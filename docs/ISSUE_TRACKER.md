# NotePilot AI - Issue Tracker

Type: Verified = reproduced or confirmed in code/tests. Suspected = not yet confirmed.
Deduplicate before adding. Closed issues stay in the table.

| ID | Type | Severity | Description | Status | Planned resolution |
|---|---|---|---|---|---|
| ISS-001 | Suspected | High | Code is untested on Windows. Path handling and subprocess use are cross-platform, but FFmpeg discovery, file locking on SQLite and console encoding have not been checked on Windows. | Open | Run the test suite on the owner's PC after approval |
| ISS-002 | Verified | High | Recordings whose upload copy is still larger than the Groq free-tier limit (25 MB) after FLAC and Opus encoding fail with UploadTooLargeError. The recording length at which this happens is not fixed: it depends on the encoding, bitrate and audio content. (Corrected 2026-12-10: an earlier note gave a fixed duration estimate.) | Open (by design for P1-T1) | Chunked upload with overlap, in a later task |
| ISS-003 | Verified | Medium | The local quota guard sees only NotePilot's own usage. Groq counts the whole organisation, so other apps using the same key can still cause HTTP 429. | Open (accepted) | 429 handling is in place; documented |
| ISS-004 | Verified | Medium | The 25 MB free-plan upload limit came from a secondary source. | Closed 2026-12-10 | Confirmed on console.groq.com/docs/speech-to-text (25 MB free tier, 100 MB developer tier). Docs and code comment now cite the primary source. |
| ISS-005 | Verified | Medium | Raw provider responses (`data/work/.../*.raw.json`) and cached transcripts contain transcript text in plain files. They are local only but not encrypted. | Open | Deletion command (ISS-006); optional encryption at rest decision |
| ISS-006 | Verified | High | No user-controlled deletion command exists yet. The brief requires it. | Open | Add `notepilot delete <transcript-id>` and `purge` in the next task or a small follow-up |
| ISS-007 | Verified | Low | The default data folder is `./data`, relative to the current directory. Running from different folders creates separate histories. | Open | Use a per-user application data folder on Windows (`%LOCALAPPDATA%`) when the desktop app is built |
| ISS-008 | Verified | Low | On a rate-limit failure the ledger records request_count = 1, although the adapter may have sent up to 3 requests. | Open | Carry the attempt count in RateLimitedError |
| ISS-009 | Verified | Low | No text normalisation for numbers in WER ("5" vs "five" counts as an error). Documented as norm-1 behaviour. | Open (accepted) | Revisit when the evaluation set exists |
| ISS-010 | Suspected | Medium | Upload copies (FLAC, Ogg/Opus) have not been checked for timestamp offset against the canonical WAV. Opus adds encoder delay (pre-skip); a shift would move every segment time. Opus is also lossy, and its effect on WER at 32 kbit/s is unmeasured. Raised by Orchestrator Review 005 (D-20). | Open | Add a test comparing durations and a marker tone position across WAV, FLAC and Opus; measure WER of WAV vs Opus uploads in the Groq benchmark if that benchmark is approved |
| ISS-011 | Verified | Low | P1-T1 tests show software pipeline correctness only. They do not measure transcription accuracy of any real speech model. | Open (by design) | Accuracy is measured from P1-T2 onward with authorised recordings |
