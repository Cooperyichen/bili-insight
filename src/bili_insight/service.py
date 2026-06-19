from __future__ import annotations

import zipfile
import math
from pathlib import Path

from .errors import BiliError
from .storage import Store


class InsightService:
    def __init__(self, store: Store):
        self.store = store

    def status(self, video_id: str) -> dict:
        return {"ok": True, **self.store.load_manifest(video_id).as_dict()}

    def _complete(self, video_id: str):
        manifest = self.store.load_manifest(video_id)
        if manifest.status != "complete":
            raise BiliError("not_ready", f"Video {video_id} is not ready", {"status": manifest.status, "stage": manifest.stage}, retryable=True, status_code=409)
        return manifest

    def segment(self, video_id: str, start: float, end: float) -> dict:
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
            raise BiliError("invalid_range", "Range must satisfy 0 <= from < to")
        manifest = self._complete(video_id)
        items = [x for x in self.store.read_transcript(video_id) if float(x["end"]) > start and float(x["start"]) < end]
        return {"ok": True, "video_id": video_id, "source_url": manifest.source_url, "from": start, "to": end, "segments": items}

    def frame(self, video_id: str, at: float) -> dict:
        if not math.isfinite(at) or at < 0: raise BiliError("invalid_timestamp", "Timestamp must be finite and non-negative")
        manifest = self._complete(video_id)
        frames = self._frame_files(video_id)
        if not frames: raise BiliError("frame_not_found", "No frame is available", status_code=404)
        stamp, path = min(frames, key=lambda item: abs(item[0] - at))
        transcript = self.store.read_transcript(video_id)
        context = min(transcript, key=lambda item: abs(float(item["start"]) - stamp)) if transcript else {}
        return {"ok": True, "video_id": video_id, "source_url": manifest.source_url, "requested_at": at, "timestamp": stamp, "exact_text": context.get("text"), "transcript_provenance": context.get("transcript_provenance") or context.get("provenance") or manifest.transcript_provenance, "frame_path": str(path)}

    def frames(self, video_id: str) -> dict:
        manifest = self._complete(video_id)
        transcript = self.store.read_transcript(video_id)
        items = []
        for stamp, path in self._frame_files(video_id):
            context = min(transcript, key=lambda item: abs(float(item["start"]) - stamp)) if transcript else {}
            items.append({"video_id": video_id, "source_url": manifest.source_url, "timestamp": stamp, "exact_text": context.get("text"), "transcript_provenance": context.get("transcript_provenance") or context.get("provenance") or manifest.transcript_provenance, "frame_path": str(path)})
        return {"ok": True, "video_id": video_id, "source_url": manifest.source_url, "frames": items}

    def _frame_files(self, video_id: str) -> list[tuple[float, Path]]:
        frames = []
        frame_dir = self.store.video_dir(video_id) / "frames"
        for path in frame_dir.glob("*.jpg"):
            if path.is_symlink() or path.resolve().parent != frame_dir.resolve():
                continue
            try:
                frames.append((float(path.stem), path.resolve()))
            except ValueError:
                continue
        return sorted(frames)

    def search(self, video_id: str, query: str) -> dict:
        manifest = self._complete(video_id)
        return {"ok": True, "video_id": video_id, "source_url": manifest.source_url, "query": query, "results": self.store.search(video_id, query)}

    def export(self, video_id: str, format: str, output: Path | None = None) -> Path:
        if format not in {"markdown", "bundle"}:
            raise BiliError("invalid_format", "Format must be markdown or bundle")
        folder = self.store.video_dir(video_id)
        self._complete(video_id)
        destination = (output or Path.cwd() / f"{video_id}.{'md' if format == 'markdown' else 'zip'}").resolve()
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise BiliError("export_failed", "Could not create export directory", {"reason": str(exc)}) from exc
        if format == "markdown":
            manifest = self._complete(video_id)
            lines = [f"# {manifest.title}", "", f"Source: {manifest.source_url}", "", f"Transcript provenance: {manifest.transcript_provenance}", "", "## Transcript", ""]
            for item in self.store.read_transcript(video_id):
                frame = f" — `{item['frame_path']}`" if item.get("frame_path") else ""
                lines.append(f"- **{float(item['start']):.3f}–{float(item['end']):.3f}s** {item['text']}{frame}")
            try:
                destination.write_text("\n".join(lines) + "\n", encoding="utf-8")
            except OSError as exc:
                destination.unlink(missing_ok=True)
                raise BiliError("export_failed", "Could not create Markdown export", {"reason": str(exc)}) from exc
            return destination
        if format == "bundle":
            try:
                with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
                    durable = {"manifest.json", "transcript.jsonl", "transcript.vtt", "overview.md", "search.sqlite3"}
                    paths = [folder / name for name in durable]
                    paths.extend((folder / "frames").glob("*.jpg"))
                    for path in paths:
                        if path.is_file() and not path.is_symlink() and path.resolve() != destination:
                            archive.write(path, path.relative_to(folder))
            except (OSError, zipfile.BadZipFile) as exc:
                destination.unlink(missing_ok=True)
                raise BiliError("export_failed", "Could not create bundle", {"reason": str(exc)}) from exc
            return destination
