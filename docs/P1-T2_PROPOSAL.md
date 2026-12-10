# P1-T2 Implementation Proposal - Local faster-whisper Provider (CPU, INT8)

| Field | Value |
|---|---|
| Document ID | NP-DOC-P1T2 |
| Version | 0.1 (Draft) |
| Date | 2026-12-10 |
| Status | Approved in principle by Orchestrator Review 006 (D-24 to D-32). Not started. Implementation pending P1-T1 source-code review and environment authorisation. |
| Precondition | Orchestrator review of the P1-T1 source-code bundle is complete |

## 1. Objective

Add real local speech recognition behind the existing `SpeechToTextProvider` interface, running on CPU with INT8 weights. Measure accuracy, speed and memory on authorised recordings on the owner's laptop. No model is selected as the default until it has been measured on that laptop or equivalent hardware.

Out of scope: GPU, CUDA, cuDNN, PyTorch, Ollama, diarization, LLM, recording, long-audio chunking, and any live Groq request (D-27, D-29).

## 1a. Changes required by Orchestrator Review 006

These items take precedence over any conflicting text in later sections.

1. Baseline first (D-30): no vocabulary prompt, no noise reduction and no other accuracy optimisation in the measured baseline. The "with and without vocabulary prompt" run in section 8 is removed. Prompting may be proposed only after the baseline is reported.
2. Recorded configuration per run: model repository and resolved revision, device, compute type, CPU threads, beam size, language setting, VAD setting, word-timestamp setting, initial prompt (expected: none).
3. Model management: an explicit download command only. Record repository, resolved revision, download size and configuration in `models/<size>/model-info.json`. The `models/` folder is excluded from Git. A missing model gives an error with the exact download command. There is no code path from the local provider to any cloud provider.
4. ISS-010 investigation: generate test audio with known marker positions (tone bursts at exact offsets, with leading silence). Pass the same source through canonical WAV, FLAC and Opus. Measure marker onset offsets and duration differences, and compare transcription WER on the authorised speech recordings for WAV vs FLAC vs Opus input. Local inference keeps using WAV unless a benefit is shown (D-31).
5. Memory: each model runs in an isolated worker process. Peak memory includes the worker process and its children. Memory is measured after release in the parent and in a warm worker. If release cannot be confirmed, the application always uses one worker process per job.
6. Generators are fully consumed before the processing timer stops.
7. Benchmark integrity: fake-provider and real-provider results are written to separate result files and never mixed. Each run records `run_kind` = cold, warm or cache. Cache hits are excluded from timing results, and the benchmark disables the cache by default. The same reference transcripts are used for every model.
8. Additional benchmark content: silent audio and audio with extended pauses, alongside the categories in section 8.
9. Additional metrics:
   - Raw WER (no normalisation) as well as normalised WER (norm-1).
   - Timestamp accuracy against hand-marked reference times.
   - Hallucinated speech: words output where the reference has no speech (silent and pause regions).
   - Missing speech: reference speech regions with no output.
   - Errors and warnings.
10. Confidence values (avg_logprob, no_speech_prob, word probability) are recorded but are not reported or used as calibrated accuracy probabilities.
11. Python version and Windows compatibility are verified before installation. Everything is installed only into a virtual environment inside the project folder (D-32).

## 2. Provider design

New module `src/notepilot/stt/faster_whisper.py`, class `FasterWhisperProvider`:

| Property | Value |
|---|---|
| `name` | `local-whisper` |
| `is_cloud` | `False` (never needs `--allow-cloud`) |
| Models | `tiny`, `base`, `small` only (allow-list) |
| Device / compute type | `cpu` / `int8`, fixed in P1-T2 |
| CPU threads | Default: physical core count (psutil); configurable |
| Decoding | `beam_size=5`, `temperature=0.0` with no fallback (repeatable output), `word_timestamps=True`, `language` and `initial_prompt` from `TranscriptionOptions` |
| VAD | `vad_filter` off by default; one benchmark run with it on (section 8) |

The provider receives the canonical 16 kHz mono WAV already produced by the P1-T1 pipeline. Caching, ledger rows (cost 0, status ok/error) and output files work unchanged. A new CLI flag `--provider local-whisper --model small` selects it. Library parameter names are taken from faster-whisper 1.2.1 and will be confirmed against its source during implementation [Pending Technical Validation].

