# NotePilot AI - Issue Tracker

Type: Verified = reproduced or confirmed in code/tests. Suspected = not yet confirmed.
Deduplicate before adding. Closed issues stay in the table.

| ID | Type | Severity | Description | Status | Planned resolution |
|---|---|---|---|---|---|
| ISS-001 | Suspected | High | Code is untested on Windows. Path handling and subprocess use are cross-platform, but FFmpeg discovery, file locking on SQLite and console encoding have not been checked on Windows. | Open | Run the test suite on the owner's PC after approval |
| ISS-002 | Verified | High | Recordings whose Opus encoding exceeds the Groq upload limit (25 MB assumed) fail with UploadTooLargeError. At 32 kbit/s this is roughly 100 minutes [Assumption]. | Open (by design for P1-T1) | Chunked upload with overlap, in a later task |
| ISS-003 | Verified | Medium | The local quota guard sees only NotePilot's own usage. Groq counts the whole organisation, so other apps using the same key can still cause HTTP 429. | Open (accepted) | 429 handling is in place; documented |
| ISS-004 | Suspected | Medium | The 25 MB free-plan upload limit comes from a secondary source, not Groq's own page. | Open | Verify in the Groq console before the live test |
| ISS-005 | Verified | Medium | Raw provider responses (`data/work/.../*.raw.json`) and cached transcripts contain transcript text in plain files. They are local only but not encrypted. | Open | Deletion command (ISS-006); optional encryption at rest decision |
| ISS-006 | Verified | High | No user-controlled deletion command exists yet. The brief requires it. | Open | Add `notepilot delete <transcript-id>` and `purge` in the next task or a small follow-up |
| ISS-007 | Verified | Low | The default data folder is `./data`, relative to the current directory. Running from different folders creates separate histories. | Open | Use a per-user application data folder on Windows (`%LOCALAPPDATA%`) when the desktop app is built |
| ISS-008 | Verified | Low | On a rate-limit failure the ledger records request_count = 1, although the adapter may have sent up to 3 requests. | Open | Carry the attempt count in RateLimitedError |
| ISS-009 | Verified | Low | No text normalisation for numbers in WER ("5" vs "five" counts as an error). Documented as norm-1 behaviour. | Open (accepted) | Revisit when the evaluation set exists |
