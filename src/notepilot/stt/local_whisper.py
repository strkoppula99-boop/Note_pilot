"""Local faster-whisper provider (CPU, INT8), run in an isolated worker process.

Baseline configuration "lw-baseline-1" (D-30): faster-whisper 1.2.1 defaults except
- device="cpu", compute_type="int8"  (D-25)
- temperature=0.0 only (library default is a fallback list 0.0..1.0 whose higher
  values sample randomly; a single 0.0 keeps runs repeatable)
- word_timestamps=True (needed for evidence links)
No vocabulary prompt, no VAD, no noise reduction in the baseline.

This provider has no network code and no cloud fallback.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from notepilot.config import Settings
from notepilot.localmodels import catalog_entry, load_model_info, model_dir
from notepilot.schemas import TranscriptionOptions, Word
from notepilot.stt.base import ProviderResult, RawSegment, SpeechToTextProvider
from notepilot.stt.worker_client import check_free_memory, run_worker

BASELINE_CONFIG_ID = "lw-baseline-1"


def physical_cores() -> int:
    try:
        import psutil

        return psutil.cpu_count(logical=False) or psutil.cpu_count() or 1
    except (ImportError, OSError):  # pragma: no cover
        return 1


class LocalWhisperConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    config_id: str = BASELINE_CONFIG_ID
    model_size: str = "base"
    device: str = "cpu"
    compute_type: str = "int8"
    cpu_threads: int = Field(default_factory=physical_cores, ge=1)
    beam_size: int = 5
    temperature: float = 0.0
    condition_on_previous_text: bool = True
    vad_filter: bool = False
    word_timestamps: bool = True
    language: str | None = None
    initial_prompt: str | None = None


class LocalWhisperProvider(SpeechToTextProvider):
    name = "local-whisper"
    is_cloud = False
    default_model = "base"
    max_upload_bytes = None  # canonical WAV is used directly (no lossy copy, D-31)

    def __init__(self, settings: Settings, config: LocalWhisperConfig | None = None, passes: int = 1):
        self.settings = settings
        self.base_config = config or LocalWhisperConfig()
        self.passes = passes
        self.last_worker_result: dict[str, Any] | None = None

    # -- identity used for cache keys and records ---------------------------------
    def resolve_model(self, options: TranscriptionOptions) -> str:
        size = options.model or self.base_config.model_size
        catalog_entry(size)
        return size

    def effective_config(self, options: TranscriptionOptions) -> LocalWhisperConfig:
        data = self.base_config.model_dump()
        data["model_size"] = self.resolve_model(options)
        if options.language is not None:
            data["language"] = options.language
        if options.prompt is not None:
            data["initial_prompt"] = options.prompt
        if data["initial_prompt"] and data["config_id"] == BASELINE_CONFIG_ID:
            data["config_id"] = BASELINE_CONFIG_ID + "+prompt"  # no longer the baseline
        return LocalWhisperConfig(**data)

    def engine_record(self, options: TranscriptionOptions) -> dict[str, Any]:
        cfg = self.effective_config(options)
        info = load_model_info(self.settings, cfg.model_size)  # raises if not installed
        return {
            **cfg.model_dump(),
            "engine": "faster-whisper",
            "repo_id": info["repo_id"],
            "revision": info["revision"],
            "model_total_bytes": info["total_bytes"],
        }

    def cache_identity(self, options: TranscriptionOptions) -> dict[str, Any]:
        return self.engine_record(options)

    # -- transcription ---------------------------------------------------------------
    def transcribe(self, audio_path: Path, duration_seconds: float, options: TranscriptionOptions) -> ProviderResult:
        cfg = self.effective_config(options)
        record = self.engine_record(options)
        check_free_memory(cfg.model_size)
        request = {
            "model_path": str(model_dir(self.settings, cfg.model_size).resolve()),
            "audio_path": str(Path(audio_path).resolve()),
            "config": cfg.model_dump(),
            "passes": self.passes,
        }
        result = run_worker(request)
        self.last_worker_result = result
        segments = [
            RawSegment(
                start=min(s["start"], duration_seconds),
                end=min(max(s["end"], s["start"]), duration_seconds),
                text=s["text"].strip(),
                words=[
                    Word(
                        text=w["text"].strip(),
                        start=min(w["start"], duration_seconds),
                        end=min(max(w["end"], w["start"]), duration_seconds),
                        # recorded as model metadata only; not a calibrated accuracy probability
                        confidence=w["probability"] if w["probability"] is not None else None,
                    )
                    for w in s["words"] if w["text"].strip()
                ],
                avg_logprob=s["avg_logprob"],
                no_speech_prob=s["no_speech_prob"],
            )
            for s in result.get("segments", [])
        ]
        return ProviderResult(
            model=f"faster-whisper-{cfg.model_size}@{record['revision'][:12]}",
            segments=segments,
            language=(result.get("info") or {}).get("language"),
            billed_audio_seconds=0.0,
            request_count=0,
            raw_response={"engine_config": record, "worker": {k: v for k, v in result.items() if k != "segments"},
                          "segments": result.get("segments", [])},
            engine_config=record,
        )
