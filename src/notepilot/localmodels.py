"""Local model management: explicit download, provenance record, verification.

Rules (Review 006, D-26, D-28):
- Models are downloaded only by `notepilot models download <size> --yes`.
  Transcription never downloads; a missing model raises ModelNotInstalledError
  with the exact command to run.
- Models live in <project>/models/<size>/ (gitignored), not the user-profile cache.
- model-info.json records repository, resolved commit revision, file sizes and
  SHA-256 hashes, download time and licence.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from notepilot.config import Settings
from notepilot.errors import ModelNotInstalledError, NotePilotError
from notepilot.hashing import sha256_file

MODEL_INFO_FILE = "model-info.json"
REQUIRED_FILES = ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt")
ALLOW_PATTERNS = ["model.bin", "config.json", "tokenizer.json", "vocabulary.*", "preprocessor_config.json"]


@dataclass(frozen=True)
class CatalogEntry:
    size: str
    repo_id: str
    expected_download_mb: float
    licence: str
    approved: bool  # Review 006 approval state; download refuses unapproved sizes


# Sizes from the Hugging Face file listings, checked 2026-12-10.
# Approval state: Base approved by the product owner on 2026-12-10. Small and Tiny need
# separate approval; flip `approved` only when that approval is recorded in DECISION_LOG.md.
CATALOG: dict[str, CatalogEntry] = {
    "tiny": CatalogEntry("tiny", "Systran/faster-whisper-tiny", 78.2, "MIT", approved=False),
    "base": CatalogEntry("base", "Systran/faster-whisper-base", 148.0, "MIT", approved=True),
    "small": CatalogEntry("small", "Systran/faster-whisper-small", 486.0, "MIT", approved=False),
}


def catalog_entry(size: str) -> CatalogEntry:
    try:
        return CATALOG[size]
    except KeyError:
        raise NotePilotError(f"Unknown local model '{size}'. Allowed: {', '.join(CATALOG)}") from None


def model_dir(settings: Settings, size: str) -> Path:
    catalog_entry(size)
    return settings.models_dir / size


def download_command(size: str) -> str:
    return f"notepilot models download {size} --yes"


def load_model_info(settings: Settings, size: str) -> dict[str, Any]:
    """Return provenance for an installed model, or raise ModelNotInstalledError."""
    directory = model_dir(settings, size)
    info_path = directory / MODEL_INFO_FILE
    missing = [f for f in REQUIRED_FILES if not (directory / f).is_file()]
    if not info_path.is_file() or missing:
        raise ModelNotInstalledError(
            f"Local model '{size}' is not installed in {directory}. "
            f"It is never downloaded automatically. To install it (about "
            f"{catalog_entry(size).expected_download_mb:g} MB, needs approval), run: {download_command(size)}"
        )
    info = json.loads(info_path.read_text(encoding="utf-8"))
    for f in info.get("files", []):
        path = directory / f["name"]
        if not path.is_file() or path.stat().st_size != f["bytes"]:
            raise ModelNotInstalledError(
                f"Local model '{size}' is incomplete or changed ({f['name']}). "
                f"Delete {directory} and run: {download_command(size)}"
            )
    return info


def verify_model(settings: Settings, size: str) -> dict[str, Any]:
    """Full SHA-256 check of every recorded file."""
    info = load_model_info(settings, size)
    directory = model_dir(settings, size)
    bad = [f["name"] for f in info["files"] if sha256_file(directory / f["name"]) != f["sha256"]]
    if bad:
        raise ModelNotInstalledError(f"Hash mismatch in {', '.join(bad)}; re-download with {download_command(size)}")
    return info


def plan_download(size: str, revision: str | None = None) -> dict[str, Any]:
    """Ask the Hub what would be downloaded (repo, resolved revision, files, total size)."""
    entry = catalog_entry(size)
    from huggingface_hub import HfApi  # local import: only the download path needs the Hub

    meta = HfApi().model_info(entry.repo_id, revision=revision or "main", files_metadata=True)
    files = [
        {"name": s.rfilename, "bytes": int(s.size or 0)}
        for s in (meta.siblings or [])
        if any(_matches(s.rfilename, p) for p in ALLOW_PATTERNS)
    ]
    return {
        "size": size,
        "repo_id": entry.repo_id,
        "revision": meta.sha,
        "licence": entry.licence,
        "files": files,
        "total_bytes": sum(f["bytes"] for f in files),
        "expected_download_mb": entry.expected_download_mb,
    }


def _matches(name: str, pattern: str) -> bool:
    from fnmatch import fnmatch

    return fnmatch(name, pattern)


def download_model(settings: Settings, size: str, *, confirmed: bool, revision: str | None = None,
                   plan: dict[str, Any] | None = None) -> dict[str, Any]:
    entry = catalog_entry(size)
    if not entry.approved:
        raise NotePilotError(
            f"Download of '{size}' ({entry.expected_download_mb:g} MB) has not been approved. "
            "Record the product owner's approval in DECISION_LOG.md and set approved=True in localmodels.CATALOG."
        )
    plan = plan or plan_download(size, revision)
    if not confirmed:
        raise NotePilotError("Download not confirmed. Re-run with --yes after reviewing the plan above.")

    from huggingface_hub import snapshot_download

    directory = model_dir(settings, size)
    staging = directory.with_name(directory.name + ".partial")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    snapshot_download(
        repo_id=plan["repo_id"],
        revision=plan["revision"],  # pin the exact commit shown in the plan
        local_dir=str(staging),
        allow_patterns=ALLOW_PATTERNS,
    )
    files = []
    for f in plan["files"]:
        path = staging / f["name"]
        if not path.is_file():
            raise NotePilotError(f"Download incomplete: {f['name']} missing")
        files.append({"name": f["name"], "bytes": path.stat().st_size, "sha256": sha256_file(path)})
    hub_cache = staging / ".cache"
    if hub_cache.exists():
        shutil.rmtree(hub_cache)
    info = {
        "size": size,
        "repo_id": plan["repo_id"],
        "revision": plan["revision"],
        "licence": plan["licence"],
        "files": files,
        "total_bytes": sum(f["bytes"] for f in files),
        "downloaded_at": datetime.now(UTC).isoformat(),
    }
    (staging / MODEL_INFO_FILE).write_text(json.dumps(info, indent=2), encoding="utf-8")
    if directory.exists():
        shutil.rmtree(directory)
    staging.replace(directory)  # model becomes visible only when complete
    return info


def installed_models(settings: Settings) -> list[dict[str, Any]]:
    out = []
    for size, entry in CATALOG.items():
        row: dict[str, Any] = {"size": size, "repo_id": entry.repo_id,
                               "expected_download_mb": entry.expected_download_mb, "approved": entry.approved}
        try:
            info = load_model_info(settings, size)
            row.update(installed=True, revision=info["revision"], total_bytes=info["total_bytes"])
        except ModelNotInstalledError:
            row.update(installed=False)
        out.append(row)
    return out
