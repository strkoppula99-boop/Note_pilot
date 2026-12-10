"""Groq Whisper adapter (OpenAI-compatible transcription endpoint).

Safety rules enforced here:
- Construction fails unless the caller passes allow_cloud=True, which the
  CLI only does when the user types --allow-cloud for that run.
- The API key is read once and never logged or put into error messages.
- HTTP 429: bounded retries honouring Retry-After; a long wait fails fast
  instead of blocking. HTTP 5xx and network errors: bounded backoff.
- No paid-plan switching exists in this code.

Tests inject an httpx.MockTransport; this module makes no network calls on
import.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from notepilot.errors import (
    CloudConsentRequiredError,
    ProviderAuthError,
    ProviderError,
    RateLimitedError,
    UploadTooLargeError,
)
from notepilot.limits import GROQ_FREE_TIER
from notepilot.schemas import TranscriptionOptions, Word
from notepilot.stt.base import ProviderResult, RawSegment, SpeechToTextProvider

log = logging.getLogger(__name__)

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
_MIME = {".wav": "audio/wav", ".flac": "audio/flac", ".ogg": "audio/ogg"}


class GroqProvider(SpeechToTextProvider):
    name = "groq"
    is_cloud = True
    default_model = "whisper-large-v3-turbo"

    def __init__(
        self,
        api_key: str | None,
        *,
        allow_cloud: bool,
        client: httpx.Client | None = None,
        base_url: str = GROQ_BASE_URL,
        max_retries: int = 2,
        max_retry_wait_seconds: float = 30.0,
        timeout_seconds: float = 300.0,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if not allow_cloud:
            raise CloudConsentRequiredError(
                "Groq is a cloud service: audio would leave this computer. "
                "Re-run with --allow-cloud only if you are authorised to send this recording."
            )
        if not api_key:
            raise ProviderAuthError("GROQ_API_KEY is not set.")
        self._api_key = api_key
        self._client = client or httpx.Client(timeout=timeout_seconds)
        self._base_url = base_url.rstrip("/")
        self._max_retries = max(0, max_retries)
        self._max_wait = max_retry_wait_seconds
        self._sleep = sleep
        self.max_upload_bytes = GROQ_FREE_TIER[self.default_model].max_upload_bytes

    def __repr__(self) -> str:  # never expose the key
        return f"GroqProvider(base_url={self._base_url!r})"

    # ------------------------------------------------------------------
    def transcribe(
        self, audio_path: Path, duration_seconds: float, options: TranscriptionOptions
    ) -> ProviderResult:
        model = self.resolve_model(options)
        limits = GROQ_FREE_TIER.get(model)
        if limits is None:
            raise ProviderError(f"Model '{model}' is not in the approved Groq model list")
        size = audio_path.stat().st_size
        if size > limits.max_upload_bytes:
            raise UploadTooLargeError(
                f"Upload is {size / 1e6:.1f} MB; Groq free-tier limit is {limits.max_upload_bytes / 1e6:.0f} MB"
            )

        data: dict[str, Any] = {
            "model": model,
            "response_format": "verbose_json",
            "timestamp_granularities[]": ["word", "segment"],
            "temperature": str(options.temperature),
        }
        if options.language:
            data["language"] = options.language
        if options.prompt:
            data["prompt"] = options.prompt

        payload, attempts = self._post_with_retries(audio_path, data)
        segments = _parse_verbose_json(payload)
        billed = max(float(payload.get("duration") or duration_seconds), limits.min_billed_seconds)
        return ProviderResult(
            model=model,
            segments=segments,
            language=payload.get("language"),
            billed_audio_seconds=billed,
            request_count=attempts,
            raw_response=payload,
        )

    # ------------------------------------------------------------------
    def _post_with_retries(self, audio_path: Path, data: dict[str, Any]) -> tuple[dict[str, Any], int]:
        url = f"{self._base_url}/audio/transcriptions"
        headers = {"Authorization": f"Bearer {self._api_key}"}
        mime = _MIME.get(audio_path.suffix.lower(), "application/octet-stream")
        attempt = 0
        while True:
            attempt += 1
            try:
                with audio_path.open("rb") as fh:
                    response = self._client.post(
                        url, headers=headers, data=data, files={"file": (audio_path.name, fh, mime)}
                    )
            except httpx.TransportError as exc:
                if attempt > self._max_retries:
                    raise ProviderError(f"Network error contacting Groq: {type(exc).__name__}") from exc
                self._sleep(min(2.0**attempt, self._max_wait))
                continue

            status = response.status_code
            if status == 200:
                try:
                    return response.json(), attempt
                except ValueError as exc:
                    raise ProviderError("Groq returned a non-JSON response") from exc
            if status in (401, 403):
                raise ProviderAuthError(f"Groq rejected the API key (HTTP {status})")
            if status == 413:
                raise UploadTooLargeError("Groq rejected the upload as too large (HTTP 413)")
            if status == 429:
                retry_after = _retry_after_seconds(response)
                if attempt > self._max_retries or (retry_after or 0) > self._max_wait:
                    raise RateLimitedError(
                        "Groq free-tier rate limit reached. Try later or use local processing.",
                        retry_after_seconds=retry_after,
                    )
                log.warning("groq_rate_limited attempt=%d retry_after=%s", attempt, retry_after)
                self._sleep(retry_after if retry_after is not None else 2.0**attempt)
                continue
            if 500 <= status < 600 and attempt <= self._max_retries:
                self._sleep(min(2.0**attempt, self._max_wait))
                continue
            raise ProviderError(f"Groq error HTTP {status}: {_safe_error_message(response)}")


def _retry_after_seconds(response: httpx.Response) -> float | None:
    raw = response.headers.get("retry-after")
    try:
        return float(raw) if raw is not None else None
    except ValueError:
        return None


def _safe_error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
        message = (body.get("error") or {}).get("message") or ""
    except ValueError:
        message = ""
    return str(message)[:200] or "no details"


def _parse_verbose_json(payload: dict[str, Any]) -> list[RawSegment]:
    """Map Groq/OpenAI verbose_json into RawSegments, attaching words by time."""
    words = [
        Word(text=str(w.get("word", "")).strip(), start=float(w["start"]), end=float(w["end"]))
        for w in payload.get("words") or []
        if "start" in w and "end" in w and str(w.get("word", "")).strip()
    ]
    raw_segments = payload.get("segments") or []
    if not raw_segments and payload.get("text"):
        dur = float(payload.get("duration") or (words[-1].end if words else 0.0))
        raw_segments = [{"start": 0.0, "end": dur, "text": payload["text"]}]

    segments: list[RawSegment] = []
    w_index = 0
    for seg in sorted(raw_segments, key=lambda s: float(s.get("start", 0.0))):
        start, end = float(seg.get("start", 0.0)), float(seg.get("end", 0.0))
        end = max(end, start)
        seg_words: list[Word] = []
        while w_index < len(words) and words[w_index].start < end:
            if words[w_index].start >= start - 0.01:
                seg_words.append(words[w_index])
            w_index += 1
        no_speech = seg.get("no_speech_prob")
        segments.append(
            RawSegment(
                start=start,
                end=end,
                text=str(seg.get("text", "")).strip(),
                words=seg_words,
                avg_logprob=seg.get("avg_logprob"),
                no_speech_prob=float(no_speech) if no_speech is not None else None,
            )
        )
    return segments
