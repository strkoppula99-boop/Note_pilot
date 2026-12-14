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

    def __init__(self, settings: Settings, provider_factory: Callable[..., Any] = build_provider):
        self.settings = settings
        self.provider_factory = provider_factory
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
        if method == "POST":
            if headers.get("x-notepilot") != "1":
                return _error(HTTPStatus.FORBIDDEN, "Missing X-NotePilot header.")
            if url.path == "/api/transcribe":
                return self.transcribe(parse_qs(url.query), body or b"")
            if url.path == "/api/wer":
                return self.wer(body or b"")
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
                             "media-src blob:; connect-src 'self'; frame-ancestors 'none'")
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
          --accent-soft:#eaf0ff; --ok:#137a4b; --bad:#b42318; }
  @media (prefers-color-scheme: dark) {
    :root { --bg:#0f1218; --card:#171b24; --ink:#e6e9ef; --muted:#98a2b3; --line:#2a303c; --accent:#7c9cff;
            --accent-soft:#1e2740; --ok:#4ad295; --bad:#ff8a80; }
  }
  * { box-sizing:border-box; }
  body { margin:0; font:15px/1.5 "Segoe UI", system-ui, -apple-system, sans-serif; background:var(--bg); color:var(--ink); }
  header { padding:18px 28px; border-bottom:1px solid var(--line); background:var(--card); display:flex; align-items:baseline; gap:14px; }
  header h1 { font-size:20px; margin:0; } header span { color:var(--muted); font-size:13px; }
  main { max-width:1100px; margin:24px auto; padding:0 20px; display:grid; grid-template-columns:340px 1fr; gap:20px; }
  @media (max-width:860px) { main { grid-template-columns:1fr; } }
  .card { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:18px; }
  .card h2 { font-size:14px; text-transform:uppercase; letter-spacing:.05em; color:var(--muted); margin:0 0 12px; }
  label { display:block; font-size:13px; color:var(--muted); margin:12px 0 4px; }
  select, input[type=text], textarea { width:100%; padding:8px 10px; border:1px solid var(--line); border-radius:8px;
          background:var(--bg); color:var(--ink); font:inherit; }
  textarea { min-height:90px; resize:vertical; }
  #drop { border:2px dashed var(--line); border-radius:10px; padding:22px 12px; text-align:center; cursor:pointer; color:var(--muted); }
  #drop.over { border-color:var(--accent); background:var(--accent-soft); }
  #drop strong { color:var(--ink); display:block; word-break:break-all; }
  button { margin-top:16px; width:100%; padding:10px; border:0; border-radius:8px; background:var(--accent); color:#fff;
           font:inherit; font-weight:600; cursor:pointer; }
  button:disabled { opacity:.5; cursor:default; }
  button.secondary { background:transparent; color:var(--accent); border:1px solid var(--line); width:auto; padding:6px 12px; margin:0; }
  .note { font-size:12px; color:var(--muted); margin-top:12px; }
  .status { margin-top:12px; font-size:13px; min-height:20px; }
  .status.bad { color:var(--bad); } .status.ok { color:var(--ok); }
  .meta { display:flex; flex-wrap:wrap; gap:8px; margin-bottom:12px; }
  .pill { background:var(--accent-soft); color:var(--ink); border-radius:999px; padding:2px 10px; font-size:12px; }
  audio { width:100%; margin-bottom:12px; }
  .seg { display:grid; grid-template-columns:86px 1fr; gap:10px; padding:8px 6px; border-radius:6px; cursor:pointer; }
  .seg:hover { background:var(--accent-soft); } .seg.active { background:var(--accent-soft); outline:1px solid var(--accent); }
  .ts { font-variant-numeric:tabular-nums; color:var(--accent); font-size:13px; padding-top:1px; }
  .empty { color:var(--muted); text-align:center; padding:50px 10px; }
  .row { display:flex; gap:8px; justify-content:flex-end; margin-bottom:8px; }
  .spinner { display:inline-block; width:12px; height:12px; border:2px solid var(--line); border-top-color:var(--accent);
             border-radius:50%; animation:spin 1s linear infinite; vertical-align:-2px; margin-right:6px; }
  @keyframes spin { to { transform:rotate(360deg); } }
  #werOut { font-size:14px; margin-top:8px; }
</style>
</head>
<body>
<header><h1>NotePilot</h1><span id="ver">local transcription &middot; runs on this PC only</span></header>
<main>
  <section>
    <div class="card">
      <h2>1. Recording</h2>
      <div id="drop" tabindex="0">Drop an audio or video file here, or click to choose<strong id="fname"></strong></div>
      <input id="file" type="file" hidden>
      <label for="provider">Engine</label>
      <select id="provider"></select>
      <label for="model">Model</label>
      <select id="model"></select>
      <label for="language">Language code (empty = detect)</label>
      <input id="language" type="text" value="en" maxlength="3">
      <button id="go" disabled>Transcribe</button>
      <div id="status" class="status"></div>
      <p class="note">Audio is processed on this computer. Nothing is sent to the internet. Use only recordings you are
        authorised to process.</p>
    </div>
    <div class="card" style="margin-top:20px">
      <h2>2. Check accuracy (optional)</h2>
      <label for="ref">Paste the correct text to measure word error rate</label>
      <textarea id="ref" placeholder="Reference transcript"></textarea>
      <button id="score" disabled>Calculate WER</button>
      <div id="werOut"></div>
    </div>
  </section>
  <section class="card">
    <h2>Transcript</h2>
    <div id="result"><div class="empty">No transcript yet. Choose a recording and press Transcribe.</div></div>
  </section>
</main>
<script>
const $ = (id) => document.getElementById(id);
let file = null, last = null, audioUrl = null;

function fmt(t) {
  const h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = Math.floor(t % 60);
  return (h ? String(h).padStart(2, "0") + ":" : "") + String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0");
}
function setStatus(msg, cls = "", busy = false) {
  $("status").className = "status " + cls;
  $("status").innerHTML = "";
  if (busy) { const sp = document.createElement("span"); sp.className = "spinner"; $("status").append(sp); }
  $("status").append(document.createTextNode(msg));
}
async function loadStatus() {
  const s = await (await fetch("/api/status")).json();
  $("ver").textContent = "v" + s.version + " · local transcription · runs on this PC only";
  $("provider").innerHTML = "";
  for (const p of s.providers) {
    const o = document.createElement("option"); o.value = p;
    o.textContent = p === "local-whisper" ? "Whisper (offline, CPU)" : "Fake (test output only)";
    $("provider").append(o);
  }
  $("model").innerHTML = "";
  for (const m of s.models) {
    const o = document.createElement("option"); o.value = m.size;
    o.textContent = m.size + (m.installed ? " (installed)" : " (not installed)");
    o.disabled = !m.installed; if (m.installed && !$("model").value) o.selected = true;
    $("model").append(o);
  }
  $("file").accept = s.allowed_extensions.join(",");
}
function pick(f) {
  if (!f) return;
  file = f; $("fname").textContent = f.name + " (" + (f.size / 1048576).toFixed(1) + " MB)";
  $("go").disabled = false;
  if (audioUrl) URL.revokeObjectURL(audioUrl);
  audioUrl = URL.createObjectURL(f);
}
$("drop").onclick = () => $("file").click();
$("drop").onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") $("file").click(); };
$("file").onchange = (e) => pick(e.target.files[0]);
$("drop").ondragover = (e) => { e.preventDefault(); $("drop").classList.add("over"); };
$("drop").ondragleave = () => $("drop").classList.remove("over");
$("drop").ondrop = (e) => { e.preventDefault(); $("drop").classList.remove("over"); pick(e.dataTransfer.files[0]); };
$("provider").onchange = () => { $("model").disabled = $("provider").value !== "local-whisper"; };

$("go").onclick = async () => {
  $("go").disabled = true;
  const started = performance.now();
  setStatus("Transcribing " + file.name + " … the first run loads the model", "", true);
  const q = new URLSearchParams({ provider: $("provider").value, model: $("model").value,
                                  language: $("language").value.trim(), filename: file.name });
  try {
    const r = await fetch("/api/transcribe?" + q, { method: "POST", headers: { "X-NotePilot": "1" }, body: file });
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || r.statusText);
    last = data; render(data);
    const secs = ((performance.now() - started) / 1000).toFixed(1);
    setStatus((data.cache_hit ? "Loaded from cache" : "Done") + " in " + secs + " s", "ok");
    $("score").disabled = false;
  } catch (err) { setStatus(err.message, "bad"); }
  $("go").disabled = false;
};

