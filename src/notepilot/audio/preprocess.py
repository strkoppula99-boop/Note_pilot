"""Convert any accepted input into canonical audio for transcription.

Canonical form: 16 kHz, mono, 16-bit PCM WAV, first audio track only,
metadata stripped, bit-exact flags so repeated runs give identical bytes.

Upload copies (for cloud providers with size limits) are derived from the
canonical WAV: FLAC first (lossless); Ogg/Opus only if FLAC is too large.
Bump PREPROCESS_VERSION whenever the output could change; it is part of
every cache key.
"""

from __future__ import annotations

from pathlib import Path

from notepilot.audio.ffmpeg import run_ffmpeg
from notepilot.config import Settings
from notepilot.errors import UploadTooLargeError

PREPROCESS_VERSION = "pp-1"
CANONICAL_SAMPLE_RATE = 16_000
OPUS_BITRATE = "32k"

_BITEXACT = ["-map_metadata", "-1", "-fflags", "+bitexact", "-flags:a", "+bitexact"]


def to_canonical_wav(src: Path, dest: Path, settings: Settings) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 44:
        return dest  # idempotent: reuse an earlier conversion
    tmp = dest.with_suffix(".tmp.wav")
    run_ffmpeg(
        settings.ffmpeg,
        [
            "-i", str(src),
            "-map", "0:a:0", "-vn", "-sn", "-dn",
            "-ac", "1", "-ar", str(CANONICAL_SAMPLE_RATE),
            "-c:a", "pcm_s16le",
            *_BITEXACT,
            str(tmp),
        ],
        settings.ffmpeg_timeout_seconds,
    )
    tmp.replace(dest)  # atomic on the same filesystem
    return dest


def encode_flac(canonical_wav: Path, settings: Settings) -> Path:
    """Lossless FLAC copy of the canonical WAV (same samples, smaller file)."""
    flac = canonical_wav.with_suffix(".flac")
    if not flac.exists():
        tmp = flac.with_suffix(".tmp.flac")
        run_ffmpeg(settings.ffmpeg, ["-i", str(canonical_wav), "-c:a", "flac", *_BITEXACT, str(tmp)],
                   settings.ffmpeg_timeout_seconds)
        tmp.replace(flac)
    return flac


def encode_opus(canonical_wav: Path, settings: Settings) -> Path:
    """Lossy Ogg/Opus copy. Used only for size-limited cloud uploads (D-20, D-31)."""
    opus = canonical_wav.with_suffix(".ogg")
    if not opus.exists():
        tmp = opus.with_suffix(".tmp.ogg")
        run_ffmpeg(settings.ffmpeg,
                   ["-i", str(canonical_wav), "-c:a", "libopus", "-b:a", OPUS_BITRATE,
                    "-application", "voip", *_BITEXACT, str(tmp)],
                   settings.ffmpeg_timeout_seconds)
        tmp.replace(opus)
    return opus


def encode_for_upload(canonical_wav: Path, max_bytes: int | None, settings: Settings) -> tuple[Path, str]:
    """Return (path, format_label) of the smallest acceptable upload copy.

    Order: WAV, then lossless FLAC, then lossy Opus. Providers without a size limit
    (local providers) always receive the canonical WAV. Raises UploadTooLargeError if
    even Opus exceeds max_bytes; chunking long recordings is planned for a later task.
    """
    if max_bytes is None or canonical_wav.stat().st_size <= max_bytes:
        return canonical_wav, "wav_pcm16_16k"
    flac = encode_flac(canonical_wav, settings)
    if flac.stat().st_size <= max_bytes:
        return flac, "flac_16k"
    opus = encode_opus(canonical_wav, settings)
    if opus.stat().st_size <= max_bytes:
        return opus, f"ogg_opus_{OPUS_BITRATE}"
    raise UploadTooLargeError(
        f"Audio is {opus.stat().st_size / 1024**2:.1f} MiB even as Opus; the provider limit is "
        f"{max_bytes / 1024**2:.0f} MiB. Chunked upload is not implemented yet (planned task)."
    )
