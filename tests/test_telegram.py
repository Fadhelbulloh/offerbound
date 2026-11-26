import threading
from pathlib import Path

import pytest
import requests

from offerbound import db, normalize, telegram

CFG = {
    "telegram": {"enabled": True, "bot_token": "123:SECRETTOKEN", "chat_id": "555"},
    "preferences": {"min_score": 60},
    "profile": {},
}


def _resp(payload=None, status=200):
    r = requests.Response()
    r.status_code = status
    r._content = (payload or '{"ok": true, "result": []}').encode()
    return r


@pytest.fixture
def conn():
    c = db.connect()
    for i, (company, title, score) in enumerate(
        [("Acme", "Backend Engineer", 90), ("Beta", "Data Engineer", 70), ("Low", "Intern", 10)]
    ):
        db.upsert_job(
            c,
            normalize.Job(
                fingerprint=normalize.make_fingerprint(company, title),
                source="remotive",
                company=company,
                title=title,
                url=f"https://x.example/{i}",
                location="Amsterdam",
                score=score,
            ),
        )
    return c


def test_parse_command():
    assert telegram.parse_command("/list") == ("list", "")
    assert telegram.parse_command("/show 12") == ("show", "12")
    assert telegram.parse_command("/Applied@my_bot  12 ") == ("applied", "12")
    assert telegram.parse_command("/qa 12\nWhy us?\nSalary?") == ("qa", "12\nWhy us?\nSalary?")
    assert telegram.parse_command("/note 12 call Monday") == ("note", "12 call Monday")
    assert telegram.parse_command("/add https://a.example/j") == ("add", "https://a.example/j")
    for text in ("hello", "", None, "/bogus 1", "/help"):
        assert telegram.parse_command(text) == ("help", ""), repr(text)


def test_help_and_list(conn):
    assert "/tailor" in telegram.handle(conn, CFG, "help", "")
    out = telegram.handle(conn, CFG, "list", "")
    assert "Acme" in out and "Backend Engineer" in out and "90" in out
    assert "Beta" in out and "Low" not in out
    assert out.index("Acme") < out.index("Beta")


def test_show_and_bad_ids(conn):
    out = telegram.handle(conn, CFG, "show", "1")
    assert "Acme" in out and "Backend Engineer" in out and "https://x.example/0" in out
    assert "No job with id 999" in telegram.handle(conn, CFG, "show", "999")
    assert "numeric job id" in telegram.handle(conn, CFG, "show", "abc")
    assert "numeric job id" in telegram.handle(conn, CFG, "applied", "")


def test_status_commands(conn):
    for status in ("shortlist", "applied", "screening", "rejected", "offer"):
        out = telegram.handle(conn, CFG, status, "1")
        assert status in out and "Acme" in out
        assert db.get_job(conn, 1)["status"] == status
    assert db.get_job(conn, 1)["applied_at"]


def test_note(conn):
    out = telegram.handle(conn, CFG, "note", "2 call Monday")
    assert "Beta" in out
    assert "call Monday" in db.get_job(conn, 2)["notes"]
    assert "Usage" in telegram.handle(conn, CFG, "note", "2")


def test_tailor_sends_files(conn, monkeypatch, tmp_path):
    cv, cover = tmp_path / "cv.pdf", tmp_path / "cover.pdf"
    cv.write_bytes(b"a")
    cover.write_bytes(b"b")
    monkeypatch.setattr(
        telegram.tailor, "tailor",
        lambda c, cfg, jid: {"cv": cv, "cover": cover, "violations": ["cv: [x] y"], "format": "pdf"},
    )
    sent = []
    monkeypatch.setattr(telegram, "send", lambda cfg, text, file=None: sent.append((text, file)))
    out = telegram.handle(conn, CFG, "tailor", "1")
    assert str(cv) in out and str(cover) in out and "cv: [x] y" in out
    assert [f for _, f in sent if f] == [cv, cover]


def test_qa(conn, monkeypatch, tmp_path):
    calls = []

    def fake_run(c, cfg, jid, text):
        calls.append((jid, text))
        return {"questions": ["q"], "answers": [{}], "path": tmp_path / "qa.html"}

    monkeypatch.setattr(telegram.qa, "run", fake_run)
    out = telegram.handle(conn, CFG, "qa", "1\nWhy us?")
    assert calls == [(1, "Why us?")] and str(tmp_path / "qa.html") in out
    assert "Usage" in telegram.handle(conn, CFG, "qa", "1")


class _Srv:
    def __init__(self):
        self.calls = []

    def enqueue(self, fn, kind, label, feature, cfg, job):
        self.calls.append((kind, label, feature, job))
        dup = any(c[0] == kind and c[3] == job for c in self.calls[:-1])
        return {"queued": True, "task": "t1", **({"duplicate": True} if dup else {})}


