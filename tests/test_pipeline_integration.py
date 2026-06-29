import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bili_insight.pipeline import Ingestor, derive_video_id

from bili_insight.config import Settings
from bili_insight.errors import BiliError
from bili_insight.models import Segment
from bili_insight.storage import Store
from bili_insight.security import normalize_url


class PipelineIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.settings = Settings(data_dir=self.root, max_duration=100, max_disk_mb=10)
        self.ingestor = Ingestor(self.settings, Store(self.root))

    def tearDown(self): self.temp.cleanup()

    def test_derive_video_id_keeps_bilibili_and_prefixes_youtube(self):
        self.assertEqual(derive_video_id({"bvid": "BVfixture00"}, 1, "bilibili"), "BVfixture00")
        self.assertEqual(derive_video_id({"id": "BVfixture00"}, 3, "bilibili"), "BVfixture00_p3")
        self.assertEqual(derive_video_id({"id": "abcDEF123_4"}, 1, "youtube"), "yt_abcDEF123_4")
        with self.assertRaises(BiliError):
            derive_video_id({"id": "abc$EF123_4"}, 1, "youtube")

    @patch("bili_insight.pipeline.extract_frames", return_value=[{"timestamp":0.0,"path":"/tmp/fixture-frame.jpg"}])
    def test_offline_ingest_writes_complete_contract(self, frames):
        self.ingestor.probe = lambda url: {"id":"BVfixture00", "title":"Fixture", "duration":10}
        def download(url, work):
            path = work / "media.mp4"; path.write_bytes(b"fixture"); return path
        self.ingestor._download = download
        self.ingestor._transcript = lambda *args: ([Segment(1, 2, "offline exact text", "creator_subtitle")], "creator_subtitle")
        result = self.ingestor.ingest("https://www.bilibili.com/video/BV1xx411c7mD")
        self.assertEqual(result.status, "complete")
        folder = self.root / "BVfixture00"
        self.assertFalse((folder / ".work").exists())
        for name in ("manifest.json", "transcript.jsonl", "transcript.vtt", "search.sqlite3", "overview.md", "frames"):
            self.assertTrue((folder / name).exists())

    def test_prepare_persists_queued_id_before_processing(self):
        self.ingestor.probe = lambda url: {"id":"BVqueued000", "title":"Fixture", "duration":10}
        prepared = self.ingestor.prepare("https://www.bilibili.com/video/BV1xx411c7mD")
        self.assertEqual(prepared.manifest.video_id, "BVqueued000")
        self.assertEqual(prepared.manifest.platform, "bilibili")
        self.assertEqual(self.ingestor.store.load_manifest("BVqueued000").status, "queued")

    def test_prepare_youtube_uses_shared_manifest_and_canonical_source(self):
        self.ingestor.probe = lambda url: {"id":"abcDEF123_4", "title":"Fixture", "duration":10}
        prepared = self.ingestor.prepare("https://youtu.be/abcDEF123_4?si=tracking")
        self.assertEqual(prepared.manifest.video_id, "yt_abcDEF123_4")
        self.assertEqual(prepared.manifest.platform, "youtube")
        self.assertEqual(prepared.manifest.selected_part, 1)
        self.assertEqual(prepared.manifest.source_url, "https://www.youtube.com/watch?v=abcDEF123_4")

    @patch("bili_insight.pipeline.extract_frames", return_value=[{"timestamp":0.0,"path":"/tmp/fixture-frame.jpg"}])
    def test_youtube_ingest_uses_shared_pipeline(self, frames):
        self.ingestor.probe = lambda url: {"id":"abcDEF123_4", "title":"Fixture", "duration":10}
        def download(url, work):
            self.assertEqual(url.platform, "youtube")
            path = work / "media.mp4"; path.write_bytes(b"fixture"); return path
        self.ingestor._download = download
        self.ingestor._transcript = lambda *args: ([Segment(1, 2, "youtube exact text", "automatic_subtitle")], "automatic_subtitle")
        result = self.ingestor.ingest("https://www.youtube.com/shorts/abcDEF123_4?feature=share")
        self.assertEqual(result.status, "complete")
        self.assertEqual(result.video_id, "yt_abcDEF123_4")
        self.assertEqual(result.source_url, "https://www.youtube.com/watch?v=abcDEF123_4")
        self.assertTrue((self.root / "yt_abcDEF123_4" / "search.sqlite3").exists())

    def test_prepare_does_not_overwrite_running_state(self):
        self.ingestor.probe = lambda url: {"id":"BVrunning00", "title":"Fixture", "duration":10}
        prepared = self.ingestor.prepare("https://www.bilibili.com/video/BV1xx411c7mD")
        manifest = prepared.manifest
        manifest.status, manifest.stage, manifest.progress = "running", "frames", .65
        self.ingestor.store.save_manifest(manifest)
        again = self.ingestor.prepare("https://www.bilibili.com/video/BV1xx411c7mD")
        self.assertEqual((again.manifest.status, again.manifest.stage, again.manifest.progress), ("running", "frames", .65))

    def test_failed_ingest_records_error_and_cleans_media(self):
        self.ingestor.probe = lambda url: {"id":"BVfailure00", "title":"Fixture", "duration":10}
        def failure(url, work):
            (work / "media.mp4").write_bytes(b"fixture")
            raise BiliError("fixture_failure", "forced")
        self.ingestor._download = failure
        with self.assertRaises(BiliError): self.ingestor.ingest("https://www.bilibili.com/video/BV1xx411c7mD")
        folder = self.root / "BVfailure00"
        self.assertFalse((folder / ".work").exists())
        self.assertEqual(self.ingestor.store.load_manifest("BVfailure00").error["code"], "fixture_failure")
        self.assertFalse((folder / "transcript.jsonl").exists())

    def test_rejects_restricted_content_before_download(self):
        self.ingestor.probe = lambda url: {"id":"BVprivate000", "duration":10, "availability":"premium_only"}
        with self.assertRaises(BiliError) as caught:
            self.ingestor.prepare("https://www.bilibili.com/video/BV1xx411c7mD")
        self.assertEqual(caught.exception.code, "restricted_content")

    def test_prepare_rejects_youtube_live_or_restricted_metadata(self):
        cases = [
            {"id":"abcDEF123_4", "duration":10, "is_live": True},
            {"id":"abcDEF123_4", "duration":10, "live_status": "is_upcoming"},
            {"id":"abcDEF123_4", "duration":10, "live_status": "was_live"},
            {"id":"abcDEF123_4", "duration":10, "availability": "needs_auth"},
            {"id":"abcDEF123_4", "duration":10, "age_limit": 18},
        ]
        for info in cases:
            with self.subTest(info=info):
                self.ingestor.probe = lambda url, info=info: info
                with self.assertRaises(BiliError) as caught:
                    self.ingestor.prepare("https://www.youtube.com/watch?v=abcDEF123_4")
                self.assertEqual(caught.exception.code, "restricted_content")

    @patch("bili_insight.pipeline.run")
    def test_broken_creator_subtitle_falls_through_to_automatic(self, runner):
        info = {
            "subtitles": {"en": [{"ext":"vtt"}]},
            "automatic_captions": {"zh": [{"ext":"vtt"}]},
        }
        with tempfile.TemporaryDirectory() as root:
            work = Path(root)
            media = work / "media.mp4"; media.write_bytes(b"fixture")
            def execute(args, timeout):
                if "--write-subs" in args:
                    raise BiliError("subprocess_failed", "forced")
                if "--write-auto-subs" in args:
                    (work / "subtitle.zh.vtt").write_text("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nautomatic exact\n")
            runner.side_effect = execute
            segments, provenance = self.ingestor._transcript(info, normalize_url("https://www.youtube.com/watch?v=abcDEF123_4"), media, work)
        self.assertEqual(provenance, "automatic_subtitle")
        self.assertEqual(segments[0].text, "automatic exact")

    @patch("bili_insight.pipeline.extract_frames", return_value=[])
    def test_empty_transcript_fails_and_cleans_outputs(self, frames):
        self.ingestor.probe = lambda url: {"id":"BVempty0000", "duration":10}
        def download(url, work):
            path = work / "media.mp4"; path.write_bytes(b"fixture"); return path
        self.ingestor._download = download
        self.ingestor._transcript = lambda *args: ([], "asr:test")
        with self.assertRaises(BiliError) as caught:
            self.ingestor.ingest("https://www.bilibili.com/video/BV1xx411c7mD")
        self.assertEqual(caught.exception.code, "empty_transcript")
        folder = self.root / "BVempty0000"
        self.assertFalse((folder / ".work").exists())
        self.assertFalse((folder / "search.sqlite3").exists())

    @patch("bili_insight.pipeline.extract_frames", return_value=[])
    def test_empty_frame_extraction_fails_and_cleans_outputs(self, frames):
        self.ingestor.probe = lambda url: {"id":"BVnoframes0", "duration":10}
        def download(url, work):
            path = work / "media.mp4"; path.write_bytes(b"fixture"); return path
        self.ingestor._download = download
        self.ingestor._transcript = lambda *args: ([Segment(0, 1, "text", "asr:test")], "asr:test")
        with self.assertRaises(BiliError) as caught:
            self.ingestor.ingest("https://www.bilibili.com/video/BV1xx411c7mD")
        self.assertEqual(caught.exception.code, "empty_frames")
        folder = self.root / "BVnoframes0"
        self.assertFalse((folder / ".work").exists())
        self.assertFalse((folder / "transcript.jsonl").exists())

    @patch("bili_insight.pipeline.extract_frames", return_value=[{"timestamp":0.0,"path":"/tmp/fixture-frame.jpg"}])
    def test_progress_callback_failure_does_not_abort(self, frames):
        self.ingestor.probe = lambda url: {"id":"BVcallback00", "duration":10}
        self.ingestor._download = lambda url, work: (work / "media.mp4")
        original_download = self.ingestor._download
        def download(url, work):
            path = original_download(url, work); path.write_bytes(b"fixture"); return path
        self.ingestor._download = download
        self.ingestor._transcript = lambda *args: ([Segment(0, 1, "text", "asr:test")], "asr:test")
        result = self.ingestor.ingest("https://www.bilibili.com/video/BV1xx411c7mD", lambda manifest: (_ for _ in ()).throw(RuntimeError("callback")))
        self.assertEqual(result.status, "complete")
