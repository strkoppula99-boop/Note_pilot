"""Local transcription benchmark (P1-T2, Review 006).

Integrity rules:
- Real-model runs only. The transcript cache is never used; every result is a fresh
  inference, labelled per pass as run_kind "cold" (first transcription after a fresh
  model load in a new worker process) or "warm" (second transcription, model loaded).
- Results produced with an injected test runner are labelled "test-double" and are
  refused for the default results folder, so they cannot be mixed with real results.
- Every model is scored against the same reference transcripts from the manifest.
- Items must declare consent and confidential=false; others are refused.
"""

from __future__ import annotations

import json
import platform
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from notepilot import __version__
from notepilot.audio.preprocess import encode_flac, encode_opus, to_canonical_wav
from notepilot.audio.validate import validate_media
from notepilot.config import Settings
from notepilot.errors import InsufficientMemoryError, NotePilotError, ProviderError
from notepilot.evaluation.metrics import raw_wer, speech_region_analysis, term_recall, timestamp_accuracy
from notepilot.evaluation.wer import compute_wer
from notepilot.localmodels import load_model_info, model_dir
from notepilot.stt.local_whisper import LocalWhisperConfig
from notepilot.stt.worker_client import check_free_memory, run_worker

DEFAULT_RESULTS_DIR = Path("eval") / "results"


