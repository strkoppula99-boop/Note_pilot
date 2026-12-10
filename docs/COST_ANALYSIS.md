# NotePilot AI - Cost Analysis (zero-cost strategy)

| Field | Value |
|---|---|
| Document ID | NP-DOC-COST |
| Version | 0.2 (Draft) |
| Date | 2026-12-10 |

The authorised recurring budget is Rs 0 (D-14). The Phase 0 SaaS cost and pricing analysis is retained in the Phase 0 document for history only and is not maintained.

## 1. Recurring cost

| Item | Cost | Note |
|---|---|---|
| Local processing (Mode A) | Rs 0 | Uses the owner's PC; electricity not counted |
| Groq free tier (Mode B) | Rs 0 | Free plan limits apply; may change |
| Storage | Rs 0 | Local disk. Canonical WAV is about 115 MB per hour of audio; FLAC/Opus copies are smaller [Estimate: 16 kHz x 2 bytes x 3600 s] |
| Hosting, database, bots | Not used | |

## 2. Cost ledger

Every run writes a row to `data/ledger.sqlite3`: provider, model, status, audio seconds, billed seconds (10 s minimum on Groq), list price per hour, estimated cost if billed, and actual cost (always 0). `notepilot ledger` shows totals.

List prices used for the "if billed" column (checked 2026-12-10, groq.com/pricing): whisper-large-v3-turbo US$0.04 per hour; whisper-large-v3 US$0.111 per hour. These are for audit only. No paid plan is used (D-23).

## 3. One-time costs

None approved. Model downloads cost bandwidth only and need approval before each download.
