import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

from . import paths

_lock = threading.Lock()
STATUSES = ("new", "shortlist", "applied", "screening", "rejected", "offer")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY,
    fingerprint TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL,
    source_url TEXT,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT,
    location TEXT,
    remote TEXT,
    salary_text TEXT,
    description TEXT,
    posted_at TEXT,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    score INTEGER,
    reason TEXT,
    lane TEXT,
    eligibility TEXT,
    evidence TEXT,
    rank_error TEXT,
    sponsor_signal TEXT,
    status TEXT NOT NULL DEFAULT 'new',
    applied_at TEXT,
    notes TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS jobs_score ON jobs(score DESC, first_seen DESC);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status);
CREATE TABLE IF NOT EXISTS watches (
    id INTEGER PRIMARY KEY,
    company TEXT NOT NULL,
    career_url TEXT NOT NULL,
    kind TEXT,
    board_id TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS source_runs (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    ran_at TEXT NOT NULL,
    ok INTEGER NOT NULL,
    count INTEGER NOT NULL,
    error TEXT
);
CREATE INDEX IF NOT EXISTS source_runs_source ON source_runs(source, id DESC);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', '1');
"""
_MIGRATIONS = {
    "2": "ALTER TABLE jobs ADD COLUMN rank_attempts INTEGER NOT NULL DEFAULT 0",
    "3": "ALTER TABLE jobs ADD COLUMN unavailable INTEGER NOT NULL DEFAULT 0",
    "4": "ALTER TABLE jobs ADD COLUMN seen_at TEXT",
}
MAX_RANK_ATTEMPTS = 2


def _now():
    return datetime.now(timezone.utc).isoformat()


def connect():
    conn = sqlite3.connect(paths.file("offerbound.db"), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(_SCHEMA)
    for version, sql in _MIGRATIONS.items():
        if int(get_meta(conn, "schema_version")) < int(version):
            with conn:
                conn.execute(sql)
                conn.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", (version,))
    return conn


def get_meta(conn, key):
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def set_meta(conn, key, value):
    with _lock, conn:
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )


def _salary_text(job):
    if not job.salary_min and not job.salary_max:
        return None
    parts = [str(v) for v in (job.salary_min, job.salary_max) if v]
    text = "-".join(parts)
    if job.salary_currency:
        text = job.salary_currency + " " + text
    if job.salary_period:
        text += " / " + job.salary_period
    return text


def upsert_job(conn, job):
    now = _now()
    with _lock, conn:
        existing = conn.execute("SELECT id FROM jobs WHERE fingerprint = ?", (job.fingerprint,)).fetchone()
        if existing:
            conn.execute(
                "UPDATE jobs SET last_seen = ?, url = COALESCE(?, url), description = COALESCE(?, description),"
                " salary_text = COALESCE(?, salary_text), location = COALESCE(?, location),"
                " source_url = COALESCE(?, source_url), sponsor_signal = COALESCE(?, sponsor_signal) WHERE id = ?",
                (now, job.url, job.description, _salary_text(job), job.location, job.source_url, job.sponsor_signal,
                 existing[0]),
            )
            return existing[0], False
        cur = conn.execute(
            "INSERT INTO jobs (fingerprint, source, source_url, company, title, url, location, remote,"
            " salary_text, description, posted_at, first_seen, last_seen, score, reason, lane, eligibility,"
            " sponsor_signal) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                job.fingerprint, job.source, job.source_url, job.company, job.title, job.url, job.location,
                job.remote_type, _salary_text(job), job.description, job.posted_at, now, now, job.score,
                job.score_reason, job.lane, job.eligibility, job.sponsor_signal,
            ),
        )
        return cur.lastrowid, True


def set_rank(conn, job_id, score, reason, lane, eligibility, evidence):
    with _lock, conn:
        conn.execute(
            "UPDATE jobs SET score = ?, reason = ?, lane = COALESCE(lane, ?), eligibility = COALESCE(eligibility, ?),"
            " evidence = CASE WHEN eligibility IS NULL THEN ? ELSE evidence END, rank_error = NULL WHERE id = ?",
            (score, reason, lane, eligibility, evidence, job_id),
        )


def set_rank_error(conn, job_id, error):
    with _lock, conn:
        conn.execute("UPDATE jobs SET rank_error = ?, rank_attempts = rank_attempts + 1 WHERE id = ?", (error, job_id))


def set_status(conn, job_id, status):
    if status not in STATUSES:
        raise ValueError("invalid status: " + str(status))
    with _lock, conn:
        conn.execute(
            "UPDATE jobs SET status = ?, applied_at = CASE WHEN ? = 'applied' AND applied_at IS NULL THEN ?"
            " ELSE applied_at END WHERE id = ?",
            (status, status, _now(), job_id),
        )


def set_seen(conn, job_id, seen=True):
    stamp = _now() if seen else None
    with _lock, conn:
        cur = conn.execute("UPDATE jobs SET seen_at = ? WHERE id = ?", (stamp, job_id))
        if cur.rowcount == 0:
            raise LookupError("no such job")
    return stamp


def mark_all_seen(conn, job_ids=None):
    now = _now()
    with _lock, conn:
        if job_ids is None:
            cur = conn.execute("UPDATE jobs SET seen_at = ? WHERE seen_at IS NULL AND status = 'new'", (now,))
            return cur.rowcount
        ids = [int(i) for i in job_ids]
        if not ids:
            return 0
        placeholders = ",".join("?" * len(ids))
        cur = conn.execute(
            f"UPDATE jobs SET seen_at = ? WHERE seen_at IS NULL AND id IN ({placeholders})",
            [now, *ids],
        )
        return cur.rowcount


def nav_summary(conn, min_score):
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    unseen_digest = conn.execute(
        "SELECT COUNT(*) FROM jobs WHERE unavailable = 0 AND first_seen >= ? AND score >= ? "
        "AND status = 'new' AND eligibility IS NOT 'ineligible' AND seen_at IS NULL",
        (cutoff, min_score),
    ).fetchone()[0]
    all_count = conn.execute("SELECT COUNT(*) FROM jobs WHERE unavailable = 0").fetchone()[0]
    applied_count = conn.execute(
        "SELECT COUNT(*) FROM jobs WHERE status IN ('applied', 'screening', 'offer')"
    ).fetchone()[0]
    shortlist_count = conn.execute(
        "SELECT COUNT(*) FROM jobs WHERE unavailable = 0 AND status = 'shortlist'"
    ).fetchone()[0]
    runs = last_source_runs(conn)
    last_fetch_at = max((r["ran_at"] for r in runs.values()), default=None)
    sources_ok = sum(1 for r in runs.values() if r["ok"])
    return {
        "unseen_digest": unseen_digest,
        "all_count": all_count,
        "applied_count": applied_count,
        "shortlist_count": shortlist_count,
        "last_fetch_at": last_fetch_at,
        "sources_ok": sources_ok,
        "sources_total": len(runs),
    }


def add_note(conn, job_id, text):
    with _lock, conn:
        row = conn.execute("SELECT notes FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            return
        notes = json.loads(row[0] or "[]")
        notes.append({"at": _now(), "text": text})
        conn.execute("UPDATE jobs SET notes = ? WHERE id = ?", (json.dumps(notes), job_id))


def get_job(conn, job_id):
    return conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()


def list_jobs(conn, since_hours, min_score, statuses, exclude_ineligible, limit=2000):
    clauses, params = [], []
    if not statuses or any(s in ("new", "shortlist") for s in statuses):
        clauses.append("unavailable = 0")
    if since_hours is not None:
        clauses.append("first_seen >= ?")
        params.append((datetime.now(timezone.utc) - timedelta(hours=since_hours)).isoformat())
    if min_score is not None:
        clauses.append("score >= ?")
        params.append(min_score)
    if statuses:
        clauses.append("status IN (" + ",".join("?" * len(statuses)) + ")")
        params.extend(statuses)
    if exclude_ineligible:
        clauses.append("eligibility IS NOT 'ineligible'")
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(limit)
    return conn.execute(
        "SELECT * FROM jobs" + where + " ORDER BY score DESC NULLS LAST, first_seen DESC LIMIT ?", params
    ).fetchall()


def pending_rank(conn, limit=200):
    return conn.execute(
        "SELECT * FROM jobs WHERE score IS NULL AND rank_attempts < ? ORDER BY first_seen DESC LIMIT ?",
        (MAX_RANK_ATTEMPTS, limit),
    ).fetchall()


def record_source_run(conn, source, ok, count, error):
    with _lock, conn:
        conn.execute(
            "INSERT INTO source_runs (source, ran_at, ok, count, error) VALUES (?, ?, ?, ?, ?)",
            (source, _now(), int(bool(ok)), count, error),
        )


def last_source_runs(conn):
    rows = conn.execute(
        "SELECT * FROM source_runs WHERE id IN (SELECT max(id) FROM source_runs GROUP BY source)"
    ).fetchall()
    return {r["source"]: r for r in rows}


def watches(conn):
    return conn.execute("SELECT * FROM watches ORDER BY company, id").fetchall()


def add_watch(conn, company, career_url, kind, board_id):
    with _lock, conn:
        return conn.execute(
            "INSERT INTO watches (company, career_url, kind, board_id, created_at) VALUES (?, ?, ?, ?, ?)",
            (company, career_url, kind, board_id, _now()),
        ).lastrowid


def set_watch_enabled(conn, watch_id, enabled):
    with _lock, conn:
        conn.execute("UPDATE watches SET enabled = ? WHERE id = ?", (int(bool(enabled)), watch_id))


def remove_watch(conn, watch_id):
    with _lock, conn:
        conn.execute("DELETE FROM watches WHERE id = ?", (watch_id,))
