# NotePilot AI - Technology Stack Decisions

| Field | Value |
|---|---|
| Document ID | NP-DOC-TECH |
| Version | 0.2 (Draft) |
| Date | 2026-12-10 |

## 1. In use (P1-T1)

| Component | Version tested | Licence | Purpose |
|---|---|---|---|
| Python | 3.13.18 and 3.11.15 (Linux) | PSF | Runtime; minimum 3.11 |
| Pydantic | 2.13.5 | MIT [Assumption] | Schemas and validation |
| httpx | 0.29.0 | BSD-3-Clause [Assumption] | Groq HTTP client; MockTransport in tests |
| jiwer | 4.0.0 | Apache-2.0 (verified via pip metadata) | WER/CER (D-19) |
| RapidFuzz (via jiwer) | 3.14.7 | MIT (verified via pip metadata) | Edit-distance backend |
| FFmpeg / ffprobe | 6.1.1 (test environment) | LGPL/GPL depending on build [Assumption] | Decoding and conversion; called as an external binary |
| SQLite | Python stdlib | Public domain | Ledger |
| pytest | 9.x | MIT [Assumption] | Tests |

## 2. Local model candidates (for P1-T2 onward; none downloaded)

| Stage | Candidate | Size on disk | Expected fit on 8 GB RAM / 4 GB VRAM | Licence | Basis |
|---|---|---|---|---|---|
| STT | faster-whisper `small` INT8, CPU (Systran/faster-whisper-small) | 486 MB (Hugging Face listing, checked 2026-12-10) | Fits. Published benchmark: 1477 MB RAM and 1 m 42 s for 13 min of audio on an 8-thread i7-12700K. A laptop CPU will be slower. | MIT | faster-whisper README |
| STT | faster-whisper `base`, `tiny` INT8, CPU (Systran/faster-whisper-base, -tiny) | 148 MB, 78.2 MB (Hugging Face listings) | Expected to fit; lower accuracy expected. Not measured. | MIT | |
| STT | faster-whisper `large-v3-turbo` INT8 on GPU | about 1.6 GB [Assumption] | Possibly fits in 4 GB VRAM. Published large-v2 INT8 GPU use was 2926 MB; turbo has fewer decoder layers. Must be measured. | MIT (model weights per OpenAI release) | faster-whisper README [Pending Technical Validation] |
| STT | `distil-large-v3` / `small.en` | - | Candidates for English-only speed tests | MIT [Assumption] | |
| Diarization | pyannote community-1 | - | CPU run time for a 1 h meeting unknown; PyTorch install is large. GPU path may fit. | CC-BY-4.0 (attribution) | Phase 0 research |
| LLM | Qwen3 1.7B Q4_K_M (Ollama) | 1.4 GB | Fits in VRAM; quality for nuanced extraction unknown | Apache-2.0 | Ollama library page |
| LLM | Qwen3 4B Q4_K_M (Ollama) | 2.5 GB | Fits in 4 GB VRAM only with a small context; long prompts add KV-cache memory. Must not run at the same time as Whisper. | Apache-2.0 | Ollama library page |

## 3. Expected hardware limitations [Pending Technical Validation]

1. GPU inference with current CTranslate2 needs CUDA 12 and cuDNN 9 libraries on Windows. faster-whisper does not document Windows GPU setup directly; it points to a third-party bundle of NVIDIA libraries. CPU-only must remain a supported path.
2. 8 GB system RAM is shared with Windows, the browser and Teams. Running Teams, capture and a transcription model at once may cause swapping. Processing after the meeting is the safer default.
3. 4 GB VRAM allows one model at a time. Whisper and the LLM must run in sequence, with the model unloaded in between.
4. A 4B model with a 12k-token transcript in one prompt is not expected to fit in 4 GB VRAM. Extraction must use short chunks (proposed: 2,000-4,000 tokens) with a running list of open items.
5. Small local LLMs are expected to miss or invent items more often than large hosted models. The evidence-verification step is therefore mandatory, not optional.

## 4. Free cloud option (Mode B)

| Item | Value | Source (checked 2026-12-10) |
|---|---|---|
| Models | whisper-large-v3-turbo, whisper-large-v3 | console.groq.com/docs/rate-limits |
| Free-tier limits | 20 requests/min, 2,000 requests/day, 7,200 audio s/hour, 28,800 audio s/day | console.groq.com/docs/rate-limits |
| Minimum billed length | 10 s per request | groq.com pricing notes |
| Direct-upload file size limit | 25 MB on the free tier; 100 MB on the developer (paid) tier, which is not used | console.groq.com/docs/speech-to-text |
| Recording length per request | Not fixed. It depends on the file size after encoding: 16 kHz mono PCM WAV uses about 1.9 MB per minute, while FLAC and Opus are smaller by amounts that depend on the audio content. The code checks the actual encoded file size, not the duration. | Derived from file size limit |
| Larger files | Groq accepts a `url` parameter for files above the upload limit. Not used: it would require publishing meeting audio at a reachable URL. Chunking is planned instead (ISS-002). | console.groq.com/docs/speech-to-text |
| Accepted formats | flac, mp3, mp4, mpeg, mpga, m4a, ogg, wav, webm; only the first audio track is transcribed | console.groq.com/docs/speech-to-text |
| Data retention | Groq documents a self-serve Zero Data Retention setting in Data Controls. Secondary sources describe limited logging for abuse investigation and no training on API data. | console.groq.com/docs/your-data [default retention wording to be confirmed] |

Free tiers can change or end without notice. Mode A must always work on its own.