class TimestampMark(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    time: float = Field(ge=0)


class BenchmarkItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    audio: str
    reference: str | None = None  # path to verified reference text; None = no speech expected
    categories: list[str] = Field(default_factory=list)
    language: str | None = None
    terms: list[str] = Field(default_factory=list)
    speech_regions: list[list[float]] | None = None  # [[start, end], ...]; [] = silent
    timestamp_marks: list[TimestampMark] = Field(default_factory=list)
    consent: str = Field(min_length=3)
    licence: str = Field(min_length=2)
    confidential: bool

    @field_validator("confidential")
    @classmethod
    def _not_confidential(cls, value: bool) -> bool:
        if value:
            raise ValueError("confidential recordings are not allowed in the benchmark")
        return value


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str
    version: str
    reference_verified_by: str
    items: list[BenchmarkItem] = Field(min_length=1)


def machine_info(settings: Settings) -> dict[str, Any]:
    info: dict[str, Any] = {
        "platform": platform.platform(),
        "processor": platform.processor() or platform.machine(),
        "python": sys.version.split()[0],
        "notepilot": __version__,
    }
    try:
        import psutil

        info["cpu_physical_cores"] = psutil.cpu_count(logical=False)
        info["cpu_logical_cores"] = psutil.cpu_count()
        info["ram_total_gb"] = round(psutil.virtual_memory().total / 1024**3, 2)
        info["ram_available_gb_at_start"] = round(psutil.virtual_memory().available / 1024**3, 2)
    except (ImportError, OSError):  # pragma: no cover - psutil missing: fields omitted
        info["psutil"] = "unavailable"
    versions = {}
    for pkg in ("faster-whisper", "ctranslate2", "onnxruntime", "av", "numpy", "tokenizers", "psutil", "jiwer"):
        try:
            versions[pkg] = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            versions[pkg] = None
    info["packages"] = versions
    try:
        out = subprocess.run([settings.ffmpeg, "-version"], capture_output=True, timeout=20, check=False)
        info["ffmpeg"] = out.stdout.decode("utf-8", "replace").splitlines()[0]
    except (OSError, IndexError, subprocess.TimeoutExpired):
        info["ffmpeg"] = None
    return info


def _variant_audio(canonical: Path, variant: str, settings: Settings) -> Path:
    if variant == "wav":
        return canonical
    if variant == "flac":
        return encode_flac(canonical, settings)
    if variant == "opus":
        return encode_opus(canonical, settings)
    raise NotePilotError(f"Unknown audio variant '{variant}' (wav|flac|opus)")


def _score(item: BenchmarkItem, base: Path, segments: list[dict[str, Any]]) -> dict[str, Any]:
    hyp_text = " ".join(s["text"].strip() for s in segments).strip()
    words = [w for s in segments for w in s["words"]]
    ref_text = (base / item.reference).read_text(encoding="utf-8-sig") if item.reference else ""
    scores: dict[str, Any] = {"hypothesis_words": len(hyp_text.split())}
    if ref_text.strip():
        norm = compute_wer(ref_text, hyp_text)
        scores["normalised_wer"] = norm.model_dump()
        scores["raw_wer"] = raw_wer(ref_text, hyp_text)
    else:
        scores["normalised_wer"] = None
        scores["raw_wer"] = None
        scores["note"] = "No reference speech: WER not defined; see hallucinated speech"
    scores["terms"] = term_recall(ref_text, hyp_text, item.terms) if item.terms else None
    scores["timestamps"] = timestamp_accuracy(words, [m.model_dump() for m in item.timestamp_marks]) \
        if item.timestamp_marks else None
    scores["speech_regions"] = speech_region_analysis(words, item.speech_regions) \
        if item.speech_regions is not None else None
    return scores


def run_benchmark(
    manifest_path: Path,
    model_sizes: list[str],
    settings: Settings,
    *,
    variant: str = "wav",
    passes: int = 2,
    out_dir: Path = DEFAULT_RESULTS_DIR,
    runner: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    config_overrides: dict[str, Any] | None = None,
) -> tuple[Path, Path]:
    manifest_path = Path(manifest_path)
    manifest = Manifest.model_validate_json(manifest_path.read_text(encoding="utf-8-sig"))
    base = manifest_path.parent
    result_kind = "real-model" if runner is None else "test-double"
    if result_kind == "test-double" and Path(out_dir).resolve() == DEFAULT_RESULTS_DIR.resolve():
        raise NotePilotError("Test-double results may not be written to the real results folder")
    runner = runner or run_worker

    started = datetime.now(UTC)
    report: dict[str, Any] = {
        "report_schema": "bench-1",
        "result_kind": result_kind,
        "provider": "local-whisper",
        "cache_used": False,
        "audio_variant": variant,
        "passes_per_item": passes,
        "dataset": {"id": manifest.dataset_id, "version": manifest.version,
                    "reference_verified_by": manifest.reference_verified_by, "manifest": manifest_path.name},
        "started_at": started.isoformat(),
        "machine": machine_info(settings),
        "note": "Model confidence values are recorded as metadata only and are not calibrated probabilities.",
        "models": [],
    }

    for size in model_sizes:  # one model at a time; each item in a fresh worker process
        model_info = load_model_info(settings, size)
        model_report: dict[str, Any] = {"model_size": size, "repo_id": model_info["repo_id"],
                                        "revision": model_info["revision"], "items": []}
        for item in manifest.items:
            row: dict[str, Any] = {"item": item.id, "categories": item.categories}
            try:
                media = validate_media(base / item.audio, settings)
                row["audio_duration_seconds"] = media.duration_seconds
                canonical = to_canonical_wav(base / item.audio,
                                             settings.work_dir / media.sha256[:16] / "audio_16k_mono.wav", settings)
                audio = _variant_audio(canonical, variant, settings)
                cfg = LocalWhisperConfig(model_size=size, language=item.language, **(config_overrides or {}))
                row["config"] = cfg.model_dump()
                row["free_ram_gb_before"] = round(check_free_memory(size), 2) if runner is run_worker else None
                result = runner({"model_path": str(model_dir(settings, size).resolve()),
                                 "audio_path": str(audio.resolve()), "config": cfg.model_dump(), "passes": passes})
                d = media.duration_seconds
                load = result.get("load_seconds")
                row["load_seconds"] = load
                row["passes"] = []
                for p in result.get("passes", []):
                    t = p["transcribe_seconds"]
                    row["passes"].append({
                        "run_kind": p["run_kind"],
                        "transcribe_seconds": t,
                        "rtf": round(t / d, 4),
                        "rtf_including_load": round((t + (load or 0)) / d, 4) if p["run_kind"] == "cold" else None,
                    })
                row["warm_output_identical_to_cold"] = result.get("warm_identical")
                row["memory_mb"] = result.get("memory")
                row["warnings"] = result.get("warnings", [])
                row["detected_language"] = (result.get("info") or {}).get("language")
                row["scores"] = _score(item, base, result.get("segments", []))
                row["status"] = "ok"
                _save_transcript(out_dir, started, size, variant, item.id, result.get("segments", []), result_kind)
            except (InsufficientMemoryError, ProviderError, NotePilotError, OSError) as exc:
                row["status"] = "error"
                row["error"] = f"{type(exc).__name__}: {str(exc)[:400]}"
            model_report["items"].append(row)
        model_report["pooled"] = _pooled(model_report["items"])
        report["models"].append(model_report)

    report["finished_at"] = datetime.now(UTC).isoformat()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    host = platform.node().split(".")[0] or "host"
    stem = f"{started.strftime('%Y%m%dT%H%M%SZ')}-{result_kind}-{host}-{'-'.join(model_sizes)}-{variant}"
    json_path, md_path = out_dir / f"{stem}.json", out_dir / f"{stem}.md"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    md_path.write_text(render_report(report), encoding="utf-8")
    return json_path, md_path


def _save_transcript(out_dir: Path, started: datetime, size: str, variant: str, item_id: str,
                     segments: list[dict[str, Any]], result_kind: str) -> None:
    folder = Path(out_dir) / "transcripts" / f"{started.strftime('%Y%m%dT%H%M%SZ')}-{result_kind}-{size}-{variant}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{item_id}.txt").write_text(" ".join(s["text"].strip() for s in segments).strip() + "\n",
                                           encoding="utf-8")
    (folder / f"{item_id}.segments.json").write_text(json.dumps(segments, indent=2), encoding="utf-8")


