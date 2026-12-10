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

## P1-T2 proposal: local faster-whisper adapter and benchmark

Scope:
1. `FasterWhisperProvider` behind the existing interface. Settings: model size, device (cpu/cuda/auto), compute type (int8, int8_float16, float16), beam size, VAD filter on/off.
2. Load the model per run and release it afterwards; record peak RAM, peak VRAM (if GPU), CPU/GPU utilisation and wall-clock time per run.
3. A `benchmark` CLI command that runs one or more provider configurations over a dataset manifest and writes a results table (WER, CER, real-time factor, peak memory) to `eval/results/`.
4. Configurations: tiny/base/small INT8 on CPU; large-v3-turbo on GPU only if the GPU path installs and fits; Groq whisper-large-v3-turbo and whisper-large-v3 (free tier, only with approval).

Prerequisites (owner approval needed): package installation on the PC; model downloads (each named before download); 3-5 authorised recordings with reference transcripts; approval of the Groq live test with Zero Data Retention enabled.

Acceptance criteria:
- The same recording gives the same transcript twice (cache), and the adapter works with no network connection.
- The benchmark table reports measured values only; any configuration that could not run is listed with the reason.
- Peak memory stays within the limits in TECH_STACK_DECISIONS.md section 3, or the configuration is marked unsuitable.
