import logging
import threading
from datetime import datetime, timedelta

from . import config, db, pipeline, sponsors, telegram

log = logging.getLogger("offerbound")


def _parse_time(daily_at):
    try:
        return datetime.strptime(daily_at, "%H:%M").time()
    except (TypeError, ValueError):
        return datetime.strptime("07:00", "%H:%M").time()


def due(now, last_daily, daily_at, last_weekly):
    today_at = datetime.combine(now.date(), _parse_time(daily_at))
    daily = today_at <= now and (last_daily is None or last_daily < today_at)
    weekly = last_weekly is None or now - last_weekly >= timedelta(days=7)
    return daily, weekly


def _meta_dt(conn, key):
    raw = db.get_meta(conn, key)
    return datetime.fromisoformat(raw) if raw else None


def tick(conn, port, now=None):
    now = now or datetime.now()
    cfg = config.load()
    if config.first_incomplete_step(cfg) is not None:
        return
    daily, weekly = due(now, _meta_dt(conn, "last_daily"), cfg["schedule"]["daily_fetch"], _meta_dt(conn, "last_weekly"))
    if daily:
        try:
            r = pipeline.run_daily(conn, cfg)
            db.set_meta(conn, "last_daily", now.isoformat())
            summary = (f"offerbound: {r.inserted} new, {r.updated} updated, {r.screened_out} screened out."
                       f" Open http://127.0.0.1:{port}/")
            if r.errors:
                summary += "\n" + r.errors[0]
            telegram.send(cfg, summary)
        except Exception:
            log.exception("daily fetch failed")
    if weekly:
        try:
            sponsors.refresh()
            db.set_meta(conn, "last_weekly", now.isoformat())
        except Exception:
            log.exception("sponsor refresh failed")


def start(conn, port, stop):
    def loop():
        while not stop.is_set():
            try:
                tick(conn, port)
            except Exception:
                log.exception("scheduler tick failed")
            stop.wait(60)

    t = threading.Thread(target=loop, daemon=True, name="scheduler")
    t.start()
    return t
