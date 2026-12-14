import json

import pytest
from pydantic import ValidationError

from notepilot.errors import NotePilotError
from notepilot.evaluation import benchmark
from notepilot.evaluation.benchmark import Manifest, run_benchmark
from notepilot.evaluation.metrics import raw_wer, speech_region_analysis, term_recall, timestamp_accuracy
from notepilot.stt import worker
from tests.test_local_whisper import StandInModel, install_fake_model


# -- metrics ---------------------------------------------------------------------------------
def test_raw_wer_counts_case_and_punctuation():
    assert raw_wer("Ship it.", "ship it")["wer"] == 1.0
    assert raw_wer("", "x") is None


def test_term_recall_phrases():
    r = term_recall("We use Kubernetes and Postgres. Kubernetes again.", "we use kubernetes and post gress",
                    ["Kubernetes", "Postgres", "Razorpay"])
    assert (r["found"], r["expected"]) == (1, 3)
    assert r["absent_from_reference"] == ["Razorpay"]


def test_timestamp_accuracy():
    words = [{"text": "deploy", "start": 10.2, "end": 10.5}, {"text": "on", "start": 10.6, "end": 10.7},
             {"text": "Friday", "start": 10.8, "end": 11.2}]
    r = timestamp_accuracy(words, [{"text": "on Friday", "time": 10.5}, {"text": "Monday", "time": 3.0}])
    assert r["matched"] == 1 and r["mean_abs_error_seconds"] == pytest.approx(0.1)


def test_speech_regions_hallucination_and_missing():
    words = [{"text": "hello", "start": 1.0, "end": 1.4}, {"text": "thanks", "start": 20.0, "end": 20.5}]
    r = speech_region_analysis(words, [[0.8, 2.0], [5.0, 8.0]])
    assert r["hallucinated_words"] == 1 and r["hallucinated_text"] == "thanks"
    assert r["missing_regions"] == 1 and r["missing_seconds"] == 3.0
    silent = speech_region_analysis(words, [])
    assert silent["hallucinated_words"] == 2 and silent["reference_regions"] == 0


# -- manifest --------------------------------------------------------------------------------
def _item(**kw):
    base = {"id": "a", "audio": "tone.wav", "reference": "ref.txt", "consent": "owner recording",
            "licence": "owner", "confidential": False}
    base.update(kw)
    return base


def test_manifest_refuses_confidential_and_missing_consent():
    with pytest.raises(ValidationError, match="confidential"):
        Manifest(dataset_id="d", version="1", reference_verified_by="owner", items=[_item(confidential=True)])
    with pytest.raises(ValidationError):
        Manifest(dataset_id="d", version="1", reference_verified_by="owner", items=[_item(consent="")])


# -- benchmark run with a test double ----------------------------------------------------------
@pytest.fixture()
def dataset(tmp_path, media_dir):
    d = tmp_path / "ds"
    d.mkdir()
    (d / "tone.wav").write_bytes((media_dir / "tone.wav").read_bytes())
    (d / "ref.txt").write_text("Ship it. Ship it.", encoding="utf-8")
    manifest = {"dataset_id": "unit", "version": "1", "reference_verified_by": "test",
                "items": [_item(terms=["ship"], speech_regions=[[0.3, 1.3], [2.3, 3.0]],
                                timestamp_marks=[{"text": "ship", "time": 0.5}]),
                          _item(id="silent", reference=None, speech_regions=[])]}
    (d / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return d / "manifest.json"


def _runner(request):
    out = worker.run(request, model_factory=StandInModel)
    out["memory"]["parent_sampled_peak_tree_mb"] = 100.0
    return out


def test_benchmark_test_double_report(settings, dataset, tmp_path):
    install_fake_model(settings)
    jp, mp = run_benchmark(dataset, ["base"], settings, out_dir=tmp_path / "out", runner=_runner)
    report = json.loads(jp.read_text())
    assert report["result_kind"] == "test-double" and report["cache_used"] is False
    assert "test-double" in jp.name
    rows = report["models"][0]["items"]
    first, silent = rows
    assert first["status"] == "ok" and [p["run_kind"] for p in first["passes"]] == ["cold", "warm"]
    assert first["scores"]["normalised_wer"]["wer"] == 0.0
    assert first["scores"]["raw_wer"]["wer"] > 0  # case/punctuation differ
    assert first["scores"]["terms"]["found"] == 2
    assert first["scores"]["timestamps"]["matched"] == 1
    assert silent["scores"]["normalised_wer"] is None
    assert silent["scores"]["speech_regions"]["hallucinated_words"] == 4  # stand-in always "speaks"
    assert report["models"][0]["pooled"]["pooled_normalised_wer"] == 0.0
    assert "| a |" in mp.read_text()
    assert (tmp_path / "out" / "transcripts").exists()


def test_test_double_cannot_write_to_real_results(settings, dataset, monkeypatch, tmp_path):
    install_fake_model(settings)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(NotePilotError, match="Test-double"):
        run_benchmark(dataset, ["base"], settings, out_dir=benchmark.DEFAULT_RESULTS_DIR, runner=_runner)


def test_benchmark_missing_model_is_reported(settings, dataset, tmp_path):
    from notepilot.errors import ModelNotInstalledError

    with pytest.raises(ModelNotInstalledError):
        run_benchmark(dataset, ["base"], settings, out_dir=tmp_path / "out", runner=_runner)


def test_manifest_and_reference_with_utf8_bom_are_accepted(settings, dataset, tmp_path):
    """Windows PowerShell 5.1 `Set-Content -Encoding utf8` and older Notepad write a BOM."""
    d = dataset.parent
    for name in ("manifest.json", "ref.txt"):
        (d / name).write_bytes(b"\xef\xbb\xbf" + (d / name).read_bytes())
    install_fake_model(settings)
    jp, _ = run_benchmark(dataset, ["base"], settings, out_dir=tmp_path / "out", runner=_runner)
    first = json.loads(jp.read_text())["models"][0]["items"][0]
    assert first["scores"]["normalised_wer"]["wer"] == 0.0


def test_wer_load_text_strips_utf8_bom(tmp_path):
    from notepilot.evaluation.wer import load_text

    p = tmp_path / "ref.txt"
    p.write_bytes(b"\xef\xbb\xbfShip it")
    assert load_text(p) == "Ship it"
