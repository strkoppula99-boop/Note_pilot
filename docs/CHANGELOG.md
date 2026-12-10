# Changelog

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