function render(data) {
  const t = data.transcript, run = t.provider_run, box = $("result");
  box.innerHTML = "";
  const meta = document.createElement("div"); meta.className = "meta";
  for (const txt of [t.source.file_name, fmt(t.duration_seconds) + " long", run.provider + " / " + run.model,
                     "language " + (t.language || "?"), run.latency_seconds + " s processing", t.segments.length + " segments"]) {
    const p = document.createElement("span"); p.className = "pill"; p.textContent = txt; meta.append(p);
  }
  box.append(meta);
  const audio = document.createElement("audio"); audio.controls = true; audio.src = audioUrl; box.append(audio);
  const row = document.createElement("div"); row.className = "row";
  for (const [label, name, body, type] of [["Download .md", ".transcript.md", data.markdown, "text/markdown"],
      ["Download .json", ".transcript.json", JSON.stringify(t, null, 2), "application/json"]]) {
    const b = document.createElement("button"); b.className = "secondary"; b.textContent = label;
    b.onclick = () => { const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([body], { type })); a.download = t.source.file_name.replace(/\.[^.]+$/, "") + name; a.click(); };
    row.append(b);
  }
  box.append(row);
  const rows = [];
  for (const s of t.segments) {
    const d = document.createElement("div"); d.className = "seg";
    const ts = document.createElement("div"); ts.className = "ts"; ts.textContent = fmt(s.start);
    const tx = document.createElement("div"); tx.textContent = s.text.trim();
    d.append(ts, tx); d.onclick = () => { audio.currentTime = s.start; audio.play(); };
    box.append(d); rows.push([s, d]);
  }
  if (!t.segments.length) { const e = document.createElement("div"); e.className = "empty"; e.textContent = "No speech found."; box.append(e); }
  audio.ontimeupdate = () => { for (const [s, d] of rows) d.classList.toggle("active", audio.currentTime >= s.start && audio.currentTime < s.end); };
}

$("score").onclick = async () => {
  const r = await fetch("/api/wer", { method: "POST", headers: { "X-NotePilot": "1", "Content-Type": "application/json" },
                                      body: JSON.stringify({ reference: $("ref").value, hypothesis: last.text }) });
  const d = await r.json();
  $("werOut").textContent = r.ok
    ? "WER " + (d.wer * 100).toFixed(1) + "%  ·  substitutions " + d.substitutions + ", deletions " + d.deletions +
      ", insertions " + d.insertions + " of " + d.reference_words + " words"
    : d.error;
};
loadStatus().catch((e) => setStatus("Could not reach NotePilot: " + e.message, "bad"));
</script>
</body>
</html>
"""


if __name__ == "__main__":
    raise SystemExit(main())
