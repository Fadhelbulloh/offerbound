import os
import threading
import time

import pytest

from offerbound import db, llm, normalize, paths, pipeline, sources, sponsors, watch
from offerbound.config import DEFAULTS

CFG = {
    "profile": {**DEFAULTS["profile"], "location_country": "Indonesia", "work_authorization": ["Indonesia"]},
    "preferences": dict(DEFAULTS["preferences"]),
    "llm": DEFAULTS["llm"],
    "sources": {"enabled": {}, "feeds": []},
}


@pytest.fixture
def conn():
    c = db.connect()
    yield c
    c.close()


def _job(company, title, source="remotive", **kw):
    return normalize.Job(fingerprint=normalize.make_fingerprint(company, title), source=source,
                         company=company, title=title, location="Worldwide", remote_type="remote", **kw)


@pytest.fixture
def stub_sources(monkeypatch):
    board = [_job("Acme", "Backend Engineer", description="We offer visa sponsorship"),
             _job("Acme", "Engineering Intern")]
    watched = [_job("Globex", "Platform Engineer", source="watch:Globex")]
    monkeypatch.setattr(sources, "fetch_enabled", lambda conn, cfg: list(board))
    monkeypatch.setattr(watch, "fetch_watched", lambda conn: list(watched))


def test_run_fetch_counts(conn, stub_sources):
    r = pipeline.run_fetch(conn, CFG)
    assert (r.fetched, r.screened_out, r.inserted, r.updated, r.errors) == (3, 1, 2, 0, [])
    titles = {row["title"] for row in conn.execute("SELECT title FROM jobs")}
    assert titles == {"Backend Engineer", "Platform Engineer"}


def test_run_fetch_updates_on_second_run(conn, stub_sources):
    pipeline.run_fetch(conn, CFG)
    r = pipeline.run_fetch(conn, CFG)
    assert (r.inserted, r.updated) == (0, 2)


def test_run_fetch_dedupes(conn, monkeypatch):
    monkeypatch.setattr(sources, "fetch_enabled", lambda conn, cfg: [_job("Acme", "Backend Engineer")] * 2)
    monkeypatch.setattr(watch, "fetch_watched", lambda conn: [_job("Acme", "Backend Engineer")])
    r = pipeline.run_fetch(conn, CFG)
    assert (r.fetched, r.inserted, r.updated) == (3, 1, 0)


def test_run_fetch_sets_sponsor_signal(conn, stub_sources):
    pipeline.run_fetch(conn, CFG)
    row = conn.execute("SELECT sponsor_signal FROM jobs WHERE title = 'Backend Engineer'").fetchone()
    assert row["sponsor_signal"] == "text"


def test_run_fetch_reports_source_errors(conn, stub_sources):
    db.record_source_run(conn, "remoteok", False, 0, "HTTPError: 503")
    db.record_source_run(conn, "remotive", True, 3, None)
    assert pipeline.run_fetch(conn, CFG).errors == ["remoteok: HTTPError: 503"]


def test_run_daily_ranks(conn, stub_sources, monkeypatch):
    monkeypatch.setattr(llm, "complete_json", lambda *a, **k: {"score": 70, "reason": "fine"})
    r = pipeline.run_daily(conn, CFG)
    assert r.inserted == 2
    assert conn.execute("SELECT count(*) FROM jobs WHERE score = 70").fetchone()[0] == 2


def test_run_daily_rejects_concurrent_run(conn, stub_sources, monkeypatch):
    lock = paths.file("run", "fetch.lock")
    monkeypatch.setattr(llm, "complete_json", lambda *a, **kw: {"score": 70, "reason": "fine"})

    def progress(text):
        assert lock.exists()
        with pytest.raises(pipeline.FetchRunning, match="A fetch is already running."):
            pipeline.run_daily(conn, CFG)

    assert pipeline.run_daily(conn, CFG, progress=progress).inserted == 2
    assert not lock.exists()


def test_run_daily_reclaims_stale_lock(conn, stub_sources, monkeypatch):
    lock = paths.file("run", "fetch.lock")
    lock.parent.mkdir(parents=True)
    lock.touch()
    os.utime(lock, (time.time() - 7201,) * 2)
    monkeypatch.setattr(llm, "complete_json", lambda *a, **kw: {"score": 70, "reason": "fine"})
    assert pipeline.run_daily(conn, CFG).inserted == 2
    assert not lock.exists()


def test_run_daily_releases_lock_on_error(conn, monkeypatch):
    def fail(*a):
        assert paths.file("run", "fetch.lock").exists()
        raise ZeroDivisionError

    monkeypatch.setattr(pipeline, "run_fetch", fail)
    with pytest.raises(ZeroDivisionError):
        pipeline.run_daily(conn, CFG)
    assert not paths.file("run", "fetch.lock").exists()

def test_run_fetch_holds_lock(conn, monkeypatch):
    seen = []

    def probe():
        got = pipeline._lock.acquire(blocking=False)
        seen.append(got)
        if got:
            pipeline._lock.release()

    def fetch(conn, cfg):
        t = threading.Thread(target=probe)
        t.start()
        t.join()
        return []

    monkeypatch.setattr(sources, "fetch_enabled", fetch)
    monkeypatch.setattr(watch, "fetch_watched", lambda conn: [])
    pipeline.run_fetch(conn, CFG)
    assert seen == [False]

def test_run_fetch_refreshes_sponsors_when_empty(conn, stub_sources, monkeypatch):
    calls = []
    monkeypatch.setattr(sponsors, "refresh", lambda: calls.append(1))
    pipeline.run_fetch(conn, CFG)
    assert calls == [1]

def test_run_fetch_survives_sponsor_refresh_failure(conn, stub_sources, monkeypatch):
    monkeypatch.setattr(sponsors, "refresh", lambda: 1 / 0)
    assert pipeline.run_fetch(conn, CFG).inserted == 2

def test_run_fetch_skips_refresh_when_loaded(conn, stub_sources, monkeypatch):
    monkeypatch.setattr(sponsors, "load", lambda: {"nl": {"acme"}, "uk": set()})
    monkeypatch.setattr(sponsors, "refresh", lambda: 1 / 0)
    assert pipeline.run_fetch(conn, CFG).inserted == 2
