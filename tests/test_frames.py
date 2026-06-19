import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bili_insight.frames import attach_frames, extract_frames
from bili_insight.models import Segment


class FrameTests(unittest.TestCase):
    @patch("bili_insight.frames._dhash", side_effect=[0, 0, (1 << 64) - 1])
    @patch("bili_insight.frames.run")
    def test_exact_pts_maximum_and_global_perceptual_dedup(self, runner, dhash):
        with tempfile.TemporaryDirectory() as root:
            destination = Path(root) / "frames"
            def create(args, timeout):
                destination.mkdir(parents=True, exist_ok=True)
                for name in ("frame-0000001000.jpg", "frame-0000002000.jpg", "frame-0000003000.jpg"):
                    (destination / name).write_bytes(b"fixture")
            runner.side_effect = create
            result = extract_frames(Path(root) / "video.mp4", destination, duration=10, interval=2, threshold=.3, timeout=4, max_frames=7)
            self.assertEqual([x["timestamp"] for x in result], [1.0, 3.0])
            args = runner.call_args.args[0]
            self.assertEqual(args[args.index("-frames:v") + 1], "7")
            self.assertEqual(args[args.index("-enc_time_base") + 1], "1/1000")
            self.assertTrue(all(Path(x["path"]).is_absolute() for x in result))

    def test_segments_before_first_frame_still_receive_absolute_frame(self):
        segment = Segment(0, 1, "text", "asr:test")
        attach_frames([segment], [{"timestamp": .2, "path": "/absolute/frame.jpg"}])
        self.assertEqual(segment.frame_path, "/absolute/frame.jpg")
