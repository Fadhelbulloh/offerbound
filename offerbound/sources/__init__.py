from offerbound import db
from offerbound.sources import arbeitnow, feed, himalayas, japandev, remoteok, remotive, weworkremotely

SOURCES = {m.NAME: m for m in (himalayas, remoteok, remotive, weworkremotely, arbeitnow, japandev)}

def _run(conn, name, call):
    try:
        jobs = call()
    except Exception as exc:
        db.record_source_run(conn, name, False, 0, f"{type(exc).__name__}: {exc}"[:200])
        return []
    db.record_source_run(conn, name, True, len(jobs), None)
    return jobs

def fetch_enabled(conn, cfg):
    enabled = cfg["sources"].get("enabled", {})
    jobs = []
    for name, mod in SOURCES.items():
        if enabled.get(name, True):
            jobs += _run(conn, name, mod.fetch)
    for f in cfg["sources"].get("feeds", []):
        if f.get("enabled", True):
            url = f["url"]
            jobs += _run(conn, "feed:" + url, lambda: feed.fetch_feed(url, "feed:" + url, f.get("label") or url))
    return jobs
