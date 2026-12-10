# NotePilot AI - Evaluation Framework

| Field | Value |
|---|---|
| Document ID | NP-DOC-EVAL |
| Version | 0.2 (Draft) |
| Date | 2026-12-10 |

## 1. Implemented (P1-T1)

- `notepilot wer --ref REF.txt --hyp HYP.txt|transcript.json` reports WER, CER, substitutions, deletions, insertions and the normalisation ID.
- Normalisation "norm-1": NFKC, lower case, curly quotes made straight, hyphens/dashes/slashes to spaces, punctuation removed except apostrophes inside words, whitespace collapsed. Numbers are not normalised.
- Scores computed with different normalisation IDs shall not be compared.

## 2. Measured results

None. No real speech has been transcribed.

Two different things are tested in this project and they shall be reported separately:

| Category | What it shows | Evidence so far |
|---|---|---|
| Software pipeline correctness | Validation, conversion, caching, schemas, error handling, ledger and WER arithmetic behave as specified | 77 automated tests passed (P1-T1), using generated tones/noise, a deterministic fake provider and mocked HTTP |
| AI transcription accuracy | How closely a real speech model's output matches a manually verified reference on real speech | Not measured. Starts in P1-T2 with authorised recordings |

A passing test suite is not evidence of transcription accuracy, and a WER figure computed from fake-provider output is not a model result.

## 3. Planned measurements (P1-T2 onward)

| Metric | Method | Engineering target (not a claim) |
|---|---|---|
| WER / CER | jiwer, norm-1 | Clean English below 5%; Indian-accented English below 10% |
| Terminology recall | Per-recording glossary; share of glossary terms present | Not set |
| Real-time factor | Processing time divided by audio duration | Not set; record per configuration |
| Peak RAM / VRAM | Sampled during each run | Within limits in TECH_STACK_DECISIONS.md section 3 |
| Speaker attribution, DER | pyannote.metrics (later) | Above 90% attribution |
| Action/decision precision and recall; owner/deadline accuracy; unsupported claim rate | Gold annotations with segment evidence (later) | Actions P above 95%, R above 90%; unsupported claims below 1% |

## 4. Test data rules

- Only recordings the owner is authorised to use, with consent from every speaker. No employer meetings.
- Audio stays out of git (`.gitignore`). Manifests and reference transcripts may be committed if they contain no confidential content.
- A dev split for tuning and a held-out split for reporting.
