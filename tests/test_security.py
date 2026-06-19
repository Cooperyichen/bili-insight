import unittest

from bili_insight.errors import BiliError
from bili_insight.security import normalize_url, validate_redirect


class SecurityTests(unittest.TestCase):
    def test_normalizes_video_and_selected_part(self):
        item = normalize_url("https://m.bilibili.com/video/BV1xx411c7mD?p=3&utm_source=x#x")
        self.assertEqual(item.url, "https://www.bilibili.com/video/BV1xx411c7mD?p=3")
        self.assertEqual(item.part, 3)
        self.assertEqual(normalize_url("https://bilibili.com/video/AV170001").url, "https://www.bilibili.com/video/av170001")
        with self.assertRaises(BiliError):
            normalize_url("https://bilibili.com/video/av170001?p=2&p=3")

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
