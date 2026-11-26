from offerbound import http
from offerbound.normalize import normalize

NAME = "aidevboard"
LABEL = "AI Dev Jobs"
HOME = "https://aidevboard.com"
TOS_NOTE = "Public API; application use permitted, no standalone dataset resale"
TOS_URL = HOME + "/terms"
KEY_FIELDS = ()
KEY_URL = ""
DEFAULT_ENABLED = True
URL = HOME + "/api/v1/jobs"

def fetch(cfg=None):
    prefs = (cfg or {}).get("preferences", {})
    params = {"limit": 20}
    if prefs.get("roles"):
        params["q"] = prefs["roles"][0]
    if prefs.get("keywords"):
        params["tags"] = ",".join(prefs["keywords"])
    if prefs.get("countries"):
        params["location"] = prefs["countries"][0]
    return [normalize({
        "source": NAME, "company": i.get("company_name"), "title": i.get("title"),
        "url": i.get("apply_url") or i.get("url"), "source_url": i.get("url") or HOME + "/job/" + str(i["id"]),
        "location": i.get("location"), "remote_type": i.get("workplace"),
        "description": i.get("description"), "posted_at": i.get("published_at"),
        "eligibility": "confirmed" if i.get("remote_scope") == "global" else None,
        "salary_min": i.get("salary_min"), "salary_max": i.get("salary_max"),
        "salary_currency": "USD", "salary_period": "yearly",
    }) for i in (http.get_json(URL, params=params).get("jobs") or []) if i.get("company_name") and i.get("title") and (i.get("url") or i.get("id"))]
