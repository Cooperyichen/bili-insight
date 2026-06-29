from __future__ import annotations

import ipaddress
import json
import math
import re
import socket
import urllib.error
import urllib.request
from pathlib import Path
from dataclasses import dataclass
from typing import Callable

from .config import Settings
from .errors import BiliError
from .frames import attach_frames, extract_frames
from .models import Manifest, Segment
from .process import run
from .security import NormalizedURL, normalize_url, validate_redirect
from .storage import Store, now
from .subtitles import parse_json3, parse_vtt, subtitle_choices
from .transcription import TranscriptionBackend, backend

Progress = Callable[[Manifest], None]


@dataclass(frozen=True)
class PreparedIngest:
    manifest: Manifest
    url: NormalizedURL
    info: dict


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _public_dns(host: str) -> None:
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    except socket.gaierror as exc:
        raise BiliError("dns_failed", "Could not resolve approved host", retryable=True) from exc
    if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise BiliError("unsafe_resolution", "Approved hostname resolved to a non-public address")


def resolve_short_url(value: NormalizedURL, timeout: int = 10) -> NormalizedURL:
    if not value.short:
        return value
    _public_dns(value.host)
    request = urllib.request.Request(value.url, method="HEAD", headers={"User-Agent": "bili-insight/0.1"})
    try:
        urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout)
    except urllib.error.HTTPError as response:
        location = response.headers.get("Location")
        if response.code not in {301, 302, 303, 307, 308} or not location:
            raise BiliError("short_link_failed", "Short URL did not return an approved redirect") from response
        target = validate_redirect(value, location)
        _public_dns(target.host)
        return target
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise BiliError("short_link_failed", "Short URL could not be resolved", {"reason": str(exc)}, retryable=True) from exc
    raise BiliError("short_link_failed", "Short URL did not redirect")


def derive_video_id(info: dict, selected_part: int, platform: str = "bilibili") -> str:
    raw = str(info.get("bvid") or info.get("id") or "")
    if platform == "youtube":
        if not re.fullmatch(r"[0-9A-Za-z_-]{11}", raw):
            raise BiliError("metadata_invalid", "Extractor returned no stable video id")
        return f"yt_{raw}"
    base = re.sub(r"[^0-9A-Za-z_-]", "", raw)
    if not base:
        raise BiliError("metadata_invalid", "Extractor returned no stable video id")
    return f"{base}_p{selected_part}" if selected_part != 1 else base


def reject_restricted_metadata(info: dict, platform: str) -> None:
    availability = info.get("availability")
    allowed_availability = {None, "public", "unlisted"}
    if availability not in allowed_availability:
        raise BiliError("restricted_content", "Only public, unrestricted videos are accepted", {"availability": availability})
    if platform == "youtube":
        live_status = info.get("live_status")
        if info.get("is_live") or info.get("was_live") or live_status not in (None, "not_live"):
            raise BiliError("restricted_content", "Live, upcoming, and past-live YouTube videos are not accepted", {"live_status": live_status})
        try:
            age_limit = int(info.get("age_limit") or 0)
        except (TypeError, ValueError):
            age_limit = 0
        if age_limit > 0:
            raise BiliError("restricted_content", "Age-restricted YouTube videos are not accepted", {"age_limit": age_limit})