## 3. Dependencies

Added as an optional extra `[local]`, so the P1-T1 install stays small.

| Package | Proposed pin | Notes | Source |
|---|---|---|---|
| faster-whisper | ==1.2.1 (released 31 Oct 2025) | MIT | pypi.org/project/faster-whisper |
| ctranslate2 | >=4.0,<5 (pulled in; current 4.9.2) | Windows x64 wheels for CPython 3.9-3.15; CPU backends selected at run time | pypi.org/project/ctranslate2 |
| huggingface_hub | >=0.23 (pulled in) | Used only by the explicit download command | faster-whisper requirements.txt |
| tokenizers | >=0.13,<1 (pulled in) | | same |
| onnxruntime | >=1.14,<2 (pulled in) | Used by the VAD filter [Assumption - Subject to Verification] | same |
| av (PyAV) | >=11 (pulled in) | Audio decoding; bundles FFmpeg libraries | same |
| tqdm | any (pulled in) | | same |
| psutil | ==7.2.2 | BSD-3-Clause; memory and CPU measurement; Windows wheels | pypi.org/project/psutil |

PyTorch and CUDA are not installed. After the first successful install on the laptop, the exact resolved versions are frozen to `requirements-local.lock` and committed. Python 3.11 or 3.12 (64-bit) is proposed for Windows.

## 4. Models

| Size | Repository | Files to download | Licence |
|---|---|---|---|
| tiny | `Systran/faster-whisper-tiny` | 78.2 MB | MIT |
| base | `Systran/faster-whisper-base` | 148 MB | MIT |
| small | `Systran/faster-whisper-small` | 486 MB (model.bin 484 MB) | MIT |

Sizes are as listed on Hugging Face on 2026-12-10. The repositories hold float16 weights. INT8 quantisation is applied by CTranslate2 when the model loads [Assumption - Subject to Verification].

Download rules:
- Nothing downloads automatically. `notepilot models download <size>` prints the repository, size and target folder and requires `--yes`. Each model needs the owner's approval first.
- Models go to `<project>/models/<size>/`, not the user-profile cache, so all files stay in the project directory (SEC-13). The resolved Hugging Face commit hash is saved with the model and recorded in every transcript (for example `faster-whisper-small@<hash>`).
- Proposed download order: `base` first; then `small`; then `tiny` only if the first two show it is needed.

## 5. RAM and storage (expected; to be measured)

| Item | Expected value | Basis |
|---|---|---|
| Disk, models | 78 MB / 148 MB / 486 MB | Section 4 |
| Disk, packages | A few hundred MB [Assumption] | Measured after install |
| Disk, audio work files | About 1.9 MB per minute of canonical WAV | 16 kHz x 16-bit mono |
| RAM, small INT8 CPU | About 1.5 GB | Published faster-whisper benchmark: 1,477 MB, beam 5, 8-thread desktop i7 |
| RAM, tiny/base INT8 CPU | Below small [Assumption] | Measured in P1-T2 |

On an 8 GB laptop with Teams and a browser open, free RAM may be well below 8 GB. The benchmark records free RAM at start.

## 6. Loading, unloading and offline execution

- The model loads at the start of a job inside a context manager. The transcription generator is consumed fully inside that block. Then the model object is deleted and garbage collection runs. Process memory after unload is recorded to confirm release.
- The application keeps no model resident between jobs. The benchmark is the only place a model stays loaded, for the warm measurement.
- Transcription loads only from the local model folder (`local_files_only`) with `HF_HUB_OFFLINE=1`. A test runs the provider with all network access blocked (as in P1-T1 tests). A missing model gives a clear error with the download command, never an automatic download.

## 7. Timestamps and failure handling

Timestamps:
- Segment and word times from faster-whisper are relative to the canonical WAV. This has the same timeline as the original, because preprocessing does not trim.
- Validation clamps ends to the audio duration and drops empty words. The existing schema checks ordering and segment IDs.
- With `vad_filter` on, times are expected to map back to the original timeline [Assumption]. A test checks this on a recording with known timings: 10 spot checks within ±0.5 s.

