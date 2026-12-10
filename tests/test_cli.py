import json

import pytest

from notepilot.cli import main


@pytest.fixture()
def run(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    def _run(*argv):
        code = main(["--data-dir", str(tmp_path / "data"), *argv])
        out = capsys.readouterr()
        return code, out.out, out.err

    return _run


def test_validate(run, media_dir):
    code, out, _ = run("validate", str(media_dir / "tone.wav"))
    assert code == 0 and json.loads(out)["file_name"] == "tone.wav"


def test_validate_invalid_exit_code(run, media_dir):
    code, _, err = run("validate", str(media_dir / "corrupt.mp3"))
    assert code == 2 and "could not be decoded" in err


def test_transcribe_fake_writes_outputs_and_caches(run, media_dir, tmp_path):
    script = tmp_path / "script.txt"
    script.write_text("we will ship on friday", encoding="utf-8")
    code, out, _ = run("transcribe", str(media_dir / "tone.wav"), "--fake-text", str(script),
                       "--out", str(tmp_path / "out"))
    assert code == 0 and out.startswith("Transcribed")
    assert (tmp_path / "out" / "tone.transcript.json").exists()
    assert (tmp_path / "out" / "tone.transcript.md").exists()

    code, out, _ = run("transcribe", str(media_dir / "tone.wav"), "--fake-text", str(script),
                       "--out", str(tmp_path / "out"))
    assert code == 0 and out.startswith("Cache hit")

    ref = tmp_path / "ref.txt"
    ref.write_text("We will ship on Friday.", encoding="utf-8")
    code, out, _ = run("wer", "--ref", str(ref), "--hyp", str(tmp_path / "out" / "tone.transcript.json"), "--json")
    assert code == 0 and json.loads(out)["wer"] == 0


def test_groq_without_consent_exit_3(run, media_dir):
    code, _, err = run("transcribe", str(media_dir / "tone.wav"), "--provider", "groq")
    assert code == 3 and "--allow-cloud" in err


def test_groq_with_consent_but_no_key_exit_5(run, media_dir):
    code, _, err = run("transcribe", str(media_dir / "tone.wav"), "--provider", "groq", "--allow-cloud")
    assert code == 5 and "GROQ_API_KEY" in err


def test_ledger_and_providers(run, media_dir):
    run("transcribe", str(media_dir / "tone.wav"))
    code, out, _ = run("ledger", "--json", "--recent", "5")
    data = json.loads(out)
    assert code == 0 and data["summary"][0]["provider"] == "fake" and len(data["recent"]) == 1
    code, out, _ = run("providers")
    assert code == 0 and "7200 audio s/h" in out and "28800 audio s/day" in out


def test_local_whisper_without_model_exit_8(run, media_dir):
    code, _, err = run("transcribe", str(media_dir / "tone.wav"), "--provider", "local-whisper", "--model", "base")
    assert code == 8 and "notepilot models download base --yes" in err


def test_models_list_and_unapproved_download(run):
    code, out, _ = run("models", "list")
    assert code == 0 and "approved=True" in out and "not installed" in out
    code, _, err = run("models", "download", "small", "--yes")
    assert code == 1 and "not been approved" in err


def test_sysinfo(run):
    code, out, _ = run("sysinfo")
    assert code == 0 and "packages" in json.loads(out)
