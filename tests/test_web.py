"""Local web page: request logic tested directly (no sockets; network stays blocked)."""

import json
from types import SimpleNamespace

import pytest

from notepilot import web

LOCAL = {"Host": "127.0.0.1:8765"}
POST = {**LOCAL, "X-NotePilot": "1"}


@pytest.fixture()
def app(settings):
    return web.WebApp(settings)


def body(resp):
    return json.loads(resp[2])


def test_page_and_status_are_served(app):
    status, headers, payload = app.handle("GET", "/", LOCAL, None)
    assert status == 200 and headers["Content-Type"].startswith("text/html")
    assert b"NotePilot" in payload and b"http://" not in payload.replace(b"http://{HOST}", b"")  # no external assets
    s = body(app.handle("GET", "/api/status", LOCAL, None))
    assert s["providers"] == ["local-whisper", "fake"]
    assert {m["size"] for m in s["models"]} == {"tiny", "base", "small"}


@pytest.mark.parametrize("host", ["evil.example", "192.168.1.5:8765", ""])
def test_non_localhost_host_is_refused(app, host):
    assert app.handle("GET", "/api/status", {"Host": host}, None)[0] == 403


def test_post_without_custom_header_is_refused(app, media_dir):
    resp = app.handle("POST", "/api/transcribe?provider=fake&filename=tone.wav", LOCAL,
                      (media_dir / "tone.wav").read_bytes())
    assert resp[0] == 403


def test_fake_transcription_round_trip_and_upload_removed(app, settings, media_dir):
    resp = app.handle("POST", "/api/transcribe?provider=fake&filename=tone.wav&language=en", POST,
                      (media_dir / "tone.wav").read_bytes())
    assert resp[0] == 200, resp[2]
    data = body(resp)
    assert data["transcript"]["source"]["file_name"] == "tone.wav"
    assert data["transcript"]["provider_run"]["provider"] == "fake"
    assert data["markdown"].startswith("# Transcript")
    assert list((settings.data_dir / "uploads").iterdir()) == []  # upload deleted after the run


def test_cloud_provider_cannot_be_selected(app, media_dir):
    resp = app.handle("POST", "/api/transcribe?provider=groq&filename=tone.wav", POST,
                      (media_dir / "tone.wav").read_bytes())
    assert resp[0] == 400 and "offline providers only" in body(resp)["error"]


def test_cloud_provider_is_refused_even_if_factory_returns_one(settings, media_dir):
    app = web.WebApp(settings, provider_factory=lambda name, **kw: SimpleNamespace(is_cloud=True))
    resp = app.handle("POST", "/api/transcribe?provider=fake&filename=tone.wav", POST,
                      (media_dir / "tone.wav").read_bytes())
    assert resp[0] == 400 and "disabled" in body(resp)["error"]


@pytest.mark.parametrize("query, fragment", [
    ("provider=fake&filename=notes.txt", "Unsupported file type"),
    ("provider=fake&filename=a.wav&language=en;rm", "Language"),
])
def test_bad_parameters_are_rejected(app, query, fragment):
    resp = app.handle("POST", f"/api/transcribe?{query}", POST, b"RIFF")
    assert resp[0] == 400 and fragment in body(resp)["error"]


def test_invalid_media_is_reported_not_crashing(app, media_dir):
    resp = app.handle("POST", "/api/transcribe?provider=fake&filename=corrupt.mp3", POST,
                      (media_dir / "corrupt.mp3").read_bytes())
    assert resp[0] == 422 and body(resp)["kind"] == "InvalidMediaError"


def test_missing_local_model_is_reported(app, media_dir):
    resp = app.handle("POST", "/api/transcribe?provider=local-whisper&model=base&filename=tone.wav", POST,
                      (media_dir / "tone.wav").read_bytes())
    assert resp[0] == 422 and "not installed" in body(resp)["error"]


def test_only_one_job_at_a_time(app, media_dir):
    app._job_lock.acquire()
    try:
        resp = app.handle("POST", "/api/transcribe?provider=fake&filename=tone.wav", POST,
                          (media_dir / "tone.wav").read_bytes())
    finally:
        app._job_lock.release()
    assert resp[0] == 409


