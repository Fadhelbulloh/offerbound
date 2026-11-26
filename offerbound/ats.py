import datetime
from urllib.parse import urlsplit

from . import http
from .normalize import Job, html_to_markdown, make_fingerprint

KINDS = ("greenhouse", "lever", "ashby", "smartrecruiters", "workable")

_HOSTS = {
    "boards.greenhouse.io": "greenhouse",
    "job-boards.greenhouse.io": "greenhouse",
    "jobs.lever.co": "lever",
    "jobs.ashbyhq.com": "ashby",
    "apply.workable.com": "workable",
    "jobs.smartrecruiters.com": "smartrecruiters",
    "careers.smartrecruiters.com": "smartrecruiters",
}

_RESERVED = {"jobs", "job", "embed", "api", "search"}

_BOARD_URLS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{}?includeCompensation=false",
    "workable": "https://apply.workable.com/api/v1/widget/accounts/{}?details=true",
    "smartrecruiters": "https://api.smartrecruiters.com/v1/companies/{}/postings?limit=100",
}

def detect(url):
    if not url:
        return None
    parts = urlsplit(url)
    kind = _HOSTS.get((parts.hostname or "").lower())
    if not kind:
        return None
    board = parts.path.strip("/").split("/")[0]
    if not board or board.lower() in _RESERVED:
        return None
    return kind, board

def board_url(kind, board_id):
    if kind not in _BOARD_URLS:
        raise ValueError("unknown ats kind: " + str(kind))
    return _BOARD_URLS[kind].format(board_id)

def _ms_to_iso(value):
    if not value:
        return None
    try:
        return datetime.datetime.fromtimestamp(int(value) / 1000, datetime.timezone.utc).isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        return None

def _location_text(value):
    if isinstance(value, dict):
        for key in ("name", "city", "locationStr", "location"):
            if value.get(key):
                return str(value[key])
        return None
    if isinstance(value, list):
        return ", ".join(p for p in map(_location_text, value) if p) or None
    return str(value) if value else None

def _greenhouse(payload, company):
    for item in payload.get("jobs", []):
        yield dict(
            url=item.get("absolute_url"), company=company, title=item.get("title"),
            location=_location_text(item.get("location")),
            description=html_to_markdown(item.get("content")),
            posted_at=item.get("updated_at") or item.get("first_published"),
        )

def _lever(payload, company):
    for item in payload:
        cats = item.get("categories") or {}
        yield dict(
            url=item.get("hostedUrl") or item.get("applyUrl"), company=company, title=item.get("text"),
            location=cats.get("location"), remote_type=cats.get("commitment"),
            description=html_to_markdown(item.get("descriptionPlain") or item.get("description")),
            posted_at=_ms_to_iso(item.get("createdAt")),
        )

def _ashby(payload, company):
    for item in payload.get("jobs", []):
        yield dict(
            url=item.get("jobUrl") or item.get("applyUrl"), company=payload.get("name") or company,
            title=item.get("title"), location=_location_text(item.get("location")),
            remote_type="remote" if item.get("isRemote") else None,
            description=html_to_markdown(item.get("descriptionPlain") or item.get("descriptionHtml")),
            posted_at=item.get("publishedAt"),
        )

def _workable(payload, company):
    for item in payload.get("jobs", []):
        yield dict(
            url=item.get("url") or item.get("shortlink"), company=payload.get("name") or company,
            title=item.get("title"), location=_location_text(item.get("location")),
            remote_type="remote" if item.get("telecommuting") else None,
            description=html_to_markdown(item.get("description")),
            posted_at=item.get("published_on") or item.get("created_at"),
        )

def _smartrecruiters(payload, company):
    for item in payload.get("content", []):
        ref = item.get("ref") if isinstance(item.get("ref"), dict) else {}
        loc = item.get("location") or {}
        yield dict(
            url=ref.get("jobAd"), company=(item.get("company") or {}).get("name") or company,
            title=item.get("name"), location=_location_text(loc),
            remote_type="remote" if loc.get("remote") else None,
            posted_at=item.get("releasedDate"),
        )

_PARSERS = {
    "greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby,
    "workable": _workable, "smartrecruiters": _smartrecruiters,
}

def fetch_board(kind, board_id, company_hint=None):
    payload = http.get_json(board_url(kind, board_id))
    if not isinstance(payload, list if kind == "lever" else dict):
        return []
    jobs = []
    for raw in _PARSERS[kind](payload, company_hint or board_id):
        if not raw.get("title"):
            continue
        raw = {k: v or None for k, v in raw.items()}
        jobs.append(Job(
            fingerprint=make_fingerprint(raw["company"], raw["title"]),
            source="watch:" + kind, source_url=raw["url"], **raw,
        ))
    return jobs

def fetch_one(url):
    detected = detect(url)
    if not detected:
        return None
    tail = url.rstrip("/").split("/")[-1]
    for job in fetch_board(*detected):
        if job.url and job.url.rstrip("/").split("/")[-1] == tail:
            return job
    return None
