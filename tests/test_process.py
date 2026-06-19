import subprocess
import unittest
from unittest.mock import MagicMock, patch

from bili_insight.errors import BiliError
from bili_insight.process import run


class ProcessTests(unittest.TestCase):
    @patch("bili_insight.process.subprocess.Popen")
    def test_uses_argument_array_without_shell_or_stdin(self, popen):
        process = popen.return_value
        process.communicate.return_value = ("ok", "")
        process.returncode = 0
        run(["tool", "$(unsafe)", "; rm -rf /"], timeout=4)
        self.assertEqual(popen.call_args.args[0][1], "$(unsafe)")
        self.assertFalse(popen.call_args.kwargs["shell"])
        self.assertTrue(popen.call_args.kwargs["start_new_session"])
        self.assertEqual(popen.call_args.kwargs["stdin"], subprocess.DEVNULL)

    @patch("bili_insight.process.os.killpg")
    @patch("bili_insight.process.subprocess.Popen")
    def test_timeout_kills_entire_process_group(self, popen, killpg):
        process = popen.return_value
        process.pid = 42
        process.communicate.side_effect = [subprocess.TimeoutExpired("tool", 1), ("", "")]
        with self.assertRaises(BiliError) as caught:
            run(["tool"], timeout=1)
        self.assertEqual(caught.exception.code, "subprocess_timeout")
        killpg.assert_called_once()

    def test_rejects_invalid_arguments(self):
        for args in ([], ["ok", "bad\x00arg"]):
            with self.subTest(args=args), self.assertRaises(BiliError):
                run(args, timeout=1)
