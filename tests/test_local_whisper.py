"""Local provider, worker and model-manager tests. No real model is downloaded:
a stand-in model object replaces faster_whisper.WhisperModel."""

import json
import subprocess
import sys
from dataclasses import replace
from types import SimpleNamespace

import pytest

from notepilot import localmodels
from notepilot.errors import InsufficientMemoryError, ModelNotInstalledError, NotePilotError, ProviderError
from notepilot.hashing import sha256_file
from notepilot.ledger import Ledger
from notepilot.pipeline import transcribe_file
from notepilot.schemas import TranscriptionOptions
from notepilot.stt import local_whisper, worker, worker_client
from notepilot.stt.local_whisper import BASELINE_CONFIG_ID, LocalWhisperConfig, LocalWhisperProvider
from notepilot.stt.registry import build_provider

REV = "0123456789abcdef0123456789abcdef01234567"


def install_fake_model(settings, size="base"):
    d = localmodels.model_dir(settings, size)
    d.mkdir(parents=True)
    files = []
    for name in localmodels.REQUIRED_FILES:
        (d / name).write_bytes(name.encode() * 10)
        files.append({"name": name, "bytes": (d / name).stat().st_size, "sha256": sha256_file(d / name)})
    info = {"size": size, "repo_id": f"Systran/faster-whisper-{size}", "revision": REV, "licence": "MIT",
            "files": files, "total_bytes": sum(f["bytes"] for f in files), "downloaded_at": "2026-12-10T00:00:00+00:00"}
    (d / localmodels.MODEL_INFO_FILE).write_text(json.dumps(info), encoding="utf-8")
    return d


class StandInModel:
    """Mimics WhisperModel: transcribe() returns a lazy generator + info."""

    instances = 0

    def __init__(self, path, **kwargs):
        StandInModel.instances += 1
        self.kwargs = kwargs
        self.consumed = 0

    def transcribe(self, audio, **kwargs):
        self.transcribe_kwargs = kwargs
        words = [SimpleNamespace(word=" Ship", start=0.5, end=0.9, probability=0.9),
                 SimpleNamespace(word=" it", start=0.95, end=1.1, probability=0.8)]

        def gen():
            for i in range(2):
                self.consumed += 1
                yield SimpleNamespace(start=0.4 + i * 2, end=1.2 + i * 2, text=" Ship it", avg_logprob=-0.2,
                                      no_speech_prob=0.01, compression_ratio=1.1, temperature=0.0,
                                      words=[SimpleNamespace(**{**vars(w), "start": w.start + i * 2,
                                                                "end": w.end + i * 2}) for w in words])

        return gen(), SimpleNamespace(language="en", language_probability=0.99, duration=3.0, duration_after_vad=3.0)


def _request(cfg=None, passes=2):
    return {"model_path": "/models/base", "audio_path": "/a.wav",
            "config": (cfg or LocalWhisperConfig()).model_dump(), "passes": passes}


# -- worker ---------------------------------------------------------------------------
def test_worker_consumes_generator_and_reports_cold_and_warm():
    holder = {}

    def factory(path, **kw):
        holder["m"] = StandInModel(path, **kw)
        return holder["m"]

    out = worker.run(_request(), model_factory=factory)
    assert out["status"] == "ok"
    assert [p["run_kind"] for p in out["passes"]] == ["cold", "warm"]
    assert holder["m"].consumed == 4  # both passes fully consumed
    assert out["warm_identical"] is True
    assert holder["m"].kwargs == {"device": "cpu", "compute_type": "int8",
                                  "cpu_threads": LocalWhisperConfig().cpu_threads, "local_files_only": True}
    kw = holder["m"].transcribe_kwargs
    assert kw["temperature"] == 0.0 and kw["beam_size"] == 5 and kw["word_timestamps"] is True
    assert kw["vad_filter"] is False and kw["initial_prompt"] is None
    assert {"rss_after_load_mb", "rss_after_release_mb", "os_peak_mb"} <= set(out["memory"])
    assert out["segments"][0]["words"][0]["text"] == " Ship"


@pytest.mark.parametrize("exc, status", [
    (MemoryError(), "insufficient_memory"),
    (RuntimeError("Failed to allocate memory for buffer"), "insufficient_memory"),
    (RuntimeError("Unable to open file 'model.bin'"), "error"),
])
def test_worker_failure_classification(exc, status):
    def factory(path, **kw):
        raise exc

    out = worker.run(_request(), model_factory=factory)
    assert out["status"] == status and out["passes"] == []


