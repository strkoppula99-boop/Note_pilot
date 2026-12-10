"""Thin, safe wrappers around the ffmpeg/ffprobe binaries.

- Arguments are passed as a list (no shell), so file names cannot inject commands.
- Every call has a timeout.
- stderr is truncated before it reaches error messages.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from pathlib import Path
from typing import Any

from notepilot.errors import FFmpegError, FFmpegNotFoundError

log = logging.getLogger(__name__)
_STDERR_LIMIT = 500


def resolve_binary(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise FFmpegNotFoundError(
            f"'{name}' was not found. Install FFmpeg and add it to PATH, "
            "or set NOTEPILOT_FFMPEG / NOTEPILOT_FFPROBE."
        )
    return found


def _run(cmd: list[str], timeout: float) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise FFmpegError(f"{Path(cmd[0]).name} timed out after {timeout:.0f}s") from exc


def probe(ffprobe: str, path: Path, timeout: float = 60.0) -> dict[str, Any]:
    binary = resolve_binary(ffprobe)
    cmd = [
        binary, "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ]
    result = _run(cmd, timeout)
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace")[:_STDERR_LIMIT].strip()
        raise FFmpegError(f"ffprobe could not read the file: {detail or 'unknown error'}")
    try:
        return json.loads(result.stdout or b"{}")
    except json.JSONDecodeError as exc:
        raise FFmpegError("ffprobe returned invalid JSON") from exc


def run_ffmpeg(ffmpeg: str, args: list[str], timeout: float) -> None:
    binary = resolve_binary(ffmpeg)
    cmd = [binary, "-hide_banner", "-nostdin", "-y", "-loglevel", "error", *args]
    log.debug("ffmpeg_start args=%d", len(args))
    result = _run(cmd, timeout)
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace")[:_STDERR_LIMIT].strip()
        raise FFmpegError(f"ffmpeg failed: {detail or 'unknown error'}")
