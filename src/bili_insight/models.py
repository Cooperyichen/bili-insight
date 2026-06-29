from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Segment:
    start: float
    end: float
    text: str
    provenance: str
    language: str | None = None
    frame_path: str | None = None

    def as_dict(self, *, video_id: str, source_url: str) -> dict[str, Any]:
        return {"video_id": video_id, "source_url": source_url, **asdict(self), "transcript_provenance": self.provenance}


@dataclass
class Manifest:
    schema_version: int
    video_id: str
    source_url: str
    selected_part: int
    title: str = ""
    duration: float = 0
    status: str = "queued"
    stage: str = "queued"
    progress: float = 0
    transcript_provenance: str | None = None
    created_at: str = ""
    updated_at: str = ""
    error: dict[str, Any] | None = None
    task_history: list[dict[str, Any]] = field(default_factory=list)
    platform: str = "bilibili"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SeriesManifest:
    series_id: str
    source_url: str
    platform: str
    discovery_method: str
    title: str | None = None
    item_count: int = 0
    limit: int = 20
    created_at: str = ""
    updated_at: str = ""
    status: str = "discovered"
    error: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SeriesItem:
    order: int
    title: str
    source_url: str
    video_id: str | None = None
    status: str = "queued"
    error: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)
