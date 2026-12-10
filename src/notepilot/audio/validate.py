"""Validate an input file before any processing or upload.

Checks, in order: exists and is a regular file; size limits; extension
allow-list; content decodes with ffprobe; has an audio stream; duration limits.
"""

from __future__ import annotations

import logging
from pathlib import Path

from notepilot.audio.ffmpeg import probe
from notepilot.config import ALLOWED_EXTENSIONS, Settings
from notepilot.errors import FFmpegError, InvalidMediaError
from notepilot.hashing import sha256_file
from notepilot.schemas import MediaInfo

log = logging.getLogger(__name__)


def _float(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def validate_media(path: Path, settings: Settings) -> MediaInfo:
    path = Path(path)
    if not path.exists():
        raise InvalidMediaError(f"File not found: {path.name}")
    if not path.is_file():
        raise InvalidMediaError(f"Not a regular file: {path.name}")

    size = path.stat().st_size
    if size == 0:
        raise InvalidMediaError(f"File is empty: {path.name}")
    if size > settings.max_file_bytes:
        raise InvalidMediaError(
            f"File is {size / 1024**2:.0f} MiB; the limit is {settings.max_file_bytes / 1024**2:.0f} MiB"
        )

    suffix = path.suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise InvalidMediaError(f"Unsupported file type '{suffix}'. Allowed: {allowed}")

    try:
        info = probe(settings.ffprobe, path)
    except FFmpegError as exc:
        # A decode failure means the file is corrupt or not media: a user error.
        # (A missing ffprobe binary raises FFmpegNotFoundError, which is not caught here.)
        raise InvalidMediaError(f"File could not be decoded as audio/video: {path.name}") from exc

    streams = info.get("streams") or []
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    if not audio:
        raise InvalidMediaError(f"No audio track found in {path.name}")
    first = audio[0]
    has_video = any(
        s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")
        for s in streams
    )

    fmt = info.get("format") or {}
    duration = _float(fmt.get("duration")) or _float(first.get("duration"))
    if duration is None or duration <= 0:
        raise InvalidMediaError(f"Could not determine the duration of {path.name}")
    if duration < settings.min_duration_seconds:
        raise InvalidMediaError(f"Recording is too short ({duration:.2f}s)")
    if duration > settings.max_duration_seconds:
        raise InvalidMediaError(
            f"Recording is {duration / 3600:.2f} h; the limit is {settings.max_duration_seconds / 3600:.2f} h"
        )

    media = MediaInfo(
        file_name=path.name,
        size_bytes=size,
        sha256=sha256_file(path),
        format_name=str(fmt.get("format_name", "unknown")),
        duration_seconds=round(duration, 3),
        audio_codec=str(first.get("codec_name", "unknown")),
        sample_rate_hz=int(first["sample_rate"]) if first.get("sample_rate") else None,
        channels=first.get("channels"),
        has_video=has_video,
    )
    log.info("media_valid format=%s duration=%.1f size=%d", media.format_name, duration, size)
    return media
