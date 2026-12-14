# Changelog

## Unreleased - 2026-12-14 (meeting notes app; not yet reviewed)

Added
- Meeting notes app: `scripts/windows/07-notes-app.ps1` (`python -m notepilot.meeting.agent`). Detects calls (any app using the microphone), asks before recording, records "You" (microphone) and "Others" (speaker loopback), cleans the audio, transcribes offline with Whisper Base, writes notes (summary, key points, decisions, action items with owner and due date, open questions) with the local qwen3:1.7b model through Ollama. Every decision and action item links to its place in the recording.
- Web page: Meetings view (notes, audio with clickable timestamps, speaker-labelled transcript, copy and download) and "Notes from a recording" upload. The transcription view is kept as a second tab.
- `requirements/win-py312-notes.lock` (soundcard, pycaw and dependencies, hash-pinned).
- Tests: 167 (was 132).

Fixed (2026-12-14, found in first real use)
- The app crashed during a meeting after about 1.5 minutes of recording (Windows Application Error: python.exe, _ctypes.pyd, 0xc0000005). The crash came from call detection reading Windows audio sessions through COM (comtypes) inside the app process. Detection now runs in a separate helper process (`python -m notepilot.meeting.detect --watch`); if it crashes it is restarted and the last state is kept, so recording continues and no false "call ended" is raised. Tested by killing the helper during a call: recording state unchanged, helper restarted.
- Interrupted recordings are no longer lost: on start the app finds meetings left in "recording" state with saved audio and asks whether to write notes from them.

Verified on this PC (Windows 11, Python 3.12.10, 2026-12-14): real microphone and speaker capture (19.4 s and 19.5 s captured over 19.6 s), detection of a program opening the microphone (start and stop events), full pipeline on a synthetic two-voice 55 s meeting (processed in 51 s; all three action items and the open question correct after the rule check). [Not Tested]: a real Teams, Zoom or browser call; real human speech; meetings longer than one minute; echo removal with real speakers.

## Unreleased - 2026-12-14 (first run on Windows; not yet reviewed)

Fixed
- Local transcription failed on Python 3.12/3.13 with `TypeError: open() got an unexpected keyword argument 'metadata_errors'`: the win-py312/313 locks pin PyAV 19.0.2, which faster-whisper 1.2.1 cannot use to open files (the py311 lock pins 18.1.1). The worker now reads the canonical 16 kHz mono PCM WAV with the standard library and passes samples to faster-whisper; other inputs are passed through unchanged. Tests: `test_worker_passes_canonical_wav_as_float_samples_not_a_path`, `test_worker_passes_non_canonical_audio_through_as_path`.
- Manifests, reference texts and `--fake-text` files saved with a UTF-8 byte-order mark (Windows PowerShell 5.1, older Notepad) were rejected or scored with a stray character. Read with `utf-8-sig`. Tests: `test_manifest_and_reference_with_utf8_bom_are_accepted`, `test_wer_load_text_strips_utf8_bom`.
- `.gitignore` did not cover `output/` (exported transcripts, although the README said it did), `run-logs/`, `tools/` or `*.ogg`.

Added
- Local web page: `python -m notepilot.web` or `scripts/windows/06-web.ps1`. Binds to 127.0.0.1 only, offline providers only (no cloud), standard library only, no external assets, Host-header and custom-header checks, one job at a time, uploads deleted after each run. Tests: `tests/test_web.py` (19).
- Tests: 132 (was 109). Run on Windows 11, Python 3.12.10, FFmpeg 9.0.2: 132 passed.

Verified on Windows 11 (2026-12-14): setup script, test script, Base model download and hash verification, offline transcription of two synthetic text-to-speech clips (WER 9.5% and 14.3%), benchmark, web page. [Not Tested]: real human speech, `02-download-model.ps1` itself (the CLI was run directly), Ctrl+C handling.

## 0.2.0 - 2026-12-10 (P1-T2, in progress; not yet run on the laptop)

Added
- `local-whisper` provider: faster-whisper 1.2.1, CPU INT8, baseline `lw-baseline-1`, isolated worker process per job, network blocked in the worker, memory pre-check (exit code 7), missing-model error with download command (exit code 8).
- `notepilot models list | download | verify`: explicit, approval-gated downloads into `./models` with repository, revision, file sizes and SHA-256 recorded in model-info.json.
- `notepilot benchmark` and `notepilot integrity` (ISS-010), `notepilot sysinfo`.
- Windows PowerShell scripts (`scripts/windows/`) and hash-pinned lock files (`requirements/`).
- Transcript schema 1.1.0 (optional `provider_run.engine_config`).
- Tests: 109 (was 77).

## Unreleased - 2026-12-10 (Orchestrator Review 006)

Documentation
- Recorded Review 006 rulings D-24 to D-32 (DECISION_LOG.md section 4).
- Added section 1a to P1-T2_PROPOSAL.md with the review's additional requirements; status set to approved in principle.
- No code changes.

## Unreleased - 2026-12-10 (Orchestrator Review 005 corrections)

Documentation
- Groq upload limit now cites the primary source (console.groq.com/docs/speech-to-text): 25 MB free tier, 100 MB developer tier. ISS-004 closed.
- Removed the fixed recording-duration estimate for the upload limit (ISS-002); the limit depends on encoding and bitrate.
- Separated software pipeline correctness from transcription accuracy (EVALUATION_FRAMEWORK.md section 2, ISS-011).
- Recorded Review 005 rulings (DECISION_LOG.md section 3) and restrictions SEC-13 to SEC-16.
- Added ISS-010 (timestamp offset and quality of FLAC/Opus upload copies, to be tested).
- Added docs/P1-T2_PROPOSAL.md.

Code
- `limits.py`: comment only (source URL for the 25 MB limit). No behaviour change.

## 0.1.0 - 2026-12-10 (P1-T1, not released)

Added
- Package `notepilot` with CLI commands `validate`, `transcribe`, `wer`, `ledger`, `providers`.
- Media validation with ffprobe: size, extension, decodability, audio stream, duration limits.
- FFmpeg preprocessing to 16 kHz mono 16-bit PCM WAV with bit-exact output; FLAC/Opus upload copies.
- Versioned Pydantic schemas (1.0.0): MediaInfo, Word, Segment, Transcript, ProviderRun, LedgerEntry, WerResult.
- Speech-to-text provider interface, deterministic fake provider, Groq Whisper adapter (free tier, consent-gated).
- SQLite cost and usage ledger with free-tier quota guard.
- WER/CER evaluation (jiwer) with documented normalisation "norm-1".
- Content-hash cache so repeated runs make no second provider call.
- 77 automated tests; network access is blocked during tests.

Documentation
- Project documents under `docs/`, including the zero-cost strategy decisions D-14 to D-23.
