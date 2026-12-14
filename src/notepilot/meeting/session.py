"""One meeting from recording to notes.

Folder layout (output/meetings/<id>/, gitignored, contains meeting content):
  meta.json          id, app, times, status, errors
  recording.json     devices, frame counts per track
  mic.wav, system.wav            raw tracks (you / everyone else)
  mic.clean.wav, system.clean.wav  cleaned copies used for recognition
  meeting.flac       cleaned mix for listening
  transcript.json    speaker-labelled lines
  notes.json, notes.md
"""

from __future__ import annotations

import difflib
import json
import os
import re
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from notepilot.config import Settings
from notepilot.ledger import Ledger
from notepilot.meeting.audioclean import SILENCE_PEAK, clean_track, mix_tracks, peak_level
from notepilot.meeting.notes import Line, MeetingNotes, generate_notes, ollama_available, render_notes_markdown
from notepilot.meeting.recorder import finalise_tracks
from notepilot.pipeline import transcribe_file
from notepilot.schemas import TranscriptionOptions

SPEAKER = {"mic": "You", "system": "Others", "upload": "Speaker"}
Progress = Callable[[str], None]
_SILENCE_PHRASES = {"thank you.", "thanks for watching!", "you", "thank you", "bye.", "."}


def meetings_dir() -> Path:
    return Path(os.environ.get("NOTEPILOT_MEETINGS_DIR", "output/meetings"))


def new_meeting_folder(app: str, root: Path | None = None) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "-", app.lower()).strip("-")[:30] or "meeting"
    folder = (root or meetings_dir()) / f"{datetime.now():%Y%m%d-%H%M%S}-{slug}"
    folder.mkdir(parents=True, exist_ok=False)
    return folder


def write_meta(folder: Path, **fields: Any) -> dict[str, Any]:
    path = folder / "meta.json"
    meta = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"id": folder.name}
    meta.update(fields)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    tmp.replace(path)
    return meta


def keep_segment(text: str, no_speech_prob: float | None, avg_logprob: float | None) -> bool:
    """Drop Whisper's typical output on silence (the standard no-speech rule plus stock phrases)."""
    if not text.strip():
        return False
    nsp, alp = no_speech_prob or 0.0, avg_logprob if avg_logprob is not None else 0.0
    if nsp > 0.6 and alp < -1.0:
        return False
    return not (nsp > 0.5 and text.strip().lower() in _SILENCE_PHRASES)


def remove_echo(lines: list[Line], window: float = 2.0, ratio: float = 0.72) -> tuple[list[Line], int]:
    """With speakers instead of a headset, the mic also hears the others. Drop 'You' lines that
    repeat an overlapping 'Others' line."""
    others = [ln for ln in lines if ln.speaker == "Others"]
    kept, dropped = [], 0
    for ln in lines:
        if ln.speaker == "You":
            for o in others:
                if o.start - window <= ln.start <= o.end + window and difflib.SequenceMatcher(
                        None, ln.text.lower(), o.text.lower()).ratio() >= ratio:
                    dropped += 1
                    break
            else:
                kept.append(ln)
        else:
            kept.append(ln)
    return kept, dropped


def transcribe_tracks(tracks: dict[str, Path], settings: Settings, provider: Any, progress: Progress,
                      language: str | None = "en") -> tuple[list[Line], list[str]]:
    raw: list[tuple[float, float, str, str]] = []
    warnings: list[str] = []
    for n, (kind, wav) in enumerate(tracks.items(), start=1):
        progress(f"Transcribing {SPEAKER.get(kind, kind)} ({n} of {len(tracks)})")
        if kind in ("mic", "system") and peak_level(wav) < SILENCE_PEAK:
            warnings.append(f"{SPEAKER[kind]} track was silent; skipped.")
            continue
        result = transcribe_file(wav, provider, settings, Ledger(settings.ledger_path),
                                 TranscriptionOptions(model="base", language=language))
        for s in result.transcript.segments:
            if keep_segment(s.text, s.no_speech_prob, s.avg_logprob):
                raw.append((s.start, s.end, SPEAKER.get(kind, kind), s.text.strip()))
    raw.sort(key=lambda r: (r[0], r[1]))
    lines = [Line(id=f"S{i:04d}", start=r[0], end=r[1], speaker=r[2], text=r[3]) for i, r in enumerate(raw, 1)]
    lines, echo = remove_echo(lines)
    if echo:
        warnings.append(f"Removed {echo} line(s) the microphone picked up from the speakers (use a headset to avoid this).")
        lines = [Line(id=f"S{i:04d}", start=ln.start, end=ln.end, speaker=ln.speaker, text=ln.text)
                 for i, ln in enumerate(lines, 1)]
    return lines, warnings


