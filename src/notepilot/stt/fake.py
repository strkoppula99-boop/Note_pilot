"""Deterministic offline provider for tests and demos.

- With a `script`, it returns exactly that text, spread evenly over the
  audio duration, so WER and timestamp handling can be tested exactly.
- Without a script, it derives pseudo-words from the audio's SHA-256, so the
  same audio always yields the same transcript and different audio differs.

It never touches the network and is not a speech recogniser.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from notepilot.hashing import sha256_file
from notepilot.schemas import TranscriptionOptions, Word
from notepilot.stt.base import ProviderResult, RawSegment, SpeechToTextProvider

_VOCAB = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet", "kilo", "lima", "mike", "november", "oscar", "papa", "quebec", "romeo", "sierra", "tango", "uniform", "victor", "whiskey", "xray", "yankee", "zulu", "meeting", "action", "decision", "deadline", "owner", "review"]
WORDS_PER_SECOND = 2.0
WORDS_PER_SEGMENT = 12


class FakeProvider(SpeechToTextProvider):
    name = "fake"
    is_cloud = False
    default_model = "fake-deterministic-1"

    def __init__(self, script: str | None = None):
        self.script = script

    def _words(self, audio_path: Path, duration: float) -> list[str]:
        if self.script is not None:
            return self.script.split()
        seed = bytes.fromhex(sha256_file(audio_path))
        count = max(1, int(duration * WORDS_PER_SECOND))
        stream = b""
        counter = 0
        while len(stream) < count:
            stream += hashlib.sha256(seed + counter.to_bytes(4, "big")).digest()
            counter += 1
        return [_VOCAB[b % len(_VOCAB)] for b in stream[:count]]

    def transcribe(
        self, audio_path: Path, duration_seconds: float, options: TranscriptionOptions
    ) -> ProviderResult:
        tokens = self._words(audio_path, duration_seconds)
        step = duration_seconds / max(len(tokens), 1)
        words = [
            Word(text=t, start=round(i * step, 3), end=round((i + 1) * step, 3), confidence=1.0)
            for i, t in enumerate(tokens)
        ]
        segments = []
        for i in range(0, len(words), WORDS_PER_SEGMENT):
            chunk = words[i : i + WORDS_PER_SEGMENT]
            segments.append(
                RawSegment(
                    start=chunk[0].start,
                    end=chunk[-1].end,
                    text=" ".join(w.text for w in chunk),
                    words=chunk,
                )
            )
        return ProviderResult(
            model=self.resolve_model(options),
            segments=segments,
            language=options.language or "en",
            billed_audio_seconds=0.0,
            request_count=0,
            raw_response={"provider": "fake", "word_count": len(words)},
        )