def test_tailor_and_qa_use_server_queue(conn, monkeypatch):
    ran = []
    monkeypatch.setattr(telegram.tailor, "tailor", lambda *a: ran.append("tailor"))
    monkeypatch.setattr(telegram.qa, "run", lambda *a: ran.append("qa"))
    srv = _Srv()
    assert "queued" in telegram.handle(conn, CFG, "tailor", "1", server=srv)
    assert "already in progress" in telegram.handle(conn, CFG, "tailor", "1", server=srv)
    assert "queued" in telegram.handle(conn, CFG, "qa", "1\nWhy us?", server=srv)
    assert [c[:1] + c[2:] for c in srv.calls] == [("tailor", "tailor", 1), ("tailor", "tailor", 1), ("qa", "qa", 1)]
    assert srv.calls[0][1] == "Tailor CV for Backend Engineer at Acme"
    assert ran == []


def test_add(conn, monkeypatch):
    monkeypatch.setattr(telegram.extract, "add", lambda c, cfg, url, text: 7)
    assert "/show 7" in telegram.handle(conn, CFG, "add", "https://a.example/j")
    assert "/show 7" in telegram.handle(conn, CFG, "add", "pasted job text")
    assert "Usage" in telegram.handle(conn, CFG, "add", "")


def test_handle_never_raises(conn, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("token 123:SECRETTOKEN leaked")

    monkeypatch.setattr(telegram.extract, "add", boom)
    out = telegram.handle(conn, CFG, "add", "https://a.example/j")
    assert out == "Error: RuntimeError"


def test_disabled_send_noop(monkeypatch):
    monkeypatch.setattr(requests, "post", lambda *a, **k: pytest.fail("network"))
    telegram.send({"telegram": {"enabled": False, "bot_token": "t", "chat_id": "1"}}, "hi")
    telegram.send({"telegram": {"enabled": True, "bot_token": "", "chat_id": "1"}}, "hi")
    telegram.send({"telegram": {"enabled": True, "bot_token": "t", "chat_id": ""}}, "hi")


def test_send_chunks_and_swallows(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(requests, "post", lambda url, **kw: calls.append((url, kw)) or _resp())
    telegram.send(CFG, "x" * 9000)
    assert len(calls) == 3
    assert all(u.endswith("/sendMessage") and kw["timeout"] == 20 for u, kw in calls)
    assert all("SECRETTOKEN" in u for u, _ in calls)
    assert calls[0][1]["data"]["chat_id"] == "555"
    f = tmp_path / "cv.pdf"
    f.write_bytes(b"pdf")
    calls.clear()
    telegram.send(CFG, "cap", file=f)
    assert calls[0][0].endswith("/sendDocument") and "document" in calls[0][1]["files"]
    assert calls[0][1]["data"]["caption"] == "cap"

    def boom(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr(requests, "post", boom)
    assert telegram.send(CFG, "hi") is None


def test_send_test(monkeypatch):
    monkeypatch.setattr(requests, "post", lambda url, **kw: _resp())
    assert telegram.send_test("123:SECRETTOKEN", "555") == (True, "ok")
    monkeypatch.setattr(requests, "post", lambda url, **kw: _resp('{"ok": false, "description": "chat not found"}', 400))
    ok, msg = telegram.send_test("123:SECRETTOKEN", "555")
    assert not ok and "chat not found" in msg

    def boom(url, **kw):
        raise requests.ConnectionError("https://api.telegram.org/bot123:SECRETTOKEN/x")

    monkeypatch.setattr(requests, "post", boom)
    ok, msg = telegram.send_test("123:SECRETTOKEN", "555")
    assert not ok and "SECRETTOKEN" not in msg


def test_foreign_chat_ignored(conn, monkeypatch):
    stop = threading.Event()
    updates = {
        "ok": True,
        "result": [
            {"update_id": 1, "message": {"chat": {"id": 999}, "text": "/help"}},
            {"update_id": 2, "message": {"chat": {"id": 555}, "text": "/help"}},
        ],
    }
    gets, posts, handled = [], [], []

    def fake_get(url, **kw):
        gets.append((url, kw))
        stop.set()
        return _resp(__import__("json").dumps(updates))

    monkeypatch.setattr(requests, "get", fake_get)
    monkeypatch.setattr(requests, "post", lambda url, **kw: posts.append((url, kw)) or _resp())
    monkeypatch.setattr(telegram, "handle", lambda c, cfg, cmd, arg, server=None: handled.append(cmd) or "reply")
    telegram.poll_forever(conn, lambda: CFG, stop)
    assert handled == ["help"]
    assert len(posts) == 1 and posts[0][1]["data"]["chat_id"] == "555"
    assert gets[0][1]["params"]["timeout"] == 30 and gets[0][1]["timeout"] == 40


def test_poll_disabled_sleeps(monkeypatch):
    stop = threading.Event()
    monkeypatch.setattr(requests, "get", lambda *a, **k: pytest.fail("network"))
    monkeypatch.setattr(telegram.time, "sleep", lambda s: stop.set())
    telegram.poll_forever(None, lambda: {"telegram": {"enabled": False, "bot_token": "", "chat_id": ""}}, stop)
