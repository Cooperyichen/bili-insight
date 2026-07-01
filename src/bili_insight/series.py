from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

from .config import Settings
from .errors import BiliError
from .models import SeriesItem, SeriesManifest
from .pipeline import Ingestor, reject_restricted_metadata, resolve_short_url
from .process import run
from .security import normalize_url
from .storage import Store

DEFAULT_SERIES_LIMIT = 20
BILIBILI_API_HOST = "https://api.bilibili.com"


@dataclass(frozen=True)
class SeriesDiscovery:
    manifest: SeriesManifest
    items: list[SeriesItem]
    no_series_found: bool = False
    reason: str | None = None

    def as_dict(self) -> dict:
        return {
            "ok": True,
            "series": self.manifest.as_dict(),
            "items": [item.as_dict() for item in self.items],
            "no_series_found": self.no_series_found,
            "reason": self.reason,
        }


class SeriesManager:
    def __init__(self, settings: Settings, store: Store | None = None, ingestor: Ingestor | None = None):
        self.settings = settings
        self.store = store or Store(settings.data_dir, work_root=settings.work_dir)
        self.ingestor = ingestor or Ingestor(settings, self.store)

    def discover(self, raw_url: str, *, limit: int = DEFAULT_SERIES_LIMIT) -> SeriesDiscovery:
        limit = _clean_limit(limit)
        explicit = _explicit_playlist_url(raw_url)
        if explicit:
            return self._discover_explicit(explicit, limit)
        try:
            normalized = normalize_url(raw_url)
        except BiliError:
            normalized = None
        if normalized and normalized.platform == "bilibili":
            try:
                info = self._flat_probe(normalized.url)
                items = _items_from_entries(info, normalized.platform, limit)
            except BiliError:
                info = {}
                items = []
            if items:
                return self._persist_discovery(normalized.url, normalized.platform, "explicit_playlist", str(info.get("title") or "") or None, items, limit, no_series_found=False, reason=None)
            return self._discover_bilibili_season(normalized, limit)
        return self._discover_title_clue(raw_url, limit)

    def ingest(self, raw_url: str, *, limit: int = DEFAULT_SERIES_LIMIT) -> dict:
        discovery = self.discover(raw_url, limit=limit)
        manifest, items = discovery.manifest, discovery.items
        if discovery.no_series_found:
            return discovery.as_dict()
        manifest.status = "processing"
        self.store.save_series_manifest(manifest)
        self.store.save_series_items(manifest.series_id, items)
        failures = 0
        for index, item in enumerate(items):
            item.status = "processing"
            self.store.save_series_items(manifest.series_id, items)
            try:
                video = self.ingestor.ingest(item.source_url)
                item.video_id = video.video_id
                item.status = "complete" if video.status == "complete" else video.status
                item.error = video.error
                if item.status != "complete":
                    failures += 1
            except Exception as exc:
                failures += 1
                item.status = "failed"
                item.error = exc.as_dict()["error"] if isinstance(exc, BiliError) else {"code": "internal_error", "message": "Unexpected series item failure", "retryable": False, "details": {"type": type(exc).__name__}}
            items[index] = item
            self.store.save_series_items(manifest.series_id, items)
            self._write_markdown(manifest, items)
        manifest.item_count = len(items)
        manifest.status = "complete" if failures == 0 else ("failed" if failures == len(items) else "partial")
        self.store.save_series_manifest(manifest)
        self._write_markdown(manifest, items)
        return {"ok": True, "series": manifest.as_dict(), "items": [item.as_dict() for item in items], "no_series_found": False, "reason": None}

    def status(self, series_id: str) -> dict:
        manifest = self.store.load_series_manifest(series_id)
        items = self.store.load_series_items(series_id)
        return {"ok": True, "series": manifest.as_dict(), "items": [item.as_dict() for item in items]}

    def export(self, series_id: str, format: str, output: Path | None = None) -> Path:
        if format not in {"markdown", "bundle"}:
            raise BiliError("invalid_format", "Format must be markdown or bundle")
        manifest = self.store.load_series_manifest(series_id)
        items = self.store.load_series_items(series_id)
        self._write_markdown(manifest, items)
        destination = (output or Path.cwd() / f"{series_id}.{'md' if format == 'markdown' else 'zip'}").resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        folder = self.store.series_dir(series_id)
        if format == "markdown":
            source = folder / "combined.md"
            try:
                destination.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
            except OSError as exc:
                destination.unlink(missing_ok=True)
                raise BiliError("export_failed", "Could not create series Markdown export", {"reason": str(exc)}) from exc
            return destination
        try:
            with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
                for name in ("manifest.json", "items.jsonl", "overview.md", "combined.md"):
                    path = folder / name
                    if path.is_file() and not path.is_symlink():
                        archive.write(path, f"series/{series_id}/{name}")
                refs = [{"order": item.order, "video_id": item.video_id, "source_url": item.source_url, "overview": str(self.store.video_dir(item.video_id) / "overview.md") if item.video_id else None} for item in items]
                archive.writestr(f"series/{series_id}/video-artifacts.json", json.dumps(refs, ensure_ascii=False, indent=2) + "\n")
        except (OSError, zipfile.BadZipFile) as exc:
            destination.unlink(missing_ok=True)
            raise BiliError("export_failed", "Could not create series bundle", {"reason": str(exc)}) from exc
        return destination

    def _discover_explicit(self, source_url: str, limit: int) -> SeriesDiscovery:
        info = self._flat_probe(source_url)
        platform = "youtube" if "youtube.com" in source_url or "youtu.be" in source_url else "bilibili"
        items = _items_from_entries(info, platform, limit)
        return self._persist_discovery(source_url, platform, "explicit_playlist", str(info.get("title") or "") or None, items, limit, no_series_found=not items, reason=None if items else "no_playlist_entries")

    def _discover_title_clue(self, raw_url: str, limit: int) -> SeriesDiscovery:
        normalized = normalize_url(raw_url)
        info = self.ingestor.probe(normalized)
        reject_restricted_metadata(info, normalized.platform)
        clue = _title_clue(str(info.get("title") or ""))
        if not clue:
            return self._persist_discovery(normalized.url, normalized.platform, "title_clue", str(info.get("title") or "") or None, [], limit, no_series_found=True, reason="no_title_clue")
        listing = _creator_listing_url(info)
        if not listing:
            return self._persist_discovery(normalized.url, normalized.platform, "title_clue", str(info.get("title") or "") or None, [], limit, no_series_found=True, reason="no_creator_listing")
        listing_info = self._flat_probe(listing)
        items = []
        for item in _items_from_entries(listing_info, normalized.platform, limit * 4):
            title = _fold_title(item.title)
            if clue in title:
                items.append(item)
            if len(items) >= limit:
                break
        return self._persist_discovery(normalized.url, normalized.platform, "title_clue", clue, items, limit, no_series_found=not items, reason=None if items else "no_matching_titles")

    def _discover_bilibili_season(self, normalized, limit: int) -> SeriesDiscovery:
        source = resolve_short_url(normalized, timeout=_api_timeout(self.settings)) if normalized.short else normalized
        bvid = source.video_key or ""
        if not re.fullmatch(r"BV[0-9A-Za-z]{10}", bvid):
            return self._persist_discovery(source.url, source.platform, "bilibili_season", None, [], limit, no_series_found=True, reason="no_bilibili_season")
        view = self._bilibili_api_json("/x/web-interface/view", {"bvid": bvid}, referer=source.url)
        data = _required_dict(view.get("data"), "view data")
        owner = data.get("owner")
        season_id = data.get("season_id")
        if not season_id or not isinstance(owner, dict) or not owner.get("mid"):
            return self._persist_discovery(source.url, source.platform, "bilibili_season", str(data.get("title") or "") or None, [], limit, no_series_found=True, reason="no_bilibili_season")
        season = self._bilibili_api_json(
            "/x/polymer/web-space/seasons_archives_list",
            {"mid": str(owner["mid"]), "season_id": str(season_id), "page_num": "1", "page_size": "30"},
            referer=source.url,
        )
        season_data = _required_dict(season.get("data"), "season data")
        archives = season_data.get("archives")
        if not isinstance(archives, list):
            raise BiliError("metadata_invalid", "Bilibili season API returned invalid archives")
        meta = season_data.get("meta") if isinstance(season_data.get("meta"), dict) else {}
        title = str(meta.get("name") or meta.get("title") or data.get("title") or "") or None
        items = _items_from_bilibili_archives(archives, limit)
        return self._persist_discovery(source.url, source.platform, "bilibili_season", title, items, limit, no_series_found=not items, reason=None if items else "no_bilibili_season_entries")

    def _bilibili_api_json(self, path: str, query: dict[str, str], *, referer: str) -> dict:
        url = f"{BILIBILI_API_HOST}{path}?{urlencode(query)}"
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "bili-insight/0.1",
                "Referer": referer,
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=_api_timeout(self.settings)) as response:
                raw = response.read(2_000_000)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise BiliError("bilibili_api_failed", "Bilibili public season API request failed", {"reason": str(exc)}, retryable=True) from exc
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BiliError("metadata_invalid", "Bilibili public season API returned invalid JSON") from exc
        if not isinstance(value, dict):
            raise BiliError("metadata_invalid", "Bilibili public season API returned invalid metadata")
        if value.get("code") != 0:
            raise BiliError("bilibili_api_failed", "Bilibili public season API returned an error", {"code": value.get("code"), "message": value.get("message")})
        return value

    def _persist_discovery(self, source_url: str, platform: str, method: str, title: str | None, items: list[SeriesItem], limit: int, *, no_series_found: bool, reason: str | None) -> SeriesDiscovery:
        series_id = _series_id(platform, method, source_url, title or "")
        manifest = SeriesManifest(series_id, source_url, platform, method, title, len(items), limit, status="discovered")
        self.store.save_series_manifest(manifest)
        self.store.save_series_items(series_id, items)
        self._write_markdown(manifest, items)
        return SeriesDiscovery(manifest, items, no_series_found, reason)

    def _flat_probe(self, url: str) -> dict:
        result = run(["yt-dlp", "--ignore-config", "--flat-playlist", "--no-cookies", "--no-cookies-from-browser", "--age-limit", "0", "--skip-download", "--dump-single-json", url], timeout=self.settings.subprocess_timeout)
        try:
            value = json.loads(result.stdout)
        except (json.JSONDecodeError, TypeError) as exc:
            raise BiliError("metadata_invalid", "Extractor returned invalid series metadata") from exc
        if not isinstance(value, dict):
            raise BiliError("metadata_invalid", "Extractor returned invalid series metadata")
        return value

    def _write_markdown(self, manifest: SeriesManifest, items: list[SeriesItem]) -> None:
        title = manifest.title or manifest.series_id
        overview = [f"# {title}", "", f"Source: {manifest.source_url}", f"Status: {manifest.status}", "", "## Items", ""]
        combined = [f"# {title}", "", f"Source: {manifest.source_url}", ""]
        for item in items:
            overview_path = str(self.store.video_dir(item.video_id) / "overview.md") if item.video_id else ""
            link = f" - {overview_path}" if overview_path else ""
            overview.append(f"{item.order}. [{item.status}] {item.title} - {item.source_url}{link}")
            combined.extend([f"## {item.order}. {item.title}", "", f"Source: {item.source_url}", ""])
            if item.video_id:
                path = self.store.video_dir(item.video_id) / "overview.md"
                if path.exists() and not path.is_symlink():
                    combined.append(path.read_text(encoding="utf-8").strip())
                else:
                    combined.append(f"Video artifact: {path}")
            elif item.error:
                combined.append(f"Error: {item.error.get('code')}")
            else:
                combined.append(f"Status: {item.status}")
            combined.append("")
        self.store.write_series_text(manifest.series_id, "overview.md", "\n".join(overview) + "\n")
        self.store.write_series_text(manifest.series_id, "combined.md", "\n".join(combined) + "\n")


