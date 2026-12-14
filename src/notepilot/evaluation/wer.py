"""Word and character error rate with documented text normalisation.

Normalisation (NORMALISATION_ID "norm-1"), applied identically to reference
and hypothesis:
1. Unicode NFKC, lower case.
2. Curly quotes to straight; hyphens, en/em dashes and slashes to spaces.
3. Remove punctuation except apostrophes inside words (don't, team's).
4. Collapse whitespace.
Numbers are NOT normalised ("5" vs "five" counts as an error). Change the ID
when this changes, and never compare scores across different IDs.

Alignment uses jiwer (Apache-2.0, RapidFuzz backend) so hour-long transcripts
are scored quickly.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

import jiwer

from notepilot.schemas import Transcript, WerResult

NORMALISATION_ID = "norm-1"
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})
_SPLITTERS = re.compile(r"[-‐-―/]+")
_NON_WORD = re.compile(r"[^\w\s']+")
_EDGE_APOSTROPHE = re.compile(r"(?<!\w)'|'(?!\w)")
_SPACES = re.compile(r"\s+")


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower().translate(_QUOTES)
    text = _SPLITTERS.sub(" ", text)
    text = _NON_WORD.sub(" ", text)
    text = _EDGE_APOSTROPHE.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


def compute_wer(reference: str, hypothesis: str) -> WerResult:
    ref, hyp = normalise(reference), normalise(hypothesis)
    if not ref:
        raise ValueError("Reference transcript is empty after normalisation")
    out = jiwer.process_words(ref, hyp if hyp else "")
    cer = jiwer.cer(ref, hyp if hyp else "")
    return WerResult(
        wer=round(float(out.wer), 6),
        cer=round(float(cer), 6),
        hits=out.hits,
        substitutions=out.substitutions,
        deletions=out.deletions,
        insertions=out.insertions,
        reference_words=len(ref.split()),
        hypothesis_words=len(hyp.split()) if hyp else 0,
        normalisation=NORMALISATION_ID,
    )


def load_text(path: Path) -> str:
    """Read plain text, or the text of a NotePilot transcript JSON."""
    path = Path(path)
    raw = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".json":
        data = json.loads(raw)
        if isinstance(data, dict) and "segments" in data:
            return Transcript.model_validate(data).text
        raise ValueError(f"{path.name} is JSON but not a NotePilot transcript")
    return raw
