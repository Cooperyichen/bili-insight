import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bili_insight.config import Settings
from bili_insight.errors import BiliError
from bili_insight.models import Manifest
from bili_insight.pipeline import Ingestor
from bili_insight.security import normalize_url
from bili_insight.series import SeriesManager
from bili_insight.storage import Store


class Result:
    def __init__(self, value):
        self.stdout = json.dumps(value)


class HTTPResult:
    def __init__(self, value):
        self.value = value

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, _limit):
        return json.dumps(self.value).encode("utf-8")


class SeriesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.settings = Settings.from_env(self.root)
        self.store = Store(self.root)

    def tearDown(self):
        self.temp.cleanup()

    @patch("bili_insight.series.run")
    def test_discovers_youtube_flat_playlist_with_limit_dedupe_and_order(self, run):
        run.return_value = Result({
            "title": "Playlist",
            "entries": [
                {"id": "AAAAAAAAAAA", "title": "One"},
                {"id": "BBBBBBBBBBB", "title": "Two"},
                {"id": "AAAAAAAAAAA", "title": "Duplicate"},
                {"id": "CCCCCCCCCCC", "title": "Three"},
            ],
        })
        result = SeriesManager(self.settings, self.store).discover("https://www.youtube.com/playlist?list=PL123", limit=2)
        self.assertFalse(result.no_series_found)
        self.assertEqual(result.manifest.discovery_method, "explicit_playlist")
        self.assertEqual(result.manifest.limit, 2)
        self.assertEqual([item.title for item in result.items], ["One", "Two"])
        self.assertEqual([item.order for item in result.items], [1, 2])
        self.assertEqual(result.items[0].source_url, "https://www.youtube.com/watch?v=AAAAAAAAAAA")

    @patch("bili_insight.series.run")
    def test_youtube_watch_with_list_discovers_playlist_without_breaking_video_canonicalization(self, run):
        run.return_value = Result({"title": "Playlist", "entries": [{"id": "BBBBBBBBBBB", "title": "Two"}]})
        url = "https://www.youtube.com/watch?v=AAAAAAAAAAA&list=PL123&index=4"
        result = SeriesManager(self.settings, self.store).discover(url)
        self.assertEqual(result.manifest.source_url, "https://www.youtube.com/playlist?list=PL123")
        self.assertEqual(normalize_url(url).url, "https://www.youtube.com/watch?v=AAAAAAAAAAA")

    @patch("bili_insight.series.run")
    def test_discovers_bilibili_flat_collection_when_entries_exist(self, run):
        run.return_value = Result({
            "title": "Bili Collection",
            "entries": [
                {"webpage_url": "https://www.bilibili.com/video/BV1xx411c7mD", "title": "One"},
                {"webpage_url": "https://www.bilibili.com/video/BV1yy411c7mE?p=2", "title": "Two"},
            ],
        })
        result = SeriesManager(self.settings, self.store).discover("https://www.bilibili.com/video/BV1xx411c7mD")
        self.assertEqual(result.manifest.platform, "bilibili")
        self.assertEqual(result.manifest.discovery_method, "explicit_playlist")
        self.assertEqual([item.source_url for item in result.items], ["https://www.bilibili.com/video/BV1xx411c7mD", "https://www.bilibili.com/video/BV1yy411c7mE?p=2"])

    @patch("bili_insight.series.urllib.request.urlopen")
    @patch("bili_insight.series.run")
    def test_bilibili_flat_probe_412_falls_back_to_public_season_api(self, run, urlopen):
        run.side_effect = BiliError("subprocess_failed", "yt-dlp failed", {"stderr": "HTTP Error 412: Precondition Failed"}, retryable=True)
        urlopen.side_effect = [
            HTTPResult({"code": 0, "data": {"title": "Video", "season_id": 422655, "owner": {"mid": 374243420, "name": "肥清哥哥"}}}),
            HTTPResult({
                "code": 0,
                "data": {
                    "meta": {"name": "合集·肥清哥哥"},
                    "archives": [
                        {"bvid": "BV135411R7ru", "title": "One"},
                        {"bvid": "BV1xx411c7mD", "title": "Two"},
                        {"bvid": "BV135411R7ru", "title": "Duplicate"},
                    ],
                },
            }),
        ]
        result = SeriesManager(self.settings, self.store).discover("https://www.bilibili.com/video/BV135411R7ru")
        self.assertFalse(result.no_series_found)
        self.assertEqual(result.manifest.discovery_method, "bilibili_season")
        self.assertEqual(result.manifest.title, "合集·肥清哥哥")
        self.assertEqual([item.source_url for item in result.items], ["https://www.bilibili.com/video/BV135411R7ru", "https://www.bilibili.com/video/BV1xx411c7mD"])

    @patch("bili_insight.series.urllib.request.urlopen")
    @patch("bili_insight.series.run")
    def test_bilibili_season_api_uses_default_limit_twenty(self, run, urlopen):
        run.return_value = Result({"entries": []})
        archives = [{"bvid": f"BV{index:010d}", "title": str(index)} for index in range(25)]
        urlopen.side_effect = [
            HTTPResult({"code": 0, "data": {"season_id": 422655, "owner": {"mid": 374243420}}}),
            HTTPResult({"code": 0, "data": {"meta": {"name": "Season"}, "archives": archives}}),
        ]
        result = SeriesManager(self.settings, self.store).discover("https://www.bilibili.com/video/BV135411R7ru")
        self.assertEqual(result.manifest.limit, 20)
        self.assertEqual(len(result.items), 20)
        self.assertEqual(result.items[-1].source_url, "https://www.bilibili.com/video/BV0000000019")

    @patch("bili_insight.series.urllib.request.urlopen")
    @patch("bili_insight.series.run")
    def test_bilibili_missing_season_id_returns_no_series_found(self, run, urlopen):
        run.side_effect = BiliError("subprocess_failed", "yt-dlp failed")
        urlopen.return_value = HTTPResult({"code": 0, "data": {"title": "Video", "owner": {"mid": 374243420}}})
        result = SeriesManager(self.settings, self.store).discover("https://www.bilibili.com/video/BV135411R7ru")
        self.assertTrue(result.no_series_found)
        self.assertEqual(result.reason, "no_bilibili_season")
        self.assertEqual(result.items, [])
        self.assertEqual(result.manifest.discovery_method, "bilibili_season")

    @patch("bili_insight.series.urllib.request.urlopen")
    @patch("bili_insight.series.run")
    def test_bilibili_empty_archives_returns_no_series_entries(self, run, urlopen):
        run.return_value = Result({"entries": []})
        urlopen.side_effect = [
            HTTPResult({"code": 0, "data": {"season_id": 422655, "owner": {"mid": 374243420}}}),
            HTTPResult({"code": 0, "data": {"meta": {"name": "Season"}, "archives": []}}),
        ]
        result = SeriesManager(self.settings, self.store).discover("https://www.bilibili.com/video/BV135411R7ru")
        self.assertTrue(result.no_series_found)
        self.assertEqual(result.reason, "no_bilibili_season_entries")
        self.assertEqual(result.items, [])

    @patch("bili_insight.series.run")
    def test_title_clue_matches_same_uploader_only(self, run):
        ingestor = Ingestor(self.settings, self.store)
        ingestor.probe = lambda url: {
            "id": "AAAAAAAAAAA",
            "title": "Deep Dive Episode 2",
            "duration": 30,
            "uploader_id": "creator-1",
            "channel_url": "https://www.youtube.com/@creator/videos",
            "availability": "public",
            "live_status": "not_live",
        }
        run.return_value = Result({
            "entries": [
                {"id": "AAAAAAAAAAA", "title": "Deep Dive Episode 2"},
                {"id": "BBBBBBBBBBB", "title": "Deep Dive Episode 1"},
                {"id": "CCCCCCCCCCC", "title": "Other Topic Episode 1"},
            ],
        })
        result = SeriesManager(self.settings, self.store, ingestor).discover("https://www.youtube.com/watch?v=AAAAAAAAAAA")
        self.assertEqual(result.manifest.discovery_method, "title_clue")
        self.assertEqual([item.title for item in result.items], ["Deep Dive Episode 2", "Deep Dive Episode 1"])
        run.assert_called_once()

    def test_title_clue_no_creator_listing_returns_structured_no_series_found(self):
        ingestor = Ingestor(self.settings, self.store)
        ingestor.probe = lambda url: {
            "id": "AAAAAAAAAAA",
            "title": "Deep Dive Episode 2",
            "duration": 30,
            "uploader_id": "creator-1",
            "availability": "public",
            "live_status": "not_live",
        }
        result = SeriesManager(self.settings, self.store, ingestor).discover("https://www.youtube.com/watch?v=AAAAAAAAAAA")
        self.assertTrue(result.no_series_found)
        self.assertEqual(result.reason, "no_creator_listing")
        self.assertEqual(result.items, [])

    @patch("bili_insight.series.run")
    def test_default_limit_is_twenty(self, run):
        run.return_value = Result({"entries": [{"id": f"{index:011d}", "title": str(index)} for index in range(25)]})
        result = SeriesManager(self.settings, self.store).discover("https://www.youtube.com/playlist?list=PL123")
        self.assertEqual(result.manifest.limit, 20)
        self.assertEqual(len(result.items), 20)

    @patch("bili_insight.series.run")
    def test_series_ingest_orchestrates_existing_per_video_ingest(self, run):
        run.return_value = Result({"title": "Playlist", "entries": [{"id": "AAAAAAAAAAA", "title": "One"}, {"id": "BBBBBBBBBBB", "title": "Two"}]})
        ingestor = Ingestor(self.settings, self.store)
        calls = []

        def fake_ingest(url):
            calls.append(url)
            video_id = f"yt_{url[-11:]}"
            manifest = Manifest(1, video_id, url, 1, video_id, 10, "complete", "complete", 1, "creator_subtitle", platform="youtube")
            self.store.create(manifest)
            (self.store.video_dir(video_id) / "overview.md").write_text(f"# {video_id}\n", encoding="utf-8")
            return manifest

        ingestor.ingest = fake_ingest
        result = SeriesManager(self.settings, self.store, ingestor).ingest("https://www.youtube.com/playlist?list=PL123")
        self.assertEqual(calls, ["https://www.youtube.com/watch?v=AAAAAAAAAAA", "https://www.youtube.com/watch?v=BBBBBBBBBBB"])
        self.assertEqual(result["series"]["status"], "complete")
        self.assertEqual([item["status"] for item in result["items"]], ["complete", "complete"])
