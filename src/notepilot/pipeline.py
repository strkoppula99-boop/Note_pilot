"""Transcription pipeline: validate -> preprocess -> cache -> quota -> provider -> save.

Idempotency: the cache key covers the source file's SHA-256, the
preprocessing version, provider, model and options. A repeated run returns
the cached transcript and makes no provider call.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

from notepilot.audio.preprocess import PREPROCESS_VERSION, encode_for_upload, to_canonical_wav
from notepilot.audio.validate import validate_media
from notepilot.config import Settings
from notepilot.errors import InsufficientMemoryError, ProviderError, QuotaExceededError, RateLimitedError
from notepilot.hashing import stable_key
from notepilot.ledger import Ledger, free_tier_limits, list_price
from notepilot.schemas import (
    LedgerEntry,
    ProviderRun,
    Segment,
    Transcript,
    TranscriptionOptions,
    utc_now,
)
from notepilot.stt.base import ProviderResult, SpeechToTextProvider

log = logging.getLogger(__name__)


@dataclass
class PipelineResult:
    transcript: Transcript
    cache_hit: bool
    transcript_path: Path


def _cache_key(source_sha: str, provider: SpeechToTextProvider, options: TranscriptionOptions) -> str:
    return stable_key(
        {
            "source_sha256": source_sha,
            "preprocess": PREPROCESS_VERSION,
            "provider": provider.name,
            "model": provider.resolve_model(options),
            "options": options.model_dump(),
            "fake_script": getattr(provider, "script", None),
            # engine identity for local models: repo, revision, full decoding configuration
            "engine": provider.cache_identity(options) if hasattr(provider, "cache_identity") else None,
        }
    )


def _build_segments(result: ProviderResult) -> list[Segment]:
    ordered = sorted(result.segments, key=lambda s: s.start)
    return [
        Segment(
            id=f"S{i:04d}",
            start=round(s.start, 3),
            end=round(max(s.end, s.start), 3),
            text=s.text,
            words=s.words,
            avg_logprob=s.avg_logprob,
            no_speech_prob=s.no_speech_prob,
        )
        for i, s in enumerate(ordered, start=1)
    ]


def _ledger_entry(
    provider: SpeechToTextProvider, model: str, status: str, audio_seconds: float,
    billed: float, requests: int, **extra: object,
) -> LedgerEntry:
    price = list_price(provider.name, model)
    plan = "free" if free_tier_limits(provider.name, model) else ("local" if not provider.is_cloud else "unknown")
    return LedgerEntry(
        provider=provider.name,
        model=model,
        is_cloud=provider.is_cloud,
        status=status,  # type: ignore[arg-type]
        audio_seconds=audio_seconds,
        billed_audio_seconds=billed,
        request_count=requests,
        assumed_plan=plan,
        list_price_usd_per_hour=price,
        estimated_cost_usd_if_billed=round((price or 0.0) * billed / 3600.0, 8),
        actual_cost_usd=0.0,
        **extra,  # type: ignore[arg-type]
    )


def transcribe_file(
    input_path: Path,
    provider: SpeechToTextProvider,
    settings: Settings,
    ledger: Ledger,
    options: TranscriptionOptions | None = None,
) -> PipelineResult:
    options = options or TranscriptionOptions()
    model = provider.resolve_model(options)
    media = validate_media(Path(input_path), settings)

    key = _cache_key(media.sha256, provider, options)
    cached = settings.cache_dir / f"{key}.transcript.json"
    if cached.exists():
        transcript = Transcript.model_validate_json(cached.read_text(encoding="utf-8"))
        ledger.record(
            _ledger_entry(provider, model, "cache_hit", media.duration_seconds, 0.0, 0,
                          transcript_id=transcript.transcript_id, note="served from cache")
        )
        log.info("cache_hit transcript_id=%s", transcript.transcript_id)
        return PipelineResult(transcript, True, cached)

    work = settings.work_dir / media.sha256[:16]
    canonical = to_canonical_wav(Path(input_path), work / "audio_16k_mono.wav", settings)
    upload_path, upload_format = encode_for_upload(canonical, provider.max_upload_bytes, settings)

    if provider.is_cloud:
        try:
            ledger.check_free_tier(provider.name, model, media.duration_seconds)
        except QuotaExceededError as exc:
            ledger.record(_ledger_entry(provider, model, "quota_refused", media.duration_seconds, 0.0, 0,
                                        note=str(exc)[:300]))
            raise

    started = utc_now()
    t0 = time.perf_counter()
    try:
        result = provider.transcribe(upload_path, media.duration_seconds, options)
    except RateLimitedError as exc:
        # At least one request reached the provider; exact retry count is not exposed on failure.
        ledger.record(_ledger_entry(provider, model, "rate_limited", media.duration_seconds, 0.0,
                                    1, note=str(exc)[:300]))
        raise
    except InsufficientMemoryError as exc:
        ledger.record(_ledger_entry(provider, model, "error", media.duration_seconds, 0.0, 0,
                                    note=f"InsufficientMemoryError: {str(exc)[:250]}"))
        raise
    except ProviderError as exc:
        ledger.record(_ledger_entry(provider, model, "error", media.duration_seconds, 0.0,
                                    1 if provider.is_cloud else 0,
                                    note=f"{type(exc).__name__}: {str(exc)[:250]}"))
        raise
    latency = time.perf_counter() - t0

    transcript = Transcript(
        transcript_id=key[:24],
        source=media,
        preprocess_version=PREPROCESS_VERSION,
        language=result.language,
        duration_seconds=media.duration_seconds,
        segments=_build_segments(result),
        provider_run=ProviderRun(
            provider=provider.name,
            model=result.model,
            is_cloud=provider.is_cloud,
            options=options,
            upload_format=upload_format,
            engine_config=result.engine_config,
            started_at=started,
            finished_at=utc_now(),
            latency_seconds=round(latency, 3),
        ),
    )

    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    tmp = cached.with_suffix(".tmp")
    tmp.write_text(transcript.model_dump_json(indent=2), encoding="utf-8")
    tmp.replace(cached)
    (work / f"{key[:24]}.{provider.name}.raw.json").write_text(
        json.dumps(result.raw_response, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    ledger.record(
        _ledger_entry(provider, result.model, "ok", media.duration_seconds, result.billed_audio_seconds,
                      result.request_count, latency_seconds=round(latency, 3),
                      transcript_id=transcript.transcript_id, note=f"upload={upload_format}")
    )
    log.info("transcribed provider=%s segments=%d latency=%.2f", provider.name, len(transcript.segments), latency)
    return PipelineResult(transcript, False, cached)


def _clock(seconds: float) -> str:
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def render_markdown(transcript: Transcript) -> str:
    run = transcript.provider_run
    lines = [
        f"# Transcript: {transcript.source.file_name}",
        "",
        f"- Duration: {_clock(transcript.duration_seconds)}",
        f"- Provider: {run.provider} / {run.model} ({'cloud' if run.is_cloud else 'local'})",
        f"- Language: {transcript.language or 'unknown'}",
        f"- Transcript ID: {transcript.transcript_id} (schema {transcript.schema_version})",
        "",
    ]
    for seg in transcript.segments:
        speaker = f" **{seg.speaker}:**" if seg.speaker else ""
        lines.append(f"`{seg.id}` [{_clock(seg.start)}]{speaker} {seg.text}")
    lines.append("")
    return "\n".join(lines)


def write_outputs(result: PipelineResult, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(result.transcript.source.file_name).stem
    json_path = out_dir / f"{stem}.transcript.json"
    md_path = out_dir / f"{stem}.transcript.md"
    json_path.write_text(result.transcript.model_dump_json(indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(result.transcript), encoding="utf-8")
    return json_path, md_path
