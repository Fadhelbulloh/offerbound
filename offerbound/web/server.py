import json
import queue
import secrets
import socketserver
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import unquote, urlparse

from .. import config, db, extract, paths, pipeline, qa, tailor
from . import pages

TOKEN = secrets.token_urlsafe(16)
_TYPES = {".pdf": "application/pdf", ".html": "text/html; charset=utf-8", ".md": "text/markdown; charset=utf-8",
          ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".txt": "text/plain; charset=utf-8"}
_STATIC = resources.files(__package__) / "static"


class HttpError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _url(value):
    if isinstance(value, Path):
        try:
            return "/out/" + value.relative_to(paths.file("out")).as_posix()
        except ValueError:
            return value.name
    if isinstance(value, dict):
        return {k: _url(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_url(v) for v in value]
    if hasattr(value, "__dataclass_fields__"):
        return _url(vars(value))
    return value


def _job_files(job_id):
    out = paths.file("out")
    if not out.exists():
        return []
    hits = [p for d in out.iterdir() if d.is_dir() and (d.name == str(job_id) or d.name.startswith(f"{job_id}-"))
            for p in sorted(d.iterdir()) if p.is_file()]
    return [_url(p) for p in hits]


def _safe_child(base, rel):
    try:
        target = (base / unquote(rel)).resolve()
        ok = ".." not in Path(unquote(rel)).parts and target.is_relative_to(base.resolve()) and target.is_file()
    except (ValueError, OSError):
        ok = False
    if not ok:
        raise HttpError(404, "not found")
    return target


class Handler(BaseHTTPRequestHandler):
    server_version = "offerbound"

    def log_message(self, fmt, *args):
        pass

    def _send(self, status, body, ctype="text/html; charset=utf-8", extra=None):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, status, obj):
        self._send(status, json.dumps(obj), "application/json")

    def _guard(self):
        port = self.server.server_address[1]
        if self.headers.get("Host") not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            raise HttpError(403, "forbidden")

    def _run(self, fn):
        api = self.path.startswith("/api/")
        try:
            self._guard()
            fn()
        except HttpError as exc:
            if api:
                self._json(exc.status, {"error": str(exc)})
            else:
                self._send(exc.status, pages.layout(str(exc.status), f"<p>{exc}</p>", TOKEN))
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            if api:
                self._json(500, {"error": type(exc).__name__})
            else:
                self._send(500, pages.layout("500", "<p>Internal error, see the terminal.</p>", TOKEN))

    def do_GET(self):
        self._run(self._get)

    def do_POST(self):
        self._run(self._post)

    def _get(self):
        path = urlparse(self.path).path
        cfg = config.load()
        conn = self.server.conn
        if path == "/":
            step = config.first_incomplete_step(cfg)
            if step is not None:
                return self._send(302, "", extra={"Location": f"/onboarding/{step}"})
            rows = db.list_jobs(conn, since_hours=24, min_score=cfg["preferences"]["min_score"], statuses=("new",),
                                exclude_ineligible=True)
            return self._send(200, pages.digest(rows, "last 24h", cfg, TOKEN))
        if path == "/all":
            rows = db.list_jobs(conn, since_hours=720, min_score=None, statuses=None, exclude_ineligible=False)
            return self._send(200, pages.digest(rows, "last 30 days", cfg, TOKEN, title="all"))
        if path == "/applied":
            rows = db.list_jobs(conn, since_hours=None, min_score=None, statuses=("applied", "screening", "offer"),
                                exclude_ineligible=False)
            rows.sort(key=lambda r: r["applied_at"] or "", reverse=True)
            return self._send(200, pages.applied(rows, cfg, TOKEN))
        if path.startswith("/job/"):
            row = db.get_job(conn, _int(path[5:]))
            if row is None:
                raise HttpError(404, "no such job")
            return self._send(200, pages.job(row, cfg, TOKEN, _job_files(row["id"])))
        if path == "/settings":
            return self._send(200, pages.settings(cfg, TOKEN))
        if path == "/sources":
            return self._send(200, pages.sources_page(db.last_source_runs(conn), cfg, TOKEN))
        if path.startswith("/api/task/"):
            rec = self.server.tasks.get(path[10:])
            if rec is None:
                raise HttpError(404, "no such task")
            return self._json(200, rec)
        if path.startswith("/out/"):
            target = _safe_child(paths.file("out"), path[5:])
            return self._send(200, target.read_bytes(), _TYPES.get(target.suffix, "application/octet-stream"))
        if path.startswith("/static/"):
            target = _safe_child(Path(str(_STATIC)), path[8:])
            return self._send(200, target.read_bytes(), _TYPES.get(target.suffix, "application/octet-stream"))
        raise HttpError(404, "not found")

    def _post(self):
        if not secrets.compare_digest(self.headers.get("X-OB-Token", ""), TOKEN):
            raise HttpError(403, "forbidden")
        path = urlparse(self.path).path
        length = _int(self.headers.get("Content-Length") or 0)
        if length > 1_000_000:
            raise HttpError(413, "body too large")
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            raise HttpError(400, "invalid JSON")
        if not isinstance(body, dict):
            raise HttpError(400, "body must be an object")
        cfg = config.load()
        conn = self.server.conn
        if path == "/api/status":
            jid = _int(body.get("id"))
            try:
                db.set_status(conn, jid, body.get("status"))
            except ValueError as exc:
                raise HttpError(400, str(exc))
            return self._json(200, {"ok": True, "id": jid, "status": body.get("status")})
        if path == "/api/note":
            jid = _int(body.get("id"))
            text = str(body.get("text") or "").strip()
            if not text:
                raise HttpError(400, "empty note")
            db.add_note(conn, jid, text)
            return self._json(200, {"ok": True, "id": jid})
        if path == "/api/add":
            try:
                jid = extract.add(conn, cfg, body.get("url") or None, body.get("text") or None)
            except ValueError as exc:
                raise HttpError(400, str(exc))
            return self._json(200, {"ok": True, "id": jid})
        if path == "/api/tailor":
            jid = _int(body.get("id"))
            return self._json(200, self.server.enqueue(lambda: tailor.tailor(conn, cfg, jid)))
        if path == "/api/qa":
            jid = _int(body.get("id"))
            questions = str(body.get("questions") or "")
            return self._json(200, self.server.enqueue(lambda: qa.run(conn, cfg, jid, questions)))
        if path == "/api/fetch":
            return self._json(200, self.server.enqueue(lambda: pipeline.run_daily(conn, cfg)))
        raise HttpError(404, "not found")


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise HttpError(400, "invalid id")


class Server(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, port):
        super().__init__(("127.0.0.1", port), Handler)
        self.conn = db.connect()
        self.tasks = {}
        self.queue = queue.Queue()
        threading.Thread(target=self._worker, daemon=True).start()

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]

    def enqueue(self, fn):
        tid = secrets.token_hex(4)
        self.tasks[tid] = {"state": "queued"}
        self.queue.put((tid, fn))
        return {"queued": True, "task": tid}

    def _worker(self):
        while True:
            tid, fn = self.queue.get()
            self.tasks[tid] = {"state": "running"}
            try:
                self.tasks[tid] = {"state": "done", "result": _url(fn())}
            except Exception as exc:
                traceback.print_exc(file=sys.stderr)
                self.tasks[tid] = {"state": "error", "error": str(exc) or type(exc).__name__}


def make_server(port):
    return Server(port)
