from __future__ import annotations

import json
import importlib.util
import os
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import Annotated

import typer

from . import __version__
from .config import Settings
from .errors import BiliError
from .pipeline import Ingestor
from .series import DEFAULT_SERIES_LIMIT, SeriesManager
from .service import InsightService
from .storage import Store

app = typer.Typer(no_args_is_help=True, pretty_exceptions_enable=False)
series_app = typer.Typer(no_args_is_help=True, pretty_exceptions_enable=False)
app.add_typer(series_app, name="series")


def _components():
    settings = Settings.from_env()
    store = Store(settings.data_dir, work_root=settings.work_dir)
    return settings, store, InsightService(store)


def _print(value: dict, machine: bool = True) -> None:
    typer.echo(json.dumps(value, ensure_ascii=False, indent=None if machine else 2))


def _guard(fn):
    try:
        return fn()
    except BiliError as exc:
        _print(exc.as_dict())
        raise typer.Exit(1)
    except Exception as exc:
        failure = BiliError("internal_error", "Unexpected command failure", {"type": type(exc).__name__})
        _print(failure.as_dict())
        raise typer.Exit(1)


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8765):
    import uvicorn
    from .api import create_app
    if host not in {"127.0.0.1", "::1", "localhost"} and os.getenv("BILI_INSIGHT_ALLOW_NON_LOOPBACK") != "1":
        raise typer.BadParameter("serve binds only to loopback")
    if not 1 <= port <= 65535:
        raise typer.BadParameter("port must be from 1 to 65535")
    uvicorn.run(create_app(), host=host, port=port)


@app.command()
def ingest(url: str, json_output: Annotated[bool, typer.Option("--json")] = False):
    def action():
        settings, store, _ = _components()
        result = Ingestor(settings, store).ingest(url)
        _print({"ok": True, **result.as_dict()}, json_output)
    _guard(action)


@app.command()
def status(video_id: str, json_output: Annotated[bool, typer.Option("--json")] = False):
    _guard(lambda: _print(_components()[2].status(video_id), json_output))


@app.command()
def search(video_id: str, query: str, json_output: Annotated[bool, typer.Option("--json")] = False):
    _guard(lambda: _print(_components()[2].search(video_id, query), json_output))


@app.command()
def segment(video_id: str, start: Annotated[float, typer.Option("--from")], end: Annotated[float, typer.Option("--to")], json_output: Annotated[bool, typer.Option("--json")] = False):
    _guard(lambda: _print(_components()[2].segment(video_id, start, end), json_output))


@app.command()
def frame(video_id: str, at: Annotated[float, typer.Option("--at")], json_output: Annotated[bool, typer.Option("--json")] = False):
    _guard(lambda: _print(_components()[2].frame(video_id, at), json_output))


@app.command("export")
def export_command(video_id: str, format: Annotated[str, typer.Option("--format")], output: Path | None = None):
    def action():
        service = _components()[2]
        manifest = service.store.load_manifest(video_id)
        path = service.export(video_id, format, output)
        _print({"ok": True, "video_id": video_id, "source_url": manifest.source_url, "format": format, "path": str(path)})
    _guard(action)


@series_app.command("discover")
def series_discover(url: str, json_output: Annotated[bool, typer.Option("--json")] = False):
    def action():
        settings, store, _ = _components()
        result = SeriesManager(settings, store).discover(url)
        _print(result.as_dict(), json_output)
    _guard(action)


@series_app.command("ingest")
def series_ingest(url: str, json_output: Annotated[bool, typer.Option("--json")] = False, limit: int = DEFAULT_SERIES_LIMIT):
    def action():
        settings, store, _ = _components()
        _print(SeriesManager(settings, store).ingest(url, limit=limit), json_output)
    _guard(action)


@series_app.command("status")
def series_status(series_id: str, json_output: Annotated[bool, typer.Option("--json")] = False):
    def action():
        settings, store, _ = _components()
        _print(SeriesManager(settings, store).status(series_id), json_output)
    _guard(action)


@series_app.command("export")
def series_export(series_id: str, format: Annotated[str, typer.Option("--format")], output: Path | None = None):
    def action():
        settings, store, _ = _components()
        path = SeriesManager(settings, store).export(series_id, format, output)
        _print({"ok": True, "series_id": series_id, "format": format, "path": str(path)})
    _guard(action)


@app.command()
def doctor(json_output: Annotated[bool, typer.Option("--json")] = False):
    settings = Settings.from_env()
    checks = {name: shutil.which(name) for name in ("ffmpeg", "ffprobe", "yt-dlp")}
    try:
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE VIRTUAL TABLE test USING fts5(text, tokenize='trigram')")
        fts = True
    except sqlite3.Error: fts = False
    python_ok = sys.version_info[:2] == (3, 12)
    if settings.asr_backend == "faster-whisper":
        backend_ok = importlib.util.find_spec("faster_whisper") is not None
    elif settings.asr_backend == "openai":
        backend_ok = importlib.util.find_spec("openai") is not None and bool(os.getenv("OPENAI_API_KEY"))
    else:
        backend_ok = False
    ok = all(checks.values()) and fts and python_ok and backend_ok
    _print({"ok": ok, "version": __version__, "python": sys.version, "python_3_12": python_ok, "executables": checks, "uv": shutil.which("uv"), "sqlite_fts5": fts, "data_dir": str(settings.data_dir), "work_dir": str(settings.work_dir) if settings.work_dir else None, "asr_backend": settings.asr_backend, "asr_backend_available": backend_ok}, json_output)
    if not ok: raise typer.Exit(1)


if __name__ == "__main__": app()