def _pooled(rows: list[dict[str, Any]]) -> dict[str, Any]:
    ok = [r for r in rows if r.get("status") == "ok"]
    errs = refs = 0
    term_found = term_expected = 0
    for r in ok:
        w = r["scores"].get("normalised_wer")
        if w:
            errs += w["substitutions"] + w["deletions"] + w["insertions"]
            refs += w["reference_words"]
        t = r["scores"].get("terms")
        if t:
            term_found += t["found"]
            term_expected += t["expected"]
    audio = sum(r["audio_duration_seconds"] for r in ok)

    def _total(kind: str) -> float:
        return sum(p["transcribe_seconds"] for r in ok for p in r["passes"] if p["run_kind"] == kind)

    return {
        "items_ok": len(ok),
        "items_failed": len(rows) - len(ok),
        "pooled_normalised_wer": round(errs / refs, 6) if refs else None,
        "pooled_term_recall": round(term_found / term_expected, 6) if term_expected else None,
        "total_audio_seconds": round(audio, 3),
        "cold_rtf": round(_total("cold") / audio, 4) if audio else None,
        "warm_rtf": round(_total("warm") / audio, 4) if audio and _total("warm") else None,
        "max_peak_tree_mb": max((r["memory_mb"].get("parent_sampled_peak_tree_mb") or 0 for r in ok), default=None),
        "max_os_peak_mb": max((r["memory_mb"].get("os_peak_mb") or 0 for r in ok), default=None),
    }


def _fmt(v: Any, pct: bool = False) -> str:
    if v is None:
        return "n/a"
    return f"{v * 100:.1f}%" if pct else str(v)


def render_report(report: dict[str, Any]) -> str:
    m = report["machine"]
    lines = [
        f"# Transcription benchmark ({report['result_kind']})",
        "",
        (f"- Dataset: {report['dataset']['id']} v{report['dataset']['version']} "
        f"(references verified by {report['dataset']['reference_verified_by']})"),
        (f"- Machine: {m.get('platform')} | {m.get('processor')} | {m.get('cpu_physical_cores')} cores / "
        f"{m.get('cpu_logical_cores')} threads | RAM {m.get('ram_total_gb')} GB "
        f"({m.get('ram_available_gb_at_start')} GB free at start)"),
        f"- Packages: {m.get('packages')}",
        (f"- Audio variant: {report['audio_variant']}; cache used: {report['cache_used']}; "
        f"passes per item: {report['passes_per_item']} (cold, then warm)"),
        f"- {report['note']}",
        "",
    ]
    for model in report["models"]:
        pooled = model["pooled"]
        lines += [
            f"## {model['model_size']} ({model['repo_id']}@{model['revision'][:12]})",
            "",
            (f"Pooled normalised WER {_fmt(pooled['pooled_normalised_wer'], True)}, term recall "
            f"{_fmt(pooled['pooled_term_recall'], True)}, cold RTF {_fmt(pooled['cold_rtf'])}, warm RTF "
            f"{_fmt(pooled['warm_rtf'])}, max peak memory {_fmt(pooled['max_peak_tree_mb'])} MB "
            f"(worker tree, sampled) / {_fmt(pooled['max_os_peak_mb'])} MB (OS peak). "
            f"Items ok {pooled['items_ok']}, failed {pooled['items_failed']}."),
            "",
            ("| Item | Audio s | Load s | Cold s | Warm s | Cold RTF (incl. load) | Warm RTF | Raw WER | Norm WER | "
            "Terms | TS err mean s | Halluc. words | Missing regions | Peak MB | After release MB | Warnings | Status |"),
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for r in model["items"]:
            if r.get("status") != "ok":
                lines.append(f"| {r['item']} | {_fmt(r.get('audio_duration_seconds'))} | | | | | | | | | | | | | | | "
                             f"error: {r.get('error', '')[:120]} |")
                continue
            s = r["scores"]
            cold = next((p for p in r["passes"] if p["run_kind"] == "cold"), {})
            warm = next((p for p in r["passes"] if p["run_kind"] == "warm"), {})
            terms = s.get("terms")
            sr = s.get("speech_regions")
            ts = s.get("timestamps")
            lines.append(
                f"| {r['item']} | {r['audio_duration_seconds']} | {_fmt(r['load_seconds'])} | "
                f"{_fmt(cold.get('transcribe_seconds'))} | {_fmt(warm.get('transcribe_seconds'))} | "
                f"{_fmt(cold.get('rtf'))} ({_fmt(cold.get('rtf_including_load'))}) | {_fmt(warm.get('rtf'))} | "
                f"{_fmt((s.get('raw_wer') or {}).get('wer'), True)} | "
                f"{_fmt((s.get('normalised_wer') or {}).get('wer'), True)} | "
                f"{(str(terms['found']) + '/' + str(terms['expected'])) if terms else 'n/a'} | "
                f"{_fmt(ts.get('mean_abs_error_seconds')) if ts else 'n/a'} | "
                f"{sr['hallucinated_words'] if sr else 'n/a'} | "
                f"{(str(sr['missing_regions']) + '/' + str(sr['reference_regions'])) if sr else 'n/a'} | "
                f"{_fmt(r['memory_mb'].get('parent_sampled_peak_tree_mb'))} | "
                f"{_fmt(r['memory_mb'].get('rss_after_release_mb'))} | {len(r['warnings'])} | ok |"
            )
        lines.append("")
    lines.append("Results apply only to the machine listed above. RTF = processing time / audio duration "
                 "(below 1.0 is faster than real time).")
    return "\n".join(lines) + "\n"
