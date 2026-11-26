import email.policy
import hashlib
import json
import queue
import secrets
import socketserver
import sys
import threading
import time
import traceback
from datetime import datetime, timezone
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .. import config, db, extract, llm, paths, pipeline, qa, sources, tailor, watch
from . import onboarding, pages

TOKEN = secrets.token_urlsafe(16)
_TYPES = {".pdf": "application/pdf", ".html": "text/html; charset=utf-8", ".md": "text/markdown; charset=utf-8",
          ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".txt": "text/plain; charset=utf-8",
          ".svg": "image/svg+xml"}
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
            for p in sorted(d.iterdir()) if p.is_file() and p.name != "qa.json"]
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


_DAYS_HOURS = {"1": 24, "7": 168, "30": 720, "90": 2160, "all": None}


def _filter_all(rows, qs):
    lane = (qs.get("lane") or "").strip()
    elig = (qs.get("eligibility") or "").strip().lower()
    seen = (qs.get("seen") or "").strip().lower()
    q = (qs.get("q") or "").strip().lower()
    out = rows
    if lane:
        out = [r for r in out if (r["lane"] or "") == lane]
    if elig:
        out = [r for r in out if (r["eligibility"] or "").lower() == elig]
    if seen == "unseen":
        out = [r for r in out if not r["seen_at"]]
    elif seen == "seen":
        out = [r for r in out if r["seen_at"]]
    if q:
        out = [
            r for r in out
            if q in " ".join(str(r[k] or "") for k in ("title", "company", "location", "reason", "description")).lower()
        ]
    return out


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
            elif exc.status == 403:
                self._send(403, "forbidden", "text/plain; charset=utf-8")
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
        url = urlparse(self.path)
        path = url.path
        cfg = config.load()
        conn = self.server.conn
        if path == "/":
            step = config.first_incomplete_step(cfg)
            if step is not None:
                return self._send(302, "", extra={"Location": f"/onboarding/{step}"})
            rows = db.list_jobs(conn, since_hours=24, min_score=cfg["preferences"]["min_score"], statuses=("new",),
                                exclude_ineligible=True)
            nav = db.nav_summary(conn, cfg["preferences"]["min_score"])
            qmap = parse_qs(url.query)
            first = "first" in qmap and "1" in qmap["first"]
            job_raw = (qmap.get("job") or [""])[0].strip()
            selected_id = int(job_raw) if job_raw.isascii() and job_raw.isdigit() else None
            notice = "First fetch running in the background. This page will refresh automatically once ready." if first else ""
            poll_task = self.server.last_fetch_task if first else None
            return self._send(200, pages.digest(rows, "last 24h", cfg, TOKEN, notice=notice,
                                                shortlist_count=nav["shortlist_count"], poll_task=poll_task,
                                                nav=nav, selected_id=selected_id))
        if path.startswith("/onboarding/"):
            nav = db.nav_summary(conn, cfg["preferences"]["min_score"])
            return self._send(200, onboarding.page(cfg, _step(path[12:]), TOKEN, nav=nav))
        if path == "/all":
            qs = {k: v[0] for k, v in parse_qs(url.query).items()}
            since = _DAYS_HOURS.get(qs.get("days", "30"), 720)
            st = qs.get("status", "")
            statuses = (st,) if st in db.STATUSES else None
            ms_raw = (qs.get("min_score") or "").strip()
            min_score = min(100, int(ms_raw)) if ms_raw.isascii() and ms_raw.isdigit() else None
            rows = db.list_jobs(conn, since_hours=since, min_score=min_score, statuses=statuses, exclude_ineligible=False)
            nav = db.nav_summary(conn, cfg["preferences"]["min_score"])
            return self._send(200, pages.all_jobs(_filter_all(rows, qs), qs, cfg, TOKEN, nav=nav))
        if path == "/applied":
            rows = db.list_jobs(conn, since_hours=None, min_score=None, statuses=("applied", "screening", "offer"),
                                exclude_ineligible=False)
            rows.sort(key=lambda r: r["applied_at"] or "", reverse=True)
            nav = db.nav_summary(conn, cfg["preferences"]["min_score"])
            return self._send(200, pages.applied(rows, cfg, TOKEN, nav=nav))
        if path.startswith("/job/"):
            row = db.get_job(conn, _int(path[5:]))
            if row is None:
                raise HttpError(404, "no such job")
            nav = db.nav_summary(conn, cfg["preferences"]["min_score"])
            return self._send(200, pages.job(row, cfg, TOKEN, _job_files(row["id"]), nav=nav))
        if path == "/settings":
            nav = db.nav_summary(conn, cfg["preferences"]["min_score"])
            return self._send(200, pages.settings(cfg, TOKEN, nav=nav))
        if path == "/sources":
            nav = db.nav_summary(conn, cfg["preferences"]["min_score"])
            return self._send(200, pages.sources(cfg, db.last_source_runs(conn), db.watches(conn), TOKEN, nav=nav))
        if path == "/api/tasks":
            return self._json(200, {"tasks": self.server.recent_tasks()})
        if path.startswith("/api/task/"):
            rec = self.server.tasks.get(path[10:])
            if rec is None:
                raise HttpError(404, "no such task")
            return self._json(200, _public(rec))
        if path.startswith("/out/"):
            target = _safe_child(paths.file("out"), path[5:])
            return self._send(200, target.read_bytes(), _TYPES.get(target.suffix, "application/octet-stream"),
                              extra={"Content-Security-Policy": "sandbox"})
        if path == "/favicon.ico":
            target = _safe_child(Path(str(_STATIC)), "favicon.svg")
            return self._send(200, target.read_bytes(), "image/svg+xml")
        if path.startswith("/static/"):
            target = _safe_child(Path(str(_STATIC)), path[8:])
            return self._send(200, target.read_bytes(), _TYPES.get(target.suffix, "application/octet-stream"))
        raise HttpError(404, "not found")

    def _post(self):
        path = urlparse(self.path).path
        ctype = self.headers.get("Content-Type", "")
        is_json = ctype.startswith("application/json")
        length = _int(self.headers.get("Content-Length") or 0)
        if length < 0:
            raise HttpError(400, "invalid content-length")
        if length > (1_000_000 if is_json else 5_000_000):
            raise HttpError(413, "body too large")
        raw = self.rfile.read(length)
        body = {} if is_json else _form(raw, ctype)
        if is_json:
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                raise HttpError(400, "invalid JSON")
            if not isinstance(body, dict):
                raise HttpError(400, "body must be an object")
        token = self.headers.get("X-OB-Token") or str(body.get("ob_token") or "")
        if not secrets.compare_digest(token, TOKEN):
            raise HttpError(403, "forbidden")
        cfg = config.load()
        conn = self.server.conn
        if path.startswith("/onboarding/"):
            n = _step(path[12:])
            was_complete = config.first_incomplete_step(cfg) is None
            errors = onboarding.STEPS[n - 1][3](cfg, body)
            if errors:
                nav = db.nav_summary(conn, cfg["preferences"]["min_score"])
                return self._send(200, onboarding.page(cfg, n, TOKEN, body, errors, nav=nav))
            if n not in cfg["onboarding"]["done_steps"]:
                cfg["onboarding"]["done_steps"].append(n)
            config.save(cfg)
            return self._send(302, "", extra={"Location": onboarding.next_url(cfg, n, was_complete)})
        if path == "/api/seen":
            jid = _int(body.get("id"))
            seen = bool(body.get("seen", True))
            try:
                stamp = db.set_seen(conn, jid, seen)
            except LookupError as exc:
                raise HttpError(404, str(exc))
            summary = db.nav_summary(conn, cfg["preferences"]["min_score"])
            return self._json(200, {"ok": True, "id": jid, "seen": seen, "seen_at": stamp,
                                    "unseen_digest": summary["unseen_digest"]})
        if path == "/api/seen/all":
            raw_ids = body.get("ids")
            if raw_ids is not None:
                if not isinstance(raw_ids, list):
                    raise HttpError(400, "ids must be a list")
                ids = [_int(x) for x in raw_ids]
            else:
                ids = None
            updated = db.mark_all_seen(conn, ids)
            summary = db.nav_summary(conn, cfg["preferences"]["min_score"])
            return self._json(200, {"ok": True, "updated": updated, "unseen_digest": summary["unseen_digest"]})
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
                res = self.server.enqueue_add(cfg, body.get("url"), body.get("text"))
            except ValueError as exc:
                raise HttpError(400, str(exc))
            return self._json(200, res)
        if path == "/api/tailor":
            jid = _int(body.get("id"))
            return self._json(200, self.server.enqueue_tailor(cfg, jid))
        if path == "/api/qa":
            jid = _int(body.get("id"))
            questions = str(body.get("questions") or "")
            return self._json(200, self.server.enqueue_qa(cfg, jid, questions))
        if path == "/api/fetch":
            return self._json(200, self.server.enqueue_fetch(cfg))
        if path.startswith("/api/task/") and path.endswith("/cancel"):
            return self._json(200, self.server.cancel(path[10:-7]))
        if path == "/api/source/keys":
            name = body.get("name")
            if not isinstance(name, str) or name not in sources.SOURCES or not getattr(sources.SOURCES[name], "KEY_FIELDS", ()):
                raise HttpError(400, "unknown key source")
            fields = sources.SOURCES[name].KEY_FIELDS
            for field in fields:
                value = body.get(field, "")
                if not isinstance(value, str) or len(value) > 4096 or any(ord(c) < 32 or ord(c) == 127 for c in value):
                    raise HttpError(400, "invalid API key")
            keys = cfg["sources"].setdefault("keys", {}).setdefault(name, {})
            for field in fields:
                if value := body.get(field, "").strip():
                    keys[field] = value
            config.save(cfg)
            return self._json(200, {"ok": True})
        if path == "/api/source/toggle":
            name = str(body.get("name") or "")
            if name not in sources.SOURCES:
                raise HttpError(400, "unknown source")
            if body.get("enabled") and not sources.has_keys(cfg, name):
                raise HttpError(400, "Add the API key first")
            cfg["sources"].setdefault("enabled", {})[name] = bool(body.get("enabled"))
            config.save(cfg)
            return self._json(200, {"ok": True})
        if path == "/api/feed/add":
            url, label = str(body.get("url") or "").strip(), str(body.get("label") or "").strip()
            feeds = cfg["sources"].setdefault("feeds", [])
            if any(f["url"] == url for f in feeds):
                raise HttpError(400, "Feed already added")
            try:
                sources.feed.validate(url)
            except ValueError as exc:
                raise HttpError(400, str(exc))
            feeds.append({"url": url, "label": label})
            config.save(cfg)
            return self._json(200, {"ok": True})
        if path == "/api/feed/remove":
            cfg["sources"]["feeds"] = [f for f in cfg["sources"].get("feeds", []) if f["url"] != body.get("url")]
            config.save(cfg)
            return self._json(200, {"ok": True})
        if path == "/api/watch/add":
            try:
                wid = watch.add(conn, str(body.get("company") or "").strip(), str(body.get("career_url") or "").strip())
            except (watch.Unsupported, ValueError) as exc:
                raise HttpError(400, str(exc))
            return self._json(200, {"ok": True, "id": wid})
        if path == "/api/watch/toggle":
            db.set_watch_enabled(conn, _int(body.get("id")), bool(body.get("enabled")))
            return self._json(200, {"ok": True})
        if path == "/api/watch/remove":
            db.remove_watch(conn, _int(body.get("id")))
            return self._json(200, {"ok": True})
        raise HttpError(404, "not found")


