import json
import sqlite3
import threading

import pytest

from offerbound import db, normalize, paths


@pytest.fixture
def conn():
    c = db.connect()
    yield c
    c.close()


def make_job(**overrides):
    fields = dict(
        fingerprint=normalize.make_fingerprint("Acme", "Backend Engineer"),
        source="remotive",
        company="Acme",
        title="Backend Engineer",
        url="https://acme.example/jobs/1",
        source_url="https://remotive.com/remote-jobs/1",
        location="Amsterdam",
        remote_type="remote",
        description="Build things",
        posted_at="2026-11-25T00:00:00+00:00",
    )
    fields.update(overrides)
    return normalize.Job(**fields)


def test_connect_sets_up(conn):
    assert isinstance(conn, sqlite3.Connection)
    assert conn.row_factory is sqlite3.Row
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert db.get_meta(conn, "schema_version") == "4"
    assert db.get_meta(conn, "missing") is None
    db.set_meta(conn, "k", "v")
    db.set_meta(conn, "k", "v2")
    assert db.get_meta(conn, "k") == "v2"


def test_connect_is_idempotent(conn):
    db.connect().close()
    assert db.get_job(conn, 1) is None


def test_upsert_dedupes(conn):
    j = make_job()
    assert db.upsert_job(conn, j)[1] and not db.upsert_job(conn, j)[1]


def test_upsert_updates_seen_fields(conn):
    jid, _ = db.upsert_job(conn, make_job())
    row = db.get_job(conn, jid)
    assert row["status"] == "new"
    assert row["first_seen"] and row["last_seen"]
    assert json.loads(row["notes"]) == []
    jid2, inserted = db.upsert_job(
        conn, make_job(url="https://acme.example/jobs/1b", description="New desc", location="Utrecht")
    )
    assert jid2 == jid and not inserted
    row = db.get_job(conn, jid)
    assert row["url"] == "https://acme.example/jobs/1b"
    assert row["description"] == "New desc"
    assert row["location"] == "Utrecht"
    assert row["last_seen"] >= row["first_seen"]


def test_set_status_rejects_unknown(conn):
    with pytest.raises(ValueError):
        db.set_status(conn, 1, "hired")


def test_applied_stamps_time(conn):
    jid, _ = db.upsert_job(conn, make_job())
    assert db.get_job(conn, jid)["applied_at"] is None
    db.set_status(conn, jid, "shortlist")
    assert db.get_job(conn, jid)["applied_at"] is None
    db.set_status(conn, jid, "applied")
    row = db.get_job(conn, jid)
    assert row["status"] == "applied" and row["applied_at"]


def test_rank_and_error(conn):
    jid, _ = db.upsert_job(conn, make_job())
    assert [r["id"] for r in db.pending_rank(conn)] == [jid]
    db.set_rank_error(conn, jid, "boom")
    assert db.get_job(conn, jid)["rank_error"] == "boom"
    db.set_rank(conn, jid, 80, "good fit", "eu", "eligible", "says EU ok")
    row = db.get_job(conn, jid)
    assert row["score"] == 80 and row["reason"] == "good fit" and row["lane"] == "eu"
    assert row["eligibility"] == "eligible" and row["evidence"] == "says EU ok"
    assert row["rank_error"] is None
    assert db.pending_rank(conn) == []


def test_rank_retry_cap(conn):
    jid, _ = db.upsert_job(conn, make_job())
    for _ in range(db.MAX_RANK_ATTEMPTS):
        assert [r["id"] for r in db.pending_rank(conn)] == [jid]
        db.set_rank_error(conn, jid, "boom")
    assert db.get_job(conn, jid)["rank_attempts"] == db.MAX_RANK_ATTEMPTS
    assert db.pending_rank(conn) == []


def test_migration_from_v1():
    raw = sqlite3.connect(paths.file("offerbound.db"))
    raw.executescript(db._SCHEMA)
    raw.close()
    conn = db.connect()
    assert db.get_meta(conn, "schema_version") == "4"
    cols = [r[1] for r in conn.execute("PRAGMA table_info(jobs)")]
    assert "rank_attempts" in cols and "unavailable" in cols and "seen_at" in cols
    conn.close()
    assert db.get_meta(db.connect(), "schema_version") == "4"


def test_add_note_appends(conn):
    jid, _ = db.upsert_job(conn, make_job())
    db.add_note(conn, jid, "first")
    db.add_note(conn, jid, "second")
    notes = json.loads(db.get_job(conn, jid)["notes"])
    assert [n["text"] for n in notes] == ["first", "second"]
    assert all(n["at"] for n in notes)


def test_list_jobs_filters(conn):
    a, _ = db.upsert_job(conn, make_job(fingerprint="a", title="A"))
    b, _ = db.upsert_job(conn, make_job(fingerprint="b", title="B"))
    c, _ = db.upsert_job(conn, make_job(fingerprint="c", title="C"))
    d, _ = db.upsert_job(conn, make_job(fingerprint="d", title="D"))
    db.set_rank(conn, a, 50, "", None, None, None)
    db.set_rank(conn, b, 70, "", None, None, None)
    db.set_rank(conn, c, 90, "", None, "ineligible", None)
    ids = lambda rows: [r["id"] for r in rows]
    assert ids(db.list_jobs(conn, None, None, None, False)) == [c, b, a, d]
    assert ids(db.list_jobs(conn, None, 60, None, False)) == [c, b]
    assert ids(db.list_jobs(conn, None, 60, None, True)) == [b]
    db.set_status(conn, b, "applied")
    assert ids(db.list_jobs(conn, None, None, ("applied",), False)) == [b]
    assert ids(db.list_jobs(conn, None, None, ("new",), True)) == [a, d]
    assert ids(db.list_jobs(conn, 1, None, None, False)) == [c, b, a, d]
    assert ids(db.list_jobs(conn, None, None, None, False, limit=1)) == [c]
    conn.execute("UPDATE jobs SET first_seen = '2000-01-01T00:00:00+00:00' WHERE id = ?", (a,))
    assert ids(db.list_jobs(conn, 1, None, None, False)) == [c, b, d]


