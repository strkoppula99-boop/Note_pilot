"""Isolated transcription worker: `python -m notepilot.stt.worker REQUEST.json RESULT.json`.

Runs in its own process so that native (CTranslate2) memory is returned to the OS
when the job ends, whatever the library does internally (Review 006, memory).

Inside the worker:
- Hugging Face offline mode is forced and all socket connections are blocked
  before faster-whisper is imported, so inference cannot reach the network and
  cannot fall back to any cloud service.
- The model is loaded from a local directory only.
- The segment generator is fully consumed inside the timed block.
- Memory is sampled in-process (RSS after load / transcription / release, and the
  OS peak: peak working set on Windows, ru_maxrss on Linux/macOS).

Exit codes: 0 ok, 7 insufficient memory, 1 other error. A result file is always
written (atomically) when possible, so the parent can report the failure.
"""

from __future__ import annotations

import gc
import json
import os
import socket
import sys
import time
import traceback
import warnings
from pathlib import Path
from typing import Any

MB = 1024 * 1024


def _block_network() -> None:
    def _refuse(*args: Any, **kwargs: Any) -> None:
        raise OSError("NotePilot local worker: network access is disabled")

    socket.create_connection = _refuse  # type: ignore[assignment]
    socket.socket.connect = _refuse  # type: ignore[method-assign]
    socket.socket.connect_ex = _refuse  # type: ignore[method-assign]


def _rss_mb() -> float | None:
    try:
        import psutil

        return round(psutil.Process().memory_info().rss / MB, 1)
    except (ImportError, OSError):  # pragma: no cover - psutil missing or process query failed
        return None


def _os_peak_mb() -> float | None:
    """Peak memory of this process as reported by the OS."""
    try:
        import psutil

        mi = psutil.Process().memory_info()
        if hasattr(mi, "peak_wset"):  # Windows
            return round(mi.peak_wset / MB, 1)
    except (ImportError, OSError):  # pragma: no cover - fall through to resource
        pass
    try:
        import resource  # not available on Windows

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(peak / (MB if sys.platform == "darwin" else 1024), 1)
    except (ImportError, OSError):  # pragma: no cover
        return None


def _is_memory_error(exc: BaseException) -> bool:
    if isinstance(exc, MemoryError):
        return True
    text = str(exc).lower()
    return isinstance(exc, RuntimeError) and any(
        k in text for k in ("out of memory", "bad_alloc", "failed to allocate", "cannot allocate", "memory allocation")
    )


def _segments_to_dicts(segments: Any) -> list[dict[str, Any]]:
    out = []
    for s in segments:  # consumes the generator
        out.append({
            "start": float(s.start),
            "end": float(s.end),
            "text": s.text,
            "avg_logprob": float(s.avg_logprob) if s.avg_logprob is not None else None,
            "no_speech_prob": float(s.no_speech_prob) if s.no_speech_prob is not None else None,
            "compression_ratio": float(s.compression_ratio) if s.compression_ratio is not None else None,
            "temperature": float(s.temperature) if s.temperature is not None else None,
            "words": [
                {"text": w.word, "start": float(w.start), "end": float(w.end),
                 "probability": float(w.probability) if w.probability is not None else None}
                for w in (s.words or [])
            ],
        })
    return out


CANONICAL_RATE = 16_000


def _load_audio(audio_path: str) -> Any:
    """Return canonical audio (16 kHz mono 16-bit PCM WAV) as float32 samples.

    faster-whisper 1.2.1 decodes file paths with ``av.open(..., metadata_errors=...)``;
    PyAV 19 removed that argument, so path decoding fails with the win-py312/313 locks.
    The pipeline always hands local providers the canonical WAV, which the standard
    library can read exactly. Any other input is passed through as a path unchanged.
    """
    import wave

    try:
        with wave.open(audio_path, "rb") as w:
            if (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getcomptype()) != (
                1, 2, CANONICAL_RATE, "NONE"):
                return audio_path
            frames = w.readframes(w.getnframes())
    except (OSError, wave.Error, EOFError):
        return audio_path
    import numpy as np

    return np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0


def run(request: dict[str, Any], model_factory: Any = None) -> dict[str, Any]:
    """Execute one job. `model_factory` is injectable for tests (no real model needed)."""
    cfg = request["config"]
    result: dict[str, Any] = {"status": "error", "passes": [], "warnings": [], "memory": {}}
    result["memory"]["rss_start_mb"] = _rss_mb()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            if model_factory is None:
                from faster_whisper import WhisperModel as model_factory

            t0 = time.perf_counter()
            model = model_factory(
                request["model_path"],
                device=cfg["device"],
                compute_type=cfg["compute_type"],
                cpu_threads=cfg["cpu_threads"],
                local_files_only=True,
            )
            result["load_seconds"] = round(time.perf_counter() - t0, 3)
            result["memory"]["rss_after_load_mb"] = _rss_mb()

            audio = _load_audio(request["audio_path"])
            for index in range(int(request.get("passes", 1))):
                t1 = time.perf_counter()
                segments, info = model.transcribe(
                    audio,
                    language=cfg["language"],
                    beam_size=cfg["beam_size"],
                    temperature=cfg["temperature"],
                    condition_on_previous_text=cfg["condition_on_previous_text"],
                    vad_filter=cfg["vad_filter"],
                    word_timestamps=cfg["word_timestamps"],
                    initial_prompt=cfg["initial_prompt"],
                )
                seg_dicts = _segments_to_dicts(segments)  # fully consumed before the timer stops
                elapsed = round(time.perf_counter() - t1, 3)
                result["passes"].append({
                    "run_kind": "cold" if index == 0 else "warm",
                    "transcribe_seconds": elapsed,
                    "rss_after_mb": _rss_mb(),
                })
                if index == 0:
                    result["segments"] = seg_dicts
                    result["info"] = {
                        "language": getattr(info, "language", None),
                        "language_probability": getattr(info, "language_probability", None),
                        "duration": getattr(info, "duration", None),
                        "duration_after_vad": getattr(info, "duration_after_vad", None),
                    }
                else:
                    result["warm_identical"] = seg_dicts == result["segments"]
            result["memory"]["rss_after_transcribe_mb"] = _rss_mb()
            del model
            gc.collect()
            result["memory"]["rss_after_release_mb"] = _rss_mb()
            result["status"] = "ok"
        except BaseException as exc:  # noqa: BLE001 - the worker must report every failure to the parent
            result["status"] = "insufficient_memory" if _is_memory_error(exc) else "error"
            result["error_type"] = type(exc).__name__
            result["message"] = str(exc)[:500]
            result["traceback_tail"] = traceback.format_exc()[-1500:]
    result["warnings"] = [f"{w.category.__name__}: {str(w.message)[:300]}" for w in caught][:50]
    result["memory"]["os_peak_mb"] = _os_peak_mb()
    return result


def _write_atomic(path: Path, payload: dict[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(path)


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    request_path, result_path = Path(argv[0]), Path(argv[1])
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    _block_network()
    request = json.loads(request_path.read_text(encoding="utf-8"))
    result = run(request)
    _write_atomic(result_path, result)
    return {"ok": 0, "insufficient_memory": 7}.get(result["status"], 1)


if __name__ == "__main__":
    sys.exit(main())
