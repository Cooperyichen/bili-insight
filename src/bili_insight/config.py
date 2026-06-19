from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _positive_int(name: str, default: int, *, maximum: int | None = None) -> int:
    try:
        value = int(os.getenv(name, default))
        if value <= 0 or (maximum is not None and value > maximum):
            return default
        return value
    except (TypeError, ValueError):
        return default


def _threshold(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name, default))
        return value if 0 < value < 1 else default
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    work_dir: Path | None = None
    max_duration: int = 4 * 60 * 60
    max_disk_mb: int = 10_240
    max_concurrency: int = 1
    subprocess_timeout: int = 30 * 60
    download_timeout: int = 30 * 60
    transcription_timeout: int = 60 * 60
    frame_interval: int = 30
    max_frames: int = 2_000
    scene_threshold: float = 0.35
    asr_backend: str = "faster-whisper"
    whisper_model: str = "small"

    @classmethod
    def from_env(cls, data_dir: Path | None = None) -> "Settings":
        configured = os.getenv("BILI_INSIGHT_DATA_DIR")
        xdg = os.getenv("XDG_DATA_HOME")
        default_root = (Path(xdg) if xdg else Path.home() / ".local/share") / "bili-insight"
        root = data_dir or (Path(configured) if configured else default_root)
        work = os.getenv("BILI_INSIGHT_WORK_DIR")
        return cls(
            data_dir=root.expanduser().resolve(),
            work_dir=Path(work).expanduser().resolve() if work else None,
            max_duration=_positive_int("BILI_INSIGHT_MAX_DURATION", 14_400),
            max_disk_mb=_positive_int("BILI_INSIGHT_MAX_DISK_MB", 10_240),
            max_concurrency=_positive_int("BILI_INSIGHT_MAX_CONCURRENCY", 1, maximum=64),
            subprocess_timeout=_positive_int("BILI_INSIGHT_SUBPROCESS_TIMEOUT", 1_800),
            download_timeout=_positive_int("BILI_INSIGHT_DOWNLOAD_TIMEOUT", 1_800),
            transcription_timeout=_positive_int("BILI_INSIGHT_TRANSCRIPTION_TIMEOUT", 3_600),
            frame_interval=_positive_int("BILI_INSIGHT_FRAME_INTERVAL", 30),
            max_frames=_positive_int("BILI_INSIGHT_MAX_FRAMES", 2_000),
            scene_threshold=_threshold("BILI_INSIGHT_SCENE_THRESHOLD", 0.35),
            asr_backend=os.getenv("BILI_INSIGHT_ASR_BACKEND", "faster-whisper").strip().lower() or "faster-whisper",
            whisper_model=os.getenv("BILI_INSIGHT_WHISPER_MODEL", "small").strip() or "small",
        )
