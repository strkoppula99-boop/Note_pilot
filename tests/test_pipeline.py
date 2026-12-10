from datetime import UTC, datetime

import httpx
import pytest

from notepilot.errors import QuotaExceededError, RateLimitedError
from notepilot.evaluation.wer import load_text
from notepilot.ledger import Ledger
from notepilot.pipeline import render_markdown, transcribe_file, write_outputs
from notepilot.schemas import LedgerEntry, TranscriptionOptions
from notepilot.stt.fake import FakeProvider
from notepilot.stt.groq import GroqProvider
from tests.test_groq_adapter import KEY, VERBOSE


class CountingFake(FakeProvider):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.calls = 0

    def transcribe(self, *a, **kw):
        self.calls += 1
        return super().transcribe(*a, **kw)


def _groq(handler):
    return GroqProvider(KEY, allow_cloud=True, client=httpx.Client(transport=httpx.MockTransport(handler)),
                        sleep=lambda s: None)


def test_end_to_end_fake_and_cache(media_dir, settings, tmp_path):
    ledger = Ledger(settings.ledger_path)
    provider = CountingFake(script=" ".join(f"w{i}" for i in range(25)))

    first = transcribe_file(media_dir / "clip.mp4", provider, settings, ledger)
    assert not first.cache_hit
    t = first.transcript
    assert [s.id for s in t.segments] == ["S0001", "S0002", "S0003"]
    assert t.provider_run.provider == "fake" and t.provider_run.is_cloud is False
    assert t.preprocess_version == "pp-1"
    assert first.transcript_path.exists()

    second = transcribe_file(media_dir / "clip.mp4", provider, settings, ledger)
    assert second.cache_hit and provider.calls == 1
    assert second.transcript.transcript_id == t.transcript_id

    statuses = sorted(r["status"] for r in ledger.entries())
    assert statuses == ["cache_hit", "ok"]

    json_path, md_path = write_outputs(first, tmp_path / "out")
    assert load_text(json_path) == t.text
    assert "`S0001` [00:00:00]" in md_path.read_text(encoding="utf-8")


def test_options_change_cache_key(media_dir, settings):
    ledger = Ledger(settings.ledger_path)
    provider = CountingFake()
    transcribe_file(media_dir / "tone.wav", provider, settings, ledger)
    transcribe_file(media_dir / "tone.wav", provider, settings, ledger, TranscriptionOptions(language="hi"))
    assert provider.calls == 2


def test_groq_through_pipeline_records_cost(media_dir, settings):
    ledger = Ledger(settings.ledger_path)
    result = transcribe_file(media_dir / "tone.wav", _groq(lambda r: httpx.Response(200, json=VERBOSE)),
                             settings, ledger)
    assert result.transcript.provider_run.is_cloud
    assert result.transcript.provider_run.upload_format == "wav_pcm16_16k"  # small file, under limit
    row = ledger.entries(1)[0]
    assert row["status"] == "ok" and row["assumed_plan"] == "free"
    assert row["actual_cost_usd"] == 0.0
    # ledger rounds to 8 decimal places; billed = 10 s minimum
    assert row["estimated_cost_usd_if_billed"] == pytest.approx(0.04 * 10 / 3600, abs=1e-8)


def test_quota_refusal_prevents_request(media_dir, settings):
    ledger = Ledger(settings.ledger_path)
    ledger.record(LedgerEntry(provider="groq", model="whisper-large-v3-turbo", is_cloud=True, status="ok",
                              audio_seconds=7200, billed_audio_seconds=7200, request_count=1,
                              timestamp=datetime.now(UTC)))
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(200, json=VERBOSE)

    with pytest.raises(QuotaExceededError):
        transcribe_file(media_dir / "tone.wav", _groq(handler), settings, ledger)
    assert calls["n"] == 0
    assert ledger.entries(1)[0]["status"] == "quota_refused"


def test_rate_limit_recorded(media_dir, settings):
    ledger = Ledger(settings.ledger_path)
    with pytest.raises(RateLimitedError):
        transcribe_file(media_dir / "tone.wav", _groq(lambda r: httpx.Response(429, headers={"retry-after": "999"})),
                        settings, ledger)
    assert ledger.entries(1)[0]["status"] == "rate_limited"


def test_markdown_has_no_speaker_when_unknown(media_dir, settings):
    ledger = Ledger(settings.ledger_path)
    result = transcribe_file(media_dir / "tone.wav", FakeProvider(script="hello"), settings, ledger)
    md = render_markdown(result.transcript)
    assert "**" not in md.split("\n", 6)[-1]
