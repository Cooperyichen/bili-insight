import unittest

from bili_insight.errors import BiliError
from bili_insight.security import normalize_url, validate_redirect


class SecurityTests(unittest.TestCase):
    def test_normalizes_video_and_selected_part(self):
        item = normalize_url("https://m.bilibili.com/video/BV1xx411c7mD?p=3&utm_source=x#x")
        self.assertEqual(item.url, "https://www.bilibili.com/video/BV1xx411c7mD?p=3")
        self.assertEqual(item.platform, "bilibili")
        self.assertEqual(item.part, 3)
        self.assertEqual(normalize_url("https://bilibili.com/video/AV170001").url, "https://www.bilibili.com/video/av170001")
        with self.assertRaises(BiliError):
            normalize_url("https://bilibili.com/video/av170001?p=2&p=3")

    def test_normalizes_youtube_video_urls(self):
        cases = {
            "https://www.youtube.com/watch?v=abcDEF123_4&list=PLx&utm_source=x": "https://www.youtube.com/watch?v=abcDEF123_4",
            "https://m.youtube.com/watch?v=abcDEF123-4&t=30s": "https://www.youtube.com/watch?v=abcDEF123-4",
            "https://youtu.be/abcDEF123_4?si=tracking": "https://www.youtube.com/watch?v=abcDEF123_4",
            "https://www.youtube.com/shorts/abcDEF123-4?feature=share": "https://www.youtube.com/watch?v=abcDEF123-4",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                item = normalize_url(raw)
                self.assertEqual(item.url, expected)
                self.assertEqual(item.platform, "youtube")
                self.assertEqual(item.video_key, expected.rsplit("=", 1)[1])
                self.assertEqual(item.part, 1)

    def test_rejects_youtube_non_public_or_non_video_forms(self):
        bad = [
            "https://www.youtube.com/playlist?list=PLonly",
            "https://www.youtube.com/channel/UCabcDEF1234",
            "https://www.youtube.com/@creator",
            "https://www.youtube.com/live/abcDEF123_4",
            "https://www.youtube.com/watch",
            "https://www.youtube.com/watch?list=PLonly",
            "https://www.youtube.com/watch?v=abcDEF123_4&v=xyzDEF123_4",
            "https://www.youtube.com/watch?v=abcDEF123",
            "https://youtube.com/watch?v=abcDEF123_4",
            "https://music.youtube.com/watch?v=abcDEF123_4",
            "https://www.youtube.com/signin",
            "https://www.youtube.com/account",
            "https://www.youtube.com/feed/history",
        ]
        for value in bad:
            with self.subTest(value=value), self.assertRaises(BiliError): normalize_url(value)

    def test_accepts_short_link_shape(self):
        self.assertTrue(normalize_url("https://b23.tv/AbCd12").short)

    def test_rejects_ssrf_and_non_video_forms(self):
        bad = [
            "http://www.bilibili.com/video/BV1xx411c7mD", "https://bilibili.com.evil.test/video/BV1xx411c7mD",
            "https://user@bilibili.com/video/BV1xx411c7mD", "https://bilibili.com:444/video/BV1xx411c7mD",
            "https://bilibili.com:notaport/video/BV1xx411c7mD",
            "https://www.bilibili.com/", "https://127.0.0.1/video/BV1xx411c7mD", "file:///etc/passwd",
        ]
        for value in bad:
            with self.subTest(value=value), self.assertRaises(BiliError): normalize_url(value)

    def test_redirect_must_be_allowed_video(self):
        source = normalize_url("https://b23.tv/AbCd12")
        target = validate_redirect(source, "https://www.bilibili.com/video/BV1xx411c7mD")
        self.assertEqual(target.video_key, "BV1xx411c7mD")
        with self.assertRaises(BiliError): validate_redirect(source, "https://example.com/")

    def test_redirect_supports_relative_target_and_preserves_requested_part(self):
        source = normalize_url("https://b23.tv/AbCd12?p=4")
        target = validate_redirect(source, "//www.bilibili.com/video/BV1xx411c7mD?p=2")
        self.assertEqual(target.url, "https://www.bilibili.com/video/BV1xx411c7mD?p=4")
        with self.assertRaises(BiliError):
            validate_redirect(normalize_url("https://www.bilibili.com/video/BV1xx411c7mD"), "https://www.bilibili.com/video/BV1xx411c7mD")