def _clean_limit(limit: int) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError):
        value = DEFAULT_SERIES_LIMIT
    return min(max(value, 1), 500)


def _api_timeout(settings: Settings) -> int:
    try:
        return min(max(int(settings.subprocess_timeout), 1), 30)
    except (TypeError, ValueError):
        return 30


def _series_id(platform: str, method: str, source_url: str, title: str) -> str:
    digest = hashlib.sha256(f"{platform}\n{method}\n{source_url}\n{title}".encode("utf-8")).hexdigest()[:16]
    return f"{platform}_{method}_{digest}"


def _explicit_playlist_url(raw_url: str) -> str | None:
    parsed = urlsplit(raw_url.strip())
    host = (parsed.hostname or "").rstrip(".").lower()
    if parsed.scheme != "https":
        return None
    if host in {"www.youtube.com", "m.youtube.com"} and parsed.path == "/playlist":
        query = parse_qs(parsed.query)
        values = query.get("list", [])
        if len(values) == 1 and values[0]:
            return urlunsplit(("https", "www.youtube.com", "/playlist", urlencode({"list": values[0]}), ""))
    if host in {"www.youtube.com", "m.youtube.com"} and parsed.path == "/watch":
        query = parse_qs(parsed.query)
        lists = query.get("list", [])
        if len(lists) == 1 and lists[0]:
            return urlunsplit(("https", "www.youtube.com", "/playlist", urlencode({"list": lists[0]}), ""))
    return None


