import re

from . import ats, http

_URL_RE = re.compile(r"https?://[^\s\"'<>)]+")

class Unsupported(RuntimeError):
    pass

def _sniff_ats_from_page(career_url):
    try:
        html = http.get_text(career_url)
    except Exception:
        return None
    for candidate in _URL_RE.findall(html):
        detected = ats.detect(candidate)
        if detected:
            return detected
    return None

def resolve(career_url):
    if http.is_blocked(career_url):
        raise Unsupported("Host is blocked: " + career_url)
    detected = ats.detect(career_url) or _sniff_ats_from_page(career_url)
    if not detected:
        raise Unsupported("No supported ATS found")
    return detected

def add(conn, company, career_url):
    from . import db

    if not company or not career_url:
        raise ValueError("Company and careers page URL are required")
    if any(r["career_url"] == career_url for r in db.watches(conn)):
        raise ValueError("Already watching " + career_url)
    kind, board = resolve(career_url)
    return db.add_watch(conn, company, career_url, kind, board)


def fetch_watched(conn):
    from . import db

    jobs = []
    for row in db.watches(conn):
        if not row["enabled"]:
            continue
        source = "watch:" + row["company"]
        try:
            found = ats.fetch_board(row["kind"], row["board_id"], company_hint=row["company"])
        except Exception as exc:
            db.record_source_run(conn, source, False, 0, type(exc).__name__ + ": " + str(exc)[:150])
            continue
        db.record_source_run(conn, source, True, len(found), None)
        jobs.extend(found)
    return jobs
