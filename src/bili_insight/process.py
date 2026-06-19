from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path

from .errors import BiliError


def run(args: list[str], *, timeout: int, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Run an argument array and kill its entire process group on timeout."""
    if timeout <= 0 or not args or not all(isinstance(arg, str) and "\x00" not in arg for arg in args):
        raise BiliError("invalid_subprocess", "Subprocess arguments must be non-empty strings")
    try:
        process = subprocess.Popen(
            args,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            shell=False,
            start_new_session=True,
        )
    except FileNotFoundError as exc:
        raise BiliError("tool_missing", f"Required executable is missing: {args[0]}", {"command": args[0]}) from exc
    except OSError as exc:
        raise BiliError("subprocess_start_failed", f"Could not start {args[0]}", {"reason": str(exc)}) from exc
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.communicate()
        raise BiliError("subprocess_timeout", f"Command timed out: {args[0]}", {"timeout": timeout}, retryable=True) from exc
    result = subprocess.CompletedProcess(args, process.returncode, stdout, stderr)
    if process.returncode:
        raise BiliError("subprocess_failed", f"{args[0]} failed", {"exit_code": process.returncode, "stderr": (stderr or "")[-4000:]}, retryable=True)
    return result
