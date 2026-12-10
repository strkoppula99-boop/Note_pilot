"""ISS-010 regression test: preprocessing and upload copies keep the timeline."""

import json

from notepilot.evaluation.audio_integrity import make_marker_source, run_integrity


def test_timeline_preserved_for_all_sources_and_variants(settings, tmp_path):
    # A structured signal (tone bursts) stands in for a real recording: a steady tone
    # has a flat envelope and no measurable lag.
    real = make_marker_source(tmp_path, "mp3_128k", settings)
    jp, mp = run_integrity(settings, tmp_path / "out", real_input=real)
    report = json.loads(jp.read_text())
    rows = report["marker_results"]
    assert len(rows) == 12  # 4 source formats x 3 variants
    for r in rows:
        assert r["markers_found"] == r["markers_expected"], r
        assert r["max_abs_offset_ms"] < 1.0, r  # within one 16 kHz sample plus codec rise
        assert r["extra_onsets"] == 0, r
        assert abs(r["duration_error_ms"]) < 50, r
    real_rows = {r["variant"]: r for r in report["real_recording_results"]}
    assert real_rows["flac"]["identical_samples"] is True
    assert real_rows["flac"]["envelope_lag_ms"] == 0
    assert abs(real_rows["opus_32k"]["envelope_lag_ms"]) <= 1
    assert "ISS-010" in mp.read_text()
