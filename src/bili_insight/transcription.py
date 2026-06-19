from __future__ import annotations

import json
import wave
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from .errors import BiliError
from .models import Segment


class TranscriptionBackend(ABC):
    name: str

    @abstractmethod
    def transcribe(self, audio: Path, language: str | None = None) -> list[Segment]: ...


class FasterWhisperBackend(TranscriptionBackend):
    name = "asr:faster-whisper"

    def __init__(self, model: str = "small", device: str = "cpu", compute_type: str = "int8"):
        self.model_name, self.device, self.compute_type = model, device, compute_type

    def transcribe(self, audio: Path, language: str | None = None) -> list[Segment]:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise BiliError("backend_unavailable", "The required faster-whisper dependency is unavailable") from exc
        try:
            model = WhisperModel(self.model_name, device=self.device, compute_type=self.compute_type)
            segments, _ = model.transcribe(str(audio), language=language, vad_filter=True)
            result = [Segment(float(s.start), float(s.end), s.text.strip(), self.name, language) for s in segments if s.text and s.text.strip()]
        except Exception as exc:
            raise BiliError("transcription_failed", "Local transcription failed", {"type": type(exc).__name__}, retryable=True) from exc
        return result


class OpenAIBackend(TranscriptionBackend):
    name = "asr:openai"

    def __init__(self, model: str = "whisper-1", timeout: int = 3600, *, max_bytes: int = 24 * 1024 * 1024, chunk_seconds: float = 600, client_factory=None):
        self.model = model
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.chunk_seconds = chunk_seconds
        self.client_factory = client_factory

    def transcribe(self, audio: Path, language: str | None = None) -> list[Segment]:
        if audio.stat().st_size <= self.max_bytes:
            return self._request(audio, language, 0)
        chunks: list[Path] = []
        result: list[Segment] = []
        try:
            with wave.open(str(audio), "rb") as source:
                rate = source.getframerate()
                frames_per_chunk = max(1, int(rate * self.chunk_seconds))
                index = 0
                while data := source.readframes(frames_per_chunk):
                    path = audio.parent / f".openai-chunk-{index:04d}.wav"
                    chunks.append(path)
                    with wave.open(str(path), "wb") as target:
                        target.setparams(source.getparams())
                        target.writeframes(data)
                    result.extend(self._request(path, language, index * self.chunk_seconds))
                    index += 1
        except (OSError, wave.Error) as exc:
            raise BiliError("transcription_failed", "Could not split audio for OpenAI transcription", {"type": type(exc).__name__}) from exc
        finally:
            for path in chunks:
                path.unlink(missing_ok=True)
        return result

    def _request(self, audio: Path, language: str | None, offset: float) -> list[Segment]:
        if self.client_factory is None:
            try:
                from openai import OpenAI
            except ImportError as exc:
                raise BiliError("backend_unavailable", "Install bili-insight[openai] for OpenAI transcription") from exc
            client = OpenAI(timeout=self.timeout)
        else:
            client = self.client_factory(timeout=self.timeout)
        kwargs: dict[str, Any] = {"model": self.model, "response_format": "verbose_json", "timestamp_granularities": ["segment"]}
        if language:
            kwargs["language"] = language
        with audio.open("rb") as stream:
            try:
                response: Any = client.audio.transcriptions.create(file=stream, **kwargs)
            except Exception as exc:
                raise BiliError("transcription_failed", "OpenAI transcription failed", {"type": type(exc).__name__}, retryable=True) from exc
        try:
            raw = response.model_dump() if hasattr(response, "model_dump") else json.loads(response.json())
            segments = raw.get("segments", [])
            return [Segment(offset + float(s["start"]), offset + float(s["end"]), s["text"].strip(), self.name, language) for s in segments if s.get("text", "").strip()]
        except (AttributeError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise BiliError("transcription_failed", "OpenAI returned an invalid transcription response", {"type": type(exc).__name__}, retryable=True) from exc


def backend(name: str, model: str = "small", timeout: int = 3600) -> TranscriptionBackend:
    if name == "faster-whisper":
        return FasterWhisperBackend(model=model)
    if name == "openai":
        return OpenAIBackend(timeout=timeout)
    raise BiliError("invalid_backend", f"Unknown transcription backend: {name}")