def _int(value):
    if isinstance(value, bool):
        raise HttpError(400, "invalid id")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise HttpError(400, "invalid id")


def _step(value):
    n = _int(value) if value.isdigit() else 0
    if not 1 <= n <= len(onboarding.STEPS):
        raise HttpError(404, "no such step")
    return n


def _form(raw, ctype):
    if ctype.startswith("multipart/form-data"):
        msg = BytesParser(policy=email.policy.HTTP).parsebytes(f"Content-Type: {ctype}\r\n\r\n".encode() + raw)
        out = {}
        for part in msg.iter_parts():
            name = part.get_param("name", header="content-disposition")
            if not name:
                continue
            data = part.get_payload(decode=True) or b""
            val = (part.get_filename() or "", data) if part.get_filename() is not None else data.decode("utf-8", "replace")
            out[name] = out[name] + [val] if isinstance(out.get(name), list) else [out[name], val] if name in out else val
        return out
    return {k: v[0] if len(v) == 1 else v
            for k, v in parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True).items()}


_PRIVATE = ("fn", "cancel")
_ACTIVE = ("running", "queued")
_RECENT_S = 600


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _public(rec):
    out = {k: v for k, v in rec.items() if k not in _PRIVATE}
    if rec.get("_t0"):
        out["elapsed"] = int((rec.get("_t1") or time.monotonic()) - rec["_t0"])
    out.pop("_t0", None)
    out.pop("_t1", None)
    return out


