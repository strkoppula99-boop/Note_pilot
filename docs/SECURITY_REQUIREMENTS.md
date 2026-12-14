# NotePilot AI - Security and Privacy Requirements

| Field | Value |
|---|---|
| Document ID | NP-DOC-SEC |
| Version | 0.2 (Draft) |
| Date | 2026-12-10 |

| ID | Requirement | P1-T1 status |
|---|---|---|
| SEC-01 | Meetings shall not be captured without appropriate authorisation. Teams recording restrictions shall not be bypassed. | No capture in P1-T1 |
| SEC-02 | Audio and transcripts shall not be sent to an external provider unless the user authorises it for that run. | Met: `--allow-cloud` required; constructor refuses otherwise; tested |
| SEC-03 | Confidential and employer recordings shall stay local unless external processing is explicitly authorised by whoever owns that confidentiality obligation. | Process rule; cannot be enforced in code |
| SEC-04 | Employer infrastructure, credentials, devices and data shall not be used for this project. | Process rule. The PC linked to this session has not been confirmed as personal. |
| SEC-05 | API keys shall be held in environment variables or a gitignored `.env`, never in code, logs or error messages. | Met: key not in repr or errors; tested |
| SEC-06 | Input files shall be validated before processing; FFmpeg shall be called without a shell and with timeouts. | Met |
| SEC-07 | Logs shall not contain transcript text or audio content. | Met for P1-T1 log statements |
| SEC-08 | The user shall be able to delete a meeting and all derived files. | Not met (ISS-006) |
| SEC-09 | Cloud use shall stop at free-tier limits; no extra accounts; no paid upgrade. | Met: model allow-list, quota guard, bounded retries |
| SEC-10 | Transcripts shall be treated as untrusted data when passed to an LLM. | Applies from the LLM task |
| SEC-11 | Before any live Groq use, Zero Data Retention should be enabled in the Groq console. | Pending owner action |
| SEC-12 | Tests shall not make network connections. | Met: socket guard in `tests/conftest.py` |
| SEC-13 | Project operations shall be restricted to the authorised NotePilot project directory. Unrelated personal or employer files, including Azure credentials, credential folders and folders such as `workhive-secrets`, shall not be accessed. (Review 005) | Met to date: no folder on the owner's PC has been accessed; work is in the cloud workspace only |
| SEC-14 | Existing credentials shall not be used merely because they are accessible. (Review 005) | Met: only `GROQ_API_KEY` supplied explicitly by the owner is read |
| SEC-15 | Confidential meeting recordings shall not be inspected. (Review 005) | Met: no recordings received or opened |
| SEC-16 | No software shall be installed on the owner's PC until the environment and the installation are explicitly authorised. (Review 005) | Met: nothing installed |
| SEC-21 | Meeting recording shall start only after the user confirms it for that meeting. Detecting a call shall only ask. (Product owner, 2026-12-14) | Met: `meeting/agent.py` shows a prompt; recording starts on "Start taking notes". Test: `test_detect_ask_record_autostop_notes` |
| SEC-22 | The prompt shall remind the user that everyone in the meeting must know about the recording and that recording must be allowed. The app shall not bypass any meeting platform's recording controls. | Met: consent text in the prompt; the app records only the PC's own microphone and speaker output, like any audio program. It does not join, control or read data from Teams or other platforms |
| SEC-23 | Notes shall be generated locally. The LLM endpoint shall be on 127.0.0.1; there shall be no cloud fallback. | Met: `meeting/notes.py` uses Ollama at 127.0.0.1:11434 |
| SEC-24 | Transcript text sent to the LLM shall be marked as data, and the LLM answer shall only be parsed into a fixed schema, never executed. Evidence IDs that do not exist in the transcript shall be removed and the item marked unverified. | Met: `test_transcript_is_sent_as_data_with_injection_warning`, `test_notes_are_parsed_and_evidence_is_verified` |
| SEC-25 | Recorded audio, transcripts and notes are stored only under `output/meetings/` and are not committed. | Met: `.gitignore`. Not encrypted (see ISS-005) |

Note (2026-12-14): SEC-13 to SEC-16 describe the earlier cloud-workspace phase. On 2026-12-14 the product owner directed setup and use on this Windows PC, including installation of Ollama (winget, per-user) and the local AI model qwen3:1.7b (1.4 GB).

Known risk: local files under `data/` and `output/` are not encrypted (ISS-005). On a personal PC with disk encryption (BitLocker) this is acceptable for personal use [Assumption - Subject to Verification of BitLocker status].
