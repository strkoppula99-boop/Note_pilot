# NotePilot AI - Development Roadmap (zero-cost personal application)

| Field | Value |
|---|---|
| Document ID | NP-DOC-ROADMAP |
| Version | 0.2 (Draft) |
| Date | 2026-12-10 |

Each task ends at a review gate: orchestrator review, then product owner approval. Order and content below are proposed except where marked approved.

| Task | Content | Status |
|---|---|---|
| P1-T1 | Transcription foundation (D-16) | Implemented in cloud workspace; Windows check pending |
| P1-T1a | Windows verification on the owner's PC: install, run the 77 tests, record results. Add `delete`/`purge` commands (ISS-006). | Proposed |
| P1-T2 | Local faster-whisper adapter; benchmark against Groq free tier | Proposed (next task) |
| P1-T3 | Long-audio chunking with overlap and timestamp merge (ISS-002); VAD (Silero) | Proposed |
| P1-T4 | Diarization feasibility on the owner's hardware (pyannote community-1; mic/system channel split) | Proposed |
| P1-T5 | Local LLM extraction with evidence IDs and verification (Ollama + Qwen3) | Proposed |
| P2 | Local meeting history in SQLite; search (FTS5); Q&A with citations; stand-up script | Proposed |
| P3 | Windows desktop capture for Teams (mic + WASAPI loopback), meeting detection, visible indicator, consent prompt | Proposed |

## P1-T2

The detailed proposal is in docs/P1-T2_PROPOSAL.md (CPU-only INT8; tiny, base and small models; no CUDA/cuDNN; GPU and Groq benchmarking excluded unless separately approved).

An earlier version of this section (same date) proposed GPU and Groq configurations within P1-T2. Orchestrator Review 005 narrowed the task to CPU inference first.
