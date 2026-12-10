from dataclasses import replace

import pytest

from notepilot.audio.validate import validate_media
from notepilot.errors import InvalidMediaError
from notepilot.hashing import sha256_file


def test_valid_wav(media_dir, settings):
    info = validate_media(media_dir / "tone.wav", settings)
    assert info.file_name == "tone.wav"
    assert info.duration_seconds == pytest.approx(3.0, abs=0.05)
    assert info.audio_codec == "pcm_s16le"
    assert info.sample_rate_hz == 44100
    assert info.channels == 2
    assert info.has_video is False
    assert info.sha256 == sha256_file(media_dir / "tone.wav")


def test_mp4_with_video_is_accepted(media_dir, settings):
    info = validate_media(media_dir / "clip.mp4", settings)
    assert info.has_video is True
    assert info.audio_codec == "aac"


@pytest.mark.parametrize(
    "name, message",
    [
        ("missing.wav", "not found"),
        ("empty.wav", "empty"),
        ("notes.txt", "Unsupported file type"),
        ("corrupt.mp3", "could not be decoded"),
        ("video_only.mp4", "No audio track"),
    ],
)
def test_rejections(media_dir, settings, name, message):
    with pytest.raises(InvalidMediaError, match=message):
        validate_media(media_dir / name, settings)


def test_directory_rejected(media_dir, settings):
    with pytest.raises(InvalidMediaError, match="Not a regular file"):
        validate_media(media_dir, settings)


def test_too_large(media_dir, settings):
    with pytest.raises(InvalidMediaError, match="limit"):
        validate_media(media_dir / "tone.wav", replace(settings, max_file_bytes=100))


def test_too_long(media_dir, settings):
    with pytest.raises(InvalidMediaError, match="limit"):
        validate_media(media_dir / "tone.wav", replace(settings, max_duration_seconds=1.0))


def test_too_short(media_dir, settings):
    with pytest.raises(InvalidMediaError, match="too short"):
        validate_media(media_dir / "tone.wav", replace(settings, min_duration_seconds=10.0))
