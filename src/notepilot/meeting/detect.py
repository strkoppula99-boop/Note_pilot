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

import os
import sys
import threading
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


def current_mic_users(ignore: Iterable[str] = DEFAULT_IGNORE) -> list[MicUser]:
    """Apps using a microphone now: audio sessions first, registry second, merged by executable."""
    if os.name != "nt":
        return []
    users = {u.executable: u for u in parse_sessions(read_capture_sessions(), ignore=ignore, own_pid=os.getpid())}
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