def test_worker_blocks_network_in_subprocess():
    code = ("from notepilot.stt.worker import _block_network; _block_network(); import socket\n"
            "try:\n socket.create_connection(('example.com', 80))\nexcept OSError as e:\n print('BLOCKED', e)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=False)
    assert "BLOCKED" in out.stdout and "network access is disabled" in out.stdout


def test_worker_client_reports_failure_from_real_subprocess(tmp_path):
    # Real child process, real faster-whisper import, model path missing -> clean ProviderError
    req = _request(passes=1)
    req["model_path"] = str(tmp_path / "missing-model")
    with pytest.raises(ProviderError, match="Local transcription failed"):
        worker_client.run_worker(req, timeout_seconds=120)


def test_free_memory_precheck(monkeypatch):
    monkeypatch.setattr(worker_client, "available_ram_gb", lambda: 0.8)
    with pytest.raises(InsufficientMemoryError, match="smaller model 'base'"):
        worker_client.check_free_memory("small")
    monkeypatch.setattr(worker_client, "available_ram_gb", lambda: 4.0)
    assert worker_client.check_free_memory("small") == 4.0


# -- model manager ----------------------------------------------------------------------
def test_missing_model_error_names_download_command(settings):
    with pytest.raises(ModelNotInstalledError, match="notepilot models download base --yes"):
        localmodels.load_model_info(settings, "base")


def test_installed_model_loads_and_verifies(settings):
    install_fake_model(settings)
    assert localmodels.load_model_info(settings, "base")["revision"] == REV
    assert localmodels.verify_model(settings, "base")["repo_id"] == "Systran/faster-whisper-base"


def test_changed_model_file_detected(settings):
    d = install_fake_model(settings)
    (d / "model.bin").write_bytes(b"different length content")
    with pytest.raises(ModelNotInstalledError, match="incomplete or changed"):
        localmodels.load_model_info(settings, "base")


def test_hash_mismatch_detected(settings):
    d = install_fake_model(settings)
    data = (d / "config.json").read_bytes()
    (d / "config.json").write_bytes(bytes([data[0] ^ 1]) + data[1:])  # same size, different content
    with pytest.raises(ModelNotInstalledError, match="Hash mismatch"):
        localmodels.verify_model(settings, "base")


def test_unapproved_and_unconfirmed_downloads_refused(settings):
    with pytest.raises(NotePilotError, match="not been approved"):
        localmodels.download_model(settings, "small", confirmed=True, plan={})
    with pytest.raises(NotePilotError, match="not confirmed"):
        localmodels.download_model(settings, "base", confirmed=False, plan={"repo_id": "x"})
    assert not localmodels.model_dir(settings, "base").exists()


def test_catalog_approval_state():
    assert localmodels.CATALOG["base"].approved is True
    assert localmodels.CATALOG["small"].approved is False
    assert localmodels.CATALOG["tiny"].approved is False


# -- provider -----------------------------------------------------------------------------
def _fake_worker(calls):
    def runner(request):
        calls.append(request)
        out = worker.run(request, model_factory=StandInModel)
        out["memory"]["parent_sampled_peak_tree_mb"] = 123.0
        return out

    return runner


def test_provider_is_local_and_records_configuration(settings, media_dir, monkeypatch):
    install_fake_model(settings)
    calls = []
    monkeypatch.setattr(local_whisper, "run_worker", _fake_worker(calls))
    monkeypatch.setattr(local_whisper, "check_free_memory", lambda size: 8.0)
    provider = build_provider("local-whisper", settings=settings)
    assert isinstance(provider, LocalWhisperProvider) and provider.is_cloud is False
    assert provider.max_upload_bytes is None  # canonical WAV, never a lossy copy

    result = transcribe_file(media_dir / "tone.wav", provider, settings, Ledger(settings.ledger_path))
    t = result.transcript
    assert t.schema_version == "1.1.0"
    assert t.provider_run.model == f"faster-whisper-base@{REV[:12]}"
    assert t.provider_run.upload_format == "wav_pcm16_16k"
    cfg = t.provider_run.engine_config
    assert cfg["config_id"] == BASELINE_CONFIG_ID and cfg["revision"] == REV
    assert cfg["device"] == "cpu" and cfg["compute_type"] == "int8" and cfg["initial_prompt"] is None
    assert [s.text for s in t.segments] == ["Ship it", "Ship it"]
    assert all(w.end <= t.duration_seconds for s in t.segments for w in s.words)
    assert calls[0]["audio_path"].endswith("audio_16k_mono.wav")

    again = transcribe_file(media_dir / "tone.wav", provider, settings, Ledger(settings.ledger_path))
    assert again.cache_hit and len(calls) == 1


def test_prompt_changes_config_id_and_cache_key(settings, media_dir, monkeypatch):
    install_fake_model(settings)
    calls = []
    monkeypatch.setattr(local_whisper, "run_worker", _fake_worker(calls))
    monkeypatch.setattr(local_whisper, "check_free_memory", lambda size: 8.0)
    provider = LocalWhisperProvider(settings)
    ledger = Ledger(settings.ledger_path)
    transcribe_file(media_dir / "tone.wav", provider, settings, ledger)
    r = transcribe_file(media_dir / "tone.wav", provider, settings, ledger, TranscriptionOptions(prompt="Kubernetes"))
    assert not r.cache_hit and len(calls) == 2
    assert r.transcript.provider_run.engine_config["config_id"] == BASELINE_CONFIG_ID + "+prompt"


def test_missing_model_fails_before_any_processing(settings, media_dir):
    with pytest.raises(ModelNotInstalledError):
        transcribe_file(media_dir / "tone.wav", LocalWhisperProvider(settings), settings, Ledger(settings.ledger_path))
    assert not settings.work_dir.exists()


def test_insufficient_memory_leaves_no_artefacts(settings, media_dir, monkeypatch):
    install_fake_model(settings)

    def oom(size):
        raise InsufficientMemoryError("Only 0.5 GB free")

    monkeypatch.setattr(local_whisper, "check_free_memory", oom)
    ledger = Ledger(settings.ledger_path)
    with pytest.raises(InsufficientMemoryError):
        transcribe_file(media_dir / "tone.wav", LocalWhisperProvider(settings), settings, ledger)
    assert not settings.cache_dir.exists() or not any(settings.cache_dir.iterdir())
    assert ledger.entries(1)[0]["status"] == "error"


def test_unknown_model_size_rejected(settings):
    with pytest.raises(NotePilotError, match="Unknown local model"):
        LocalWhisperProvider(settings).resolve_model(TranscriptionOptions(model="large-v3"))


def test_models_dir_setting(settings, tmp_path):
    s = replace(settings, models_dir=tmp_path / "m")
    assert localmodels.model_dir(s, "base") == tmp_path / "m" / "base"


# -- canonical WAV is decoded in-process (PyAV 19 incompatibility, found 2026-12-14) ------
def _write_wav(path, rate, channels, samples):
    import struct
    import wave

    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def _capture_audio_arg(tmp_path, wav):
    seen = {}

    class Recorder(StandInModel):
        def transcribe(self, audio, **kwargs):
            seen["audio"] = audio
            return super().transcribe(audio, **kwargs)

    request = {**_request(passes=1), "audio_path": str(wav)}
    out = worker.run(request, model_factory=Recorder)
    return out, seen["audio"]


def test_worker_passes_canonical_wav_as_float_samples_not_a_path(tmp_path):
    """faster-whisper 1.2.1 decodes file paths with av.open(metadata_errors=...), which
    PyAV 19 (pinned in win-py312/313.lock) rejects. Canonical audio must bypass PyAV."""
    np = pytest.importorskip("numpy")
    wav = tmp_path / "canonical.wav"
    _write_wav(wav, 16_000, 1, [0, 16384, -32768, 32767])
    out, audio = _capture_audio_arg(tmp_path, wav)
    assert out["status"] == "ok"
    assert isinstance(audio, np.ndarray) and audio.dtype == np.float32
    assert audio.tolist() == pytest.approx([0.0, 0.5, -1.0, 32767 / 32768])


def test_worker_passes_non_canonical_audio_through_as_path(tmp_path):
    wav = tmp_path / "other.wav"
    _write_wav(wav, 44_100, 2, [0, 0, 1, 1])
    _out, audio = _capture_audio_arg(tmp_path, wav)
    assert audio == str(wav)
