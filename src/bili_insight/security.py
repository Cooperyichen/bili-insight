from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit, urlunsplit

from .errors import BiliError

_HOSTS = {"www.bilibili.com", "bilibili.com", "m.bilibili.com", "b23.tv", "www.youtube.com", "m.youtube.com", "youtu.be"}
_VIDEO = re.compile(r"^/video/(BV[0-9A-Za-z]{10}|[aA][vV][0-9]+)(?:/)?$")
_B23 = re.compile(r"^/[0-9A-Za-z_-]{4,32}/?$")
_YOUTUBE_ID = re.compile(r"^[0-9A-Za-z_-]{11}$")


@dataclass(frozen=True)
class NormalizedURL:
    url: str
    host: str
    video_key: str | None
    part: int
    short: bool
    platform: str = "bilibili"


def normalize_url(raw: str) -> NormalizedURL:
    """Strictly accept approved public video URLs; strip tracking/query noise."""
    if not raw or len(raw) > 2048 or any(c in raw for c in "\r\n\t"):
        raise BiliError("invalid_url", "URL is empty, too long, or contains control characters")
    try:
        parsed = urlsplit(raw.strip())
    except ValueError as exc:
        raise BiliError("invalid_url", "Malformed URL") from exc
    host = (parsed.hostname or "").rstrip(".").lower()
    if parsed.scheme != "https" or host not in _HOSTS:
        raise BiliError("url_not_allowed", "Only approved HTTPS Bilibili and YouTube video URLs are accepted")
    try:
        port = parsed.port
    except ValueError as exc:
        raise BiliError("invalid_url", "Malformed URL port") from exc
    if parsed.username or parsed.password or port not in (None, 443):
        raise BiliError("url_not_allowed", "Credentials and nonstandard ports are not accepted")
    try:
        ipaddress.ip_address(host)
        raise BiliError("url_not_allowed", "IP-literal hosts are not accepted")
    except ValueError:
        pass
    path = parsed.path
    if host in {"www.youtube.com", "m.youtube.com", "youtu.be"}:
        return _normalize_youtube(host, path, parsed.query)
    short = host == "b23.tv"
    match = _B23.fullmatch(path) if short else _VIDEO.fullmatch(path)
    if not match:
        raise BiliError("url_not_allowed", "URL must identify a public Bilibili video")
    query = parse_qs(parsed.query, keep_blank_values=False)
    if len(query.get("p", [])) > 1:
        raise BiliError("invalid_part", "Part may be specified only once")
    part_raw = query.get("p", ["1"])[0]
    if not part_raw.isdigit() or not 1 <= int(part_raw) <= 1000:
        raise BiliError("invalid_part", "Part must be an integer from 1 to 1000")
    part = int(part_raw)
    normalized_query = urlencode({"p": part}) if part != 1 else ""
    canonical_host = "b23.tv" if short else "www.bilibili.com"
    key = None if short else match.group(1)
    if key and key.lower().startswith("av"):
        key = "av" + key[2:]
        path = f"/video/{key}"
    return NormalizedURL(urlunsplit(("https", canonical_host, path.rstrip("/"), normalized_query, "")), canonical_host, key, part, short, "bilibili")


def _normalize_youtube(host: str, path: str, raw_query: str) -> NormalizedURL:
    query = parse_qs(raw_query, keep_blank_values=False)
    video_id: str | None = None
    if host in {"www.youtube.com", "m.youtube.com"} and path == "/watch":
        values = query.get("v", [])
        if len(values) != 1:
            raise BiliError("url_not_allowed", "YouTube URL must identify one public video")
        video_id = values[0]
    elif host == "youtu.be":
        parts = [part for part in path.split("/") if part]
        if len(parts) == 1:
            video_id = parts[0]
    elif host == "www.youtube.com":
        match = re.fullmatch(r"/shorts/([^/?#]+)/?", path)
        if match:
            video_id = match.group(1)
    if not video_id or not _YOUTUBE_ID.fullmatch(video_id):
        raise BiliError("url_not_allowed", "YouTube URL must identify one public video")
    canonical = urlunsplit(("https", "www.youtube.com", "/watch", urlencode({"v": video_id}), ""))
    return NormalizedURL(canonical, "www.youtube.com", video_id, 1, False, "youtube")


def validate_redirect(source: NormalizedURL, target: str) -> NormalizedURL:
    """Validate every redirect target; b23 may redirect only to a normal video URL."""
    if not source.short:
        raise BiliError("redirect_not_allowed", "Only approved short links may redirect")
    result = normalize_url(urljoin(source.url, target))
    if result.short:
        raise BiliError("redirect_not_allowed", "Nested short-link redirects are not accepted")
    if source.part != 1:
        parsed = urlsplit(result.url)
        url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode({"p": source.part}), ""))
        result = NormalizedURL(url, result.host, result.video_key, source.part, False, result.platform)
    return result
