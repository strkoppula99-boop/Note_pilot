# Changelog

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
