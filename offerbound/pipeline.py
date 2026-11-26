import logging
import os
import threading
import time
from dataclasses import dataclass, field

from . import db, filters, normalize, paths, rank, sources, sponsors, watch

_lock = threading.RLock()
log = logging.getLogger("offerbound")


class FetchRunning(RuntimeError):
    pass


@dataclass
class FetchResult:
    fetched: int = 0
    screened_out: int = 0
    inserted: int = 0
    updated: int = 0
    errors: list = field(default_factory=list)
    ranked: int = 0


def _registers():
    registers = sponsors.load()
    if any(registers.values()):
        return registers
    try:
        sponsors.refresh()
        return sponsors.load()
    except Exception:
        log.exception("sponsor refresh failed")
        return registers

def run_fetch(conn, cfg):
    with _lock:
        return _fetch(conn, cfg)

def _fetch(conn, cfg):
    result = FetchResult()
    jobs = sources.fetch_enabled(conn, cfg) + watch.fetch_watched(conn)
    result.fetched = len(jobs)
    registers = _registers()
    for job in normalize.dedupe(jobs):
        if not filters.screen(job, cfg["profile"], cfg["preferences"]).passed:
            result.screened_out += 1
            continue
        job.sponsor_signal = filters.sponsor_signal(job, registers)
        _, is_new = db.upsert_job(conn, job)
        if is_new:
            result.inserted += 1
        else:
            result.updated += 1
    result.errors = [f"{name}: {row['error']}" for name, row in sorted(db.last_source_runs(conn).items()) if not row["ok"]]
    return result


def run_daily(conn, cfg, progress=None):
    lock = paths.file("run", "fetch.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime <= 7200:
                    raise FetchRunning("A fetch is already running.")
                lock.unlink()
            except FileNotFoundError:
                pass
    try:
        with _lock:
            if progress:
                progress("fetching sources")
            result = run_fetch(conn, cfg)
            result.ranked = rank.rank_pending(conn, cfg, progress=progress)
        return result
    finally:
        try:
            if lock.exists() and lock.stat().st_ino == os.fstat(fd).st_ino:
                lock.unlink()
        finally:
            os.close(fd)
