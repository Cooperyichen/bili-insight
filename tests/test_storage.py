import json
import math
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from bili_insight.models import Manifest, Segment
from bili_insight.service import InsightService
from bili_insight.storage import Store


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.store = Store(Path(self.temp.name))
        self.manifest = Manifest(1, "BVtest", "https://www.bilibili.com/video/BV1xx411c7mD", 1, "Fixture", 10, "complete", "complete", 1, "creator_subtitle")
        self.store.create(self.manifest)
        frame = self.store.video_dir("BVtest") / "frames" / "000002.000.jpg"; frame.write_bytes(b"jpeg")
        self.store.write_transcript(self.manifest, [Segment(1, 3.5, "Hello world", "creator_subtitle", "en", str(frame.resolve())), Segment(4, 6, "Exact transcript text", "creator_subtitle", "en", str(frame.resolve()))])

    def tearDown(self): self.temp.cleanup()

    def test_contract_files_and_fts(self):
        folder = self.store.video_dir("BVtest")
        for name in ("manifest.json", "transcript.jsonl", "transcript.vtt", "search.sqlite3"):
            self.assertTrue((folder / name).exists())
        result = self.store.search("BVtest", "transcript")[0]
        self.assertEqual(result["text"], "Exact transcript text")
        self.assertTrue(Path(result["frame_path"]).is_absolute())
        self.assertEqual(result["source_url"], self.manifest.source_url)
        self.assertEqual(stat.S_IMODE((folder / "transcript.jsonl").stat().st_mode), 0o600)

    def test_loads_old_manifest_without_platform(self):
        folder = self.store.video_dir("BVlegacy")
        folder.mkdir()
        (folder / "manifest.json").write_text(json.dumps({
            "schema_version": 1,
            "video_id": "BVlegacy",
            "source_url": "https://www.bilibili.com/video/BV1xx411c7mD",
            "selected_part": 1,
        }))
        self.assertEqual(self.store.load_manifest("BVlegacy").platform, "bilibili")

    def test_search_supports_short_and_long_cjk_substrings(self):
        frame = self.store.video_dir("BVtest") / "frames" / "000002.000.jpg"
        self.store.write_transcript(self.manifest, [Segment(0, 2, "这是一个准确的中文字幕测试", "creator_subtitle", "zh", str(frame))])
        self.assertEqual(self.store.search("BVtest", "准确")[0]["text"], "这是一个准确的中文字幕测试")
        self.assertEqual(self.store.search("BVtest", "中文字幕")[0]["text"], "这是一个准确的中文字幕测试")

    def test_segment_frame_and_status_contract_consistency(self):
        service = InsightService(self.store)
        segment = service.segment("BVtest", 0, 5)
        frame = service.frame("BVtest", 2.2)
        status = service.status("BVtest")
        self.assertEqual(segment["segments"][0]["provenance"], "creator_subtitle")
        self.assertEqual(frame["timestamp"], 2.0)
        self.assertEqual(status["source_url"], segment["source_url"])
        self.assertEqual(frame["exact_text"], "Hello world")
        listed = service.frames("BVtest")["frames"]
        self.assertEqual(listed[0]["frame_path"], str((self.store.video_dir("BVtest") / "frames" / "000002.000.jpg").resolve()))
        self.assertEqual(listed[0]["transcript_provenance"], "creator_subtitle")

    def test_non_finite_timestamps_are_rejected(self):
        service = InsightService(self.store)
        for action in (lambda: service.frame("BVtest", math.nan), lambda: service.segment("BVtest", 0, math.inf)):
            with self.assertRaises(Exception) as caught:
                action()
            self.assertIn(caught.exception.code, {"invalid_timestamp", "invalid_range"})

    def test_temporary_media_cleanup_success_and_failure(self):
        for fail in (False, True):
            try:
                with self.store.temporary_media("BVtest") as work:
                    (work / "audio.wav").write_bytes(b"x"); (work / "video.mp4").write_bytes(b"x")
                    if fail: raise RuntimeError("fixture failure")
            except RuntimeError: pass
            self.assertFalse((self.store.video_dir("BVtest") / ".work").exists())

    def test_cleanup_failure_is_structured(self):
        with patch("bili_insight.storage.shutil.rmtree", side_effect=OSError("forced")):
            with self.assertRaises(Exception) as caught:
                with self.store.temporary_media("BVtest") as work:
                    (work / "audio.wav").write_bytes(b"x")
        self.assertEqual(caught.exception.code, "cleanup_failed")

    def test_external_work_root_is_used_and_cleaned(self):
        work_root = Path(self.temp.name) / "ephemeral-work"
        store = Store(Path(self.temp.name) / "persistent", work_root=work_root)
        manifest = Manifest(1, "V", "https://www.bilibili.com/video/BV1xx411c7mD", 1)
        store.create(manifest)
        with store.temporary_media("V") as work:
            self.assertEqual(work.parent, work_root.resolve())
            (work / "audio.wav").write_bytes(b"x")
        self.assertFalse((work_root / "V").exists())

    def test_ingestion_lock_rejects_duplicate(self):
        with self.store.ingestion_lock("BVtest"):
            with self.assertRaises(Exception) as caught:
                with self.store.ingestion_lock("BVtest"):
                    pass
            self.assertEqual(caught.exception.code, "already_running")
            with self.assertRaises(Exception) as deletion:
                self.store.delete("BVtest")
            self.assertEqual(deletion.exception.code, "already_running")

    def test_global_capacity_lock_rejects_extra_ingestion(self):
        with self.store.capacity_lock(1):
            with self.assertRaises(Exception) as caught:
                with self.store.capacity_lock(1):
                    pass
            self.assertEqual(caught.exception.code, "capacity_reached")

    def test_index_build_failure_keeps_previous_transcript_and_removes_staging(self):
        before = self.store.read_transcript("BVtest")
        with patch.object(self.store, "_write_index", side_effect=RuntimeError("forced")):
            with self.assertRaises(RuntimeError):
                self.store.write_transcript(self.manifest, [Segment(0, 1, "replacement", "asr:test")])
        self.assertEqual(self.store.read_transcript("BVtest"), before)
        self.assertFalse(list(self.store.video_dir("BVtest").glob(".*.tmp*")))

    def test_vtt_sanitizes_cue_delimiter_without_changing_json_text(self):
        text = "exact --> text"
        self.store.write_transcript(self.manifest, [Segment(0, 1, text, "creator_subtitle")])
        self.assertEqual(self.store.read_transcript("BVtest")[0]["text"], text)
        self.assertIn("exact → text", (self.store.video_dir("BVtest") / "transcript.vtt").read_text())

    def test_bundle_does_not_include_itself(self):
        output = self.store.video_dir("BVtest") / "bundle.zip"
        (self.store.video_dir("BVtest") / "unrelated.secret").write_text("do not export")
        path = InsightService(self.store).export("BVtest", "bundle", output)
        with zipfile.ZipFile(path) as archive:
            self.assertNotIn("bundle.zip", archive.namelist())
            self.assertNotIn("unrelated.secret", archive.namelist())

    def test_completed_missing_artifacts_are_storage_errors(self):
        (self.store.video_dir("BVtest") / "transcript.jsonl").unlink()
        with self.assertRaises(Exception) as caught:
            self.store.read_transcript("BVtest")
        self.assertEqual(caught.exception.code, "storage_corrupt")

    def test_storage_rejects_artifact_symlinks_and_oversized_ids(self):
        with self.assertRaises(Exception) as long_id:
            self.store.video_dir("V" * 129)
        self.assertEqual(long_id.exception.code, "invalid_video_id")
        transcript = self.store.video_dir("BVtest") / "transcript.jsonl"
        transcript.unlink()
        transcript.symlink_to(Path(self.temp.name) / "outside.json")
        with self.assertRaises(Exception) as unsafe:
            self.store.read_transcript("BVtest")
        self.assertEqual(unsafe.exception.code, "unsafe_storage")