def process_meeting(folder: Path, settings: Settings, provider: Any | None = None,
                    progress: Progress = lambda _m: None, chat: Any = None, language: str | None = "en",
                    upload: Path | None = None) -> dict[str, Any]:
    """Recorded (or uploaded) audio -> cleaned audio -> transcript -> notes. Never raises for a
    notes failure: the transcript is still saved and the error is recorded."""
    t0 = time.perf_counter()
    write_meta(folder, status="processing")
    try:
        if provider is None:
            from notepilot.stt.registry import build_provider

            provider = build_provider("local-whisper", settings=settings)
        progress("Cleaning up audio")
        if upload is not None:
            cleaned = {"upload": clean_track(upload, "system", settings)}
        else:
            raw_tracks = finalise_tracks(folder)
            if not raw_tracks:
                raise RuntimeError("No audio was captured on either track.")
            cleaned = {k: clean_track(v, k, settings) for k, v in raw_tracks.items()}
        mix_tracks(list(cleaned.values()), folder / "meeting.flac", settings)

        lines, warnings = transcribe_tracks(cleaned, settings, provider, progress, language)
        (folder / "transcript.json").write_text(json.dumps([ln.__dict__ for ln in lines], indent=2), encoding="utf-8")

        ok, why = (True, "ok") if chat is not None else ollama_available()
        if ok:
            try:
                notes = generate_notes(lines, chat=chat, progress=progress)
            except Exception as exc:  # noqa: BLE001 - keep the transcript even if the LLM fails
                notes = MeetingNotes(generated_by="none", error=f"{type(exc).__name__}: {exc}")
        else:
            notes = MeetingNotes(generated_by="none", error=why)
        meta = write_meta(folder, status="ready", processed_seconds=round(time.perf_counter() - t0, 1),
                          lines=len(lines), warnings=warnings, notes_error=notes.error, title=notes.title)
        (folder / "notes.json").write_text(notes.model_dump_json(indent=2), encoding="utf-8")
        (folder / "notes.md").write_text(render_notes_markdown(notes, lines, meta), encoding="utf-8")
        progress("Notes ready")
        return meta
    except Exception as exc:  # noqa: BLE001 - record any failure in meta.json for the UI
        meta = write_meta(folder, status="failed", error=f"{type(exc).__name__}: {exc}")
        progress(f"Failed: {exc}")
        return meta


def regenerate_notes(folder: Path, chat: Any = None, progress: Progress = lambda _m: None) -> dict[str, Any]:
    """Write the notes again from the saved transcript (after a model or prompt change)."""
    lines = [Line(**d) for d in json.loads((folder / "transcript.json").read_text(encoding="utf-8"))]
    ok, why = (True, "ok") if chat is not None else ollama_available()
    try:
        notes = generate_notes(lines, chat=chat, progress=progress) if ok else MeetingNotes(generated_by="none", error=why)
    except Exception as exc:  # noqa: BLE001 - keep the previous notes file untouched on failure
        return write_meta(folder, notes_error=f"{type(exc).__name__}: {exc}")
    meta = write_meta(folder, notes_error=notes.error, title=notes.title)
    (folder / "notes.json").write_text(notes.model_dump_json(indent=2), encoding="utf-8")
    (folder / "notes.md").write_text(render_notes_markdown(notes, lines, meta), encoding="utf-8")
    return meta


def recorded_seconds(folder: Path) -> float:
    """Audio saved so far, from the longest raw or finished track."""
    from notepilot.meeting.recorder import SAMPLE_RATE, TRACKS

    best = 0
    for name in TRACKS:
        for path, header in ((folder / f"{name}.pcm", 0), (folder / f"{name}.wav", 44)):
            if path.is_file():
                best = max(best, path.stat().st_size - header)
    return best / (2 * SAMPLE_RATE)


def interrupted_meetings(root: Path | None = None) -> list[Path]:
    """Meetings still marked "recording" or "processing" that have saved audio: the app ended
    before they were finished (crash, power loss). Call only when this app is not recording."""
    out = []
    root = root or meetings_dir()
    if not root.is_dir():
        return out
    for folder in sorted(root.iterdir()):
        meta_file = folder / "meta.json"
        if not meta_file.is_file():
            continue
        try:
            status = json.loads(meta_file.read_text(encoding="utf-8")).get("status")
        except ValueError:
            continue
        if status in ("recording", "processing") and recorded_seconds(folder) > 0.5:
            out.append(folder)
    return out


def list_meetings(root: Path | None = None) -> list[dict[str, Any]]:
    root = root or meetings_dir()
    out = []
    if root.is_dir():
        for meta_path in sorted(root.glob("*/meta.json"), reverse=True):
            try:
                out.append(json.loads(meta_path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
    return out