class Ingestor:
    def __init__(self, settings: Settings, store: Store | None = None, transcriber: TranscriptionBackend | None = None):
        self.settings, self.store, self.transcriber = settings, store or Store(settings.data_dir, work_root=settings.work_dir), transcriber

    def _stage(self, manifest: Manifest, stage: str, progress: float, callback: Progress | None) -> None:
        manifest.stage, manifest.progress = stage, progress
        manifest.task_history.append({"stage": stage, "at": now()})
        self.store.save_manifest(manifest)
        if callback:
            try:
                callback(manifest)
            except Exception:
                pass

    def probe(self, url: NormalizedURL) -> dict:
        result = run(["yt-dlp", "--ignore-config", "--no-playlist", "--no-cookies", "--no-cookies-from-browser", "--age-limit", "0", "--skip-download", "--dump-single-json", url.url], timeout=self.settings.subprocess_timeout)
        try:
            value = json.loads(result.stdout)
        except (json.JSONDecodeError, TypeError) as exc:
            raise BiliError("metadata_invalid", "Extractor returned invalid metadata") from exc
        if not isinstance(value, dict):
            raise BiliError("metadata_invalid", "Extractor returned invalid metadata")
        return value

    def prepare(self, raw_url: str) -> PreparedIngest:
        normalized = resolve_short_url(normalize_url(raw_url))
        info = self.probe(normalized)
        reject_restricted_metadata(info, normalized.platform)
        try:
            duration = float(info.get("duration") or 0)
        except (TypeError, ValueError) as exc:
            raise BiliError("metadata_invalid", "Extractor returned an invalid duration") from exc
        if not math.isfinite(duration) or duration <= 0 or duration > self.settings.max_duration:
            raise BiliError("duration_limit", "Video duration is missing or exceeds the configured limit", {"duration": duration, "limit": self.settings.max_duration})
        video_id = derive_video_id(info, normalized.part, normalized.platform)
        try:
            manifest = self.store.load_manifest(video_id)
        except BiliError as exc:
            if exc.code != "not_found":
                raise
            manifest = Manifest(1, video_id, normalized.url, normalized.part, str(info.get("title") or video_id), duration, platform=normalized.platform)
            self.store.create(manifest)
        if manifest.status not in {"complete", "running"}:
            manifest.source_url = normalized.url
            manifest.selected_part = normalized.part
            manifest.platform = normalized.platform
            manifest.title = str(info.get("title") or video_id)
            manifest.duration = duration
            manifest.status, manifest.stage, manifest.progress, manifest.error = "queued", "queued", 0, None
            manifest.task_history.append({"stage": "queued", "at": now()})
            self.store.save_manifest(manifest)
        return PreparedIngest(manifest, normalized, info)

    def ingest(self, raw_url: str, callback: Progress | None = None) -> Manifest:
        return self.ingest_prepared(self.prepare(raw_url), callback)

    def ingest_prepared(self, prepared: PreparedIngest, callback: Progress | None = None) -> Manifest:
        manifest, normalized, info = prepared.manifest, prepared.url, prepared.info
        video_id = manifest.video_id
        try:
            with self.store.ingestion_lock(video_id):
                with self.store.capacity_lock(self.settings.max_concurrency):
                    return self._ingest_locked(manifest, normalized, info, callback)
        except BiliError as exc:
            if exc.code == "capacity_reached":
                current = self.store.load_manifest(video_id)
                if current.status not in {"running", "complete"}:
                    current.status, current.stage, current.error = "failed", "failed", exc.as_dict()["error"]
                    self.store.save_manifest(current)
            raise

    def _ingest_locked(self, manifest: Manifest, normalized: NormalizedURL, info: dict, callback: Progress | None) -> Manifest:
        video_id, duration = manifest.video_id, manifest.duration
        current = self.store.load_manifest(video_id)
        if current.status == "complete":
            return current
        manifest = current
        manifest.status, manifest.error, manifest.transcript_provenance = "running", None, None
        try:
            self._stage(manifest, "metadata", 0.1, callback)
            self._clear_incomplete_outputs(video_id)
            with self.store.temporary_media(video_id) as work:
                media = self._download(normalized, work)
                self._enforce_disk(work)
                self._stage(manifest, "transcript", 0.4, callback)
                segments, provenance = self._transcript(info, normalized, media, work)
                self._validate_segments(segments)
                manifest.transcript_provenance = provenance
                self._stage(manifest, "frames", 0.65, callback)
                frame_limit = min(self.settings.max_frames, max(1, self.settings.max_disk_mb * 4))
                frames = extract_frames(media, self.store.video_dir(video_id) / "frames", duration=duration, interval=self.settings.frame_interval, threshold=self.settings.scene_threshold, timeout=self.settings.subprocess_timeout, max_frames=frame_limit)
                if not frames:
                    raise BiliError("empty_frames", "No video frames could be extracted")
                self._enforce_disk(self.store.video_dir(video_id))
                attach_frames(segments, frames)
                self._stage(manifest, "index", 0.85, callback)
                self.store.write_transcript(manifest, segments)
                self._overview(manifest, segments, frames)
                self._enforce_disk(self.store.video_dir(video_id))
            manifest.status, manifest.stage, manifest.progress = "complete", "complete", 1
            manifest.task_history.append({"stage": "complete", "at": now()})
            self.store.save_manifest(manifest)
            return manifest
        except Exception as exc:
            self._clear_incomplete_outputs(video_id)
            manifest.status, manifest.stage = "failed", "failed"
            manifest.error = exc.as_dict()["error"] if isinstance(exc, BiliError) else {"code": "internal_error", "message": "Unexpected ingestion failure", "retryable": False, "details": {"type": type(exc).__name__}}
            manifest.task_history.append({"stage": "failed", "at": now()})
            self.store.save_manifest(manifest)
            raise

    def _download(self, url: NormalizedURL, work: Path) -> Path:
        run(["yt-dlp", "--ignore-config", "--no-playlist", "--no-cookies", "--no-cookies-from-browser", "--age-limit", "0", "--no-progress", "--no-write-comments", "--no-write-thumbnail", "--max-filesize", f"{self.settings.max_disk_mb}M", "-f", "bv*+ba/b", "--merge-output-format", "mp4", "-o", str(work / "media.%(ext)s"), url.url], timeout=self.settings.download_timeout)
        files = list(work.glob("media.*"))
        if not files: raise BiliError("download_missing", "Downloader produced no media file")
        return max(files, key=lambda p: p.stat().st_size)

    def _transcript(self, info: dict, url: NormalizedURL, media: Path, work: Path) -> tuple[list[Segment], str]:
        for provenance, track in subtitle_choices(info):
            for previous in work.glob("subtitle*.*"):
                previous.unlink(missing_ok=True)
            lang, ext = track["language"], track.get("ext", "vtt")
            flag = "--write-subs" if provenance == "creator_subtitle" else "--write-auto-subs"
            try:
                run(["yt-dlp", "--ignore-config", "--no-playlist", "--no-cookies", "--no-cookies-from-browser", "--age-limit", "0", "--no-progress", "--skip-download", flag, "--sub-langs", lang, "--sub-format", ext, "-o", str(work / "subtitle"), url.url], timeout=self.settings.subprocess_timeout)
            except BiliError:
                continue
            candidates = [p for p in work.glob("subtitle*.*") if p.suffix in {".json3", ".vtt", ".srt"}]
            if candidates:
                self._enforce_disk(work)
                path = candidates[0]
                try:
                    parsed = parse_json3(path, provenance, lang) if path.suffix == ".json3" else parse_vtt(path, provenance, lang)
                except (OSError, ValueError, json.JSONDecodeError):
                    continue
                if parsed: return parsed, provenance
        audio = work / "audio.wav"
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(media), "-vn", "-ac", "1", "-ar", "16000", str(audio)], timeout=self.settings.subprocess_timeout)
        self._enforce_disk(work)
        transcriber = self.transcriber or backend(self.settings.asr_backend, self.settings.whisper_model, self.settings.transcription_timeout)
        return transcriber.transcribe(audio), transcriber.name

    @staticmethod
    def _validate_segments(segments: list[Segment]) -> None:
        if not segments:
            raise BiliError("empty_transcript", "No usable subtitles or speech were found")
        for item in segments:
            if not math.isfinite(item.start) or not math.isfinite(item.end) or item.start < 0 or item.end <= item.start or not item.text.strip():
                raise BiliError("invalid_transcript", "Transcription backend returned an invalid segment")
        segments.sort(key=lambda item: (item.start, item.end))

    def _clear_incomplete_outputs(self, video_id: str) -> None:
        folder = self.store.video_dir(video_id)
        for name in ("transcript.jsonl", "transcript.vtt", "search.sqlite3", "overview.md"):
            (folder / name).unlink(missing_ok=True)
        for partial in (folder / "frames").glob("*.jpg"):
            partial.unlink(missing_ok=True)

    def _enforce_disk(self, folder: Path) -> None:
        total = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
        if total > self.settings.max_disk_mb * 1024 * 1024:
            raise BiliError("disk_limit", "Temporary media exceeds the configured disk limit", {"bytes": total})

    def _overview(self, manifest: Manifest, segments: list[Segment], frames: list[dict]) -> None:
        sample = "\n".join(f"- [{s.start:.1f}s] {s.text}" for s in segments[:30])
        text = f"# {manifest.title}\n\nSource: {manifest.source_url}\n\nDuration: {manifest.duration:.1f}s\n\nTranscript: {manifest.transcript_provenance}\n\n## Timeline\n\n{sample}\n\nFrames: {len(frames)}\n"
        self.store._atomic_text(self.store.video_dir(manifest.video_id) / "overview.md", text)
