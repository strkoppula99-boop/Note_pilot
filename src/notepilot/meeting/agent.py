"""NotePilot meeting notes app: `python -m notepilot.meeting.agent`.

- Watches for any app starting to use the microphone (a call).
- Asks "Take notes?"; records only after you click Start (never automatically).
- Shows a recording bar with a timer, level meters and Stop.
- When the call app releases the microphone, stops after a short grace period
  (you can keep recording), then transcribes offline and writes notes locally.
- Serves the notes on http://127.0.0.1:8765 (the local web page).
"""

from __future__ import annotations

import argparse
import json
import queue
import socket
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any

from notepilot.config import Settings
from notepilot.meeting.detect import CallWatcher, IsolatedSource, MicUser
from notepilot.meeting.recorder import DualRecorder
from notepilot.meeting.session import (
    interrupted_meetings,
    meetings_dir,
    new_meeting_folder,
    process_meeting,
    recorded_seconds,
    write_meta,
)

WEB_PORT = 8765
END_GRACE_SECONDS = 15
PROMPT_TIMEOUT_SECONDS = 90
CONSENT_TEXT = ("Only record if everyone in the meeting knows it is being recorded and recording "
                "is allowed (for example by your employer and the meeting organiser).")
BG, FG, MUTED, ACCENT, RED = "#ffffff", "#1d2433", "#667085", "#2f5bd3", "#c0392b"