Insufficient memory:
- Before loading, available RAM is checked against a per-model threshold: tiny 1.0 GB, base 1.2 GB, small 2.0 GB [Proposed Configuration; adjusted after measurement]. Below the threshold, the job stops with a message naming a smaller model.
- `MemoryError`, and `RuntimeError` messages that indicate allocation failure, are converted to a new `InsufficientMemoryError` (exit code 7). The ledger records `error`, and no partial transcript is saved (writes are already atomic).

Unit tests use a mocked `WhisperModel`, so no download is needed in CI. One integration test is marked `model` and is skipped unless the model is present locally.

## 8. Benchmark

Command: `notepilot benchmark --manifest eval/datasets/<set>/manifest.json --model base --model small [--vad] [--prompt-file terms.txt]`.

Dataset: 3-5 non-confidential, authorised recordings covering clear English, Indian-accented English, technical terminology, multiple speakers and background noise where practical. Each manifest entry records file, duration, reference transcript (manually verified by the owner), term list, consent basis and licence. Audio stays out of git.

Procedure:
- Each model runs in its own child process, one at a time, so peak memory is not mixed between models.
- Per file, a cold run comes first: load plus first transcription. A warm run follows: a second transcription with the model already loaded. Cold and warm results are reported separately.
- Peak memory is sampled every 100 ms with psutil, plus the Windows peak working set (`peak_wset`).

| Reported value | Definition |
|---|---|
| Audio duration | Seconds, from validation |
| Model and configuration | Size, repo commit hash, compute type, threads, beam size, VAD on/off, prompt on/off |
| Model load time | Seconds (cold run only) |
| Processing time | Transcription seconds, cold and warm |
| Real-time factor (RTF) | Processing time divided by audio duration; cold RTF includes load time |
| WER, CER | norm-1, per file and pooled (total errors / total reference words) |
| Technical term recall | Reference term occurrences found in the normalised hypothesis (exact phrase match) / occurrences in the reference; reported with and without the vocabulary prompt for `small` |
| Peak RAM | MB, per run |
| Peak VRAM | Not applicable (CPU only) |
| Free RAM at start; machine info | CPU model, cores, RAM, OS build, Python and package versions |
| Errors and limitations | Any run that failed or was stopped, with the reason |

Results are written to `eval/results/<date>-<machine>.json` and `.md`. Runs in the cloud workspace (2 vCPU, Linux) may be used only to check the benchmark code. They shall not be reported as laptop performance.

## 9. Windows compatibility testing

These steps run on the owner's laptop only after installation is authorised (SEC-16):
1. Create a virtual environment inside the NotePilot project folder. Run `pip install -e ".[dev,local]"`.
2. FFmpeg on PATH, installed by a method the owner approves.
3. Run the full test suite: the 77 P1-T1 tests plus the new tests. Results are recorded exactly.
4. Check file names with spaces and non-ASCII characters, a project path containing spaces, SQLite file locking, and console output encoding.
5. Check the RAM pre-check under a low-memory condition, using a large threshold override rather than exhausting memory.

Any failure is logged in ISSUE_TRACKER.md. ISS-001 is closed only when the suite passes on Windows.

## 10. Approvals required before starting

1. Orchestrator: P1-T1 source-code review complete.
2. Owner: confirmation that the laptop is a personal device, and authorisation of the project folder path.
3. Owner: package installation on the laptop (section 3) and the FFmpeg installation method.
4. Owner: download of `base` (148 MB), then `small` (486 MB); `tiny` (78.2 MB) only if requested.
5. Owner: 3-5 non-confidential recordings with verified references, placed in the project's `eval/datasets/` folder.

## 11. Acceptance criteria

- `local-whisper` transcribes a recording with all network access blocked, after the model is present.
- The same recording and configuration give an identical transcript on repeat (and a cache hit on a second CLI run).
- The model is released after each job (process memory after unload is reported).
- Insufficient memory produces exit code 7 with a clear message and no partial output.
- The benchmark report contains every value in section 8 from measured runs on the laptop. Configurations that did not run are listed with the reason.
- No model is described as suitable for the laptop unless measured there.
- All tests pass on Windows, or failures are recorded with issue IDs.
