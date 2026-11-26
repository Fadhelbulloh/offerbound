import re
import threading
import time

from offerbound import db, http
from offerbound.normalize import normalize

NAME = "jobicy"
LABEL = "Jobicy"
HOME = "https://jobicy.com"
TOS_NOTE = "Public API; credit/link back; hourly sync, closed jobs hidden"
TOS_URL = HOME + "/terms-and-conditions"
KEY_FIELDS = ()
KEY_URL = ""
DEFAULT_ENABLED = True
URL = HOME + "/api/jobs"
_lock = threading.Lock()
_cache = {}
_last_request = 0

def _get(url, params):
    # ponytail: process-local hourly cache; persist only if cross-restart polling becomes common.
    global _last_request
    key = (url, tuple(sorted(params.items())))
    with _lock:
        now = time.monotonic()
        for k in list(_cache):
            if now - _cache[k][0] >= 3600:
                del _cache[k]
        if key in _cache:
            return _cache[key][1]
        time.sleep(max(0, 1 - (now - _last_request)))
        try:
            data = http.get_json(url, params=params)
        finally:
            _last_request = time.monotonic()
        _cache[key] = (_last_request, data)
        return data

def fetch(cfg=None):
    prefs = (cfg or {}).get("preferences", {})
    params = {"count": 20, "industry": "engineering"}
    terms = prefs.get("roles") or prefs.get("keywords")
    if terms:
        params["tag"] = terms[0][:50]
    if prefs.get("countries"):
        country = prefs["countries"][0].lower()
        locations = _get(URL, {"get": "locations"}).get("locations") or []
        aliases = {"united states": "usa", "united kingdom": "uk"}
        geo = next((i["geoSlug"] for i in locations if country in (i["geoName"].lower(), i["geoSlug"])), aliases.get(country))
        if geo:
            params["geo"] = geo
    return [normalize({
        "source": NAME, "company": i.get("companyName"), "title": i.get("jobTitle"),
        "url": i.get("url"), "source_url": i.get("url"), "location": i.get("jobGeo"),
        "remote_type": "remote", "description": i.get("jobDescription") or i.get("jobExcerpt"),
        "posted_at": i.get("pubDate"), "salary_min": i.get("salaryMin"), "salary_max": i.get("salaryMax"),
        "salary_currency": i.get("salaryCurrency"), "salary_period": i.get("salaryPeriod"),
    }) for i in (_get(URL, params).get("jobs") or []) if i.get("companyName") and i.get("jobTitle") and i.get("url")]

def refresh(conn):
    # One bounded status batch per pass; rotate through saved jobs without deleting application history.
    if time.time() - float(db.get_meta(conn, "jobicy_status_checked") or 0) < 3600:
        return
    after = int(db.get_meta(conn, "jobicy_status_after") or 0)
    rows = conn.execute("SELECT id, source_url FROM jobs WHERE source = ? AND unavailable != 1 ORDER BY id > ? DESC, id LIMIT 100", (NAME, after)).fetchall()
    ids = {r["id"]: re.search(r"/jobs/(\d+)(?:-|$)", r["source_url"] or "") for r in rows}
    ids = {jid: int(match[1]) for jid, match in ids.items() if match}
    if not ids:
        return
    db.set_meta(conn, "jobicy_status_checked", time.time())
    data = _get(URL + "/status", {"ids": ",".join(map(str, ids.values()))})
    statuses = {i["id"]: i.get("status") for i in (data.get("jobs") or [])}
    with db._lock, conn:
        conn.executemany("UPDATE jobs SET unavailable = ? WHERE id = ?", [({"active": 0, "closed": 1}.get(statuses.get(source_id), 2), jid) for jid, source_id in ids.items()])
    db.set_meta(conn, "jobicy_status_after", rows[-1]["id"])