def test_wer_endpoint(app):
    resp = app.handle("POST", "/api/wer", POST, json.dumps({"reference": "ship it now", "hypothesis": "ship it"}).encode())
    assert resp[0] == 200 and body(resp)["deletions"] == 1
    assert app.handle("POST", "/api/wer", POST, b"not json")[0] == 400


@pytest.mark.parametrize("raw, expected", [
    ("C:\\Users\\me\\meeting.m4a", "meeting.m4a"),
    ("../../etc/passwd.wav", "passwd.wav"),
    ("..hidden.wav", "hidden.wav"),
    ("a<b>|c.wav", "a_b__c.wav"),
    ("", "upload"),
])
def test_safe_filename(raw, expected):
    assert web.safe_filename(raw) == expected


# -- meetings ---------------------------------------------------------------------------------
NOTES_ANSWER = {"title": "Weekly sync", "summary": ["Talked about release."], "key_points": [], "decisions": [],
                "action_items": [{"task": "Ship", "owner": None, "due": "Thursday", "evidence": ["S0001"]}],
                "open_questions": []}


@pytest.fixture()
def mapp(settings, tmp_path):
    from notepilot.stt.fake import FakeProvider

    return web.WebApp(settings, provider_factory=lambda name, **kw: FakeProvider(script="we ship on thursday"),
                      meetings_root=tmp_path / "meetings", notes_chat=lambda m, s: json.dumps(NOTES_ANSWER))


def test_notes_from_upload_then_list_view_and_audio(mapp, media_dir):
    resp = mapp.handle("POST", "/api/notes?filename=standup.wav&language=en", POST, (media_dir / "tone.wav").read_bytes())
    assert resp[0] == 200, resp[2]
    mid = body(resp)["meta"]["id"]
    listing = body(mapp.handle("GET", "/api/meetings", LOCAL, None))["meetings"]
    assert listing[0]["id"] == mid and listing[0]["title"] == "Weekly sync"
    detail = body(mapp.handle("GET", f"/api/meetings/{mid}", LOCAL, None))
    assert detail["notes"]["action_items"][0]["due"] == "Thursday"
    assert detail["transcript"][0]["speaker"] == "Speaker" and detail["has_audio"]
    full = mapp.handle("GET", f"/api/meetings/{mid}/audio", LOCAL, None)
    part = mapp.handle("GET", f"/api/meetings/{mid}/audio", {**LOCAL, "Range": "bytes=0-99"}, None)
    assert full[0] == 200 and part[0] == 206 and part[2] == full[2][:100]
    assert part[1]["Content-Range"] == f"bytes 0-99/{len(full[2])}"
    md = mapp.handle("GET", f"/api/meetings/{mid}/notes.md", LOCAL, None)
    assert md[0] == 200 and b"| Ship | - | Thursday |" in md[2]
    assert not list((mapp.meetings_root / mid).glob("upload.*"))  # uploaded original removed


@pytest.mark.parametrize("path", ["/api/meetings/..%2F..%2Fsecrets", "/api/meetings/../../etc",
                                  "/api/meetings/20261214-100000-nope", "/api/meetings/20261214-100000-x/../../a"])
def test_meeting_paths_cannot_escape_or_guess(mapp, path):
    assert mapp.handle("GET", path, LOCAL, None)[0] == 404


def test_notes_upload_rejects_bad_input(mapp):
    assert mapp.handle("POST", "/api/notes?filename=a.txt", POST, b"x")[0] == 400
    assert mapp.handle("POST", "/api/notes?filename=a.wav", POST, b"")[0] == 400
    assert mapp.handle("POST", "/api/notes?filename=a.wav", LOCAL, b"RIFF")[0] == 403
    bad = mapp.handle("POST", "/api/notes?filename=a.wav", POST, b"RIFF0000WAVEjunk")
    assert bad[0] == 422 and body(bad)["meta"]["status"] == "failed"
