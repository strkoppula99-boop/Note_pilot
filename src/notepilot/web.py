"""Local web page for NotePilot: `python -m notepilot.web [--port 8765]`.

Scope (personal, single user, this computer only):
- Binds to 127.0.0.1 only. There is no option to listen on other interfaces.
- Offers only offline providers (local-whisper, fake). Cloud providers are not
  reachable from the page, whatever the request says.
- Standard library only (http.server); no extra dependencies, no CDN, no
  external scripts or fonts, so the page works with the network off.
- Requests whose Host header is not localhost are refused (DNS rebinding), and
  POST requests need the `X-NotePilot: 1` header, which a page on another site
  cannot send without a CORS preflight that this server never approves.
- One transcription runs at a time. Uploaded files are deleted after the run;
  the transcript is kept in the normal cache under data/.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import tempfile
import threading
import webbrowser
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from notepilot import __version__, localmodels
from notepilot.config import ALLOWED_EXTENSIONS, Settings
from notepilot.errors import NotePilotError
from notepilot.evaluation.wer import compute_wer
from notepilot.ledger import Ledger
from notepilot.meeting.session import list_meetings, meetings_dir, new_meeting_folder, process_meeting, write_meta
from notepilot.pipeline import render_markdown, transcribe_file
from notepilot.schemas import TranscriptionOptions
from notepilot.stt.registry import build_provider

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
WEB_PROVIDERS = ("local-whisper", "fake")  # offline only, by design
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
MAX_WER_BODY = 1024 * 1024
_LANGUAGE_RE = re.compile(r"^[a-z]{2,3}$")
_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._ -]")
_MEETING_PATH = re.compile(r"^/api/meetings/([0-9]{8}-[0-9]{6}-[a-z0-9-]{1,30})(?:/(audio|notes\.md))?$")

Response = tuple[int, dict[str, str], bytes]


def _json(status: int, payload: Any) -> Response:
    return status, {"Content-Type": "application/json; charset=utf-8"}, json.dumps(payload).encode("utf-8")


def _error(status: int, message: str, kind: str = "error") -> Response:
    return _json(status, {"error": message, "kind": kind})


def safe_filename(name: str) -> str:
    """Base name only, unsafe characters replaced, extension kept."""
    base = Path(name.replace("\\", "/")).name.strip()
    cleaned = _UNSAFE_NAME.sub("_", base).lstrip(".")[:200]
    return cleaned or "upload"


class WebApp:
    """Request logic, independent of the socket server so it can be tested offline."""

    def __init__(self, settings: Settings, provider_factory: Callable[..., Any] = build_provider,
                 meetings_root: Path | None = None, notes_chat: Any = None):
        self.settings = settings
        self.provider_factory = provider_factory
        self.meetings_root = meetings_root or meetings_dir()
        self.notes_chat = notes_chat  # injectable for tests; None = local Ollama
        self._job_lock = threading.Lock()

    # -- entry point -------------------------------------------------------------------
    def handle(self, method: str, target: str, headers: dict[str, str], body: bytes | None) -> Response:
        headers = {k.lower(): v for k, v in headers.items()}
        host = headers.get("host", "").rsplit(":", 1)[0].strip("[]")
        if host not in ALLOWED_HOSTS:
            return _error(HTTPStatus.FORBIDDEN, "This server only answers requests addressed to localhost.")
        url = urlsplit(target)
        if method == "GET" and url.path == "/":
            return HTTPStatus.OK, {"Content-Type": "text/html; charset=utf-8"}, PAGE.encode("utf-8")
        if method == "GET" and url.path == "/api/status":
            return _json(HTTPStatus.OK, self.status())
        if method == "GET" and url.path == "/api/meetings":
            return _json(HTTPStatus.OK, {"meetings": list_meetings(self.meetings_root)})
        m = _MEETING_PATH.match(url.path)
        if method == "GET" and m:
            return self.meeting(m.group(1), m.group(2), headers.get("range"))
        if method == "POST":
            if headers.get("x-notepilot") != "1":
                return _error(HTTPStatus.FORBIDDEN, "Missing X-NotePilot header.")
            if url.path == "/api/transcribe":
                return self.transcribe(parse_qs(url.query), body or b"")
            if url.path == "/api/wer":
                return self.wer(body or b"")
            if url.path == "/api/notes":
                return self.notes_from_upload(parse_qs(url.query), body or b"")
        return _error(HTTPStatus.NOT_FOUND, "Not found.")

    # -- endpoints ---------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        return {
            "version": __version__,
            "providers": list(WEB_PROVIDERS),
            "models": localmodels.installed_models(self.settings),
            "allowed_extensions": sorted(ALLOWED_EXTENSIONS),
            "max_file_bytes": self.settings.max_file_bytes,
            "busy": self._job_lock.locked(),
        }

    def transcribe(self, query: dict[str, list[str]], body: bytes) -> Response:
        def arg(name: str, default: str | None = None) -> str | None:
            return (query.get(name) or [default])[0]

        provider_name = arg("provider", "local-whisper")
        if provider_name not in WEB_PROVIDERS:
            return _error(HTTPStatus.BAD_REQUEST,
                          f"Provider '{provider_name}' is not available in the web page (offline providers only).")
        model = arg("model", "base") if provider_name == "local-whisper" else None
        language = (arg("language") or "").strip().lower() or None
        if language and not _LANGUAGE_RE.match(language):
            return _error(HTTPStatus.BAD_REQUEST, "Language must be a 2 or 3 letter code such as 'en', or empty.")
        name = safe_filename(arg("filename", "upload") or "upload")
        if Path(name).suffix.lower() not in ALLOWED_EXTENSIONS:
            allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
            return _error(HTTPStatus.BAD_REQUEST, f"Unsupported file type. Allowed: {allowed}")
        if not body:
            return _error(HTTPStatus.BAD_REQUEST, "The uploaded file is empty.")
        if not self._job_lock.acquire(blocking=False):
            return _error(HTTPStatus.CONFLICT, "Another transcription is running. Try again when it finishes.")
        try:
            uploads = self.settings.data_dir / "uploads"
            uploads.mkdir(parents=True, exist_ok=True)
            job_dir = Path(tempfile.mkdtemp(prefix="job-", dir=uploads))
            try:
                path = job_dir / name
                path.write_bytes(body)
                provider = self.provider_factory(provider_name, allow_cloud=False, settings=self.settings)
                if getattr(provider, "is_cloud", True):  # defence in depth: never reach a cloud provider
                    return _error(HTTPStatus.BAD_REQUEST, "Cloud providers are disabled in the web page.")
                options = TranscriptionOptions(model=model, language=language)
                result = transcribe_file(path, provider, self.settings, Ledger(self.settings.ledger_path), options)
            finally:
                shutil.rmtree(job_dir, ignore_errors=True)
        except NotePilotError as exc:
            return _error(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc), type(exc).__name__)
        finally:
            self._job_lock.release()
        t = result.transcript
        return _json(HTTPStatus.OK, {
            "cache_hit": result.cache_hit,
            "transcript": json.loads(t.model_dump_json()),
            "text": t.text,
            "markdown": render_markdown(t),
        })

    def meeting(self, meeting_id: str, part: str | None, range_header: str | None) -> Response:
        folder = (self.meetings_root / meeting_id).resolve()
        if folder.parent != self.meetings_root.resolve() or not (folder / "meta.json").is_file():
            return _error(HTTPStatus.NOT_FOUND, "Meeting not found.")
        if part == "audio":
            return _file_response(folder / "meeting.flac", "audio/flac", range_header)
        if part == "notes.md":
            path = folder / "notes.md"
            if not path.is_file():
                return _error(HTTPStatus.NOT_FOUND, "Notes not ready.")
            return HTTPStatus.OK, {"Content-Type": "text/markdown; charset=utf-8",
                                   "Content-Disposition": f'attachment; filename="{meeting_id}-notes.md"'}, \
                path.read_bytes()

        def load(name: str) -> Any:
            path = folder / name
            return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

        return _json(HTTPStatus.OK, {"meta": load("meta.json"), "notes": load("notes.json"),
                                     "transcript": load("transcript.json") or [],
                                     "has_audio": (folder / "meeting.flac").is_file()})

    def notes_from_upload(self, query: dict[str, list[str]], body: bytes) -> Response:
        name = safe_filename((query.get("filename") or ["upload"])[0])
        language = ((query.get("language") or [""])[0]).strip().lower() or None
        if language and not _LANGUAGE_RE.match(language):
            return _error(HTTPStatus.BAD_REQUEST, "Language must be a 2 or 3 letter code such as 'en', or empty.")
        if Path(name).suffix.lower() not in ALLOWED_EXTENSIONS:
            return _error(HTTPStatus.BAD_REQUEST, "Unsupported file type. Allowed: " + ", ".join(sorted(ALLOWED_EXTENSIONS)))
        if not body:
            return _error(HTTPStatus.BAD_REQUEST, "The uploaded file is empty.")
        if not self._job_lock.acquire(blocking=False):
            return _error(HTTPStatus.CONFLICT, "Another job is running. Try again when it finishes.")
        try:
            from datetime import datetime

            folder = new_meeting_folder("upload", self.meetings_root)
            write_meta(folder, app=f"Uploaded file: {name}", status="processing",
                       started_local=f"{datetime.now():%Y-%m-%d %H:%M}")
            upload = folder / ("upload" + Path(name).suffix.lower())
            upload.write_bytes(body)
            try:
                from notepilot.audio.validate import validate_media

                media = validate_media(upload, self.settings)
                write_meta(folder, duration_seconds=round(media.duration_seconds, 1))
                provider = self.provider_factory("local-whisper", allow_cloud=False, settings=self.settings)
                if getattr(provider, "is_cloud", True):
                    return _error(HTTPStatus.BAD_REQUEST, "Cloud providers are disabled in the web page.")
                meta = process_meeting(folder, self.settings, provider=provider, chat=self.notes_chat,
                                       language=language, upload=upload)
            except NotePilotError as exc:
                meta = write_meta(folder, status="failed", error=str(exc))
            finally:  # keep only meeting.flac; drop the original upload and its cleaned copy
                upload.unlink(missing_ok=True)
                upload.with_name(f"{upload.stem}.clean.wav").unlink(missing_ok=True)
        finally:
            self._job_lock.release()
        status = HTTPStatus.OK if meta.get("status") == "ready" else HTTPStatus.UNPROCESSABLE_ENTITY
        return _json(status, {"meta": meta, "error": meta.get("error")})

    def wer(self, body: bytes) -> Response:
        if len(body) > MAX_WER_BODY:
            return _error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Text too large.")
        try:
            data = json.loads(body.decode("utf-8-sig"))
            reference, hypothesis = str(data["reference"]), str(data["hypothesis"])
            result = compute_wer(reference, hypothesis)
        except (ValueError, KeyError, TypeError) as exc:
            return _error(HTTPStatus.BAD_REQUEST, f"Could not score: {exc}")
        return _json(HTTPStatus.OK, json.loads(result.model_dump_json()))


def _file_response(path: Path, content_type: str, range_header: str | None) -> Response:
    if not path.is_file():
        return _error(HTTPStatus.NOT_FOUND, "File not found.")
    size = path.stat().st_size
    headers = {"Content-Type": content_type, "Accept-Ranges": "bytes"}
    m = re.match(r"bytes=(\d*)-(\d*)$", range_header or "")
    if m and (m.group(1) or m.group(2)):
        if m.group(1):
            start = int(m.group(1))
            end = min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
        else:
            start, end = max(0, size - int(m.group(2))), size - 1
        if start > end or start >= size:
            return HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, {"Content-Range": f"bytes */{size}"}, b""
        with path.open("rb") as f:
            f.seek(start)
            data = f.read(end - start + 1)
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        return HTTPStatus.PARTIAL_CONTENT, headers, data
    return HTTPStatus.OK, headers, path.read_bytes()


def make_handler(app: WebApp) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = f"NotePilot/{__version__}"

        def _dispatch(self, method: str) -> None:
            body: bytes | None = None
            if method == "POST":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = -1
                if length < 0 or length > app.settings.max_file_bytes:
                    self._send(*_error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "File too large."))
                    return
                body = self.rfile.read(length)
            self._send(*app.handle(method, self.path, dict(self.headers.items()), body))

        def _send(self, status: int, headers: dict[str, str], payload: bytes) -> None:
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                             "media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:
            self._dispatch("GET")

        def do_POST(self) -> None:
            self._dispatch("POST")

        def log_message(self, format: str, *args: Any) -> None:  # no file names or content in logs
            print(f"{self.command} {urlsplit(self.path).path} -> {args[1] if len(args) > 1 else ''}")

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="notepilot-web", description="NotePilot local web page (this PC only)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true", help="Do not open a browser window")
    args = parser.parse_args(argv)
    app = WebApp(Settings.from_env())
    server = ThreadingHTTPServer((HOST, args.port), make_handler(app))
    url = f"http://{HOST}:{server.server_address[1]}/"
    print(f"NotePilot web page: {url}  (local only; Ctrl+C to stop)")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>NotePilot</title>
<style>
  :root { --bg:#f6f7f9; --card:#fff; --ink:#1d2433; --muted:#667085; --line:#e4e7ec; --accent:#2f5bd3;
          --accent-soft:#eaf0ff; --ok:#137a4b; --bad:#b42318; --you:#7a4cc2; --others:#0e7c86; --warn:#a15c07; }
  @media (prefers-color-scheme: dark) {
    :root { --bg:#0f1218; --card:#171b24; --ink:#e6e9ef; --muted:#98a2b3; --line:#2a303c; --accent:#7c9cff;
            --accent-soft:#1e2740; --ok:#4ad295; --bad:#ff8a80; --you:#c4a5ff; --others:#5fd4dc; --warn:#f5b55c; }
  }
  * { box-sizing:border-box; }
  body { margin:0; font:15px/1.5 "Segoe UI", system-ui, -apple-system, sans-serif; background:var(--bg); color:var(--ink); }
  header { padding:14px 28px; border-bottom:1px solid var(--line); background:var(--card); display:flex; align-items:center; gap:18px; flex-wrap:wrap; }
  header h1 { font-size:20px; margin:0; } header .sub { color:var(--muted); font-size:13px; }
  nav { margin-left:auto; display:flex; gap:4px; }
  nav a { padding:6px 12px; border-radius:8px; color:var(--muted); text-decoration:none; font-size:14px; }
  nav a.on { background:var(--accent-soft); color:var(--ink); font-weight:600; }
  main { max-width:1180px; margin:22px auto; padding:0 20px; display:grid; grid-template-columns:330px 1fr; gap:20px; }
  @media (max-width:880px) { main { grid-template-columns:1fr; } }
  .card { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:18px; }
  .card + .card { margin-top:16px; }
  h2 { font-size:13px; text-transform:uppercase; letter-spacing:.05em; color:var(--muted); margin:0 0 10px; }
  h3 { font-size:15px; margin:22px 0 8px; }
  label { display:block; font-size:13px; color:var(--muted); margin:12px 0 4px; }
  select, input[type=text], textarea { width:100%; padding:8px 10px; border:1px solid var(--line); border-radius:8px;
          background:var(--bg); color:var(--ink); font:inherit; }
  textarea { min-height:90px; resize:vertical; }
  .drop { border:2px dashed var(--line); border-radius:10px; padding:18px 12px; text-align:center; cursor:pointer; color:var(--muted); font-size:14px; }
  .drop.over { border-color:var(--accent); background:var(--accent-soft); }
  .drop strong { color:var(--ink); display:block; word-break:break-all; }
  button { margin-top:14px; width:100%; padding:10px; border:0; border-radius:8px; background:var(--accent); color:#fff;
           font:inherit; font-weight:600; cursor:pointer; }
  button:disabled { opacity:.5; cursor:default; }
  .btn2 { background:transparent; color:var(--accent); border:1px solid var(--line); width:auto; padding:6px 12px; margin:0; font-weight:500; }
  .note { font-size:12px; color:var(--muted); margin-top:10px; }
  .status { margin-top:10px; font-size:13px; min-height:20px; } .status.bad { color:var(--bad); } .status.ok { color:var(--ok); }
  .mlist { list-style:none; margin:0; padding:0; }
  .mlist li { padding:10px; border-radius:8px; cursor:pointer; border:1px solid transparent; }
  .mlist li:hover { background:var(--accent-soft); } .mlist li.on { border-color:var(--accent); background:var(--accent-soft); }
  .mlist .t { font-weight:600; font-size:14px; } .mlist .d { font-size:12px; color:var(--muted); }
  .badge { font-size:11px; padding:1px 7px; border-radius:999px; margin-left:6px; background:var(--line); color:var(--ink); }
  .badge.processing, .badge.recording { background:#fff1d6; color:var(--warn); } .badge.failed { background:#fde2e0; color:var(--bad); }
  .meta { display:flex; flex-wrap:wrap; gap:8px; margin:6px 0 12px; }
  .pill { background:var(--accent-soft); border-radius:999px; padding:2px 10px; font-size:12px; }
  audio { width:100%; margin:4px 0 6px; }
  ul.b { margin:0; padding-left:20px; } ul.b li { margin:3px 0; }
  table { width:100%; border-collapse:collapse; font-size:14px; }
  th, td { text-align:left; padding:8px 6px; border-bottom:1px solid var(--line); vertical-align:top; }
  th { font-size:12px; color:var(--muted); font-weight:600; }
  .chip { display:inline-block; font-size:12px; color:var(--accent); background:var(--accent-soft); border-radius:6px; padding:0 6px; margin:0 3px 0 0; cursor:pointer; font-variant-numeric:tabular-nums; }
  .unv { font-size:11px; color:var(--warn); }
  .seg { display:grid; grid-template-columns:64px 62px 1fr; gap:8px; padding:6px; border-radius:6px; cursor:pointer; }
  .seg:hover, .seg.active { background:var(--accent-soft); }
  .ts { font-variant-numeric:tabular-nums; color:var(--accent); font-size:13px; padding-top:1px; }
  .who { font-size:12px; font-weight:700; padding-top:2px; } .who.You { color:var(--you); } .who.Others { color:var(--others); }
  .empty { color:var(--muted); text-align:center; padding:50px 10px; }
  .warn { background:#fff7e6; color:#7a4a00; border-radius:8px; padding:8px 12px; font-size:13px; margin:8px 0; }
  @media (prefers-color-scheme: dark) { .warn { background:#3a2c12; color:#f5d398; } }
  .row { display:flex; gap:8px; justify-content:flex-end; flex-wrap:wrap; }
  .spinner { display:inline-block; width:12px; height:12px; border:2px solid var(--line); border-top-color:var(--accent);
             border-radius:50%; animation:spin 1s linear infinite; vertical-align:-2px; margin-right:6px; }
  @keyframes spin { to { transform:rotate(360deg); } }
  .hidden { display:none !important; }
</style>
</head>
<body>
<header>
  <h1>NotePilot</h1><span class="sub" id="ver">meeting notes &middot; runs on this PC only</span>
  <nav><a href="#meetings" id="navM" class="on">Meetings</a><a href="#transcribe" id="navT">Transcribe a file</a></nav>
</header>

<main id="viewMeetings">
  <section>
    <div class="card">
      <h2>Meetings</h2>
      <ul class="mlist" id="mlist"><li class="d">Loading...</li></ul>
      <p class="note">New meetings appear here when the NotePilot notes app records a call
        (<code>scripts\windows\07-notes-app.ps1</code>). It asks before recording.</p>
    </div>
    <div class="card">
      <h2>Notes from a recording</h2>
      <div class="drop" id="ndrop" tabindex="0">Drop a meeting recording here, or click to choose<strong id="nname"></strong></div>
      <input id="nfile" type="file" hidden>
      <label for="nlang">Language code (empty = detect)</label>
      <input id="nlang" type="text" value="en" maxlength="3">
      <button id="ngo" disabled>Make notes</button>
      <div id="nstatus" class="status"></div>
      <p class="note">Processed on this computer with Whisper and a local AI model. Nothing is sent to the internet.</p>
    </div>
  </section>
  <section class="card" id="detail"><div class="empty">Select a meeting, or make notes from a recording.</div></section>
</main>

<main id="viewTranscribe" class="hidden">
  <section>
    <div class="card">
      <h2>1. Recording</h2>
      <div class="drop" id="drop" tabindex="0">Drop an audio or video file here, or click to choose<strong id="fname"></strong></div>
      <input id="file" type="file" hidden>
      <label for="provider">Engine</label><select id="provider"></select>
      <label for="model">Model</label><select id="model"></select>
      <label for="language">Language code (empty = detect)</label>
      <input id="language" type="text" value="en" maxlength="3">
      <button id="go" disabled>Transcribe</button>
      <div id="status" class="status"></div>
    </div>
    <div class="card">
      <h2>2. Check accuracy (optional)</h2>
      <label for="ref">Paste the correct text to measure word error rate</label>
      <textarea id="ref" placeholder="Reference transcript"></textarea>
      <button id="score" disabled>Calculate WER</button>
      <div id="werOut" class="note"></div>
    </div>
  </section>
  <section class="card"><h2>Transcript</h2>
    <div id="result"><div class="empty">No transcript yet. Choose a recording and press Transcribe.</div></div>
  </section>
</main>

<script>
const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
function fmt(t) { t = Math.max(0, Math.floor(t || 0)); const h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = t % 60;
  return (h ? String(h).padStart(2, "0") + ":" : "") + String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0"); }
function status(node, msg, cls = "", busy = false) { node.className = "status " + cls; node.innerHTML = "";
  if (busy) node.append(el("span", "spinner")); node.append(document.createTextNode(msg)); }
function dropZone(zone, input, onPick) {
  zone.onclick = () => input.click();
  zone.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") input.click(); };
  input.onchange = (e) => onPick(e.target.files[0]);
  zone.ondragover = (e) => { e.preventDefault(); zone.classList.add("over"); };
  zone.ondragleave = () => zone.classList.remove("over");
  zone.ondrop = (e) => { e.preventDefault(); zone.classList.remove("over"); onPick(e.dataTransfer.files[0]); };
}

/* ---------- routing ---------- */
let current = null;
function route() {
  const h = location.hash;
  const tx = h === "#transcribe";
  $("viewMeetings").classList.toggle("hidden", tx); $("viewTranscribe").classList.toggle("hidden", !tx);
  $("navM").classList.toggle("on", !tx); $("navT").classList.toggle("on", tx);
  const m = h.match(/^#meeting=([0-9a-z-]+)$/);
  if (m && m[1] !== current) openMeeting(m[1]);
}
window.onhashchange = route;

/* ---------- meetings ---------- */
async function loadMeetings() {
  const r = await fetch("/api/meetings"); const { meetings } = await r.json();
  const ul = $("mlist"); ul.innerHTML = "";
  if (!meetings.length) ul.append(el("li", "d", "No meetings yet."));
  for (const m of meetings) {
    const li = el("li"); li.dataset.id = m.id; if (m.id === current) li.classList.add("on");
    const t = el("div", "t", m.title && m.status === "ready" ? m.title : (m.app || m.id));
    if (m.status !== "ready") t.append(el("span", "badge " + m.status, m.status));
    li.append(t, el("div", "d", [m.started_local, m.app, m.duration_seconds ? fmt(m.duration_seconds) : ""].filter(Boolean).join(" · ")));
    li.onclick = () => { location.hash = "#meeting=" + m.id; };
    ul.append(li);
  }
  return meetings;
}

async function openMeeting(id) {
  current = id;
  document.querySelectorAll("#mlist li").forEach((li) => li.classList.toggle("on", li.dataset.id === id));
  const box = $("detail"); box.innerHTML = ""; box.append(el("div", "empty", "Loading..."));
  const r = await fetch("/api/meetings/" + id);
  if (!r.ok) { box.innerHTML = ""; box.append(el("div", "empty", "Meeting not found.")); return; }
  renderMeeting(id, await r.json());
}

function renderMeeting(id, data) {
  const { meta, notes, transcript } = data, box = $("detail"); box.innerHTML = "";
  box.append(el("h2", null, "Meeting notes"));
  const title = el("h1", null, (notes && notes.title) || meta.app || id); title.style.cssText = "font-size:22px;margin:0";
  box.append(title);
  const pills = el("div", "meta");
  for (const p of [meta.started_local, meta.app, meta.duration_seconds ? fmt(meta.duration_seconds) + " long" : null,
                   notes && notes.model ? "notes: " + notes.model + " (local)" : null,
                   meta.processed_seconds ? "processed in " + meta.processed_seconds + " s" : null]) if (p) pills.append(el("span", "pill", p));
  box.append(pills);
  if (meta.status !== "ready") {
    box.append(el("div", "warn", meta.status === "failed" ? "Processing failed: " + (meta.error || "unknown error")
                                   : "This meeting is " + meta.status + ". The page refreshes when it is ready."));
    if (meta.status !== "failed") setTimeout(() => current === id && openMeeting(id), 4000);
    return;
  }
  for (const w of meta.warnings || []) box.append(el("div", "warn", w));
  if (notes && notes.error) box.append(el("div", "warn", "Notes could not be written: " + notes.error + " The transcript is below."));

  let audio = null;
  if (data.has_audio) { audio = el("audio"); audio.controls = true; audio.preload = "metadata"; audio.src = "/api/meetings/" + id + "/audio"; box.append(audio); }
  const byId = Object.fromEntries(transcript.map((l) => [l.id, l]));
  const seek = (t) => { if (audio) { audio.currentTime = t; audio.play(); } };
  const chips = (ids) => { const s = el("span"); for (const i of ids || []) if (byId[i]) { const c = el("span", "chip", fmt(byId[i].start)); c.onclick = () => seek(byId[i].start); s.append(c); } return s; };

  const actions = el("div", "row");
  const dl = el("a", "btn2", "Download notes (.md)"); dl.href = "/api/meetings/" + id + "/notes.md"; dl.style.textDecoration = "none";
  const cp = el("button", "btn2", "Copy notes"); cp.onclick = async () => { const t = await (await fetch(dl.href)).text(); await navigator.clipboard.writeText(t); cp.textContent = "Copied"; };
  actions.append(cp, dl); box.append(actions);

  if (notes) {
    const list = (heading, items) => { if (!items || !items.length) return; box.append(el("h3", null, heading)); const ul = el("ul", "b"); for (const i of items) ul.append(el("li", null, i)); box.append(ul); };
    list("Summary", notes.summary); list("Key points", notes.key_points);
    if (notes.decisions && notes.decisions.length) {
      box.append(el("h3", null, "Decisions")); const ul = el("ul", "b");
      for (const d of notes.decisions) { const li = el("li", null, d.text + " "); li.append(chips(d.evidence)); if (d.unverified) li.append(el("span", "unv", "not found in transcript")); ul.append(li); }
      box.append(ul);
    }
    if (notes.action_items && notes.action_items.length) {
      box.append(el("h3", null, "Action items"));
      const tb = el("table"); const hr = el("tr"); for (const h of ["Task", "Owner", "Due", "Where"]) hr.append(el("th", null, h)); tb.append(hr);
      for (const a of notes.action_items) { const tr = el("tr"); tr.append(el("td", null, a.task), el("td", null, a.owner || "-"), el("td", null, a.due || "-"));
        const td = el("td"); td.append(chips(a.evidence)); if (a.unverified) td.append(el("span", "unv", "not found in transcript")); tr.append(td); tb.append(tr); }
      box.append(tb);
    }
    list("Open questions", notes.open_questions);
  }
  box.append(el("h3", null, "Transcript"));
  if (!transcript.length) box.append(el("div", "empty", "No speech found."));
  const rows = [];
  for (const l of transcript) {
    const d = el("div", "seg"); d.append(el("div", "ts", fmt(l.start)), el("div", "who " + l.speaker, l.speaker), el("div", null, l.text));
    d.onclick = () => seek(l.start); box.append(d); rows.push([l, d]);
  }
  if (audio) audio.ontimeupdate = () => { for (const [l, d] of rows) d.classList.toggle("active", audio.currentTime >= l.start && audio.currentTime < l.end); };
}

let nfile = null;
dropZone($("ndrop"), $("nfile"), (f) => { if (!f) return; nfile = f; $("nname").textContent = f.name + " (" + (f.size / 1048576).toFixed(1) + " MB)"; $("ngo").disabled = false; });
$("ngo").onclick = async () => {
  $("ngo").disabled = true; const t0 = performance.now();
  status($("nstatus"), "Transcribing and writing notes for " + nfile.name + " ... this can take a few minutes", "", true);
  const timer = setInterval(loadMeetings, 4000);
  try {
    const q = new URLSearchParams({ filename: nfile.name, language: $("nlang").value.trim() });
    const r = await fetch("/api/notes?" + q, { method: "POST", headers: { "X-NotePilot": "1" }, body: nfile });
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || r.statusText);
    status($("nstatus"), "Notes ready in " + ((performance.now() - t0) / 1000).toFixed(0) + " s", "ok");
    await loadMeetings(); location.hash = "#meeting=" + d.meta.id;
  } catch (err) { status($("nstatus"), err.message, "bad"); await loadMeetings(); }
  clearInterval(timer); $("ngo").disabled = false;
};

/* ---------- transcribe a file (unchanged feature) ---------- */
let file = null, last = null, audioUrl = null;
async function loadStatus() {
  const s = await (await fetch("/api/status")).json();
  $("ver").textContent = "v" + s.version + " · meeting notes · runs on this PC only";
  $("provider").innerHTML = "";
  for (const p of s.providers) { const o = el("option", null, p === "local-whisper" ? "Whisper (offline, CPU)" : "Fake (test output only)"); o.value = p; $("provider").append(o); }
  $("model").innerHTML = "";
  for (const m of s.models) { const o = el("option", null, m.size + (m.installed ? " (installed)" : " (not installed)")); o.value = m.size; o.disabled = !m.installed; if (m.installed && !$("model").value) o.selected = true; $("model").append(o); }
  $("file").accept = $("nfile").accept = s.allowed_extensions.join(",");
}
dropZone($("drop"), $("file"), (f) => { if (!f) return; file = f; $("fname").textContent = f.name + " (" + (f.size / 1048576).toFixed(1) + " MB)"; $("go").disabled = false;
  if (audioUrl) URL.revokeObjectURL(audioUrl); audioUrl = URL.createObjectURL(f); });
$("provider").onchange = () => { $("model").disabled = $("provider").value !== "local-whisper"; };
$("go").onclick = async () => {
  $("go").disabled = true; const t0 = performance.now();
  status($("status"), "Transcribing " + file.name + " ...", "", true);
  const q = new URLSearchParams({ provider: $("provider").value, model: $("model").value, language: $("language").value.trim(), filename: file.name });
  try {
    const r = await fetch("/api/transcribe?" + q, { method: "POST", headers: { "X-NotePilot": "1" }, body: file });
    const data = await r.json(); if (!r.ok) throw new Error(data.error || r.statusText);
    last = data; renderTranscript(data);
    status($("status"), (data.cache_hit ? "Loaded from cache" : "Done") + " in " + ((performance.now() - t0) / 1000).toFixed(1) + " s", "ok");
    $("score").disabled = false;
  } catch (err) { status($("status"), err.message, "bad"); }
  $("go").disabled = false;
};
function renderTranscript(data) {
  const t = data.transcript, run = t.provider_run, box = $("result"); box.innerHTML = "";
  const meta = el("div", "meta");
  for (const txt of [t.source.file_name, fmt(t.duration_seconds) + " long", run.provider + " / " + run.model, run.latency_seconds + " s processing"]) meta.append(el("span", "pill", txt));
  box.append(meta);
  const audio = el("audio"); audio.controls = true; audio.src = audioUrl; box.append(audio);
  const rows = [];
  for (const s of t.segments) { const d = el("div", "seg"); d.style.gridTemplateColumns = "70px 1fr"; d.append(el("div", "ts", fmt(s.start)), el("div", null, s.text.trim()));
    d.onclick = () => { audio.currentTime = s.start; audio.play(); }; box.append(d); rows.push([s, d]); }
  audio.ontimeupdate = () => { for (const [s, d] of rows) d.classList.toggle("active", audio.currentTime >= s.start && audio.currentTime < s.end); };
}
$("score").onclick = async () => {
  const r = await fetch("/api/wer", { method: "POST", headers: { "X-NotePilot": "1", "Content-Type": "application/json" }, body: JSON.stringify({ reference: $("ref").value, hypothesis: last.text }) });
  const d = await r.json();
  $("werOut").textContent = r.ok ? "WER " + (d.wer * 100).toFixed(1) + "% · substitutions " + d.substitutions + ", deletions " + d.deletions + ", insertions " + d.insertions + " of " + d.reference_words + " words" : d.error;
};

loadStatus().catch(() => {});
loadMeetings().then((ms) => { route(); if (!location.hash.startsWith("#meeting=") && location.hash !== "#transcribe" && ms.length) location.hash = "#meeting=" + ms[0].id; });
setInterval(() => { if ($("viewTranscribe").classList.contains("hidden")) loadMeetings(); }, 10000);
</script>
</body>
</html>
"""


if __name__ == "__main__":
    raise SystemExit(main())
