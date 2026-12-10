"""Provider price and free-tier limit tables (configuration, not logic).

Every figure carries its source and the date it was checked. These values
change; re-verify before relying on them. Groq applies limits per
organisation, so other apps using the same Groq account also consume them:
the server's HTTP 429 response is always the final authority.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FreeTierLimits:
    requests_per_minute: int
    requests_per_day: int
    audio_seconds_per_hour: int
    audio_seconds_per_day: int
    max_upload_bytes: int
    min_billed_seconds: float
    source: str
    verified_on: str


@dataclass(frozen=True)
class PriceEntry:
    usd_per_audio_hour: float
    source: str
    verified_on: str


GROQ_FREE_TIER: dict[str, FreeTierLimits] = {
    model: FreeTierLimits(
        requests_per_minute=20,
        requests_per_day=2000,
        audio_seconds_per_hour=7200,
        audio_seconds_per_day=28800,
        # Direct-upload limit: 25 MB on the free tier (100 MB on the paid dev tier, never used).
        # Source: https://console.groq.com/docs/speech-to-text, checked 2026-12-10.
        # Recording length that fits depends on encoding and bitrate; it is not a fixed duration.
        max_upload_bytes=25 * 1000 * 1000,
        min_billed_seconds=10.0,
        source="https://console.groq.com/docs/rate-limits",
        verified_on="2026-12-10",
    )
    for model in ("whisper-large-v3-turbo", "whisper-large-v3")
}

# List prices are recorded only as "what this would cost if billed".
# NotePilot never selects a paid plan; actual_cost_usd stays 0 on the free plan.
LIST_PRICES: dict[tuple[str, str], PriceEntry] = {
    ("groq", "whisper-large-v3-turbo"): PriceEntry(0.04, "https://groq.com/pricing", "2026-12-10"),
    ("groq", "whisper-large-v3"): PriceEntry(0.111, "https://groq.com/pricing", "2026-12-10"),
}
