"""ISS-010: does preprocessing preserve the original timeline?

Method
1. Generate marker sources with FFmpeg: silence with 60 ms, 1 kHz tone bursts at
   exactly known times, in several source formats (WAV 44.1 kHz stereo, MP3, AAC/M4A,
   Opus/WebM). MP3 and AAC encoders add priming delay that decoders must remove.
2. Run each source through the real pipeline: canonical 16 kHz mono WAV, then the
   FLAC and Ogg/Opus upload copies made from it.
3. Decode every file back to 16 kHz PCM, detect burst onsets, and compare them with
   the known times. Also compare durations.

Detection resolution is 1 sample at 16 kHz (0.0625 ms) after an amplitude threshold,
so reported offsets also include the filter rise time of each codec (a few ms).

Optionally, a real recording can be compared: canonical WAV vs FLAC vs Opus decodes
(duration difference, and lag found by cross-correlation of 1 ms energy envelopes).
"""

from __future__ import annotations

import json
import tempfile
import wave
from array import array
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from notepilot.audio.ffmpeg import run_ffmpeg
from notepilot.audio.preprocess import encode_flac, encode_opus, to_canonical_wav
from notepilot.config import Settings

MARK_TIMES = [2.0, 7.5, 13.25, 30.0, 45.125, 59.9]
SOURCE_DURATION = 61.0
BURST_SECONDS = 0.06
SOURCE_FORMATS = {
    "wav_44k_stereo": ("wav", ["-ac", "2", "-c:a", "pcm_s16le"]),
    "mp3_128k": ("mp3", ["-ac", "2", "-c:a", "libmp3lame", "-b:a", "128k"]),
    "m4a_aac_96k": ("m4a", ["-ac", "2", "-c:a", "aac", "-b:a", "96k"]),
    "webm_opus_48k": ("webm", ["-ac", "1", "-c:a", "libopus", "-b:a", "48k"]),
}
THRESHOLD = 0.1  # fraction of full scale; bursts are generated at 0.5


def _burst_expression() -> str:
    gates = "+".join(f"between(t,{t},{t + BURST_SECONDS})" for t in MARK_TIMES)
    return f"0.5*sin(2*PI*1000*t)*({gates})"


def make_marker_source(dest: Path, fmt: str, settings: Settings) -> Path:
    ext, codec_args = SOURCE_FORMATS[fmt]
    out = dest / f"markers_{fmt}.{ext}"
    run_ffmpeg(settings.ffmpeg,
               ["-f", "lavfi", "-i", f"aevalsrc='{_burst_expression()}':s=44100:d={SOURCE_DURATION}",
                *codec_args, str(out)], settings.ffmpeg_timeout_seconds)
    return out


