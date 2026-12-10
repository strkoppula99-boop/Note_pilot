# NotePilot AI - Architecture

| Field | Value |
|---|---|
| Document ID | NP-DOC-ARCH |
| Version | 0.2 (Draft) |
| Date | 2026-12-10 |

## 1. Current architecture (implemented in P1-T1)

A single Python package used from the command line. There is no server, database server or background service.

```
  input file (wav/mp3/m4a/mp4/...)
        |
        v
  [validate]  ffprobe: size, type, audio stream, duration  --> MediaInfo
        |
        v
  [cache lookup]  key = sha256(source) + preprocess version + provider + model + options
        |  hit --> return cached Transcript, ledger "cache_hit", no provider call
        v
  [preprocess]  ffmpeg --> 16 kHz mono PCM WAV (bit-exact)
        |              --> upload copy if provider has a size limit: WAV -> FLAC -> Opus 32k
        v
  [quota guard]  cloud providers only; checks SQLite ledger against free-tier limits
        |
        v
  [provider]  SpeechToTextProvider.transcribe()
        |       - fake  (local, deterministic)
        |       - groq  (cloud, needs --allow-cloud and GROQ_API_KEY)
        v
  [build Transcript]  segments S0001.., words, timestamps, schema 1.0.0
        |
        +--> data/cache/transcripts/<key>.transcript.json
        +--> data/work/<sha16>/<id>.<provider>.raw.json
        +--> data/ledger.sqlite3  (usage row, no transcript text)
        +--> output/<name>.transcript.json and .md
```

## 2. Data stored locally

| Path | Content | Sensitive |
|---|---|---|
| `data/work/<sha16>/audio_16k_mono.wav` (+ .flac/.ogg) | Normalised audio | Yes |
| `data/work/<sha16>/*.raw.json` | Provider response including transcript text | Yes |
| `data/cache/transcripts/*.json` | Transcript | Yes |
| `data/ledger.sqlite3` | Usage, cost, status, notes. No transcript text. | Low |
| `output/` | Exported transcript JSON and Markdown | Yes |

## 3. Failure behaviour

| Condition | Behaviour | Exit code |
|---|---|---|
| Missing, empty, unsupported, corrupt, video-only, too long/short/large file | Rejected before processing | 2 |
| ffmpeg/ffprobe missing | Error naming the binary and the env var to set | 6 |
| Cloud provider without `--allow-cloud` | Refused before any network use | 3 |
| Missing or rejected API key | Error; key never printed | 5 |
| Local free-tier quota would be exceeded | Refused before sending; ledger row `quota_refused` | 4 |
| HTTP 429 | Up to 2 retries honouring Retry-After; fails at once if Retry-After > 30 s; ledger row `rate_limited` | 4 |
| HTTP 5xx / network error | Up to 2 retries with 2 s, 4 s backoff, then error | 5 |
| Upload too large after Opus | Error; chunking not implemented (ISS-002) | 5 |
| Interrupted run | Atomic renames for WAV and cache files; a re-run reuses completed work | - |

## 4. Target architecture (proposed, local-first, not implemented)

```
  Windows PC (8 GB RAM, GTX 1650 Ti 4 GB)
  +---------------------------------------------------------------+
  | Desktop app (recording, meeting detection, history, Q&A UI)   |  later
  |    |                                                          |
  |    v                                                          |
  | Job runner (one heavy stage at a time; models unloaded after) |
  |    |-- STT:  faster-whisper (local)  | Groq free tier (opt-in) |
  |    |-- Diarization: pyannote community-1 (if hardware allows)  |  later
  |    |-- LLM: Ollama + Qwen3 1.7B/4B (local)                     |  later
  |    v                                                          |
  | SQLite (meetings, segments, items, FTS5 search) + local files |
  +---------------------------------------------------------------+
        |  only with --allow-cloud / explicit consent
        v
  Groq API (free tier)
```

Mode A (local) is the default. Mode B (Groq free tier) is opt-in per run. Search across meetings is planned with SQLite FTS5 first. Vector search is added only if measured retrieval quality requires it [Proposed Configuration].
