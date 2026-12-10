# NotePilot AI - Product Requirements

| Field | Value |
|---|---|
| Document ID | NP-DOC-PRD |
| Version | 0.2 (Draft) |
| Date | 2026-12-10 |
| Status | Under review |

## 1. Purpose

NotePilot AI is a personal meeting assistant for the product owner's own daily use. It produces accurate transcripts and evidence-backed meeting notes at zero recurring cost (D-14).

Version 0.1 of this document (Phase 0) described a paid SaaS product. That scope is deferred. Its full text is kept in the Phase 0 assessment document.

## 2. Users

One user: the product owner, on a personal Windows PC. Multi-user support, accounts and tenancy are out of scope.

## 3. Requirements

"Shall" marks a mandatory requirement. Priority: M = must for the first useful version, S = should, L = later.

| ID | Requirement | Priority | Status |
|---|---|---|---|
| ZR-01 | The application shall not call any paid API. | M | Enforced in code: Groq model allow-list, no paid-plan logic (D-23) |
| ZR-02 | The application shall not require paid cloud infrastructure. | M | Met: local SQLite and filesystem |
| ZR-03 | The application shall not use commercial meeting bots. | M | Met |
| ZR-04 | Transcription accuracy shall be measured (WER) on authorised recordings before a model is made the default. | M | Tooling done (P1-T1); measurements pending |
| ZR-05 | Meeting notes shall be detailed and grounded: every decision, action, owner and deadline shall cite transcript segment IDs; missing information shall be marked unspecified. | M | Not started (later task). Segment IDs exist (S0001...). |
| ZR-06 | The application shall support Microsoft Teams meetings by capturing local audio with the user's authorisation, without bypassing Teams recording restrictions. | M | Not started. Design pending. |
| ZR-07 | The application should detect when a meeting starts and offer to record. It shall not record without the user's confirmation. | S | Not started |
| ZR-08 | The application shall keep meeting history locally. | M | Partial: transcripts cached locally; no history browser |
| ZR-09 | The application should answer questions across previous meetings, citing source segments. | S | Not started |
| ZR-10 | The application should generate a daily stand-up script from recent meetings. | S | Not started |
| ZR-11 | Heavy stages (transcription, diarization, LLM) shall run one at a time, and models shall be unloaded after use, to fit 8 GB RAM / 4 GB VRAM. | M | Not started (applies from P1-T2) |
| ZR-12 | Audio or transcripts shall not leave the PC unless the user authorises cloud processing for that run. | M | Met for P1-T1 (`--allow-cloud`) |
| ZR-13 | The user shall be able to delete a meeting and all derived files. | M | Not met (ISS-006) |
| ZR-14 | When a free-tier quota is exhausted, the application shall stop or queue the job, or offer local processing. It shall not create extra accounts or bypass limits. | M | Partial: local quota guard and 429 handling stop the job with a message; no queue yet |

## 4. Out of scope (deferred)

Subscriptions, payments, multi-tenancy, PostgreSQL, cloud hosting, Kubernetes, paid APIs, commercial bots, enterprise administration, public website.

## 5. Constraints

- Hardware: Windows, 8 GB RAM, NVIDIA GTX 1650 Ti with 4 GB VRAM, no WSL. [Pending Technical Validation on the actual PC]
- Employer meetings: personal use does not override employer recording restrictions or confidentiality obligations. Employer recordings shall not be sent to cloud providers without authorisation, and shall not be used as test data.
