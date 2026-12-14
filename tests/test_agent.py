"""Desktop app flow with real tkinter windows and stand-ins for devices, Whisper and the LLM."""

import json
import time

import pytest

tk = pytest.importorskip("tkinter")

from notepilot.meeting import agent as agent_mod
from notepilot.meeting import session
from notepilot.meeting.detect import MicUser
from notepilot.stt.fake import FakeProvider
from tests.test_meeting import _tone_wav

TEAMS = MicUser("ms-teams", "Microsoft Teams", "ms-teams")


class FakeRecorder:
    def __init__(self, folder):
        from notepilot.meeting.recorder import RecordingInfo, TrackState

        self.folder = folder
        self.info = RecordingInfo(folder=folder, started_at=time.time(),
                                  tracks={n: TrackState(n) for n in ("mic", "system")})

    def start(self):
        pass

    def elapsed(self):
        return time.time() - self.info.started_at

    def stop(self):
        _tone_wav(self.folder / "mic.wav", 1.5, 0.3)
        self.info.stopped_at = time.time()
        return self.info


@pytest.fixture()
def app(tmp_path, monkeypatch, settings):
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"no display: {exc}")
    root.withdraw()
    monkeypatch.setenv("NOTEPILOT_MEETINGS_DIR", str(tmp_path / "meetings"))
    monkeypatch.setattr(agent_mod, "DualRecorder", FakeRecorder)
    monkeypatch.setattr(agent_mod, "start_web", lambda s: None)
    monkeypatch.setattr(agent_mod.CallWatcher, "start", lambda self: None)
    monkeypatch.setattr(agent_mod, "END_GRACE_SECONDS", 1)
    answer = {"title": "Team call", "summary": ["ok"], "key_points": [], "decisions": [], "action_items": [],
              "open_questions": []}

    def process(folder, settings_, progress, language):
        return session.process_meeting(folder, settings, provider=FakeProvider(script="hello team"),
                                       chat=lambda m, s: json.dumps(answer), progress=progress)

    monkeypatch.setattr(agent_mod, "process_meeting", process)
    a = agent_mod.Agent(root, settings, "en")
    yield a, root
    # Let any notes thread finish first: if it held the last reference to the Agent, Tk objects
    # would be freed on that thread and Tcl aborts the process (Windows fatal exception 0x80000003).
    deadline = time.time() + 30
    while a.busy and time.time() < deadline:
        pump(root, 0.1)
    root.destroy()


def pump(root, seconds):
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        time.sleep(0.02)


def test_detect_ask_record_autostop_notes(app, tmp_path):
    a, root = app
    a.events.put(("start", TEAMS))
    pump(root, 0.5)
    assert a.prompt is not None and a.recorder is None  # asked, not recording yet
    a._start_recording(TEAMS)
    assert a.recorder is not None and a.bar is not None and a.prompt is None
    a.events.put(("stop", TEAMS))  # call app released the mic
    pump(root, 2.0)               # grace period (1 s in test) runs out
    assert a.recorder is None
    deadline = time.time() + 30
    while a.busy and time.time() < deadline:
        pump(root, 0.2)
    meetings = session.list_meetings(tmp_path / "meetings")
    assert meetings[0]["status"] == "ready" and meetings[0]["title"] == "Team call"
    assert meetings[0]["app"] == "Microsoft Teams"
    assert "Notes ready" in a.status.cget("text")


def test_not_this_time_snoozes_until_the_app_releases_the_mic(app):
    a, root = app
    a.events.put(("start", TEAMS))
    pump(root, 0.3)
    a._snooze(TEAMS)
    a.events.put(("start", TEAMS))
    pump(root, 0.3)
    assert a.prompt is None  # not asked again during the same call
    a.events.put(("stop", TEAMS))
    a.events.put(("start", TEAMS))
    pump(root, 0.3)
    assert a.prompt is not None  # next call asks again


def test_call_resuming_during_grace_keeps_recording(app):
    a, root = app
    a._start_recording(TEAMS)
    a.events.put(("stop", TEAMS))
    pump(root, 0.3)
    assert a.end_timer is not None
    a.events.put(("start", TEAMS))
    pump(root, 1.5)
    assert a.recorder is not None and a.end_timer is None
    a._stop_recording()
