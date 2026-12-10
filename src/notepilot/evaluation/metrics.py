"""Benchmark metrics beyond normalised WER (Review 006).

- raw_wer: no normalisation except whitespace splitting (case and punctuation count).
- term_recall: technical-term occurrences found in the hypothesis.
- timestamp_accuracy: hypothesis word start times vs hand-marked reference times.
- speech_region_analysis: hallucinated speech (output where the reference marks no
  speech) and missing speech (reference speech regions with no output).

Model confidence values are never used here; they are not calibrated probabilities.
"""

from __future__ import annotations

from typing import Any

import jiwer

from notepilot.evaluation.wer import normalise


def raw_wer(reference: str, hypothesis: str) -> dict[str, Any] | None:
    ref, hyp = " ".join(reference.split()), " ".join(hypothesis.split())
    if not ref:
        return None
    out = jiwer.process_words(ref, hyp)
    return {
        "wer": round(float(out.wer), 6),
        "substitutions": out.substitutions,
        "deletions": out.deletions,
        "insertions": out.insertions,
        "hits": out.hits,
        "reference_words": len(ref.split()),
    }


def _count_phrase(tokens: list[str], phrase: list[str]) -> int:
    if not phrase:
        return 0
    n = len(phrase)
    return sum(1 for i in range(len(tokens) - n + 1) if tokens[i : i + n] == phrase)


def term_recall(reference: str, hypothesis: str, terms: list[str]) -> dict[str, Any]:
    ref_tokens, hyp_tokens = normalise(reference).split(), normalise(hypothesis).split()
    per_term = []
    expected = found = 0
    for term in terms:
        phrase = normalise(term).split()
        in_ref = _count_phrase(ref_tokens, phrase)
        in_hyp = _count_phrase(hyp_tokens, phrase)
        hit = min(in_ref, in_hyp)
        expected += in_ref
        found += hit
        per_term.append({"term": term, "in_reference": in_ref, "in_hypothesis": in_hyp, "found": hit})
    return {
        "recall": round(found / expected, 6) if expected else None,
        "found": found,
        "expected": expected,
        "terms": per_term,
        "absent_from_reference": [t["term"] for t in per_term if t["in_reference"] == 0],
    }


def timestamp_accuracy(words: list[dict[str, Any]], marks: list[dict[str, Any]], window: float = 5.0) -> dict[str, Any]:
    """For each mark {text, time}, find the matching word sequence whose start is
    nearest to `time` (within `window` s) and report the absolute error."""
    tokens = [(normalise(w["text"]), float(w["start"])) for w in words]
    tokens = [(t, s) for t, s in tokens if t]
    results, errors = [], []
    for mark in marks:
        phrase = normalise(str(mark["text"])).split()
        target = float(mark["time"])
        best = None
        for i in range(len(tokens) - len(phrase) + 1):
            if [t for t, _ in tokens[i : i + len(phrase)]] == phrase:
                err = abs(tokens[i][1] - target)
                if err <= window and (best is None or err < best):
                    best = err
        results.append({"text": mark["text"], "time": target,
                        "abs_error_seconds": round(best, 3) if best is not None else None})
        if best is not None:
            errors.append(best)
    return {
        "marks": len(marks),
        "matched": len(errors),
        "mean_abs_error_seconds": round(sum(errors) / len(errors), 3) if errors else None,
        "max_abs_error_seconds": round(max(errors), 3) if errors else None,
        "details": results,
    }


def _inside(t: float, regions: list[tuple[float, float]], tol: float) -> bool:
    return any(start - tol <= t <= end + tol for start, end in regions)


def speech_region_analysis(
    words: list[dict[str, Any]], speech_regions: list[list[float]], tolerance: float = 0.5
) -> dict[str, Any]:
    """Words whose midpoint is outside every reference speech region (+/- tolerance)
    count as hallucinated. Reference regions with no word midpoint inside count as missing.
    An empty region list means the reference contains no speech (silent audio)."""
    regions = [(float(a), float(b)) for a, b in speech_regions]
    halluc = [w for w in words if not _inside((w["start"] + w["end"]) / 2, regions, tolerance)]
    mids = [(w["start"] + w["end"]) / 2 for w in words]
    missing = [r for r in regions if not any(r[0] - tolerance <= m <= r[1] + tolerance for m in mids)]
    return {
        "hallucinated_words": len(halluc),
        "hallucinated_seconds": round(sum(max(0.0, w["end"] - w["start"]) for w in halluc), 3),
        "hallucinated_text": " ".join(w["text"].strip() for w in halluc)[:500],
        "reference_regions": len(regions),
        "missing_regions": len(missing),
        "missing_seconds": round(sum(b - a for a, b in missing), 3),
        "tolerance_seconds": tolerance,
    }
