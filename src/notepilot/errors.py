"""Exception hierarchy. Each error maps to a CLI exit code (see cli.py).

Messages must never contain API keys, transcript text or audio content.
"""

from __future__ import annotations


class NotePilotError(Exception):
    """Base class for all NotePilot errors."""

    exit_code = 1


class InvalidMediaError(NotePilotError):
    """The input file is missing, unreadable, too large/long, or has no audio."""

    exit_code = 2


class FFmpegNotFoundError(NotePilotError):
    """ffmpeg/ffprobe is not installed or not on PATH."""

    exit_code = 6


class FFmpegError(NotePilotError):
    """ffmpeg/ffprobe ran but failed."""

    exit_code = 6


class CloudConsentRequiredError(NotePilotError):
    """A cloud provider was requested without explicit per-run authorisation."""

    exit_code = 3


class ProviderError(NotePilotError):
    """A speech-to-text provider failed."""

    exit_code = 5


class ProviderAuthError(ProviderError):
    """Missing or rejected credentials."""


class UploadTooLargeError(ProviderError):
    """Audio is larger than the provider accepts, even after compression."""


class RateLimitedError(ProviderError):
    """The provider returned HTTP 429 and bounded retries were exhausted."""

    exit_code = 4

    def __init__(self, message: str, retry_after_seconds: float | None = None):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class InsufficientMemoryError(NotePilotError):
    """Not enough free RAM to load or run a local model. No artefacts are written."""

    exit_code = 7


class ModelNotInstalledError(NotePilotError):
    """A local model is required but has not been downloaded. Never auto-downloaded."""

    exit_code = 8


class QuotaExceededError(NotePilotError):
    """The local free-tier quota guard refused the request before sending it."""

    exit_code = 4
