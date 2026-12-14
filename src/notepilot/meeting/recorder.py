"""Dual-track meeting recorder (Windows WASAPI through the `soundcard` package).

Track "mic": the default microphone (you).
Track "system": a loopback of the default speaker (everyone else in the call).

Each track is written as raw 16-bit PCM while recording, so a crash or power loss
keeps everything captured up to the last 0.1 s block (a WAV header would only be
finalised on a clean stop). `finalise_tracks` converts the raw files to WAV.
"""

from __future__ import annotations

import json
import threading
import time
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SAMPLE_RATE = 48_000
BLOCK = 4_800  # 0.1 s
TRACKS = ("mic", "system")


@dataclass
class TrackState:
    name: str
    device: str = ""
    frames: int = 0
    level: float = 0.0  # RMS of the last block, 0..1, for the UI meter
    peak: float = 0.0
    error: str | None = None


@dataclass
class RecordingInfo:
    folder: Path
    started_at: float
    stopped_at: float | None = None
    tracks: dict[str, TrackState] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {
            "started_at": self.started_at, "stopped_at": self.stopped_at,
            "sample_rate": SAMPLE_RATE,
            "tracks": {k: {"device": t.device, "frames": t.frames, "seconds": round(t.frames / SAMPLE_RATE, 3),
                           "peak": round(t.peak, 4), "error": t.error} for k, t in self.tracks.items()},
        }


def _com_init() -> None:
    """WASAPI needs COM initialised in every thread that touches it."""
    try:
        import ctypes

        ctypes.windll.ole32.CoInitializeEx(None, 0)  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        pass


class DualRecorder:
    def __init__(self, folder: Path, sound_module: Any = None):
        self.folder = Path(folder)
        self._sc = sound_module
        self._halt = threading.Event()
        self._threads: list[threading.Thread] = []
        self.info = RecordingInfo(folder=self.folder, started_at=0.0,
                                  tracks={name: TrackState(name) for name in TRACKS})

    def _soundcard(self) -> Any:
        if self._sc is None:
            import soundcard

            self._sc = soundcard
        return self._sc

    def _device(self, name: str) -> Any:
        sc = self._soundcard()
        if name == "mic":
            return sc.default_microphone()
        speaker = sc.default_speaker()
        return sc.get_microphone(speaker.name, include_loopback=True)

    def start(self) -> None:
        # soundcard sets up COM when first imported; that must happen on this (main) thread,
        # otherwise every device fails to open in the worker threads ("Error 0x100000001").
        self._soundcard()
        self.folder.mkdir(parents=True, exist_ok=True)
        self.info.started_at = time.time()
        for name in TRACKS:
            t = threading.Thread(target=self._record, args=(name,), daemon=True, name=f"notepilot-rec-{name}")
            self._threads.append(t)
            t.start()

    def _record(self, name: str) -> None:
        import numpy as np

        _com_init()
        state = self.info.tracks[name]
        channels = 1 if name == "mic" else 2
        try:
            device = self._device(name)
            state.device = str(getattr(device, "name", device))
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # soundcard warns on WASAPI data discontinuities
                with device.recorder(samplerate=SAMPLE_RATE, channels=channels, blocksize=BLOCK) as rec, \
                        (self.folder / f"{name}.pcm").open("wb") as out:
                    while not self._halt.is_set():
                        data = rec.record(numframes=BLOCK)
                        if data.ndim == 2 and data.shape[1] > 1:
                            data = data.mean(axis=1)
                        data = np.clip(data.reshape(-1), -1.0, 1.0)
                        out.write((data * 32767.0).astype("<i2").tobytes())
                        out.flush()
                        state.frames += len(data)
                        if len(data):
                            state.level = float(np.sqrt(np.mean(data * data)))
                            state.peak = max(state.peak, float(np.max(np.abs(data))))
        except Exception as exc:  # noqa: BLE001 - report per track; the other track keeps recording
            state.error = f"{type(exc).__name__}: {exc}"

    def elapsed(self) -> float:
        return (self.info.stopped_at or time.time()) - self.info.started_at if self.info.started_at else 0.0

    def stop(self) -> RecordingInfo:
        self._halt.set()
        for t in self._threads:
            t.join(timeout=5)
        self.info.stopped_at = time.time()
        (self.folder / "recording.json").write_text(json.dumps(self.info.to_json(), indent=2), encoding="utf-8")
        return self.info


def pcm_to_wav(pcm: Path, wav: Path, sample_rate: int = SAMPLE_RATE) -> Path:
    """Wrap raw mono 16-bit PCM in a WAV header (also used for crash recovery)."""
    import wave

    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        with pcm.open("rb") as src:
            while chunk := src.read(1 << 20):
                w.writeframes(chunk)
    return wav


def finalise_tracks(folder: Path) -> dict[str, Path]:
    """Convert every <track>.pcm in folder to <track>.wav and remove the .pcm. Returns non-empty tracks."""
    out = {}
    for name in TRACKS:
        pcm = folder / f"{name}.pcm"
        if pcm.is_file():
            wav = pcm_to_wav(pcm, folder / f"{name}.wav")
            pcm.unlink()
        else:
            wav = folder / f"{name}.wav"
        if wav.is_file() and wav.stat().st_size > 44 + SAMPLE_RATE:  # more than ~0.5 s of audio
            out[name] = wav
    return out
