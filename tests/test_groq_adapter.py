"""Groq adapter contract tests. All HTTP is mocked with httpx.MockTransport."""

import json

import httpx
import pytest

from notepilot.errors import (
    CloudConsentRequiredError,
    ProviderAuthError,
    ProviderError,
    RateLimitedError,
    UploadTooLargeError,
)
from notepilot.schemas import TranscriptionOptions
from notepilot.stt.groq import GroqProvider

KEY = "gsk_TEST_SECRET_123"

VERBOSE = {
    "task": "transcribe",
    "language": "english",
    "duration": 4.2,
    "text": "Hello team. Ship it Friday.",
    "segments": [
        {"id": 0, "start": 0.0, "end": 1.5, "text": " Hello team.", "avg_logprob": -0.2, "no_speech_prob": 0.01},
        {"id": 1, "start": 1.6, "end": 4.2, "text": " Ship it Friday.", "avg_logprob": -0.3, "no_speech_prob": 0.02},
    ],
    "words": [
        {"word": "Hello", "start": 0.0, "end": 0.6},
        {"word": "team.", "start": 0.7, "end": 1.4},
        {"word": "Ship", "start": 1.7, "end": 2.1},
        {"word": "it", "start": 2.2, "end": 2.4},
        {"word": "Friday.", "start": 2.5, "end": 3.4},
    ],
}


@pytest.fixture()
def audio(tmp_path):
    p = tmp_path / "a.flac"
    p.write_bytes(b"fLaC" + b"\0" * 2048)
    return p


def _provider(handler, sleeps=None, **kw):
    sleeps = sleeps if sleeps is not None else []
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GroqProvider(KEY, allow_cloud=True, client=client, sleep=sleeps.append, **kw)


def test_requires_explicit_cloud_consent():
    with pytest.raises(CloudConsentRequiredError, match="--allow-cloud"):
        GroqProvider(KEY, allow_cloud=False)


def test_requires_api_key():
    with pytest.raises(ProviderAuthError):
        GroqProvider(None, allow_cloud=True)


def test_repr_hides_key():
    p = _provider(lambda r: httpx.Response(200, json=VERBOSE))
    assert KEY not in repr(p)


def test_success_request_shape_and_parsing(audio):
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = request.content
        return httpx.Response(200, json=VERBOSE)

    p = _provider(handler)
    result = p.transcribe(audio, 4.2, TranscriptionOptions(language="en", prompt="NotePilot, Groq"))

    assert seen["url"] == "https://api.groq.com/openai/v1/audio/transcriptions"
    assert seen["auth"] == f"Bearer {KEY}"
    body = seen["body"]
    for fragment in (b"whisper-large-v3-turbo", b"verbose_json", b'name="timestamp_granularities[]"',
                     b"word", b"segment", b'name="language"', b"NotePilot, Groq", b'filename="a.flac"'):
        assert fragment in body

    assert result.model == "whisper-large-v3-turbo"
    assert result.language == "english"
    assert result.request_count == 1
    assert result.billed_audio_seconds == pytest.approx(10.0)  # 10 s minimum billing
    assert [s.text for s in result.segments] == ["Hello team.", "Ship it Friday."]
    assert [w.text for w in result.segments[0].words] == ["Hello", "team."]
    assert [w.text for w in result.segments[1].words] == ["Ship", "it", "Friday."]
    assert result.segments[1].no_speech_prob == pytest.approx(0.02)


def test_text_only_response_becomes_one_segment(audio):
    p = _provider(lambda r: httpx.Response(200, json={"text": "Just text", "duration": 12.0}))
    result = p.transcribe(audio, 12.0, TranscriptionOptions())
    assert len(result.segments) == 1 and result.segments[0].text == "Just text"
    assert result.billed_audio_seconds == pytest.approx(12.0)


def test_429_then_success_honours_retry_after(audio):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"retry-after": "2"}, json={"error": {"message": "rate"}})
        return httpx.Response(200, json=VERBOSE)

    sleeps = []
    result = _provider(handler, sleeps).transcribe(audio, 4.2, TranscriptionOptions())
    assert sleeps == [2.0] and result.request_count == 2


def test_429_retries_are_bounded(audio):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(429, headers={"retry-after": "1"})

    sleeps = []
    with pytest.raises(RateLimitedError) as err:
        _provider(handler, sleeps, max_retries=2).transcribe(audio, 4.2, TranscriptionOptions())
    assert calls["n"] == 3 and sleeps == [1.0, 1.0]
    assert err.value.retry_after_seconds == 1.0


def test_429_with_long_wait_fails_fast(audio):
    sleeps = []
    with pytest.raises(RateLimitedError):
        _provider(lambda r: httpx.Response(429, headers={"retry-after": "3600"}), sleeps).transcribe(
            audio, 4.2, TranscriptionOptions())
    assert sleeps == []


def test_401_is_auth_error_without_leaking_key(audio):
    with pytest.raises(ProviderAuthError) as err:
        _provider(lambda r: httpx.Response(401, json={"error": {"message": "Invalid API Key"}})).transcribe(
            audio, 4.2, TranscriptionOptions())
    assert KEY not in str(err.value)


def test_5xx_retried_then_success(audio):
    responses = iter([httpx.Response(503), httpx.Response(200, json=VERBOSE)])
    sleeps = []
    result = _provider(lambda r: next(responses), sleeps).transcribe(audio, 4.2, TranscriptionOptions())
    assert result.request_count == 2 and sleeps == [2.0]


def test_4xx_error_message_is_truncated(audio):
    long_message = "x" * 1000
    with pytest.raises(ProviderError) as err:
        _provider(lambda r: httpx.Response(400, json={"error": {"message": long_message}})).transcribe(
            audio, 4.2, TranscriptionOptions())
    assert len(str(err.value)) < 300


def test_network_error_bounded(audio):
    def handler(request):
        raise httpx.ConnectError("down")

    sleeps = []
    with pytest.raises(ProviderError, match="Network error"):
        _provider(handler, sleeps, max_retries=1).transcribe(audio, 4.2, TranscriptionOptions())
    assert sleeps == [2.0]


def test_upload_too_large_is_refused_before_sending(audio):
    called = {"n": 0}

    def handler(request):
        called["n"] += 1
        return httpx.Response(200, json=VERBOSE)

    p = _provider(handler)
    audio.write_bytes(b"\0" * (25 * 1000 * 1000 + 1))
    with pytest.raises(UploadTooLargeError):
        p.transcribe(audio, 4.2, TranscriptionOptions())
    assert called["n"] == 0


def test_unapproved_model_rejected(audio):
    with pytest.raises(ProviderError, match="approved"):
        _provider(lambda r: httpx.Response(200, json=VERBOSE)).transcribe(
            audio, 4.2, TranscriptionOptions(model="some-paid-model"))


def test_fixture_is_valid_json():
    json.dumps(VERBOSE)