def decode_to_pcm16k(src: Path, dest: Path, settings: Settings) -> Path:
    run_ffmpeg(settings.ffmpeg, ["-i", str(src), "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dest)],
               settings.ffmpeg_timeout_seconds)
    return dest


def read_pcm(path: Path) -> tuple[array, int]:
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise ValueError("expected 16-bit mono PCM")
        rate = w.getframerate()
        data = array("h")
        data.frombytes(w.readframes(w.getnframes()))
    return data, rate


def detect_onsets(samples: array, rate: int, min_gap: float = 1.0) -> list[float]:
    limit = int(32767 * THRESHOLD)
    onsets: list[float] = []
    last = -10**9
    gap = int(min_gap * rate)
    for i, v in enumerate(samples):
        if (v > limit or v < -limit) and i - last > gap:
            onsets.append(i / rate)
            last = i
        elif v > limit or v < -limit:
            last = i
    return onsets


def _compare(onsets: list[float]) -> dict[str, Any]:
    offsets = []
    for t in MARK_TIMES:
        nearest = min(onsets, key=lambda o: abs(o - t)) if onsets else None
        offsets.append(round((nearest - t) * 1000, 2) if nearest is not None and abs(nearest - t) < 0.5 else None)
    found = [o for o in offsets if o is not None]
    return {
        "onset_offsets_ms": offsets,
        "markers_found": len(found),
        "markers_expected": len(MARK_TIMES),
        "max_abs_offset_ms": max((abs(o) for o in found), default=None),
        "extra_onsets": max(0, len(onsets) - len(found)),
    }


def run_marker_check(settings: Settings, work: Path) -> list[dict[str, Any]]:
    rows = []
    for fmt in SOURCE_FORMATS:
        src = make_marker_source(work, fmt, settings)
        canonical = to_canonical_wav(src, work / f"{fmt}_canonical.wav", settings)
        variants = {"canonical_wav": canonical, "flac": encode_flac(canonical, settings),
                    "opus_32k": encode_opus(canonical, settings)}
        for name, path in variants.items():
            pcm = decode_to_pcm16k(path, work / f"{fmt}_{name}_decoded.wav", settings)
            samples, rate = read_pcm(pcm)
            rows.append({"source_format": fmt, "variant": name,
                         "duration_seconds": round(len(samples) / rate, 4),
                         "duration_error_ms": round((len(samples) / rate - SOURCE_DURATION) * 1000, 2),
                         **_compare(detect_onsets(samples, rate))})
    return rows


def _envelope(samples: array, rate: int, step_ms: int = 1) -> list[float]:
    step = max(1, rate * step_ms // 1000)
    return [sum(abs(x) for x in samples[i : i + step]) / step for i in range(0, len(samples) - step + 1, step)]


def _lag_ms(a: list[float], b: list[float], max_lag: int = 200) -> int:
    n = min(len(a), len(b), 60_000)  # first 60 s at 1 ms resolution
    a, b = a[:n], b[:n]
    # Mean (not sum) of products, so lags with shorter overlap are not penalised.
    # Only meaningful for audio with structure (speech, markers); a steady tone has no peak.
    best_lag, best = 0, float("-inf")
    for lag in range(-max_lag, max_lag + 1):
        idx = range(max(0, -lag), min(n, n - lag), 4)
        s = sum(a[i] * b[i + lag] for i in idx) / max(1, len(idx))
        if s > best:
            best, best_lag = s, lag
    return best_lag


def run_real_check(source: Path, settings: Settings, work: Path) -> list[dict[str, Any]]:
    canonical = to_canonical_wav(source, work / "real_canonical.wav", settings)
    ref, rate = read_pcm(canonical)
    ref_env = _envelope(ref, rate)
    rows = []
    for name, path in {"flac": encode_flac(canonical, settings), "opus_32k": encode_opus(canonical, settings)}.items():
        samples, r2 = read_pcm(decode_to_pcm16k(path, work / f"real_{name}_decoded.wav", settings))
        rows.append({"variant": name,
                     "duration_difference_ms": round((len(samples) - len(ref)) / rate * 1000, 2),
                     "envelope_lag_ms": _lag_ms(ref_env, _envelope(samples, r2)),
                     "identical_samples": samples == ref})
    return rows


def run_integrity(settings: Settings, out_dir: Path, real_input: Path | None = None) -> tuple[Path, Path]:
    with tempfile.TemporaryDirectory(prefix="notepilot-integrity-") as tmp:
        work = Path(tmp)
        report: dict[str, Any] = {
            "report_schema": "integrity-1",
            "generated_at": datetime.now(UTC).isoformat(),
            "issue": "ISS-010",
            "mark_times_seconds": MARK_TIMES,
            "source_duration_seconds": SOURCE_DURATION,
            "marker_results": run_marker_check(settings, work),
            "real_recording_results": run_real_check(real_input, settings, work) if real_input else None,
        }
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    jp, mp = out_dir / f"{stamp}-integrity.json", out_dir / f"{stamp}-integrity.md"
    jp.write_text(json.dumps(report, indent=2), encoding="utf-8")
    lines = ["# ISS-010 audio timeline check", "",
             f"Markers at {MARK_TIMES} s in a {SOURCE_DURATION} s source. Offsets in ms (decoded onset minus true time).",
             "", "| Source | Variant | Duration error ms | Markers found | Max abs offset ms | Offsets ms |",
             "|---|---|---|---|---|---|"]
    for r in report["marker_results"]:
        lines.append(f"| {r['source_format']} | {r['variant']} | {r['duration_error_ms']} | "
                     f"{r['markers_found']}/{r['markers_expected']} | {r['max_abs_offset_ms']} | {r['onset_offsets_ms']} |")
    if report["real_recording_results"]:
        lines += ["", "Real recording vs canonical WAV:", "", "| Variant | Duration diff ms | Envelope lag ms | Identical samples |",
                  "|---|---|---|---|"]
        for r in report["real_recording_results"]:
            lines.append(f"| {r['variant']} | {r['duration_difference_ms']} | {r['envelope_lag_ms']} | {r['identical_samples']} |")
    mp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return jp, mp
