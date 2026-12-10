"""Runtime settings, read from environment variables with safe defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# Formats accepted for upload. Content is still verified with ffprobe;
# the extension check only rejects obviously wrong files early.
ALLOWED_EXTENSIONS = frozenset(
    {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".webm", ".mp4", ".mkv", ".mov"}
)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:  # pragma: no cover - defensive
        raise ValueError(f"Environment variable {name} must be an integer") from exc


@dataclass(frozen=True)
class Settings:
    data_dir: Path = field(default_factory=lambda: Path("data"))
    models_dir: Path = field(default_factory=lambda: Path("models"))
    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"
    max_file_bytes: int = 2 * 1024**3  # 2 GiB
    max_duration_seconds: float = 4 * 3600.0  # 4 hours
    min_duration_seconds: float = 0.5
    ffmpeg_timeout_seconds: float = 1800.0

    @classmethod
    def from_env(cls, data_dir: Path | None = None) -> Settings:
        return cls(
            data_dir=Path(data_dir or os.environ.get("NOTEPILOT_DATA_DIR", "data")),
            models_dir=Path(os.environ.get("NOTEPILOT_MODELS_DIR", "models")),
            ffmpeg=os.environ.get("NOTEPILOT_FFMPEG", "ffmpeg"),
            ffprobe=os.environ.get("NOTEPILOT_FFPROBE", "ffprobe"),
            max_file_bytes=_env_int("NOTEPILOT_MAX_FILE_BYTES", 2 * 1024**3),
            max_duration_seconds=float(_env_int("NOTEPILOT_MAX_DURATION_SECONDS", 4 * 3600)),
        )

    # Derived locations -------------------------------------------------
    @property
    def work_dir(self) -> Path:
        return self.data_dir / "work"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache" / "transcripts"

    @property
    def ledger_path(self) -> Path:
        return self.data_dir / "ledger.sqlite3"
