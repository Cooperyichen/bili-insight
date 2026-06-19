from __future__ import annotations

import json
import html
import re
from pathlib import Path

from .models import Segment

_TAG = re.compile(r"<[^>]+>")


def subtitle_choices(info: dict) -> list[tuple[str, dict]]:
    """Return supported tracks in creator-first, automatic-second order."""
    preferred = ["zh-CN", "zh-Hans", "zh", "en"]
    manual = info.get("subtitles") or {}
    automatic = info.get("automatic_captions") or {}
    result: list[tuple[str, dict]] = []
    for provenance, pool in (("creator_subtitle", manual), ("automatic_subtitle", automatic)):
        if not isinstance(pool, dict):
            continue
        for lang in preferred + sorted(set(pool) - set(preferred)):
            if lang in pool and isinstance(pool[lang], list) and pool[lang]:
                tracks = pool[lang]
                selected = next((x for x in tracks if isinstance(x, dict) and x.get("ext") in {"json3", "vtt", "srt"}), None)
                if selected:
                    result.append((provenance, {**selected, "language": lang}))
    return result


def choose_subtitle(info: dict) -> tuple[str, dict] | None:
    choices = subtitle_choices(info)
    return choices[0] if choices else None


def parse_json3(path: Path, provenance: str, language: str | None) -> list[Segment]:
    data = json.loads(path.read_text(encoding="utf-8"))
    result = []
    for event in data.get("events", []):
        text = "".join(part.get("utf8", "") for part in event.get("segs", [])).strip()
        if not text:
            continue
        start = event.get("tStartMs", 0) / 1000
        end = start + event.get("dDurationMs", 0) / 1000
        result.append(Segment(start, end, text, provenance, language))
    return result


def parse_vtt(path: Path, provenance: str, language: str | None) -> list[Segment]:
    timestamp = re.compile(r"(?:(\d+):)?(\d+):(\d+(?:[.,]\d+)?)\s+-->\s+(?:(\d+):)?(\d+):(\d+(?:[.,]\d+)?)")
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    result: list[Segment] = []
    i = 0
    while i < len(lines):
        match = timestamp.search(lines[i])
        if not match:
            i += 1; continue
        vals = match.groups()
        start = int(vals[0] or 0) * 3600 + int(vals[1]) * 60 + float(vals[2].replace(",", "."))
        end = int(vals[3] or 0) * 3600 + int(vals[4]) * 60 + float(vals[5].replace(",", "."))
        i += 1; text = []
        while i < len(lines) and lines[i].strip():
            text.append(html.unescape(_TAG.sub("", lines[i])).strip()); i += 1
        joined = " ".join(x for x in text if x)
        if joined: result.append(Segment(start, end, joined, provenance, language))
    return result
