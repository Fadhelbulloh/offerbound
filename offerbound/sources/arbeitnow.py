from offerbound import http
from offerbound.normalize import epoch_iso, normalize

NAME = "arbeitnow"
LABEL = "Arbeitnow"
HOME = "https://www.arbeitnow.com"
TOS_NOTE = "Public API"
URL = "https://www.arbeitnow.com/api/job-board-api"

def _row(i, **extra):
    return normalize({
        "source": NAME,
        "company": i.get("company_name"),
        "title": i.get("title"),
        "url": i.get("url"),
        "source_url": i.get("url"),
        "location": i.get("location"),
        "remote_type": "remote" if i.get("remote") else "onsite",
        "description": i.get("description"),
        "posted_at": epoch_iso(i.get("created_at")),
        **extra,
    })

def fetch():
    ok = lambda i: i.get("company_name") and i.get("title")
    visa = http.get_json(URL, params={"visa_sponsorship": "true"}).get("data") or []
    plain = http.get_json(URL).get("data") or []
    # visa rows first so pipeline dedupe keeps the tagged copy
    return [_row(i, lane="relocation", eligibility="confirmed") for i in visa if ok(i)] + [_row(i) for i in plain if ok(i)]
