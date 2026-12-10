from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from notepilot.schemas import (
    SCHEMA_VERSION,
    MediaInfo,
    ProviderRun,
    Segment,
    Transcript,
    TranscriptionOptions,
    Word,
)

NOW = datetime(2026, 12, 10, tzinfo=UTC)


def _media():
    return MediaInfo(file_name="m.wav", size_bytes=10, sha256="a" * 64, format_name="wav",
                     duration_seconds=10.0, audio_codec="pcm_s16le")


def _run():
    return ProviderRun(provider="fake", model="m", is_cloud=False, options=TranscriptionOptions(),
                       started_at=NOW, finished_at=NOW, latency_seconds=0.1)


def _transcript(segments):
    return Transcript(transcript_id="t1", source=_media(), preprocess_version="pp-1",
                      duration_seconds=10.0, segments=segments, provider_run=_run())


def test_schema_version_and_roundtrip():
    t = _transcript([Segment(id="S0001", start=0, end=1, text="hello",
                             words=[Word(text="hello", start=0, end=1)])])
    assert t.schema_version == SCHEMA_VERSION == "1.1.0"
    again = Transcript.model_validate_json(t.model_dump_json())
    assert again == t and again.text == "hello"


@pytest.mark.parametrize("bad_id", ["1", "S1", "X0001", "s0001"])
def test_segment_id_pattern(bad_id):
    with pytest.raises(ValidationError):
        Segment(id=bad_id, start=0, end=1, text="x")


def test_end_before_start_rejected():
    with pytest.raises(ValidationError):
        Segment(id="S0001", start=2, end=1, text="x")
    with pytest.raises(ValidationError):
        Word(text="x", start=2, end=1)


def test_unsorted_and_duplicate_segments_rejected():
    a = Segment(id="S0001", start=5, end=6, text="a")
    b = Segment(id="S0002", start=1, end=2, text="b")
    with pytest.raises(ValidationError, match="sorted"):
        _transcript([a, b])
    with pytest.raises(ValidationError, match="unique"):
        _transcript([Segment(id="S0001", start=0, end=1, text="a"),
                     Segment(id="S0001", start=1, end=2, text="b")])


def test_unknown_fields_forbidden():
    with pytest.raises(ValidationError):
        Segment(id="S0001", start=0, end=1, text="x", owner="invented")


def test_version_1_0_0_files_still_load():
    data = _transcript([]).model_dump()
    data["schema_version"] = "1.0.0"
    data["provider_run"].pop("engine_config")
    assert Transcript.model_validate(data).schema_version == "1.0.0"


def test_wrong_schema_version_rejected():
    data = _transcript([]).model_dump()
    data["schema_version"] = "2.0.0"
    with pytest.raises(ValidationError):
        Transcript.model_validate(data)
