import re
import time

import requests

from offerbound import db, extract, qa, tailor

_API = "https://api.telegram.org/bot"
_CMD_RE = re.compile(r"^/([a-z]+)(?:@\w+)?(?:\s+(.*))?$", re.IGNORECASE | re.DOTALL)
_STATUS_CMDS = tuple(s for s in db.STATUSES if s != "new")
_COMMANDS = ("list", "show", "tailor", "qa", "add", "note", *_STATUS_CMDS)
HELP = (
    "offerbound\n"
    "/list top new jobs from the last 24h\n"
    "/show <id> job detail\n"
    "/tailor <id> tailored CV and cover letter\n"
    "/qa <id> then paste form questions, one per line\n"
    "/add <url or pasted text> add a posting\n"
    "/note <id> <text> add a note\n"
    + "".join(f"/{s} <id> mark as {s}\n" for s in _STATUS_CMDS)
    + "/help this message"
)


def _redact(text, token):
    return str(text).replace(token, "***") if token else str(text)


def _post(token, method, data, files=None):
    r = requests.post(f"{_API}{token}/{method}", data=data, files=files, timeout=20)
    body = r.json() if r.content else {}
    if not body.get("ok"):
        raise RuntimeError(body.get("description") or f"HTTP {r.status_code}")


def send(cfg, text, file=None):
    tg = cfg.get("telegram") or {}
    token, chat_id = tg.get("bot_token"), tg.get("chat_id")
    if not (tg.get("enabled") and token and chat_id):
        return None
    try:
        if file is not None:
            with open(file, "rb") as fh:
                _post(token, "sendDocument", {"chat_id": chat_id, "caption": text[:1024]}, {"document": fh})
            return None
        for i in range(0, max(len(text), 1), 4000):
            _post(token, "sendMessage", {"chat_id": chat_id, "text": text[i:i + 4000]})
    except Exception:
        pass
    return None


def send_test(token, chat_id):
    try:
        _post(token, "sendMessage", {"chat_id": chat_id, "text": "offerbound: Telegram connected"})
        return True, "ok"
    except Exception as exc:
        return False, _redact(f"{type(exc).__name__}: {exc}", token)


def parse_command(text):
    m = _CMD_RE.match((text or "").strip())
    if not m or m.group(1).lower() not in _COMMANDS:
        return ("help", "")
    return (m.group(1).lower(), (m.group(2) or "").strip())


def _line(job):
    return f"#{job['id']} [{job['score'] if job['score'] is not None else '-'}] {job['company']}: {job['title']}"


def _handle(conn, cfg, cmd, arg, server=None):
    if cmd == "help":
        return HELP
    if cmd == "list":
        jobs = db.list_jobs(conn, 24, cfg["preferences"]["min_score"], ("new",), True, limit=10)
        return "\n".join(_line(j) for j in jobs) or "No new jobs in the last 24h."
    if cmd == "add":
        if not arg:
            return "Usage: /add <url or pasted job text>"
        is_url = arg.startswith("http")
        if server is not None:
            res = server.enqueue_add(cfg, arg if is_url else None, None if is_url else arg, notify=True)
            return "Add already in progress; wait for it to finish." if res.get("duplicate") else "Queued, I'll message you when done"
        job_id = extract.add(conn, cfg, arg if is_url else "", "" if is_url else arg)
        return f"Added. /show {job_id}"
    head, _, rest = arg.partition("\n") if cmd == "qa" else arg.partition(" ")
    rest = rest.strip()
    try:
        job_id = int(head)
    except ValueError:
        return "That command needs a numeric job id. Try /help."
    job = db.get_job(conn, job_id)
    if not job:
        return f"No job with id {job_id}."
    if cmd == "show":
        bits = [_line(job), job["location"] or "", f"status: {job['status']}", job["reason"] or "", job["url"] or ""]
        return "\n".join(b for b in bits if b)
    if cmd in _STATUS_CMDS:
        db.set_status(conn, job_id, cmd)
        return f"{job['company']}: {cmd}"
    if cmd == "note":
        if not rest:
            return f"Usage: /note {job_id} <text>"
        db.add_note(conn, job_id, rest)
        return f"Noted on {job['company']}."
    caption = f"{job['title']} at {job['company']}"
    if cmd == "qa":
        if not rest:
            return f"Usage: /qa {job_id} then paste the questions on the following lines."

        def run_qa(task=None):
            result = qa.run(conn, cfg, job_id, rest)
            if task is not None:
                send(cfg, f"{len(result['answers'])} answers ready. {caption}", file=result["path"])
            return result

        if server is None:
            result = run_qa()
            return f"{len(result['answers'])} answers ready.\n{result['path']}"
        return _queued(server.enqueue(run_qa, "qa", "Answer questions for " + caption, "qa", cfg, job_id), "Q&A")
    if cmd == "tailor":
        def run_tailor(task=None):
            result = tailor.tailor(conn, cfg, job_id)
            send(cfg, "CV. " + caption, file=result["cv"])
            send(cfg, "Cover letter. " + caption, file=result["cover"])
            if task is not None and result.get("violations"):
                send(cfg, "Style warnings:\n" + "\n".join(result["violations"]))
            return result

        if server is None:
            result = run_tailor()
            lines = [str(result["cv"]), str(result["cover"]), *result.get("violations", [])]
            return "\n".join(lines)
        return _queued(server.enqueue(run_tailor, "tailor", "Tailor CV for " + caption, "tailor", cfg, job_id), "Tailoring")
    return HELP


def _queued(res, what):
    return f"{what} already in progress; wait for it to finish." if res.get("duplicate") else f"{what} queued. Files arrive here when ready."


def handle(conn, cfg, cmd, arg, server=None):
    try:
        return _handle(conn, cfg, cmd, arg, server)
    except Exception as exc:
        return f"Error: {type(exc).__name__}"


def poll_forever(conn, cfg_getter, stop, server=None):
    offset = None
    while not stop.is_set():
        cfg = cfg_getter()
        tg = cfg.get("telegram") or {}
        if not (tg.get("enabled") and tg.get("bot_token") and tg.get("chat_id")):
            time.sleep(5)
            continue
        try:
            r = requests.get(
                f"{_API}{tg['bot_token']}/getUpdates",
                params={"offset": offset, "timeout": 30},
                timeout=40,
            )
            for upd in r.json().get("result", []):
                offset = upd["update_id"] + 1
                msg = upd.get("message") or upd.get("edited_message") or {}
                if str((msg.get("chat") or {}).get("id")) != str(tg["chat_id"]):
                    continue
                send(cfg, handle(conn, cfg, *parse_command(msg.get("text")), server=server))
        except Exception:
            time.sleep(5)
