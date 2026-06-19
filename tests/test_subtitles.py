import tempfile
import unittest
from pathlib import Path

from bili_insight.subtitles import choose_subtitle, parse_json3, parse_vtt, subtitle_choices


class SubtitleTests(unittest.TestCase):
    def test_preference(self):
        info = {"subtitles": {"en": [{"ext": "vtt", "url": "x"}]}, "automatic_captions": {"zh": [{"ext": "vtt", "url": "y"}]}}
        self.assertEqual(choose_subtitle(info)[0], "creator_subtitle")
        self.assertEqual(choose_subtitle({"automatic_captions": info["automatic_captions"]})[0], "automatic_subtitle")
        mixed = {"subtitles": {"en": [{"ext": "ttml"}]}, "automatic_captions": {"zh": [{"ext": "vtt"}]}}
        self.assertEqual(subtitle_choices(mixed)[0][0], "automatic_subtitle")

    def test_vtt_fixture(self):
        path = Path(__file__).parent / "fixtures/sample.vtt"
        items = parse_vtt(path, "creator_subtitle", "en")
        self.assertEqual(items[0].text, "Hello world")
        self.assertEqual((items[0].start, items[0].end), (1, 3.5))

    def test_json3(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "x.json3"
            path.write_text('{"events":[{"tStartMs":1000,"dDurationMs":2000,"segs":[{"utf8":"exact"}]}]}')
            self.assertEqual(parse_json3(path, "automatic_subtitle", "zh")[0].text, "exact")

    def test_srt_comma_timestamps(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "x.srt"
            path.write_text("1\n00:00:01,250 --> 00:00:02,500\nSRT exact\n", encoding="utf-8")
            item = parse_vtt(path, "creator_subtitle", "en")[0]
            self.assertEqual((item.start, item.end, item.text), (1.25, 2.5, "SRT exact"))

    def test_vtt_decodes_visible_html_entities(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "x.vtt"
            path.write_text("WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nA &amp; B\n", encoding="utf-8")
            self.assertEqual(parse_vtt(path, "creator_subtitle", "en")[0].text, "A & B")
