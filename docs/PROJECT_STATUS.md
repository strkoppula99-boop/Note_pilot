# NotePilot AI - Project Status

| Field | Value |
|---|---|
| Document ID | NP-DOC-STATUS |
| Report date | 2026-12-10 |
| Current phase | Phase 1, task P1-T1 (transcription foundation) |
| Strategy | Zero-cost personal application (D-14) |

## 1. Completed

| Item | Evidence |
|---|---|
| Phase 0 assessment (SaaS strategy) | Claude Doc "NotePilot AI - Phase 0 architecture and feasibility assessment". Superseded in part by D-14 to D-23. |
| Strategy change recorded | docs/DECISION_LOG.md, entries D-14 to D-23 |
| P1-T1 implementation | Source under `src/notepilot/`. 77 automated tests pass on Python 3.13.18 and 3.11.15 (Linux). These tests show software pipeline correctness only, not transcription accuracy (ISS-011). |
| Orchestrator Review 005 | P1-T1 provisionally accepted; final approval pending independent source-code review. Documentation corrections applied 2026-12-10. |
| Orchestrator Review 006 | P1-T2 proposal approved in principle (D-24 to D-32). Requirements added to docs/P1-T2_PROPOSAL.md section 1a. Implementation not started: waiting for the P1-T1 source-code review result and environment authorisation. |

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

| Dependency | Owner |
|---|---|
| Approval to install Python packages and FFmpeg on the owner's PC, and confirmation that the PC is personal, not employer-issued | Product owner |
| Approval of each model download for P1-T2 (base 148 MB, small 486 MB, tiny 78.2 MB; see P1-T2_PROPOSAL.md section 4) | Product owner |
| Consented test recordings with reference transcripts | Product owner |
| Optional: approval of a live Groq free-tier benchmark, with an authorised free-tier account, non-confidential audio and Zero Data Retention switched on (not part of P1-T2 unless approved separately) | Product owner |

## 6. Next proposed task

P1-T2: local faster-whisper provider, CPU-only INT8, with benchmarks. Proposal: docs/P1-T2_PROPOSAL.md. Not started. It cannot start until the orchestrator completes the P1-T1 source-code review and the owner approves the items in section 10 of the proposal.
