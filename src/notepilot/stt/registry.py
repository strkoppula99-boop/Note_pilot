"""Build providers by name. New adapters (e.g. faster-whisper) register here."""

from __future__ import annotations

import os

from notepilot.config import Settings
from notepilot.errors import NotePilotError
from notepilot.stt.base import SpeechToTextProvider
from notepilot.stt.fake import FakeProvider

PROVIDERS = {
    "fake": {"is_cloud": False, "description": "Deterministic offline test provider (not real speech recognition)"},
    "local-whisper": {"is_cloud": False, "description": "faster-whisper on CPU (INT8), offline; models: tiny/base/small (explicit download)"},
    "groq": {"is_cloud": True, "description": "Groq Whisper, free tier only; needs GROQ_API_KEY and --allow-cloud"},
}


def build_provider(
    name: str, *, allow_cloud: bool = False, fake_script: str | None = None, settings: Settings | None = None
) -> SpeechToTextProvider:
    if name == "fake":
        return FakeProvider(script=fake_script)
    if name == "local-whisper":
        # Local only: no network code, no cloud fallback (D-28).
        from notepilot.stt.local_whisper import LocalWhisperProvider

        return LocalWhisperProvider(settings or Settings.from_env())
    if name == "groq":
        from notepilot.stt.groq import GroqProvider

        return GroqProvider(os.environ.get("GROQ_API_KEY"), allow_cloud=allow_cloud)
    raise NotePilotError(f"Unknown provider '{name}'. Available: {', '.join(PROVIDERS)}")
