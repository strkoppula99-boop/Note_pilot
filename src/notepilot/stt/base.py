"""Provider-independent speech-to-text interface.

A provider receives a prepared audio file and returns timestamped segments.
It must not write to the ledger or cache; the pipeline does that, so every
provider gets the same caching, quota and cost behaviour.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from notepilot.schemas import TranscriptionOptions, Word


@dataclass
class RawSegment:
    start: float
    end: float
    text: str
    words: list[Word] = field(default_factory=list)
    avg_logprob: float | None = None
    no_speech_prob: float | None = None


@dataclass
class ProviderResult:
    model: str
    segments: list[RawSegment]
    language: str | None
    billed_audio_seconds: float
    request_count: int
    raw_response: dict[str, Any]
    engine_config: dict[str, Any] | None = None


class SpeechToTextProvider(ABC):
    #: short identifier used in the CLI, cache keys and the ledger
    name: str
    #: True if audio leaves this machine; such providers need explicit consent
    is_cloud: bool
    default_model: str
    #: None = no size limit (local providers)
    max_upload_bytes: int | None = None

    def resolve_model(self, options: TranscriptionOptions) -> str:
        return options.model or self.default_model

    @abstractmethod
    def transcribe(
        self, audio_path: Path, duration_seconds: float, options: TranscriptionOptions
    ) -> ProviderResult:
        """Transcribe one prepared audio file."""
