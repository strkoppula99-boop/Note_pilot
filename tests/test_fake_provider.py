import itertools

from notepilot.audio.preprocess import to_canonical_wav
from notepilot.schemas import TranscriptionOptions
from notepilot.stt.fake import FakeProvider


def _wav(media_dir, settings, tmp_path, name):
    return to_canonical_wav(media_dir / name, tmp_path / f"{name}.wav", settings)


def test_deterministic(media_dir, settings, tmp_path):
    wav = _wav(media_dir, settings, tmp_path, "tone.wav")
    r1 = FakeProvider().transcribe(wav, 3.0, TranscriptionOptions())
    r2 = FakeProvider().transcribe(wav, 3.0, TranscriptionOptions())
    assert [s.text for s in r1.segments] == [s.text for s in r2.segments]
    assert r1.request_count == 0 and r1.billed_audio_seconds == 0


def test_different_audio_differs(media_dir, settings, tmp_path):
    a = FakeProvider().transcribe(_wav(media_dir, settings, tmp_path, "tone.wav"), 3.0, TranscriptionOptions())
    b = FakeProvider().transcribe(_wav(media_dir, settings, tmp_path, "tone.mp3"), 3.0, TranscriptionOptions())
    assert [s.text for s in a.segments] != [s.text for s in b.segments]


def test_script_mode_and_timestamps(media_dir, settings, tmp_path):
    script = " ".join(f"w{i}" for i in range(30))
    result = FakeProvider(script=script).transcribe(
        _wav(media_dir, settings, tmp_path, "tone.wav"), 3.0, TranscriptionOptions())
    assert " ".join(s.text for s in result.segments) == script
    words = [w for s in result.segments for w in s.words]
    assert words[0].start == 0 and words[-1].end <= 3.0 + 1e-6
    assert all(a.end <= b.start + 1e-9 for a, b in itertools.pairwise(words))
    assert len(result.segments) == 3  # 12 words per segment
