"""SQLite cost and usage ledger, plus the local free-tier quota guard.

The ledger records every transcription attempt (including cache hits,
rate-limit refusals and errors) without transcript text. On the free plan
actual_cost_usd is always 0; estimated_cost_usd_if_billed records what the
same usage would cost at list price, for auditing only.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from notepilot.errors import QuotaExceededError
from notepilot.limits import GROQ_FREE_TIER, LIST_PRICES, FreeTierLimits
from notepilot.schemas import LedgerEntry

LEDGER_SCHEMA_VERSION = 1

_DDL = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    ts_epoch REAL NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    is_cloud INTEGER NOT NULL,
    status TEXT NOT NULL,
    audio_seconds REAL NOT NULL,
    billed_audio_seconds REAL NOT NULL,
    request_count INTEGER NOT NULL,
    assumed_plan TEXT NOT NULL,
    list_price_usd_per_hour REAL,
    estimated_cost_usd_if_billed REAL NOT NULL,
    actual_cost_usd REAL NOT NULL,
    latency_seconds REAL,
    transcript_id TEXT,
    note TEXT
);
CREATE INDEX IF NOT EXISTS usage_provider_time ON usage (provider, model, ts_epoch);
"""


def list_price(provider: str, model: str) -> float | None:
    entry = LIST_PRICES.get((provider, model))
    return entry.usd_per_audio_hour if entry else None


def free_tier_limits(provider: str, model: str) -> FreeTierLimits | None:
    if provider == "groq":
        return GROQ_FREE_TIER.get(model)
    return None


class Ledger:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn, conn:
            conn.executescript(_DDL)
            conn.execute(
                "INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', ?)",
                (str(LEDGER_SCHEMA_VERSION),),
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    # ------------------------------------------------------------------
    def record(self, entry: LedgerEntry) -> int:
        ts = entry.timestamp.astimezone(UTC)
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                """INSERT INTO usage (ts, ts_epoch, provider, model, is_cloud, status, audio_seconds,
                   billed_audio_seconds, request_count, assumed_plan, list_price_usd_per_hour,
                   estimated_cost_usd_if_billed, actual_cost_usd, latency_seconds, transcript_id, note)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    ts.isoformat(), ts.timestamp(), entry.provider, entry.model, int(entry.is_cloud),
                    entry.status, entry.audio_seconds, entry.billed_audio_seconds, entry.request_count,
                    entry.assumed_plan, entry.list_price_usd_per_hour, entry.estimated_cost_usd_if_billed,
                    entry.actual_cost_usd, entry.latency_seconds, entry.transcript_id, entry.note,
                ),
            )
            return int(cur.lastrowid)

    def usage_since(self, provider: str, model: str, since: datetime) -> tuple[int, float]:
        """(requests sent, billed audio seconds) for real provider calls since `since`."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                """SELECT COALESCE(SUM(request_count),0) AS req, COALESCE(SUM(billed_audio_seconds),0) AS sec
                   FROM usage WHERE provider=? AND model=? AND ts_epoch>=? AND status IN ('ok','rate_limited','error')""",
                (provider, model, since.astimezone(UTC).timestamp()),
            ).fetchone()
        return int(row["req"]), float(row["sec"])

    def entries(self, limit: int = 50) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT * FROM usage ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def summary(self) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """SELECT provider, model, status, COUNT(*) AS runs,
                          ROUND(SUM(audio_seconds)/3600.0, 4) AS audio_hours,
                          ROUND(SUM(billed_audio_seconds)/3600.0, 4) AS billed_hours,
                          ROUND(SUM(estimated_cost_usd_if_billed), 6) AS est_usd_if_billed,
                          ROUND(SUM(actual_cost_usd), 6) AS actual_usd
                   FROM usage GROUP BY provider, model, status ORDER BY provider, model, status"""
            ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    def check_free_tier(
        self, provider: str, model: str, planned_audio_seconds: float, now: datetime | None = None
    ) -> None:
        """Refuse a request locally if it would exceed known free-tier limits.

        This only sees NotePilot's own usage; Groq counts the whole organisation.
        """
        limits = free_tier_limits(provider, model)
        if limits is None:
            return
        now = now or datetime.now(UTC)
        planned = max(planned_audio_seconds, limits.min_billed_seconds)
        checks = [
            (timedelta(minutes=1), limits.requests_per_minute, None, "requests per minute"),
            (timedelta(days=1), limits.requests_per_day, None, "requests per day"),
            (timedelta(hours=1), None, limits.audio_seconds_per_hour, "audio seconds per hour"),
            (timedelta(days=1), None, limits.audio_seconds_per_day, "audio seconds per day"),
        ]
        for window, max_requests, max_seconds, label in checks:
            used_requests, used_seconds = self.usage_since(provider, model, now - window)
            if max_requests is not None and used_requests + 1 > max_requests:
                raise QuotaExceededError(
                    f"Free-tier limit of {max_requests} {label} reached for {provider}/{model}. "
                    "Wait, or process locally."
                )
            if max_seconds is not None and used_seconds + planned > max_seconds:
                raise QuotaExceededError(
                    f"This recording ({planned:.0f}s) would exceed the free-tier limit of {max_seconds} "
                    f"{label} for {provider}/{model} ({used_seconds:.0f}s already used). "
                    "Wait, or process locally."
                )
