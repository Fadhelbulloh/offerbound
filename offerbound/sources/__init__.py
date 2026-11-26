import base64
from urllib.parse import quote, quote_plus

from offerbound import config, db
from offerbound.sources import aidevboard, arbeitnow, feed, himalayas, japandev, jobicy, reed, remoteok, remotive, weworkremotely

SOURCES = {m.NAME: m for m in (himalayas, remoteok, remotive, weworkremotely, arbeitnow, japandev, jobicy, aidevboard, reed)}

def has_keys(cfg, name):
    keys = cfg["sources"].get("keys", {}).get(name, {})
    return all(keys.get(k, "").strip() for k in getattr(SOURCES[name], "KEY_FIELDS", ()))

def _redact(text, cfg):
    for keys in cfg["sources"].get("keys", {}).values():
        for key in keys.values():
            if key:
                values = {quote(key, safe=""), quote_plus(key), base64.b64encode((key + ":").encode()).decode(), key}
                for value in sorted(values, key=len, reverse=True):
                    text = text.replace(value, config.mask(key) if len(key) > 4 else "••••")
    return text

def _run(conn, name, call, cfg=None):
    try:
        jobs = call()
    except Exception as exc:
        text = f"{type(exc).__name__}: {exc}"
        db.record_source_run(conn, name, False, 0, (_redact(text, cfg) if cfg else text)[:200])
        return []
    db.record_source_run(conn, name, True, len(jobs), None)
    return jobs

def fetch_enabled(conn, cfg):
    enabled = cfg["sources"].get("enabled", {})
    jobs = []
    for name, mod in SOURCES.items():
        if enabled.get(name, getattr(mod, "DEFAULT_ENABLED", True)):
            if not has_keys(cfg, name):
                db.record_source_run(conn, name, True, 0, "API key not set")
                continue
            def fetch(mod=mod):
                if hasattr(mod, "refresh"):
                    mod.refresh(conn)
                return mod.fetch(cfg) if hasattr(mod, "KEY_FIELDS") else mod.fetch()
            jobs += _run(conn, name, fetch, cfg)
    for f in cfg["sources"].get("feeds", []):
        if f.get("enabled", True):
            url = f["url"]
            jobs += _run(conn, "feed:" + url, lambda: feed.fetch_feed(url, "feed:" + url, f.get("label") or url), cfg)
    return jobs
