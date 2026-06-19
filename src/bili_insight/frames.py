from __future__ import annotations

import re
from pathlib import Path

from .models import Segment
from .process import run

_PTS = re.compile(r"frame-(\d+(?:\.\d+)?)\.jpg$")


def _dhash(path: Path) -> int:
    from PIL import Image
    with Image.open(path) as image:
        pixels = list(image.convert("L").resize((9, 8)).getdata())
    value = 0
    for row in range(8):
        for col in range(8):
            value = (value << 1) | (pixels[row * 9 + col] > pixels[row * 9 + col + 1])
    return value


def extract_frames(video: Path, destination: Path, *, duration: float, interval: int, threshold: float, timeout: int, max_frames: int = 2_000) -> list[dict]:
    destination.mkdir(parents=True, exist_ok=True)
    for old in destination.glob("*.jpg"):
        old.unlink()
    expr = f"isnan(prev_selected_t)+gte(t-prev_selected_t\\,{interval})+gt(scene\\,{threshold})"
    filters = f"select='{expr}',settb=1/1000,scale=w='min(1280\\,iw)':h=-2"
    # image2's -frame_pts names files in the encoder time base. Without an
    # explicit encoder time base FFmpeg commonly uses the input frame-rate
    # time base (for example, 1/24), which makes a 48-frame timestamp look like
    # 48 milliseconds below instead of 2 seconds.
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(video), "-vf", filters, "-fps_mode", "vfr", "-enc_time_base", "1/1000", "-frames:v", str(max_frames), "-q:v", "3", "-frame_pts", "1", str(destination / "frame-%010d.jpg")], timeout=timeout)
    candidates = sorted(destination.glob("frame-*.jpg"))
    kept: list[dict] = []
    hashes: list[int] = []
    for path in candidates:
        match = re.search(r"frame-(\d+)\.jpg$", path.name)
        stamp = float(match.group(1)) / 1000 if match else 0
        signature = _dhash(path)
        if hashes and min((signature ^ old).bit_count() for old in hashes) <= 5:
            path.unlink(missing_ok=True)
            continue
        final = destination / f"{stamp:010.3f}.jpg"
        path.replace(final)
        kept.append({"timestamp": stamp, "path": str(final.resolve())})
        hashes.append(signature)
    return kept


def attach_frames(segments: list[Segment], frames: list[dict]) -> None:
    for segment in segments:
        eligible = [f for f in frames if f["timestamp"] <= segment.start]
        if eligible:
            segment.frame_path = eligible[-1]["path"]
        elif frames:
            segment.frame_path = min(frames, key=lambda frame: abs(frame["timestamp"] - segment.start))["path"]
