from __future__ import annotations

import asyncio
import concurrent.futures
import os
import re
import tempfile
import threading
from pathlib import Path

from fastapi import FastAPI, Form, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.background import BackgroundTask

from .config import Settings
from .errors import BiliError
from .pipeline import Ingestor
from .security import normalize_url
from .service import InsightService
from .storage import Store


def create_app(settings: Settings | None = None, ingestor: Ingestor | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    store = ingestor.store if ingestor else Store(settings.data_dir, work_root=settings.work_dir)
    runtime_paths = {"data": settings.data_dir}
    if settings.work_dir:
        runtime_paths["work"] = settings.work_dir
    for label, variable in (("cache", "XDG_CACHE_HOME"), ("models", "HF_HOME")):
        if value := os.getenv(variable):
            path = Path(value).expanduser().resolve()
            path.mkdir(parents=True, exist_ok=True, mode=0o700)
            runtime_paths[label] = path
    ingestor = ingestor or Ingestor(settings, store)
    service = InsightService(store)
    app = FastAPI(title="bili-insight", version="0.1.0")
    base = Path(__file__).parent
    templates = Jinja2Templates(directory=base / "templates")
    app.mount("/static", StaticFiles(directory=base / "static"), name="static")
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=settings.max_concurrency, thread_name_prefix="bili-ingest")
    probe_executor = concurrent.futures.ThreadPoolExecutor(max_workers=settings.max_concurrency, thread_name_prefix="bili-probe")
    active: dict[str, concurrent.futures.Future] = {}
    active_sources: dict[str, str] = {}
    pending_sources: set[str] = set()
    active_lock = threading.Lock()

    def submit(prepared, requested_url: str) -> bool:
        video_id = prepared.manifest.video_id
        with active_lock:
            pending_sources.discard(requested_url)
            current = active.get(video_id)
            if current and not current.done():
                return False
            future = executor.submit(ingestor.ingest_prepared, prepared)
            active[video_id] = future
            active_sources[requested_url] = video_id
        # add_done_callback invokes synchronously when the future has already
        # completed. Register outside active_lock so a fast job cannot deadlock
        # when _finished acquires the same lock.
        future.add_done_callback(lambda done, key=video_id: _finished(key, done))
        return True

    def _finished(video_id: str, future: concurrent.futures.Future) -> None:
        if not future.cancelled():
            future.exception()
        with active_lock:
            if active.get(video_id) is future:
                active.pop(video_id, None)
                for source, identifier in list(active_sources.items()):
                    if identifier == video_id:
                        active_sources.pop(source, None)

    async def prepare_task(raw_url: str):
        requested_url = normalize_url(raw_url).url
        with active_lock:
            existing_id = active_sources.get(requested_url)
            if existing_id:
                return ingestor.store.load_manifest(existing_id), False
            if requested_url in pending_sources:
                raise BiliError("already_queued", "This URL is already being prepared", retryable=True, status_code=409)
            if len(active) + len(pending_sources) >= settings.max_concurrency:
                raise BiliError("capacity_reached", "Ingestion concurrency limit reached", retryable=True, status_code=429)
            pending_sources.add(requested_url)
        try:
            prepared = await asyncio.get_running_loop().run_in_executor(probe_executor, ingestor.prepare, raw_url)
        except Exception:
            with active_lock:
                pending_sources.discard(requested_url)
            raise
        if prepared.manifest.status == "complete":
            with active_lock:
                pending_sources.discard(requested_url)
            return prepared.manifest, False
        return prepared.manifest, submit(prepared, requested_url)

    @app.on_event("shutdown")
    def shutdown_executor() -> None:
        executor.shutdown(wait=False, cancel_futures=True)
        probe_executor.shutdown(wait=False, cancel_futures=True)

    @app.exception_handler(BiliError)
    async def bili_error(_: Request, exc: BiliError):
        return JSONResponse(exc.as_dict(), status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        error = BiliError("validation_error", "Request validation failed", {"errors": jsonable_encoder(exc.errors())})
        return JSONResponse(error.as_dict(), status_code=422)

    @app.exception_handler(Exception)
    async def internal_error(_: Request, exc: Exception):
        error = BiliError("internal_error", "Unexpected server error", {"type": type(exc).__name__}, status_code=500)
        return JSONResponse(error.as_dict(), status_code=500)

    @app.middleware("http")
    async def loopback_guard(request: Request, call_next):
        host = request.headers.get("host", "").lower()
        if not re.fullmatch(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?", host):
            error = BiliError("host_not_allowed", "Only loopback Host headers are accepted", status_code=400)
            return JSONResponse(error.as_dict(), status_code=400)
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            cross_site = request.headers.get("sec-fetch-site") == "cross-site"
            if cross_site or (origin and origin.lower() != f"http://{host}"):
                error = BiliError("origin_not_allowed", "Cross-origin state changes are not accepted", status_code=403)
                return JSONResponse(error.as_dict(), status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/", response_class=HTMLResponse)
    async def home(request: Request):
        return templates.TemplateResponse(request=request, name="index.html", context={"videos": store.list()})

    @app.get("/healthz")
    async def health():
        def writable(path: Path) -> bool:
            probe: Path | None = None
            result = False
            try:
                descriptor, name = tempfile.mkstemp(prefix=".health-", dir=path)
                os.close(descriptor)
                probe = Path(name)
                result = True
            except OSError:
                result = False
            finally:
                if probe:
                    try:
                        probe.unlink(missing_ok=True)
                    except OSError:
                        result = False
            return result

        checks = {label: path.is_dir() and writable(path) for label, path in runtime_paths.items()}
        healthy = all(checks.values())
        return JSONResponse({"ok": healthy, "status": "healthy" if healthy else "unhealthy", "checks": checks}, status_code=200 if healthy else 503)

    @app.post("/import")
    async def import_form(url: str = Form(...)):
        manifest, _ = await prepare_task(url)
        return RedirectResponse(f"/?video={manifest.video_id}", status_code=303)

    @app.post("/api/ingest", status_code=202)
    async def ingest_api(payload: dict):
        raw_url = str(payload.get("url", ""))
        manifest, accepted = await prepare_task(raw_url)
        return {"ok": True, "accepted": accepted, "video_id": manifest.video_id, "status": manifest.status, "source_url": manifest.source_url}

    @app.get("/api/videos")
    async def videos(): return {"ok": True, "videos": store.list()}

    @app.get("/api/videos/{video_id}")
    async def detail(video_id: str):
        status = service.status(video_id)
        complete = status["status"] == "complete"
        return {**status, "transcript": store.read_transcript(video_id) if complete else [], "frames": service.frames(video_id)["frames"] if complete else []}

    @app.get("/api/videos/{video_id}/search")
    async def search(video_id: str, q: str = Query(...)): return service.search(video_id, q)

    @app.get("/api/videos/{video_id}/segment")
    async def segment(video_id: str, start: float, end: float): return service.segment(video_id, start, end)

    @app.get("/api/videos/{video_id}/frame")
    async def frame(video_id: str, at: float): return service.frame(video_id, at)

    @app.get("/api/videos/{video_id}/frames")
    async def frames(video_id: str): return service.frames(video_id)

    @app.get("/api/videos/{video_id}/frames/{name}")
    async def frame_file(video_id: str, name: str):
        if Path(name).name != name or not name.endswith(".jpg"):
            raise BiliError("invalid_frame", "Invalid frame name")
        service._complete(video_id)
        path = store.video_dir(video_id) / "frames" / name
        if path.is_symlink() or not path.is_file(): raise BiliError("frame_not_found", "Frame was not found", status_code=404)
        return FileResponse(path, media_type="image/jpeg")

    @app.get("/api/videos/{video_id}/export/{format}")
    async def export(video_id: str, format: str):
        if format not in {"markdown", "bundle"}:
            raise BiliError("invalid_format", "Format must be markdown or bundle")
        exports = settings.data_dir / ".exports"
        exports.mkdir(parents=True, exist_ok=True)
        suffix = ".md" if format == "markdown" else ".zip"
        descriptor, raw_path = tempfile.mkstemp(prefix=f"{video_id}-", suffix=suffix, dir=exports)
        os.close(descriptor)
        Path(raw_path).unlink(missing_ok=True)
        try:
            path = await asyncio.to_thread(service.export, video_id, format, Path(raw_path))
        except Exception:
            Path(raw_path).unlink(missing_ok=True)
            raise
        return FileResponse(path, filename=f"{video_id}{suffix}", media_type="text/markdown; charset=utf-8" if format == "markdown" else "application/zip", background=BackgroundTask(path.unlink, missing_ok=True))

    @app.delete("/api/videos/{video_id}")
    async def delete(video_id: str):
        with active_lock:
            if video_id in active and not active[video_id].done():
                raise BiliError("already_running", "Cannot delete an active ingestion", retryable=True, status_code=409)
        await asyncio.to_thread(store.delete, video_id)
        return {"ok": True, "video_id": video_id}

    return app
