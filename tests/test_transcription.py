import tempfile
import unittest
import wave
from pathlib import Path

from bili_insight.errors import BiliError
from bili_insight.transcription import FasterWhisperBackend, OpenAIBackend, backend


class _Response:
    def model_dump(self):
        return {"segments": [{"start": 0.0, "end": 0.1, "text": " exact "}]}


class _Transcriptions:
    def create(self, **kwargs):
        return _Response()


class _Audio:
    transcriptions = _Transcriptions()


class _Client:
    audio = _Audio()


class TranscriptionTests(unittest.TestCase):
    def test_local_defaults_are_cpu_int8_and_backend_is_extensible(self):
        local = FasterWhisperBackend()
        self.assertEqual((local.device, local.compute_type), ("cpu", "int8"))
        self.assertIsInstance(backend("faster-whisper"), FasterWhisperBackend)
        with self.assertRaises(BiliError):
            backend("cuda-maybe-later")

    def test_openai_large_wav_is_chunked_offset_and_cleaned(self):
        with tempfile.TemporaryDirectory() as root:
            audio = Path(root) / "audio.wav"
            with wave.open(str(audio), "wb") as target:
                target.setnchannels(1)
                target.setsampwidth(2)
                target.setframerate(10)
                target.writeframes(b"\0\0" * 10)
            service = OpenAIBackend(max_bytes=1, chunk_seconds=0.5, client_factory=lambda timeout: _Client())
            segments = service.transcribe(audio)
            self.assertEqual([item.start for item in segments], [0.0, 0.5])
            self.assertEqual([item.text for item in segments], ["exact", "exact"])
            self.assertFalse(list(Path(root).glob(".openai-chunk-*.wav")))