def test_source_runs_latest(conn):
    db.record_source_run(conn, "remotive", True, 10, None)
    db.record_source_run(conn, "remotive", False, 0, "timeout")
    db.record_source_run(conn, "arbeitnow", True, 3, None)
    runs = db.last_source_runs(conn)
    assert set(runs) == {"remotive", "arbeitnow"}
    assert runs["remotive"]["ok"] == 0 and runs["remotive"]["error"] == "timeout"
    assert runs["arbeitnow"]["count"] == 3


def test_concurrent_writes_are_serialized(conn):
    errors = []

    def run(fn):
        threads = [threading.Thread(target=lambda: _catch(fn, errors)) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    run(lambda: [db.upsert_job(conn, make_job()) for _ in range(50)])
    assert errors == []
    assert conn.execute("SELECT count(*) FROM jobs").fetchone()[0] == 1
    jid = db.get_job(conn, 1)["id"]
    run(lambda: [db.add_note(conn, jid, "n") for _ in range(50)])
    assert errors == []
    assert len(json.loads(db.get_job(conn, jid)["notes"])) == 100


def _catch(fn, errors):
    try:
        fn()
    except Exception as e:
        errors.append(e)


def test_watches(conn):
    wid = db.add_watch(conn, "Acme", "https://acme.example/careers", "greenhouse", "acme")
    rows = db.watches(conn)
    assert [r["id"] for r in rows] == [wid]
    assert rows[0]["enabled"] == 1 and rows[0]["kind"] == "greenhouse" and rows[0]["board_id"] == "acme"
    db.set_watch_enabled(conn, wid, False)
    assert db.watches(conn)[0]["enabled"] == 0
    db.remove_watch(conn, wid)
    assert db.watches(conn) == []

def test_upsert_sets_sponsor_signal_on_update(conn):
    jid, _ = db.upsert_job(conn, make_job())
    assert db.get_job(conn, jid)["sponsor_signal"] is None
    db.upsert_job(conn, make_job(sponsor_signal="ind"))
    assert db.get_job(conn, jid)["sponsor_signal"] == "ind"
    db.upsert_job(conn, make_job())
    assert db.get_job(conn, jid)["sponsor_signal"] == "ind"


def test_seen_and_mark_all_seen(conn):
    j1, _ = db.upsert_job(conn, make_job(fingerprint="s1", title="Role A"))
    j2, _ = db.upsert_job(conn, make_job(fingerprint="s2", title="Role B"))
    assert db.get_job(conn, j1)["seen_at"] is None
    stamp = db.set_seen(conn, j1, True)
    assert stamp and db.get_job(conn, j1)["seen_at"] == stamp
    assert db.set_seen(conn, j1, False) is None
    assert db.get_job(conn, j1)["seen_at"] is None
    with pytest.raises(LookupError):
        db.set_seen(conn, 999999, True)
    assert db.mark_all_seen(conn, []) == 0
    assert db.mark_all_seen(conn, [j1]) == 1
    assert db.get_job(conn, j1)["seen_at"] is not None
    assert db.get_job(conn, j2)["seen_at"] is None
    assert db.mark_all_seen(conn) == 1
    assert db.get_job(conn, j2)["seen_at"] is not None


def test_nav_summary_counts(conn):
    j1, _ = db.upsert_job(conn, make_job(fingerprint="n1", title="Top Unseen"))
    db.set_rank(conn, j1, 90, "Great", "remote", "confirmed", "")
    j2, _ = db.upsert_job(conn, make_job(fingerprint="n2", title="Seen One"))
    db.set_rank(conn, j2, 85, "Good", "remote", "likely", "")
    db.set_seen(conn, j2, True)
    j3, _ = db.upsert_job(conn, make_job(fingerprint="n3", title="Applied One"))
    db.set_rank(conn, j3, 80, "Ok", "remote", "confirmed", "")
    db.set_status(conn, j3, "applied")
    j4, _ = db.upsert_job(conn, make_job(fingerprint="n4", title="Shortlisted"))
    db.set_rank(conn, j4, 88, "Nice", "remote", "confirmed", "")
    db.set_status(conn, j4, "shortlist")
    j5, _ = db.upsert_job(conn, make_job(fingerprint="n5", title="Unavailable"))
    db.set_rank(conn, j5, 95, "Gone", "remote", "confirmed", "")
    conn.execute("UPDATE jobs SET unavailable = 1 WHERE id = ?", (j5,))
    db.record_source_run(conn, "remotive", True, 12, None)
    db.record_source_run(conn, "himalayas", False, 0, "timeout")
    s = db.nav_summary(conn, 70)
    assert s["unseen_digest"] == 1
    assert s["all_count"] == 4
    assert s["applied_count"] == 1
    assert s["shortlist_count"] == 1
    assert s["sources_ok"] == 1 and s["sources_total"] == 2
    assert s["last_fetch_at"] is not None
