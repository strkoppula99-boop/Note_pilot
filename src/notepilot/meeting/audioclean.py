"""Make meeting audio clearer for listening and for speech recognition (FFmpeg filters).

The raw tracks are kept unchanged; cleaned copies are written next to them.
- mic:    high-pass 80 Hz (rumble, desk knocks), FFT noise reduction (fan, hum),
          dynamic loudness normalisation (quiet and loud speakers evened out).
- system: high-pass 60 Hz and loudness normalisation only (already digital, no room noise).
- mix:    both cleaned tracks mixed, peak-limited, saved as FLAC for playback.
Filters change level and noise only; timing is unchanged (no silence removal, no VAD),
so transcript timestamps still match the recording.
"""

from __future__ import annotations

from pathlib import Path

from notepilot.audio.ffmpeg import run_ffmpeg
from notepilot.config import Settings

FILTERS = {
    "mic": "highpass=f=80,afftdn=nr=12:nf=-30,dynaudnorm=f=250:g=15:p=0.9",
    "system": "highpass=f=60,dynaudnorm=f=250:g=15:p=0.9",
}
SILENCE_PEAK = 0.003  # about -50 dBFS: a track this quiet holds no speech worth transcribing


def clean_track(src: Path, kind: str, settings: Settings) -> Path:
    dest = src.with_name(f"{src.stem}.clean.wav")
    run_ffmpeg(settings.ffmpeg, ["-i", str(src), "-af", FILTERS[kind], "-ac", "1", "-c:a", "pcm_s16le", str(dest)],
               timeout=settings.ffmpeg_timeout_seconds)
    return dest


def mix_tracks(tracks: list[Path], dest: Path, settings: Settings) -> Path:
    if len(tracks) == 1:
        args = ["-i", str(tracks[0]), "-af", "alimiter=limit=0.95", "-c:a", "flac", str(dest)]
    else:
        inputs: list[str] = []
        for t in tracks:
            inputs += ["-i", str(t)]
        graph = f"amix=inputs={len(tracks)}:duration=longest:normalize=0,alimiter=limit=0.95"
        args = [*inputs, "-filter_complex", graph, "-ac", "1", "-c:a", "flac", str(dest)]
    run_ffmpeg(settings.ffmpeg, args, timeout=settings.ffmpeg_timeout_seconds)
    return dest


def peak_level(wav: Path) -> float:
    """Peak absolute sample value (0..1) of a 16-bit mono WAV."""
    import wave

    import numpy as np

    peak = 0.0
    with wave.open(str(wav), "rb") as w:
        while frames := w.readframes(48_000 * 10):
            data = np.frombuffer(frames, dtype="<i2")
            if data.size:
                peak = max(peak, float(np.max(np.abs(data.astype(np.int32)))) / 32768.0)
    return peak