def _items_from_entries(info: dict, platform: str, limit: int) -> list[SeriesItem]:
    entries = info.get("entries") or []
    if not isinstance(entries, list):
        return []
    seen: set[str] = set()
    items: list[SeriesItem] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        url = _entry_url(entry, platform)
        if not url or url in seen:
            continue
        try:
            normalized = normalize_url(url)
        except BiliError:
            continue
        if normalized.platform != platform or normalized.url in seen:
            continue
        seen.add(normalized.url)
        items.append(SeriesItem(len(items) + 1, str(entry.get("title") or normalized.video_key or normalized.url), normalized.url))
        if len(items) >= limit:
            break
    return items


def _items_from_bilibili_archives(archives: list, limit: int) -> list[SeriesItem]:
    seen: set[str] = set()
    items: list[SeriesItem] = []
    for archive in archives:
        if not isinstance(archive, dict):
            continue
        bvid = archive.get("bvid")
        if not isinstance(bvid, str) or not re.fullmatch(r"BV[0-9A-Za-z]{10}", bvid):
            continue
        url = f"https://www.bilibili.com/video/{bvid}"
        if url in seen:
            continue
        seen.add(url)
        title = str(archive.get("title") or bvid)
        items.append(SeriesItem(len(items) + 1, title, url))
        if len(items) >= limit:
            break
    return items


