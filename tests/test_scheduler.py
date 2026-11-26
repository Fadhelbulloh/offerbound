from datetime import datetime

from offerbound import config, db, pipeline, scheduler, sponsors, telegram
from offerbound.scheduler import due


def dt(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M")


def test_due_daily():
    assert due(dt("2026-11-26 07:05"), dt("2026-11-25 07:01"), "07:00", None)[0]


def test_not_due_before_time():
    assert not due(dt("2026-11-26 06:59"), dt("2026-11-25 07:01"), "07:00", None)[0]


def test_weekly():
    assert due(dt("2026-12-03 01:00"), None, "07:00", dt("2026-11-26 01:00"))[1]


def test_already_ran_today_and_invalid_time():
    assert not due(dt("2026-11-26 08:00"), dt("2026-11-26 07:30"), "07:00", None)[0]
    assert due(dt("2026-11-26 07:05"), None, "garbage", dt("2026-11-26 07:00")) == (True, False)


def _done_cfg():
    cfg = config.load()
    cfg["onboarding"]["done_steps"] = list(range(1, config.ONBOARDING_STEPS + 1))
    cfg["telegram"] = {"enabled": True, "bot_token": "t", "chat_id": "1"}
    config.save(cfg)


def test_tick_runs_daily_and_weekly(monkeypatch):
    _done_cfg()
    calls = []
    monkeypatch.setattr(pipeline, "run_daily", lambda conn, cfg, **kw: pipeline.FetchResult(inserted=2, updated=1, screened_out=3, errors=["x: boom"]))
    monkeypatch.setattr(telegram, "send", lambda cfg, text: calls.append(text))
    monkeypatch.setattr(sponsors, "refresh", lambda: calls.append("refresh"))
    conn = db.connect()
    now = dt("2026-11-26 07:05")
    scheduler.tick(conn, 8790, now=now)
    assert db.get_meta(conn, "last_daily") == now.isoformat()
    assert db.get_meta(conn, "last_weekly") == now.isoformat()
    assert "refresh" in calls
    msg = next(c for c in calls if c != "refresh")
    assert "http://127.0.0.1:8790/" in msg and "2 new, 1 updated, 3 screened out" in msg and "x: boom" in msg
    calls.clear()
    scheduler.tick(conn, 8790, now=dt("2026-11-26 08:00"))
    assert calls == []


def test_tick_uses_server_queue(monkeypatch):
    _done_cfg()
    monkeypatch.setattr(pipeline, "run_daily", lambda conn, cfg, **kw: 1 / 0)
    monkeypatch.setattr(sponsors, "refresh", lambda: None)

    class Srv:
        calls = []

        def enqueue(self, fn, kind, label, feature, cfg):
            self.calls.append(kind)
            return {"queued": True, "task": "x"}

    conn = db.connect()
    scheduler.tick(conn, 8787, now=dt("2026-11-26 07:05"), server=Srv())
    assert Srv.calls == ["fetch"] and db.get_meta(conn, "last_daily") is None


def test_tick_skips_when_onboarding_incomplete(monkeypatch):
    monkeypatch.setattr(pipeline, "run_daily", lambda conn, cfg, **kw: 1 / 0)
    conn = db.connect()
    scheduler.tick(conn, 8787, now=dt("2026-11-26 07:05"))
    assert db.get_meta(conn, "last_daily") is None


def test_tick_swallows_errors_and_does_not_retry_every_minute(monkeypatch):
    _done_cfg()
    calls = []
    monkeypatch.setattr(pipeline, "run_daily", lambda conn, cfg, **kw: calls.append(1) or 1 / 0)
    monkeypatch.setattr(sponsors, "refresh", lambda: None)
    conn = db.connect()
    scheduler.tick(conn, 8787, now=dt("2026-11-26 07:05"))
    assert db.get_meta(conn, "last_daily") == dt("2026-11-26 07:05").isoformat()
    scheduler.tick(conn, 8787, now=dt("2026-11-26 07:06"))
    assert calls == [1]

def test_tick_skips_daily_after_onboarding_stamp(monkeypatch):
    _done_cfg()
    monkeypatch.setattr(pipeline, "run_daily", lambda conn, cfg, **kw: 1 / 0)
    monkeypatch.setattr(sponsors, "refresh", lambda: None)
    conn = db.connect()
    db.set_meta(conn, "last_daily", dt("2026-11-26 07:03").isoformat())
    scheduler.tick(conn, 8787, now=dt("2026-11-26 07:04"))
    assert db.get_meta(conn, "last_daily") == dt("2026-11-26 07:03").isoformat()
