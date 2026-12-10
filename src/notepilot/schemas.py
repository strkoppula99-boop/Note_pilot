"""Versioned data schemas (Pydantic v2).

SCHEMA_VERSION follows semantic versioning:
- patch: documentation only
- minor: new optional fields (old files still load)
- major: breaking change (a migration is required)

Times are seconds from the start of the ORIGINAL media file.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = "1.1.0"
# 1.1.0 (P1-T2): ProviderRun.engine_config added (optional). 1.0.0 files still load.
SUPPORTED_TRANSCRIPT_VERSIONS = ("1.0.0", "1.1.0")


def utc_now() -> datetime:
    return datetime.now(UTC)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=False)


class MediaInfo(_Model):
    """Facts about the input file, measured with ffprobe."""

    file_name: str
    size_bytes: int = Field(ge=0)
    sha256: str = Field(min_length=64, max_length=64)
    format_name: str
    duration_seconds: float = Field(gt=0)
    audio_codec: str
    sample_rate_hz: int | None = None
    channels: int | None = None
    has_video: bool = False


class Word(_Model):
    text: str
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    confidence: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def _ordered(self) -> Word:
        if self.end < self.start:
            raise ValueError("word end must be >= start")
        return self


class Segment(_Model):
    """A timestamped stretch of speech. `id` is the stable evidence anchor."""

    id: str = Field(pattern=r"^S\d{4,}$")
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    text: str
    speaker: str | None = None  # filled by diarization in a later task
    words: list[Word] = Field(default_factory=list)
    avg_logprob: float | None = None
    no_speech_prob: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def _ordered(self) -> Segment:
        if self.end < self.start:
            raise ValueError("segment end must be >= start")
        return self


class TranscriptionOptions(_Model):
    language: str | None = Field(default=None, description="ISO-639-1 code, e.g. 'en'; None = auto")
    prompt: str | None = Field(default=None, max_length=1000, description="Vocabulary / spelling hints")
    model: str | None = None
    temperature: float = Field(default=0.0, ge=0, le=1)


class ProviderRun(_Model):
    provider: str
    model: str
    is_cloud: bool
    options: TranscriptionOptions
    upload_format: str | None = None
    #: full engine configuration for reproducibility (local models: repo, revision,
    #: device, compute type, threads, beam size, language, VAD, word timestamps, prompt)
    engine_config: dict[str, Any] | None = None
    started_at: datetime
    finished_at: datetime
    latency_seconds: float = Field(ge=0)


class Transcript(_Model):
    schema_version: Literal["1.0.0", "1.1.0"] = SCHEMA_VERSION
    transcript_id: str
    source: MediaInfo
    preprocess_version: str
    language: str | None = None
    duration_seconds: float = Field(gt=0)
    segments: list[Segment]
    provider_run: ProviderRun
    created_at: datetime = Field(default_factory=utc_now)

    @field_validator("segments")
    @classmethod
    def _unique_sorted(cls, segments: list[Segment]) -> list[Segment]:
        ids = [s.id for s in segments]
        if len(ids) != len(set(ids)):
            raise ValueError("segment ids must be unique")
        starts = [s.start for s in segments]
        if starts != sorted(starts):
            raise ValueError("segments must be sorted by start time")
        return segments

    @property
    def text(self) -> str:
        return " ".join(s.text.strip() for s in self.segments if s.text.strip())


class LedgerEntry(_Model):
    """One row of the cost/usage ledger. Never contains transcript text."""

    timestamp: datetime = Field(default_factory=utc_now)
    provider: str
    model: str
    is_cloud: bool
    status: Literal["ok", "cache_hit", "rate_limited", "quota_refused", "error"]
    audio_seconds: float = Field(ge=0)
    billed_audio_seconds: float = Field(ge=0)
    request_count: int = Field(ge=0)
    assumed_plan: str = "none"
    list_price_usd_per_hour: float | None = None
    estimated_cost_usd_if_billed: float = Field(ge=0, default=0.0)
    actual_cost_usd: float = Field(ge=0, default=0.0)
    latency_seconds: float | None = None
    transcript_id: str | None = None
    note: str | None = None


class WerResult(_Model):
    schema_version: Literal["1.0.0"] = "1.0.0"
    wer: float = Field(ge=0)
    cer: float = Field(ge=0)
    hits: int
    substitutions: int
    deletions: int
    insertions: int
    reference_words: int
    hypothesis_words: int
    normalisation: str
    details: dict[str, Any] = Field(default_factory=dict)
