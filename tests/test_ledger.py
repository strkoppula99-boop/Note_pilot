from datetime import UTC, datetime, timedelta

import pytest

from notepilot.errors import QuotaExceededError
from notepilot.ledger import Ledger
from notepilot.schemas import LedgerEntry

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _entry(**kw):
    base = {"provider": "groq", "model": "whisper-large-v3-turbo", "is_cloud": True, "status": "ok",
                "audio_seconds": 600, "billed_audio_seconds": 600, "request_count": 1, "assumed_plan": "free",
                "list_price_usd_per_hour": 0.04, "estimated_cost_usd_if_billed": 0.04 * 600 / 3600,
                "actual_cost_usd": 0.0, "timestamp": NOW}
    base.update(kw)
    return LedgerEntry(**base)


def test_record_and_summary(tmp_path):
    ledger = Ledger(tmp_path / "l.sqlite3")
    ledger.record(_entry())
    ledger.record(_entry(status="cache_hit", billed_audio_seconds=0, request_count=0,
                         estimated_cost_usd_if_billed=0))
    rows = {r["status"]: r for r in ledger.summary()}
    assert rows["ok"]["runs"] == 1
    assert rows["ok"]["actual_usd"] == 0.0
    assert rows["ok"]["est_usd_if_billed"] == pytest.approx(0.006667, abs=1e-6)
    assert rows["cache_hit"]["billed_hours"] == 0
    assert len(ledger.entries(10)) == 2


def test_ledger_persists_across_instances(tmp_path):
    Ledger(tmp_path / "l.sqlite3").record(_entry())
    assert len(Ledger(tmp_path / "l.sqlite3").entries()) == 1


def test_usage_excludes_cache_hits_and_old_rows(tmp_path):
    ledger = Ledger(tmp_path / "l.sqlite3")
    ledger.record(_entry(timestamp=NOW - timedelta(days=2)))
    ledger.record(_entry(status="cache_hit", request_count=0, billed_audio_seconds=0))
    ledger.record(_entry())
    req, sec = ledger.usage_since("groq", "whisper-large-v3-turbo", NOW - timedelta(days=1))
    assert (req, sec) == (1, 600)


def test_quota_audio_seconds_per_hour(tmp_path):
    ledger = Ledger(tmp_path / "l.sqlite3")
    ledger.record(_entry(billed_audio_seconds=7000, timestamp=NOW - timedelta(minutes=30)))
    ledger.check_free_tier("groq", "whisper-large-v3-turbo", 150, now=NOW)  # 7150 <= 7200
    with pytest.raises(QuotaExceededError, match="audio seconds per hour"):
        ledger.check_free_tier("groq", "whisper-large-v3-turbo", 300, now=NOW)


def test_quota_minimum_billing_counted(tmp_path):
    ledger = Ledger(tmp_path / "l.sqlite3")
    ledger.record(_entry(billed_audio_seconds=7195, timestamp=NOW - timedelta(minutes=5)))
    with pytest.raises(QuotaExceededError):
        ledger.check_free_tier("groq", "whisper-large-v3-turbo", 1, now=NOW)  # billed as 10 s


def test_quota_requests_per_minute(tmp_path):
    ledger = Ledger(tmp_path / "l.sqlite3")
    for _ in range(20):
        ledger.record(_entry(billed_audio_seconds=10, timestamp=NOW - timedelta(seconds=20)))
    with pytest.raises(QuotaExceededError, match="requests per minute"):
        ledger.check_free_tier("groq", "whisper-large-v3-turbo", 10, now=NOW)


def test_quota_audio_seconds_per_day(tmp_path):
    ledger = Ledger(tmp_path / "l.sqlite3")
    for h in range(2, 6):  # 4 x 7200 s spread over earlier hours today
        ledger.record(_entry(billed_audio_seconds=7200, timestamp=NOW - timedelta(hours=h)))
    with pytest.raises(QuotaExceededError, match="per day"):
        ledger.check_free_tier("groq", "whisper-large-v3-turbo", 60, now=NOW)


def test_no_limits_for_local_providers(tmp_path):
    Ledger(tmp_path / "l.sqlite3").check_free_tier("fake", "fake-deterministic-1", 10**9, now=NOW)
