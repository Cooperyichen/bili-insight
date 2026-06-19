import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bili_insight.config import Settings


class ConfigTests(unittest.TestCase):
    def test_xdg_default_and_limit_validation(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {
            "XDG_DATA_HOME": root,
            "BILI_INSIGHT_MAX_CONCURRENCY": "0",
            "BILI_INSIGHT_MAX_DURATION": "invalid",
            "BILI_INSIGHT_SCENE_THRESHOLD": "2",
            "BILI_INSIGHT_MAX_FRAMES": "25",
            "BILI_INSIGHT_WORK_DIR": str(Path(root) / "work"),
        }, clear=True):
            settings = Settings.from_env()
            self.assertEqual(settings.data_dir, (Path(root) / "bili-insight").resolve())
            self.assertEqual(settings.max_concurrency, 1)
            self.assertEqual(settings.max_duration, 14_400)
            self.assertEqual(settings.scene_threshold, 0.35)
            self.assertEqual(settings.max_frames, 25)
            self.assertEqual(settings.work_dir, (Path(root) / "work").resolve())
