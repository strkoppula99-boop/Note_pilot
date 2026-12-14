"""Detect calls by watching which applications are using the microphone (Windows).

Primary source: the Windows audio session list. Every program recording from a microphone
has a capture session; its state is Active while it is recording. Read through the Core
Audio API (pycaw/comtypes) every 2 seconds; no admin rights, nothing is changed.
Tested 2026-12-14: a program recording from the mic appeared as Active within 3 seconds
and disappeared when it stopped.

Secondary source (some apps register only here): Windows records microphone use per application under
HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\CapabilityAccessManager\\ConsentStore\\microphone.
An application is using the microphone right now when LastUsedTimeStart is set and
LastUsedTimeStop is 0. This needs no admin rights and reads nothing but that key;
the registry is never written.

Any application counts as a call (product owner decision), except an ignore list
(NotePilot's own Python, voice typing, other recorders the user lists).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import PureWindowsPath

MIC_KEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"

# Friendly names for common call apps; anything else is shown by its executable or package name.
FRIENDLY = {
    "msteams": "Microsoft Teams", "ms-teams": "Microsoft Teams", "teams": "Microsoft Teams",
    "zoom": "Zoom", "webex": "Webex", "ciscocollabhost": "Webex", "slack": "Slack",
    "skype": "Skype", "whatsapp": "WhatsApp", "discord": "Discord", "telegram": "Telegram",
    "chrome": "Chrome (browser call)", "msedge": "Edge (browser call)", "brave": "Brave (browser call)",
    "firefox": "Firefox (browser call)", "opera": "Opera (browser call)",
}
DEFAULT_IGNORE = ("python", "pythonw", "voiceaccess", "soundrecorder", "windowssoundrecorder", "granola")


@dataclass(frozen=True)
class MicUser:
    key: str          # registry subkey name (stable identity)
    name: str         # friendly name for the pop-up
    executable: str   # executable stem or package family, lower case


def _stem(key: str) -> str:
    if "#" in key:  # NonPackaged: path with '\' replaced by '#'
        return PureWindowsPath(key.replace("#", "\\")).stem.lower()
    if key.lower().endswith(".exe"):  # process image name from an audio session
        return PureWindowsPath(key).stem.lower()
    return key.split("_")[0].split(".")[-1].lower()  # e.g. MSTeams_8wekyb3d8bbwe -> msteams


def friendly_name(key: str) -> str:
    stem = _stem(key)
    for token, name in FRIENDLY.items():
        if token in stem:
            return name
    return stem or key


def parse_entries(entries: Iterable[tuple[str, int | None, int | None]], ignore: Iterable[str] = DEFAULT_IGNORE,
                  own_exe: str | None = None) -> list[MicUser]:
    """entries: (subkey, LastUsedTimeStart, LastUsedTimeStop). Pure, for tests."""
    ignore_set = {i.lower() for i in ignore}
    own = PureWindowsPath(own_exe).stem.lower() if own_exe else None
    users = []
    for key, start, stop in entries:
        if not start or stop != 0:  # in use only while started and not yet stopped
            continue
        stem = _stem(key)
        if stem in ignore_set or (own and stem == own):
            continue
        users.append(MicUser(key=key, name=friendly_name(key), executable=stem))
    return users


def parse_sessions(sessions: Iterable[tuple[str, int, int]], ignore: Iterable[str] = DEFAULT_IGNORE,
                   own_pid: int | None = None) -> list[MicUser]:
    """sessions: (process image name, pid, state) where state 1 = Active. Pure, for tests."""
    ignore_set = {i.lower() for i in ignore}
    users: dict[str, MicUser] = {}
    for image, pid, state in sessions:
        if state != 1 or not pid or pid == own_pid:
            continue
        stem = PureWindowsPath(image).stem.lower()
        if not stem or stem in ignore_set:
            continue
        users.setdefault(stem, MicUser(key=stem, name=friendly_name(image), executable=stem))
    return list(users.values())


def read_capture_sessions() -> list[tuple[str, int, int]]:  # pragma: no cover - Windows only
    """(process image name, pid, state) for every capture session on every active microphone."""
    from ctypes import POINTER, cast

    import comtypes
    import psutil
    from pycaw.constants import DEVICE_STATE, CLSID_MMDeviceEnumerator, EDataFlow
    from pycaw.pycaw import IAudioSessionControl2, IAudioSessionManager2, IMMDeviceEnumerator

    comtypes.CoInitialize()
    out: list[tuple[str, int, int]] = []
    enumerator = comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER)
    devices = enumerator.EnumAudioEndpoints(EDataFlow.eCapture.value, DEVICE_STATE.ACTIVE.value)
    for d in range(devices.GetCount()):
        manager = cast(devices.Item(d).Activate(IAudioSessionManager2._iid_, comtypes.CLSCTX_ALL, None),
                       POINTER(IAudioSessionManager2))
        sessions = manager.GetSessionEnumerator()
        for i in range(sessions.GetCount()):
            control = sessions.GetSession(i).QueryInterface(IAudioSessionControl2)
            pid = control.GetProcessId()
            try:
                image = psutil.Process(pid).name() if pid else ""
            except psutil.Error:
                image = ""
            out.append((image, pid, control.GetState()))
    return out


def read_registry_entries() -> list[tuple[str, int | None, int | None]]:  # pragma: no cover - Windows only
    import winreg

    out: list[tuple[str, int | None, int | None]] = []

    def scan(path: str) -> None:
        try:
            root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
        except OSError:
            return
        with root:
            i = 0
            while True:
                try:
                    name = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                if name == "NonPackaged":
                    continue
                try:
                    with winreg.OpenKey(root, name) as sub:
                        start = _qword(sub, "LastUsedTimeStart")
                        stop = _qword(sub, "LastUsedTimeStop")
                except OSError:
                    continue
                out.append((name, start, stop))

    scan(MIC_KEY)
    scan(MIC_KEY + r"\NonPackaged")
    return out


def _qword(key: object, value: str) -> int | None:  # pragma: no cover - Windows only
    import winreg

    try:
        data, _ = winreg.QueryValueEx(key, value)  # type: ignore[arg-type]
        return int(data)
    except (OSError, ValueError, TypeError):
        return None


def current_mic_users(ignore: Iterable[str] = DEFAULT_IGNORE, ignore_pid: int | None = None) -> list[MicUser]:
    """Apps using a microphone now: audio sessions first, registry second, merged by executable."""
    if os.name != "nt":
        return []
    sessions = parse_sessions(read_capture_sessions(), ignore=ignore, own_pid=ignore_pid or os.getpid())
    users = {u.executable: u for u in sessions}
    for u in parse_entries(read_registry_entries(), ignore=ignore, own_exe=sys.executable):
        users.setdefault(u.executable, MicUser(key=u.executable, name=u.name, executable=u.executable))
    return list(users.values())


class CallWatcher(threading.Thread):
    """Polls microphone use; calls on_start(user) / on_stop(user) when an app starts or stops."""

    def __init__(self, on_start: Callable[[MicUser], None], on_stop: Callable[[MicUser], None],
                 interval: float = 2.0, source: Callable[[], list[MicUser]] = current_mic_users):
        super().__init__(daemon=True, name="notepilot-call-watcher")
        self.on_start, self.on_stop, self.interval, self.source = on_start, on_stop, interval, source
        self.active: dict[str, MicUser] = {}
        self._halt = threading.Event()

    def poll_once(self) -> None:
        now = {u.key: u for u in self.source()}
        for key, user in now.items():
            if key not in self.active:
                self.on_start(user)
        for key, user in self.active.items():
            if key not in now:
                self.on_stop(user)
        self.active = now

    def run(self) -> None:
        while not self._halt.is_set():
            try:
                self.poll_once()
            except Exception as exc:  # noqa: BLE001 - keep watching; a bad registry read must not end detection
                print(f"call watcher: {type(exc).__name__}: {exc}", file=sys.stderr)
            self._halt.wait(self.interval)

    def stop(self) -> None:
        self._halt.set()


class IsolatedSource:
    """Runs detection in a child process (`python -m notepilot.meeting.detect --watch`).

    Reading audio sessions goes through COM (comtypes). On 2026-12-14 a COM object released on the
    wrong thread crashed the whole app (access violation in _ctypes) in the middle of a recording.
    In a child process such a crash only restarts detection; the recording is not affected.
    While the child restarts, the last known state is kept, so a detector crash never looks like
    "the call ended".
    """

    RESTART_DELAY = 3.0

    def __init__(self, interval: float = 2.0, command: list[str] | None = None):
        self.interval = interval
        self.command = command or [sys.executable, "-m", "notepilot.meeting.detect", "--watch",
                                   "--interval", str(interval), "--ignore-pid", str(os.getpid())]
        self.latest: list[MicUser] = []
        self.restarts = -1
        self._proc: subprocess.Popen[str] | None = None
        self._last_start = 0.0
        self._lock = threading.Lock()

    def _start(self) -> None:
        self.restarts += 1
        self._last_start = time.monotonic()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen(self.command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, text=True, encoding="utf-8", creationflags=flags)
        threading.Thread(target=self._read, args=(self._proc,), daemon=True, name="notepilot-detect-reader").start()

    def _read(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            try:
                users = [MicUser(**u) for u in json.loads(line)]
            except (ValueError, TypeError):
                continue
            with self._lock:
                self.latest = users

    def __call__(self) -> list[MicUser]:
        alive = self._proc is not None and self._proc.poll() is None
        if not alive and time.monotonic() - self._last_start >= self.RESTART_DELAY:
            if self._proc is not None:
                print(f"call detection helper exited ({self._proc.returncode}); restarting", file=sys.stderr)
            self._start()
        with self._lock:
            return list(self.latest)

    def close(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self._proc.kill()
            self._proc.wait(timeout=5)


def _watch(interval: float, ignore_pid: int | None) -> int:  # pragma: no cover - runs in the child process
    """Child process: print the current microphone users as one JSON line per interval.
    Ends when the parent closes the pipe or disappears."""
    import psutil

    while ignore_pid is None or psutil.pid_exists(ignore_pid):
        try:
            users = current_mic_users(ignore_pid=ignore_pid)
        except Exception as exc:  # noqa: BLE001 - report nothing new for this poll, keep running
            print(f"detect: {type(exc).__name__}: {exc}", file=sys.stderr)
            time.sleep(interval)
            continue
        try:
            print(json.dumps([u.__dict__ for u in users]), flush=True)
        except (BrokenPipeError, OSError):
            return 0
        time.sleep(interval)
    return 0


if __name__ == "__main__":  # pragma: no cover
    import argparse

    ap = argparse.ArgumentParser(description="Print applications using the microphone.")
    ap.add_argument("--watch", action="store_true")
    ap.add_argument("--interval", type=float, default=2.0)
    ap.add_argument("--ignore-pid", type=int, default=None)
    a = ap.parse_args()
    if a.watch:
        sys.exit(_watch(a.interval, a.ignore_pid))
    print(json.dumps([u.__dict__ for u in current_mic_users()], indent=2))

