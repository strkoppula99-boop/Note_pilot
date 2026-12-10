# NotePilot AI - Decision Log

| Field | Value |
|---|---|
| Document ID | NP-DOC-DL |
| Version | 0.2 (Draft) |
| Last updated | 2026-12-10 |
| Status | Under review by orchestrator |

Entries are never deleted. When a decision changes, the old entry stays and its status shows what replaced it.

Status values: Proposed, Approved, Superseded, Deferred, Open.

## 1. Phase 0 decisions (proposed 2026-12-10, SaaS strategy)

These were raised in the Phase 0 assessment ("NotePilot AI - Phase 0 architecture and feasibility assessment", Claude Docs). None were approved as SaaS decisions. The zero-cost strategy (D-14) changed most of them the same day.

| ID | Decision as proposed in Phase 0 | Status after 2026-12-10 | Replaced by / note |
|---|---|---|---|
| D-01 | MVP capture: file upload first; own desktop recorder in Phase 4; no bots | Partly retained | File upload remains the first input. Microsoft Teams support through local desktop capture is now a primary objective (ZR-06). Design is pending. |
| D-02 | Hosted STT and LLM behind interfaces; no GPUs | Superseded | D-15 (local-first, optional free cloud) |
| D-03 | Send customer audio to non-Indian providers only with disclosure | Superseded | D-15. No customers. Cloud use is per-run, opt-in, by the owner only. |
| D-04 | STT bake-off: AssemblyAI, Deepgram, ElevenLabs, Groq; Sarvam | Superseded | D-21. Paid providers excluded. Local faster-whisper against free-tier Groq. |
| D-05 | Claude Haiku 5.5 for bulk LLM passes | Superseded | D-22. Local LLM via Ollama; free cloud LLM only if verified. |
| D-06 | Languages: English and Indian-accented English first | Retained | Unchanged. Hindi/Hinglish decided after measured results. |
| D-07 | Commercialisation before desktop app | Superseded | D-14. Commercialisation deferred indefinitely. |
| D-08 | Hour-capped pricing plans | Deferred | D-14 |
| D-09 | Managed authentication service | Deferred | D-14. Single local user; no authentication service. |
| D-10 | Phase 1 API spend cap of US$20 | Superseded | D-14. Recurring budget is Rs 0. |
| D-11 | Owner collects 10-15 h of consented, non-employer recordings | Retained | Still required for any accuracy claim. |
| D-12 | Tauri for the desktop app | Open | To be decided at the desktop task kickoff. |
| D-13 | Lawyer review before public launch | Deferred | No public launch. Personal-use obligations remain (see SECURITY_REQUIREMENTS.md). |

## 2. Decisions recorded on 2026-12-10 (zero-cost strategy)

| ID | Decision | Status | Source / rationale |
|---|---|---|---|
| D-14 | NotePilot is a free application for the owner's personal daily use. Recurring API and cloud budget is Rs 0. Commercialisation is deferred indefinitely. | Approved | Product owner brief "Zero-Cost Personal Application Strategy", 2026-12-10 |
| D-15 | Local processing is the default. Cloud processing happens only when the user authorises it for that run (`--allow-cloud`). No silent transmission. | Approved | Same brief, privacy requirements |
| D-16 | P1-T1 scope approved as listed in the brief: audio validation, FFmpeg preprocessing, versioned schemas, provider interface, deterministic fake provider, Groq adapter with mocked tests, cost ledger, WER evaluation, CLI, automated tests. No diarization, LLM or recording in P1-T1. | Approved | Product owner answer in session, 2026-12-10 |
| D-17 | P1-T1 is built and tested in the Claude cloud workspace (Linux, Python 3.13, also tested on 3.11). Nothing is installed on the owner's PC. Windows verification is a separate step. | Approved | Product owner answer in session, 2026-12-10 |
| D-18 | Metadata and the ledger use SQLite; files use the local filesystem. PostgreSQL, object storage and cloud hosting are not used. | Approved | Brief, "Deferred functionality" |
| D-19 | WER/CER use jiwer (Apache-2.0, RapidFuzz backend) with project normalisation "norm-1". A pure-Python alignment was rejected because O(n x m) alignment is too slow for hour-long transcripts. | Approved (implementation decision, for review) | Engineering decision in P1-T1 |
| D-20 | Uploads to size-limited cloud providers try WAV, then FLAC (lossless), then Ogg/Opus 32 kbit/s. If still too large, the run fails with a clear message. Chunking is a later task. | Proposed (for review) | Engineering decision in P1-T1 |
| D-21 | Speech-to-text candidates: local faster-whisper (tiny/base/small INT8 on CPU; larger models on GPU only if benchmarked) and Groq free-tier Whisper Large v3 / v3 Turbo. Only these two Groq models are on the approved list in code. | Proposed | Brief, Mode A and Mode B |
| D-22 | LLM candidates: Ollama with Qwen3 1.7B or 4B (Q4_K_M) locally. A free Groq LLM may be evaluated only after its free-tier terms are verified. | Proposed | Brief, Mode A and Mode B |
| D-23 | The application never selects a paid plan or paid model. The ledger records list-price equivalents for audit only. `actual_cost_usd` is always 0. | Approved | Brief, "Never automatically upgrade" |

## 3. Orchestrator Review 005 rulings (2026-12-10)

P1-T1 is provisionally accepted. Final approval is pending independent review of the source-code bundle. The statuses in section 2 are unchanged, and the rulings below apply on top of them.

| ID | Ruling | Condition / follow-up |
|---|---|---|
| D-14 to D-18 | Accepted in principle | None stated |
| D-19 | Conditionally accepted | Review of normalisation (norm-1), jiwer alignment and edge cases |
| D-20 | Conditionally accepted | Review of audio quality and timestamp preservation for FLAC/Opus upload copies (ISS-010) |
| D-21 | Accepted for benchmarking only | Not a final model selection |
| D-22 | Remains proposed; deferred | None |
| D-23 | Approved | None |

Restrictions added by Review 005 are recorded in SECURITY_REQUIREMENTS.md as SEC-13 to SEC-16.
