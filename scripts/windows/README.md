# Windows scripts (P1-T2)

Run each script from the NotePilot project folder in PowerShell, in order. Each writes a log to `run-logs\`.
`-ExecutionPolicy Bypass` applies only to that one PowerShell process.

| Step | Command | Network | Needs approval |
|---|---|---|---|
| 1 | `powershell -ExecutionPolicy Bypass -File scripts\windows\01-setup.ps1` | Yes: PyPI (~93 MB of pinned wheels), gyan.dev (FFmpeg) | Given 2026-12-10 (packages, portable FFmpeg) |
| 2 | `... 02-download-model.ps1 -Size base` | Yes: Hugging Face (148 MB) | Given 2026-12-10 (Base only) |
| 3 | `... 03-run-tests.ps1` | No | - |
| 4 | `... 04-first-transcription.ps1 -Audio <clip> -Reference <txt>` | No | Recording must be authorised and non-confidential |
| 5 | `... 05-benchmark.ps1 -Manifest eval\datasets\<set>\manifest.json -Models base` | No | Same |
| 6 | `... 06-web.ps1 [-Port 8765] [-MinFreeRamGb 0.5]` - local web page | No | Same |
| 7 | `... 07-notes-app.ps1 [-Language en] [-MinFreeRamGb 0.5]` - meeting notes app (detects calls, asks, records, writes notes) | No (Ollama runs locally) | Record only meetings you are allowed to record |

Small (486 MB) and Tiny (78.2 MB) cannot be downloaded until their approval is recorded in `docs/DECISION_LOG.md` and in `src/notepilot/localmodels.py`.

Nothing is installed outside the project folder. Python itself must already be installed (64-bit 3.11, 3.12 or 3.13); the setup script stops if it is not.