def _job_label(conn, jid):
    row = db.get_job(conn, jid)
    return f"{row['company']} — {row['title']}" if row else f"job #{jid}"


class Server(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, port):
        super().__init__(("127.0.0.1", port), Handler)
        self.conn = db.connect()
        onboarding.CTX["server"] = self
        self.tasks = {}
        self.last_fetch_task = None
        self.queue = queue.Queue()
        self._lock = threading.Lock()
        threading.Thread(target=self._worker, daemon=True).start()

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]

    def enqueue(self, fn, kind="task", label="", feature=None, cfg=None, job=None):
        """fn(task) runs on the worker thread; task["progress"] may be updated by fn.

        One active task per (kind, job): a repeat click returns the existing id with duplicate=True.
        """
        with self._lock:
            # ponytail: retain finished tasks for one hour; use durable history if longer retention is needed.
            for tid, rec in list(self.tasks.items()):
                if rec["state"] not in _ACTIVE and rec.get("_t1") is not None and time.monotonic() - rec["_t1"] > 3600:
                    del self.tasks[tid]
            dup = next((r for r in self.tasks.values() if r["state"] in _ACTIVE and (r["kind"], r["job"]) == (kind, job)), None)
            if dup:
                return {"queued": True, "task": dup["id"], "duplicate": True}
            tid = secrets.token_hex(4)
            eff = config.llm_for(cfg, feature) if cfg and feature else {}
            self.tasks[tid] = {
                "id": tid, "kind": kind, "label": label, "feature": feature, "job": job,
                "model": eff.get("model"), "host": urlparse(eff.get("base_url") or "").hostname,
                "state": "queued", "progress": None, "queued_at": _now(), "started_at": None, "finished_at": None,
                "fn": fn, "cancel": threading.Event(),
            }
        self.queue.put(tid)
        return {"queued": True, "task": tid}

    progress = staticmethod(lambda task: _progress(task))

    def enqueue_add(self, cfg, url, text, notify=False):
        url, text = extract.validate(url, text)

        def run(task):
            jid = extract.add(self.conn, cfg, url, text)
            if notify:
                from .. import telegram
                telegram.send(cfg, f"Added. /show {jid}")
            return {"id": jid}

        return self.enqueue(run, "add", "Add job: " + (urlparse(url or "").hostname or "pasted text"),
                            "extract", cfg, url or hashlib.sha1(text.encode()).hexdigest()[:12])

    def enqueue_fetch(self, cfg):
        res = self.enqueue(lambda t: pipeline.run_daily(self.conn, cfg, progress=_progress(t)),
                           "fetch", "Fetch and rank new jobs", "rank", cfg)
        self.last_fetch_task = res["task"]
        return res

    def enqueue_tailor(self, cfg, jid):
        return self.enqueue(lambda t: tailor.tailor(self.conn, cfg, jid), "tailor",
                            "Tailor CV for " + _job_label(self.conn, jid), "tailor", cfg, jid)

    def enqueue_qa(self, cfg, jid, questions):
        return self.enqueue(lambda t: qa.run(self.conn, cfg, jid, questions), "qa",
                            "Answer questions for " + _job_label(self.conn, jid), "qa", cfg, jid)

    def cancel(self, tid):
        rec = self.tasks.get(tid)
        if rec is None:
            raise HttpError(404, "no such task")
        with self._lock:
            if rec["state"] == "queued":
                rec.update(state="cancelled", finished_at=_now(), _t1=time.monotonic())
            elif rec["state"] == "running":
                rec["cancel"].set()
                rec["progress"] = "stopping after the current call"
        return {"ok": True, "state": rec["state"]}

    def recent_tasks(self):
        with self._lock:
            recs = sorted(self.tasks.values(), key=lambda r: (r["state"] not in _ACTIVE, r["queued_at"]))
        active = [r for r in recs if r["state"] in _ACTIVE]
        done = [r for r in recs if r["state"] not in _ACTIVE and r.get("_t1") and time.monotonic() - r["_t1"] < _RECENT_S]
        return [_public(r) for r in active + done[-10:]]

    def _worker(self):
        while True:
            tid = self.queue.get()
            with self._lock:
                rec = self.tasks.get(tid)
                if rec is None or rec["state"] != "queued":
                    continue
                rec.update(state="running", started_at=_now(), _t0=time.monotonic())
            llm.set_cancel(rec["cancel"])
            try:
                rec.update(state="done", result=_url(rec["fn"](rec)))
            except llm.Cancelled:
                rec.update(state="cancelled")
            except Exception as exc:
                traceback.print_exc(file=sys.stderr)
                rec.update(state="error", error=str(exc) or type(exc).__name__)
            rec.update(finished_at=_now(), _t1=time.monotonic(), progress=None)


def _progress(task):
    def set_progress(text):
        task["progress"] = text
    return set_progress


def make_server(port):
    return Server(port)