def _port_free(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def start_web(settings: Settings) -> str | None:
    if not _port_free(WEB_PORT):
        return f"http://127.0.0.1:{WEB_PORT}/"  # already running (for example 06-web.ps1)
    from http.server import ThreadingHTTPServer

    from notepilot.web import WebApp, make_handler

    server = ThreadingHTTPServer(("127.0.0.1", WEB_PORT), make_handler(WebApp(settings)))
    threading.Thread(target=server.serve_forever, daemon=True, name="notepilot-web").start()
    return f"http://127.0.0.1:{WEB_PORT}/"


class Agent:
    def __init__(self, root: tk.Tk, settings: Settings, language: str | None):
        self.root, self.settings, self.language = root, settings, language
        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.recorder: DualRecorder | None = None
        self.recording_app: MicUser | None = None
        self.folder: Path | None = None
        self.prompt: tk.Toplevel | None = None
        self.bar: tk.Toplevel | None = None
        self.end_timer: str | None = None
        self.snoozed: set[str] = set()
        self.busy = False
        self.web_url = start_web(settings)
        self._build_main()
        self.detector = IsolatedSource()
        self.watcher = CallWatcher(lambda u: self.events.put(("start", u)), lambda u: self.events.put(("stop", u)),
                                   source=self.detector)
        self.watcher.start()
        self.root.after(300, self._pump)
        self.root.after(1500, self._offer_recovery)

    # -- recordings interrupted by a crash or power loss ---------------------------------
    def _offer_recovery(self) -> None:
        if self.busy or self.recorder:
            return
        for folder in interrupted_meetings(meetings_dir()):
            meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
            seconds = recorded_seconds(folder)
            when = meta.get("started_local", folder.name)
            if messagebox.askyesno(
                    "NotePilot - interrupted recording",
                    f"A recording stopped unexpectedly ({meta.get('app', 'meeting')}, {when}, "
                    f"{int(seconds // 60)} min {int(seconds % 60)} s saved).\n\nWrite notes from what was saved?",
                    parent=self.root):
                write_meta(folder, duration_seconds=round(seconds, 1), interrupted=True)
                self.busy = True
                self._set_status("Writing notes from the interrupted recording...")
                threading.Thread(target=self._process, args=(folder,), daemon=True, name="notepilot-process").start()
                return  # one at a time; the next is offered after this one finishes
            write_meta(folder, status="interrupted")

    # -- main window ---------------------------------------------------------------------
    def _build_main(self) -> None:
        r = self.root
        r.title("NotePilot")
        r.configure(bg=BG)
        r.resizable(False, False)
        frm = tk.Frame(r, bg=BG, padx=18, pady=14)
        frm.pack()
        tk.Label(frm, text="NotePilot", font=("Segoe UI", 14, "bold"), bg=BG, fg=FG).pack(anchor="w")
        self.status = tk.Label(frm, text="Watching for calls. You will be asked before anything is recorded.",
                               font=("Segoe UI", 9), bg=BG, fg=MUTED, wraplength=330, justify="left")
        self.status.pack(anchor="w", pady=(2, 10))
        row = tk.Frame(frm, bg=BG)
        row.pack(fill="x")
        ttk.Button(row, text="Take notes now", command=lambda: self._start_recording(None)).pack(side="left")
        ttk.Button(row, text="Open notes", command=self._open_notes).pack(side="left", padx=6)
        ttk.Button(row, text="Quit", command=self._quit).pack(side="right")
        r.protocol("WM_DELETE_WINDOW", r.iconify)  # closing the window minimises; Quit exits

    def _set_status(self, text: str) -> None:
        self.status.config(text=text)

    # -- events from the watcher (run on the Tk thread) ----------------------------------
    def _pump(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "start":
                    self._on_call_start(payload)
                elif kind == "stop":
                    self._on_call_stop(payload)
                elif kind == "progress":
                    self._set_status(payload)
                elif kind == "done":
                    self._on_done(payload)
        except queue.Empty:
            pass
        if self.recorder and self.bar:
            self._update_bar()
        self.root.after(300, self._pump)

    def _on_call_start(self, user: MicUser) -> None:
        if self.recorder:
            if self.end_timer and self.recording_app and user.key == self.recording_app.key:
                self._cancel_end()  # the call app picked the mic up again
            return
        if user.key in self.snoozed or self.prompt is not None or self.busy:
            return
        self._show_prompt(user)

    def _on_call_stop(self, user: MicUser) -> None:
        self.snoozed.discard(user.key)
        if self.prompt is not None and getattr(self.prompt, "user_key", None) == user.key:
            self._close_prompt()
        if self.recorder and self.recording_app and user.key == self.recording_app.key and not self.end_timer:
            self._begin_end_countdown(END_GRACE_SECONDS)

    # -- consent prompt --------------------------------------------------------------------
    def _show_prompt(self, user: MicUser) -> None:
        p = tk.Toplevel(self.root, bg=BG, padx=18, pady=14)
        p.user_key = user.key  # type: ignore[attr-defined]
        p.title("NotePilot")
        p.attributes("-topmost", True)
        p.resizable(False, False)
        tk.Label(p, text=f"Call detected: {user.name}", font=("Segoe UI", 12, "bold"), bg=BG, fg=FG).pack(anchor="w")
        tk.Label(p, text="Take notes for this meeting?", font=("Segoe UI", 10), bg=BG, fg=FG).pack(anchor="w", pady=(4, 2))
        tk.Label(p, text=CONSENT_TEXT, font=("Segoe UI", 8), bg=BG, fg=MUTED, wraplength=320,
                 justify="left").pack(anchor="w", pady=(0, 10))
        row = tk.Frame(p, bg=BG)
        row.pack(fill="x")
        ttk.Button(row, text="Start taking notes", command=lambda: self._start_recording(user)).pack(side="left")
        ttk.Button(row, text="Not this time", command=lambda: self._snooze(user)).pack(side="left", padx=6)
        p.update_idletasks()
        x = p.winfo_screenwidth() - p.winfo_width() - 24
        p.geometry(f"+{x}+{60}")
        p.protocol("WM_DELETE_WINDOW", lambda: self._snooze(user))
        p.bell()
        self.prompt = p
        self.root.after(PROMPT_TIMEOUT_SECONDS * 1000, lambda: self.prompt is p and self._snooze(user))

    def _close_prompt(self) -> None:
        if self.prompt is not None:
            self.prompt.destroy()
            self.prompt = None

    def _snooze(self, user: MicUser) -> None:
        self.snoozed.add(user.key)  # do not ask again until this app releases the mic
        self._close_prompt()

    # -- recording ------------------------------------------------------------------------
    def _start_recording(self, user: MicUser | None) -> None:
        self._close_prompt()
        if self.recorder or self.busy:
            return
        app = user.name if user else "Manual"
        self.folder = new_meeting_folder(app)
        from datetime import datetime

        write_meta(self.folder, app=app, status="recording", started_local=f"{datetime.now():%Y-%m-%d %H:%M}")
        self.recorder = DualRecorder(self.folder)
        self.recorder.start()
        self.recording_app = user
        self._show_bar(app)
        self._set_status(f"Recording {app}.")

    def _show_bar(self, app: str) -> None:
        b = tk.Toplevel(self.root, bg=BG, padx=12, pady=8)
        b.title("NotePilot - recording")
        b.attributes("-topmost", True)
        b.resizable(False, False)
        top = tk.Frame(b, bg=BG)
        top.pack(fill="x")
        tk.Label(top, text="●", fg=RED, bg=BG, font=("Segoe UI", 12)).pack(side="left")
        self.bar_label = tk.Label(top, text=f"Recording {app}  00:00", font=("Segoe UI", 10, "bold"), bg=BG, fg=FG)
        self.bar_label.pack(side="left", padx=(4, 12))
        ttk.Button(top, text="Stop and write notes", command=self._stop_recording).pack(side="right")
        self.meters = {}
        for name, label in (("mic", "You"), ("system", "Others")):
            row = tk.Frame(b, bg=BG)
            row.pack(fill="x", pady=(4, 0))
            tk.Label(row, text=label, width=7, anchor="w", font=("Segoe UI", 8), bg=BG, fg=MUTED).pack(side="left")
            bar = ttk.Progressbar(row, length=230, maximum=100)
            bar.pack(side="left")
            self.meters[name] = bar
        self.bar_note = tk.Label(b, text="", font=("Segoe UI", 8), bg=BG, fg=MUTED)
        self.bar_note.pack(anchor="w", pady=(4, 0))
        b.update_idletasks()
        b.geometry(f"+{b.winfo_screenwidth() - b.winfo_width() - 24}+{60}")
        b.protocol("WM_DELETE_WINDOW", self._stop_recording)
        self.bar = b

    def _update_bar(self) -> None:
        assert self.recorder is not None
        secs = int(self.recorder.elapsed())
        app = self.recording_app.name if self.recording_app else "Manual"
        self.bar_label.config(text=f"Recording {app}  {secs // 3600:d}:{secs % 3600 // 60:02d}:{secs % 60:02d}")
        for name, bar in self.meters.items():
            state = self.recorder.info.tracks[name]
            bar["value"] = min(100, state.level * 400)
            if state.error:
                self.bar_note.config(text=f"{name} track error: {state.error[:80]}", fg=RED)

    def _begin_end_countdown(self, remaining: int) -> None:
        if not self.recorder:
            return
        if remaining <= 0:
            self.end_timer = None
            self._stop_recording()
            return
        self.bar_note.config(text=f"Call seems to have ended. Stopping in {remaining} s.", fg=MUTED)
        if not hasattr(self, "keep_btn") or not self.keep_btn.winfo_exists():
            self.keep_btn = ttk.Button(self.bar, text="Keep recording", command=self._cancel_end)
            self.keep_btn.pack(anchor="e")
        self.end_timer = self.root.after(1000, lambda: self._begin_end_countdown(remaining - 1))

    def _cancel_end(self) -> None:
        if self.end_timer:
            self.root.after_cancel(self.end_timer)
            self.end_timer = None
        if hasattr(self, "keep_btn") and self.keep_btn.winfo_exists():
            self.keep_btn.destroy()
        self.bar_note.config(text="")

    def _stop_recording(self) -> None:
        if not self.recorder:
            return
        self._cancel_end()
        info = self.recorder.stop()
        folder = self.folder
        assert folder is not None
        write_meta(folder, duration_seconds=round(info.stopped_at - info.started_at, 1) if info.stopped_at else 0)
        self.recorder = None
        if self.bar:
            self.bar.destroy()
            self.bar = None
        self.busy = True
        self._set_status("Recording saved. Transcribing and writing notes on this PC...")
        threading.Thread(target=self._process, args=(folder,), daemon=True, name="notepilot-process").start()

    def _process(self, folder: Path) -> None:
        meta = process_meeting(folder, self.settings, progress=lambda m: self.events.put(("progress", m)),
                               language=self.language)
        self.events.put(("done", meta))

    def _on_done(self, meta: dict[str, Any]) -> None:
        self.busy = False
        self.root.after(1000, self._offer_recovery)
        if meta.get("status") == "ready":
            extra = f" ({meta['notes_error']})" if meta.get("notes_error") else ""
            self._set_status(f"Notes ready: {meta.get('title', meta['id'])}{extra}")
            self._open_notes(meta["id"])
        else:
            self._set_status(f"Could not process the meeting: {meta.get('error', 'unknown error')}")

    def _open_notes(self, meeting_id: str | None = None) -> None:
        if self.web_url:
            webbrowser.open(self.web_url + (f"#meeting={meeting_id}" if meeting_id else "#meetings"))

    def _quit(self) -> None:
        if self.recorder:
            self._stop_recording()
            self._set_status("Finishing notes before quitting...")
            self.root.after(1000, self._quit_when_idle)
            return
        self._quit_when_idle()

    def _quit_when_idle(self) -> None:
        if self.busy:
            self.root.after(1000, self._quit_when_idle)
            return
        self.watcher.stop()
        self.detector.close()
        self.root.destroy()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="notepilot-notes", description="NotePilot meeting notes (this PC only)")
    parser.add_argument("--language", default="en", help="Meeting language code, or 'auto' to detect")
    args = parser.parse_args(argv)
    root = tk.Tk()
    app = Agent(root, Settings.from_env(), None if args.language == "auto" else args.language)
    root.mainloop()  # Quit waits for any notes job, so no Tk object is freed on a worker thread
    del app
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