def _required_dict(value, label: str) -> dict:
    if not isinstance(value, dict):
        raise BiliError("metadata_invalid", f"Bilibili public season API returned invalid {label}")
    return value


def _entry_url(entry: dict, platform: str) -> str | None:
    for key in ("webpage_url", "original_url"):
        value = entry.get(key)
        if isinstance(value, str) and value.startswith("https://"):
            return value
    raw = entry.get("url") or entry.get("id")
    if not raw:
        return None
    value = str(raw)
    if value.startswith("https://"):
        return value
    if platform == "youtube" and re.fullmatch(r"[0-9A-Za-z_-]{11}", value):
        return f"https://www.youtube.com/watch?v={value}"
    return None


def _fold_title(title: str) -> str:
    words = re.findall(r"[0-9a-zA-Z]+", title.casefold())
    return " ".join(words)


def _title_clue(title: str) -> str | None:
    folded = _fold_title(title)
    patterns = [
        r"^(.*?)\s+(?:ep|episode|part|pt)\s*[0-9]+(?:\s|$)",
        r"^(.*?)\s+[0-9]{1,3}(?:\s|$)",
    ]
    for pattern in patterns:
        match = re.search(pattern, folded)
        if match:
            clue = " ".join(match.group(1).split())
            if len(clue) >= 6 and len(clue.split()) >= 2:
                return clue
    return None


def _creator_listing_url(info: dict) -> str | None:
    uploader_id = info.get("uploader_id") or info.get("channel_id")
    if not uploader_id:
        return None
    for key in ("channel_url", "uploader_url"):
        value = info.get(key)
        if isinstance(value, str) and _allowed_creator_listing(value):
            return value
    return None


def _allowed_creator_listing(url: str) -> bool:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").rstrip(".").lower()
    if parsed.scheme != "https":
        return False
    if host in {"www.youtube.com", "m.youtube.com"}:
        return bool(re.fullmatch(r"/(?:@[^/?#]+|channel/[^/?#]+|c/[^/?#]+|user/[^/?#]+)/?(?:videos)?/?", parsed.path))
    if host in {"space.bilibili.com", "www.bilibili.com"}:
        return bool(re.fullmatch(r"/[0-9]+/?", parsed.path) or re.fullmatch(r"/medialist/detail/ml[0-9]+/?", parsed.path))
    return False
