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

## 4. Orchestrator Review 006 rulings (2026-12-10)

The P1-T2 proposal (docs/P1-T2_PROPOSAL.md) is approved in principle. Implementation stays conditional on the independent P1-T1 source-code review and on product owner authorisation of the development environment.

| ID | Decision | Status |
|---|---|---|
| D-24 | faster-whisper is the initial local transcription engine. | Approved in principle |
| D-25 | CPU-only INT8 inference. | Approved in principle |
| D-26 | Model order: Base first; Small benchmarked afterwards; Tiny only if hardware constraints justify it. Each download needs separate owner approval. | Approved in principle |
| D-27 | CUDA, cuDNN, PyTorch and Ollama are not installed in P1-T2 unless a separately approved requirement arises. | Approved |
| D-28 | Inference runs fully offline after model installation. Local inference cannot fall back to cloud processing. | Approved |
| D-29 | No live Groq requests in P1-T2. This replaces the optional Groq benchmark mentioned in Review 005 for this task. | Approved |
| D-30 | A reproducible baseline configuration is fixed first. Vocabulary prompting, aggressive noise reduction and other accuracy optimisations are not introduced until the baseline is measured. | Approved |
| D-31 | Lossy compression is not used for local inference without a demonstrated benefit. (P1-T1 already passes the canonical WAV to providers that have no upload limit.) | Approved |
| D-32 | A project-specific virtual environment is used; system-wide Python packages are not modified. | Approved |

## 5. Product owner clearances and P1-T2 implementation decisions (2026-12-10)

Clearances given by the product owner in session on 2026-12-10:
- The independent P1-T1 source-code review is complete with no blocking findings (as reported by the product owner; the review record itself is not held in this repository).
- The laptop is a personal device. One dedicated NotePilot project folder is authorised.
- Windows installation, tests and benchmarks are run by the owner using PowerShell scripts prepared in `scripts/windows/`.
- Download of Whisper Base (Systran/faster-whisper-base, 148 MB) is approved. Small and Tiny are not approved yet.
- FFmpeg is provided as a portable copy inside the project folder (`tools/ffmpeg`), not installed system-wide.

| ID | Decision | Status |
|---|---|---|
| D-33 | Baseline configuration `lw-baseline-1`: faster-whisper 1.2.1 defaults except device=cpu, compute_type=int8, temperature=0.0 only (the library default is a fallback list whose higher values sample randomly, so runs would not be repeatable), word_timestamps=True. No prompt, no VAD, no noise reduction. | Proposed for review |
| D-34 | Every local transcription runs in a separate worker process. Native memory is returned to the OS when the job ends; the worker blocks network access and forces Hugging Face offline mode. | Implemented; for review |
| D-35 | Transcript schema 1.1.0 adds optional `provider_run.engine_config`. 1.0.0 files still load. | Implemented; for review |
| D-36 | Windows dependencies are installed from hash-pinned lock files (`requirements/win-py311.lock`, `win-py312.lock`, `win-py313.lock`), wheels only. | Implemented; for review |
| D-37 | Model download approval is enforced in code (`localmodels.CATALOG[...].approved`). Only Base is enabled. | Implemented |

## 2026-12-14 - Meeting notes app (product owner direction; not yet reviewed by the orchestrator)

The product owner asked for a notes taker rather than a transcription tool: detect when a call starts, take notes, with clear audio. Answers given on 2026-12-14: ask before recording; local AI through Ollama; watch any app that uses the microphone.

| ID | Decision | Status |
|---|---|---|
| D-48 | Call detection uses the Windows audio session list (capture sessions in the Active state), read every 2 s through pycaw/comtypes; the registry ConsentStore is a secondary source. The registry alone did not show a test program while it used the microphone. | Implemented; for review |
| D-49 | On detection the app asks; it records only after the user clicks Start. "Not this time" suppresses the prompt until that app releases the microphone. When the app releases the microphone, recording stops after 15 s unless the user keeps it. | Implemented; for review |
| D-50 | Two tracks are recorded: microphone ("You") and speaker loopback ("Others"), 48 kHz, written as raw PCM while recording (crash-safe), each transcribed separately. Lines the microphone picked up from the speakers are removed by text similarity. | Implemented; for review |
| D-51 | Clear audio: FFmpeg high-pass, FFT noise reduction (microphone only) and dynamic loudness normalisation; raw tracks are kept; timing is unchanged. This departs from D-19 (no noise reduction) for the notes path only; the transcription path is unchanged. | Implemented; for review |
| D-52 | Notes by qwen3:1.7b through Ollama (D-22), structured JSON output, temperature 0.1, unloaded after each meeting (low free RAM). Every decision and action item cites transcript lines. A rule-based check adds commitment sentences ("I will", "Priya will ... by Friday") the model missed and removes items based only on a question. | Implemented; for review |
| D-53 | Audio capture and detection packages (soundcard, cffi, pycparser, pycaw, comtypes) are installed from a separate hash-pinned lock, `requirements/win-py312-notes.lock` (Python 3.12 only). | Implemented; py311/py313 locks not generated |

