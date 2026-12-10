# NotePilot AI - Project Status

| Field | Value |
|---|---|
| Document ID | NP-DOC-STATUS |
| Report date | 2026-12-10 |
| Current phase | Phase 1, task P1-T2 (local faster-whisper provider), in progress |
| Strategy | Zero-cost personal application (D-14) |

## 1. Completed

| Item | Evidence |
|---|---|
| Phase 0 assessment (SaaS strategy) | Claude Doc "NotePilot AI - Phase 0 architecture and feasibility assessment". Superseded in part by D-14 to D-23. |
| Strategy change recorded | docs/DECISION_LOG.md, entries D-14 to D-23 |
| P1-T1 implementation | Source under `src/notepilot/`. 77 automated tests pass on Python 3.13.18 and 3.11.15 (Linux). These tests show software pipeline correctness only, not transcription accuracy (ISS-011). |
| Orchestrator Review 005 | P1-T1 provisionally accepted; final approval pending independent source-code review. Documentation corrections applied 2026-12-10. |
| Orchestrator Review 006 | P1-T2 proposal approved in principle (D-24 to D-32). Requirements added to docs/P1-T2_PROPOSAL.md section 1a. |
| Owner clearances | Recorded in DECISION_LOG.md section 5 (P1-T1 review complete, personal laptop, owner-run scripts, Base download, portable FFmpeg). |
| P1-T2 code (built in cloud workspace) | Local provider, isolated worker, model manager, benchmark, ISS-010 integrity check, Windows scripts and hash-pinned lock files. 109 automated tests pass on Linux (Python 3.11, 3.12 and 3.13) (stand-in model; no real model run). |

## 2. Repository status at the start of this task

No earlier NotePilot repository existed in any location available to the session. This covered the cloud workspace, the "Notes AI" Claude project (no documents), the owner's GitHub (not linked) and the owner's PC (no folder connected). P1-T1 was therefore implemented new and did not duplicate existing work.

## 3. P1-T1 deliverables

| Deliverable | Status | Location |
|---|---|---|
| Audio validation | Done, tested | `audio/validate.py` |
| FFmpeg preprocessing (16 kHz mono PCM, bit-exact) | Done, tested | `audio/preprocess.py` |
| Versioned schemas (1.0.0) | Done, tested | `schemas.py` |
| Provider-independent interface | Done | `stt/base.py` |
| Deterministic fake provider | Done, tested | `stt/fake.py` |
| Groq adapter with mocked tests | Done, tested with mocked HTTP only. No live call made. | `stt/groq.py` |
| Cost ledger + free-tier quota guard | Done, tested | `ledger.py`, `limits.py` |
| WER/CER evaluation | Done, tested | `evaluation/wer.py` |
| CLI | Done, tested | `cli.py` |
| Automated tests | 77 passed, 0 failed | `tests/` |

## 4. Not done / not tested

- Windows execution. [Not Tested]. The code uses only cross-platform calls, but this is unverified (ISS-001).
- Live Groq request. [Not Tested]. It needs owner approval and the owner's own API key.
- Real speech accuracy. No real speech recording has been transcribed. The fake provider is not a recogniser.
- User-controlled deletion command (ISS-006).

## 5. Blockers and dependencies

| Dependency | Owner | Status |
|---|---|---|
| P1-T1 source-code review | Orchestrator | Complete, no blockers (reported by owner 2026-12-10) |
| Personal laptop, one NotePilot folder, package installation, portable FFmpeg | Product owner | Authorised 2026-12-10 |
| Whisper Base download (148 MB) | Product owner | Approved 2026-12-10 |
| Project files on the laptop: the bridge was offline, so the owner extracts the delivered zip (ISS-012) | Product owner | Open |
| Python 64-bit 3.11/3.12/3.13 present on the laptop (setup stops if not; installing Python needs separate approval) | Product owner | Unknown |
| 3-5 authorised, non-confidential recordings with hand-checked references (eval/datasets/README.md) | Product owner | Open |
| Whisper Small download (486 MB) | Product owner | Not yet requested (after Base benchmark) |
| Live Groq requests | - | Not authorised in P1-T2 (D-29) |

## 6. P1-T2 steps (Review 006 execution sequence)

| Step | Status |
|---|---|
| 1. Install approved dependencies | Scripts and lock files ready; not run on the laptop (ISS-013) |
| 2. Download Whisper Base | Approved; script ready; not run |
| 3. Implement local provider | Done in cloud workspace; for review |
| 4. Offline integration tests | Ready (03-run-tests.ps1); not run on the laptop |
| 5-6. First authorised recording and reference check | Waiting for a recording (04-first-transcription.ps1) |
| 7. Benchmark Base | Waiting for the dataset (05-benchmark.ps1) |
| 8-9. Small approval and benchmark | Not started |
| 10. Recommend default model | Not started |
| 11. Regression tests | Linux: 109 passed (Python 3.11, 3.12 and 3.13). Windows: pending |
| 12. Updated review bundle | Delivered with this update (code); results to follow |

## 7. Next action

Owner runs scripts/windows/01-setup.ps1, 02-download-model.ps1 -Size base and 03-run-tests.ps1 on the laptop and shares the run-logs folder. Then the first authorised recording (04) and the Base benchmark (05).
