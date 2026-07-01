from __future__ import annotations

import json
import os
import shutil
import sqlite3
import threading
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Iterator

import fcntl

from .errors import BiliError
from .models import Manifest, Segment, SeriesItem, SeriesManifest


def now() -> str:
    return datetime.now(UTC).isoformat()


class Store:
    def __init__(self, root: Path, *, create: bool = True, work_root: Path | None = None):
        self.root = root.resolve()
        self.work_root = work_root.resolve() if work_root else None
        if not create:
            self._lock = threading.RLock()
            return
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        locks = self.root / ".locks"
        if locks.is_symlink():
            raise BiliError("unsafe_storage", "Lock directory must not be a symbolic link")
        locks.mkdir(exist_ok=True, mode=0o700)
        if self.work_root:
            if self.work_root.is_symlink():
                raise BiliError("unsafe_storage", "Work directory must not be a symbolic link")
            self.work_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._lock = threading.RLock()

    def video_dir(self, video_id: str) -> Path:
        if not video_id or len(video_id) > 128 or any(c not in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_-" for c in video_id):
            raise BiliError("invalid_video_id", "Invalid video id")
        folder = self.root / video_id
        if folder.is_symlink() or (folder.exists() and folder.resolve().parent != self.root):
            raise BiliError("unsafe_storage", "Video directory must remain inside the data root", status_code=500)
        for name in ("frames", ".work", "manifest.json", "transcript.jsonl", "transcript.vtt", "search.sqlite3", "overview.md"):
            if (folder / name).is_symlink():
                raise BiliError("unsafe_storage", f"Storage artifact must not be a symbolic link: {name}", status_code=500)
        return folder

    def series_dir(self, series_id: str) -> Path:
        if not series_id or len(series_id) > 128 or any(c not in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_-" for c in series_id):
            raise BiliError("invalid_series_id", "Invalid series id")
        base = self.root / "series"
        folder = base / series_id
        if base.is_symlink() or folder.is_symlink() or (folder.exists() and folder.resolve().parent != base.resolve()):
            raise BiliError("unsafe_storage", "Series directory must remain inside the data root", status_code=500)
        for name in ("manifest.json", "items.jsonl", "overview.md", "combined.md"):
            if (folder / name).is_symlink():
                raise BiliError("unsafe_storage", f"Series artifact must not be a symbolic link: {name}", status_code=500)
        return folder

    def create(self, manifest: Manifest) -> Path:
        folder = self.video_dir(manifest.video_id)
        (folder / "frames").mkdir(parents=True, exist_ok=True, mode=0o700)
        self.save_manifest(manifest)
        return folder

    def save_manifest(self, manifest: Manifest) -> None:
        with self._lock:
            manifest.updated_at = now()
            if not manifest.created_at:
                manifest.created_at = manifest.updated_at
            manifest.task_history = manifest.task_history[-200:]
            folder = self.video_dir(manifest.video_id)
            folder.mkdir(parents=True, exist_ok=True)
            self._atomic_json(folder / "manifest.json", manifest.as_dict())

    def load_manifest(self, video_id: str) -> Manifest:
        path = self.video_dir(video_id) / "manifest.json"
        try:
            return Manifest(**json.loads(path.read_text(encoding="utf-8")))
        except FileNotFoundError as exc:
            raise BiliError("not_found", f"Video {video_id} was not found", status_code=404) from exc
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            raise BiliError("storage_corrupt", f"Manifest for {video_id} could not be read", {"reason": str(exc)}, status_code=500) from exc

    def save_series_manifest(self, manifest: SeriesManifest) -> None:
        with self._lock:
            manifest.updated_at = now()
            if not manifest.created_at:
                manifest.created_at = manifest.updated_at
            folder = self.series_dir(manifest.series_id)
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            self._atomic_json(folder / "manifest.json", manifest.as_dict())

    def load_series_manifest(self, series_id: str) -> SeriesManifest:
        path = self.series_dir(series_id) / "manifest.json"
        try:
            return SeriesManifest(**json.loads(path.read_text(encoding="utf-8")))
        except FileNotFoundError as exc:
            raise BiliError("not_found", f"Series {series_id} was not found", status_code=404) from exc
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            raise BiliError("storage_corrupt", f"Manifest for series {series_id} could not be read", {"reason": str(exc)}, status_code=500) from exc

    def save_series_items(self, series_id: str, items: list[SeriesItem]) -> None:
        folder = self.series_dir(series_id)
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        text = "".join(json.dumps(item.as_dict(), ensure_ascii=False) + "\n" for item in items)
        self._atomic_text(folder / "items.jsonl", text)

    def load_series_items(self, series_id: str) -> list[SeriesItem]:
        path = self.series_dir(series_id) / "items.jsonl"
        if not path.exists():
            return []
        try:
            return [SeriesItem(**json.loads(line)) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            raise BiliError("storage_corrupt", f"Items for series {series_id} could not be read", {"reason": str(exc)}, status_code=500) from exc

    def write_series_text(self, series_id: str, name: str, text: str) -> Path:
        if name not in {"overview.md", "combined.md"}:
            raise BiliError("invalid_series_artifact", "Invalid series artifact")
        path = self.series_dir(series_id) / name
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._atomic_text(path, text)
        return path

    @staticmethod
    def _atomic_json(path: Path, value: object) -> None:
        Store._atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")

    @staticmethod
    def _atomic_text(path: Path, value: str) -> None:
        temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            temp.write_text(value, encoding="utf-8")
            temp.chmod(0o600)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)

    def write_transcript(self, manifest: Manifest, segments: list[Segment]) -> None:
        folder = self.video_dir(manifest.video_id)
        jsonl = "".join(json.dumps(s.as_dict(video_id=manifest.video_id, source_url=manifest.source_url), ensure_ascii=False) + "\n" for s in segments)
        jsonl_path = folder / "transcript.jsonl"
        vtt_path = folder / "transcript.vtt"
        index_path = folder / "search.sqlite3"
        jsonl_temp = folder / f".transcript.{os.getpid()}.tmp.jsonl"
        vtt_temp = folder / f".transcript.{os.getpid()}.tmp.vtt"
        index_temp = folder / f".search.{os.getpid()}.tmp.sqlite3"
        try:
            jsonl_temp.write_text(jsonl, encoding="utf-8")
            vtt_temp.write_text(to_vtt(segments), encoding="utf-8")
            jsonl_temp.chmod(0o600)
            vtt_temp.chmod(0o600)
            self._write_index(index_temp, manifest, segments)
            index_temp.chmod(0o600)
            jsonl_temp.replace(jsonl_path)
            vtt_temp.replace(vtt_path)
            index_temp.replace(index_path)
        finally:
            jsonl_temp.unlink(missing_ok=True)
            vtt_temp.unlink(missing_ok=True)
            index_temp.unlink(missing_ok=True)

    def read_transcript(self, video_id: str) -> list[dict]:
        path = self.video_dir(video_id) / "transcript.jsonl"
        if not path.exists():
            if self.load_manifest(video_id).status == "complete":
                raise BiliError("storage_corrupt", f"Transcript for {video_id} is missing", status_code=500)
            return []
        try:
            return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            raise BiliError("storage_corrupt", f"Transcript for {video_id} could not be read", {"reason": str(exc)}, status_code=500) from exc

    @staticmethod
    def _write_index(path: Path, manifest: Manifest, segments: list[Segment]) -> None:
        with closing(sqlite3.connect(path)) as db:
            db.executescript("DROP TABLE IF EXISTS transcript; CREATE VIRTUAL TABLE transcript USING fts5(text, start UNINDEXED, end UNINDEXED, provenance UNINDEXED, source_url UNINDEXED, frame_path UNINDEXED, tokenize='trigram');")
            db.executemany("INSERT INTO transcript VALUES (?, ?, ?, ?, ?, ?)", [(s.text, s.start, s.end, s.provenance, manifest.source_url, s.frame_path) for s in segments])
            db.commit()

    def search(self, video_id: str, query: str, limit: int = 50) -> list[dict]:
        manifest = self.load_manifest(video_id)
        if not query.strip() or len(query) > 500:
            raise BiliError("invalid_query", "Search query must contain 1 to 500 characters")
        db_path = self.video_dir(video_id) / "search.sqlite3"
        if not db_path.exists():
            raise BiliError("storage_corrupt", f"Search index for {video_id} is missing", status_code=500)
        try:
            with closing(sqlite3.connect(db_path)) as db:
                if len(query) < 3:
                    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                    rows = db.execute("SELECT start,end,text,provenance,frame_path,0.0 FROM transcript WHERE text LIKE ? ESCAPE '\\' ORDER BY start LIMIT ?", (f"%{escaped}%", min(max(limit, 1), 100))).fetchall()
                else:
                    rows = db.execute("SELECT start,end,text,provenance,frame_path,bm25(transcript) FROM transcript WHERE transcript MATCH ? ORDER BY bm25(transcript) LIMIT ?", (query, min(max(limit, 1), 100))).fetchall()
        except sqlite3.OperationalError as exc:
            raise BiliError("invalid_query", "Invalid FTS5 query", {"reason": str(exc)}) from exc
        return [{"video_id": video_id, "source_url": manifest.source_url, "start": float(r[0]), "end": float(r[1]), "text": r[2], "provenance": r[3], "transcript_provenance": r[3], "frame_path": r[4], "score": r[5]} for r in rows]

    def delete(self, video_id: str) -> None:
        folder = self.video_dir(video_id)
        with self.ingestion_lock(video_id):
            if not folder.exists():
                raise BiliError("not_found", f"Video {video_id} was not found", status_code=404)
            shutil.rmtree(folder)

    @contextmanager
    def ingestion_lock(self, video_id: str) -> Iterator[None]:
        lock_path = self.root / ".locks" / f"{video_id}.lock"
        with lock_path.open("a+b") as stream:
            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise BiliError("already_running", f"Video {video_id} is already being ingested", retryable=True, status_code=409) from exc
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    @contextmanager
    def capacity_lock(self, maximum: int) -> Iterator[None]:
        streams = []
        selected = None
        try:
            for index in range(maximum):
                stream = (self.root / ".locks" / f"capacity-{index}.lock").open("a+b")
                streams.append(stream)
                try:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    selected = stream
                    break
                except BlockingIOError:
                    continue
            if selected is None:
                raise BiliError("capacity_reached", "Ingestion concurrency limit reached", retryable=True, status_code=429)
            yield
        finally:
            if selected is not None:
                fcntl.flock(selected.fileno(), fcntl.LOCK_UN)
            for stream in streams:
                stream.close()

    def list(self) -> list[dict]:
        result = []
        for path in sorted(self.root.glob("*/manifest.json")):
            try:
                result.append(self.load_manifest(path.parent.name).as_dict())
            except (BiliError, OSError, json.JSONDecodeError):
                continue
        return result

    @contextmanager
    def temporary_media(self, video_id: str) -> Iterator[Path]:
        video_folder = self.video_dir(video_id)
        folder = self.work_root / video_id if self.work_root else video_folder / ".work"
        if folder.is_symlink() or (folder.exists() and folder.resolve().parent != (self.work_root or video_folder).resolve()):
            raise BiliError("unsafe_storage", "Temporary work directory escaped its configured root", status_code=500)
        if folder.exists():
            try:
                shutil.rmtree(folder)
            except OSError as exc:
                raise BiliError("cleanup_failed", "Stale temporary media could not be removed", {"path": str(folder), "reason": str(exc)}) from exc
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            yield folder
        finally:
            if folder.exists():
                try:
                    shutil.rmtree(folder)
                except OSError as exc:
                    raise BiliError("cleanup_failed", "Temporary media could not be removed", {"path": str(folder), "reason": str(exc)}) from exc
            if folder.exists():
                raise BiliError("cleanup_failed", "Temporary media could not be removed", {"path": str(folder)})


def _ts(value: float) -> str:
    ms = round(value * 1000)
    hours, ms = divmod(ms, 3_600_000)
    minutes, ms = divmod(ms, 60_000)
    seconds, ms = divmod(ms, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02}.{ms:03}"


def to_vtt(segments: list[Segment]) -> str:
    chunks = ["WEBVTT\n"]
    for i, item in enumerate(segments, 1):
        text = item.text.replace("\r", "").replace("-->", "→")
        chunks.append(f"{i}\n{_ts(item.start)} --> {_ts(item.end)}\n{text}\n")
    return "\n".join(chunks)
