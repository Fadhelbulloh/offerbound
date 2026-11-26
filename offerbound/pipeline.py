import logging
import threading
from dataclasses import dataclass, field

from . import db, filters, normalize, rank, sources, sponsors, watch

_lock = threading.RLock()
log = logging.getLogger("offerbound")


@dataclass
class FetchResult:
    fetched: int = 0
    screened_out: int = 0
    inserted: int = 0
    updated: int = 0
    errors: list = field(default_factory=list)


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
    with _lock:
        if progress:
            progress("fetching sources")
        result = run_fetch(conn, cfg)
        rank.rank_pending(conn, cfg, progress=progress)
    return result
