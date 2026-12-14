# NotePilot AI

**Meeting notes app (Windows):** `powershell -ExecutionPolicy Bypass -File scripts\windows\07-notes-app.ps1`.
It watches for calls, asks "Take notes?", records you and the other participants on separate tracks,
and when the call ends writes notes (summary, decisions, action items, open questions) on this PC with
Whisper and a local AI model (Ollama, qwen3:1.7b). Notes open at http://127.0.0.1:8765/.
One-time setup: `scripts\windows\01-setup.ps1`, `pip install --require-hashes -r requirements\win-py312-notes.lock`,
Base model download, Ollama install and `ollama pull qwen3:1.7b`.
Record only meetings where everyone knows and recording is allowed.

Personal, local-first meeting assistant. Current state: P1-T1 transcription foundation (version 0.1.0). It validates and normalises recordings, transcribes them through a provider interface, records usage in a local ledger and scores transcripts with WER.

The `local-whisper` provider (faster-whisper, CPU) runs offline once a model has been downloaded explicitly. The `fake` provider is deterministic test output, and the `groq` provider is a cloud service that is off unless you pass `--allow-cloud`.

## Requirements

- Python 3.11 or newer
- FFmpeg and ffprobe on PATH (or set `NOTEPILOT_FFMPEG` / `NOTEPILOT_FFPROBE`)

## Install (Windows PowerShell; not yet tested on Windows, see ISS-001)

```
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m pytest
```

Linux/macOS: `python3 -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]" && python -m pytest`

## Commands

```
notepilot validate meeting.m4a
notepilot transcribe meeting.m4a                       # fake provider, local
notepilot transcribe meeting.m4a --fake-text ref.txt   # fake provider returns given text
notepilot transcribe meeting.m4a --provider groq --allow-cloud --language en
notepilot wer --ref ref.txt --hyp output/meeting.transcript.json
notepilot ledger --recent 10
notepilot providers
notepilot models list
notepilot models download base            # shows the plan; add --yes to download (Base is the only approved size)
notepilot transcribe meeting.m4a --provider local-whisper --model base   # offline, CPU
notepilot benchmark --manifest eval/datasets/pilot/manifest.json --model base
notepilot integrity
python -m notepilot.web                   # local web page at http://127.0.0.1:8765 (offline providers only)
```

On Windows, use the scripts in `scripts/windows/` (see its README). `scripts\windows\06-web.ps1` starts the web page; add `-MinFreeRamGb 0.5` if the free-RAM pre-check refuses on a busy PC (Base peaked at 0.32 GB in testing).

Groq use needs `GROQ_API_KEY` in the environment. Use it only for recordings you are authorised to send outside your PC. Enable Zero Data Retention in the Groq console first.

Exit codes: 0 ok, 1 other, 2 invalid input, 3 cloud consent required, 4 quota or rate limit, 5 provider error, 6 FFmpeg problem, 7 insufficient memory, 8 local model not installed.

## Local data

Everything is written under `./data` (cache, normalised audio, raw provider responses, ledger) and `./output` (exported transcripts). These contain meeting content. Both are gitignored.

## Documents

See `docs/`: PROJECT_STATUS, DECISION_LOG, PRODUCT_REQUIREMENTS, ARCHITECTURE, TECH_STACK_DECISIONS, DEVELOPMENT_ROADMAP, SECURITY_REQUIREMENTS, EVALUATION_FRAMEWORK, COST_ANALYSIS, ISSUE_TRACKER, CHANGELOG.
