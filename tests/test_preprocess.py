import pytest

from notepilot.audio.ffmpeg import probe
from notepilot.audio.preprocess import encode_for_upload, to_canonical_wav
from notepilot.errors import UploadTooLargeError
from notepilot.hashing import sha256_file


def test_canonical_format(media_dir, settings, tmp_path):
    out = to_canonical_wav(media_dir / "clip.mp4", tmp_path / "a.wav", settings)
    stream = probe(settings.ffprobe, out)["streams"][0]
    assert stream["codec_name"] == "pcm_s16le"
    assert int(stream["sample_rate"]) == 16000
    assert stream["channels"] == 1
    assert len(probe(settings.ffprobe, out)["streams"]) == 1  # video dropped


def test_deterministic_output(media_dir, settings, tmp_path):
    a = to_canonical_wav(media_dir / "tone.mp3", tmp_path / "a.wav", settings)
    b = to_canonical_wav(media_dir / "tone.mp3", tmp_path / "b.wav", settings)
    assert sha256_file(a) == sha256_file(b)


def test_idempotent_reuse(media_dir, settings, tmp_path):
    out = to_canonical_wav(media_dir / "tone.wav", tmp_path / "a.wav", settings)
    mtime = out.stat().st_mtime_ns
    again = to_canonical_wav(media_dir / "tone.wav", tmp_path / "a.wav", settings)
    assert again == out and out.stat().st_mtime_ns == mtime


def test_upload_no_limit_returns_wav(media_dir, settings, tmp_path):
    wav = to_canonical_wav(media_dir / "noise60.wav", tmp_path / "n.wav", settings)
    path, fmt = encode_for_upload(wav, None, settings)
    assert path == wav and fmt == "wav_pcm16_16k"


def test_upload_falls_back_to_flac_then_opus(media_dir, settings, tmp_path):
    wav = to_canonical_wav(media_dir / "noise60.wav", tmp_path / "n.wav", settings)
    wav_size = wav.stat().st_size  # ~1.92 MB
    path, fmt = encode_for_upload(wav, wav_size - 1, settings)
    assert fmt == "flac_16k" and path.stat().st_size < wav_size

    flac_size = path.stat().st_size
    path2, fmt2 = encode_for_upload(wav, flac_size - 1, settings)
    assert fmt2.startswith("ogg_opus") and path2.stat().st_size < flac_size


def test_upload_too_large_even_as_opus(media_dir, settings, tmp_path):
    wav = to_canonical_wav(media_dir / "noise60.wav", tmp_path / "n.wav", settings)
    with pytest.raises(UploadTooLargeError, match="Chunked upload"):
        encode_for_upload(wav, 1000, settings)
