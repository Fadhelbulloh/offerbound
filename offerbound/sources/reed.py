from datetime import datetime, timezone

from offerbound import http
from offerbound.normalize import normalize

NAME = "reed"
LABEL = "Reed"
HOME = "https://www.reed.co.uk"
TOS_NOTE = "Official Jobseeker API; private/domestic job search only, no commercial use"
TOS_URL = HOME + "/policies#termsConditions"
KEY_FIELDS = ("api_key",)
KEY_URL = HOME + "/developers/Jobseeker#API-key"
DEFAULT_ENABLED = False
URL = HOME + "/api/1.0/search"

def fetch(cfg=None):
    cfg = cfg or {}
    key = cfg.get("sources", {}).get("keys", {}).get(NAME, {}).get("api_key", "").strip()
    if not key:
        return []
    prefs = cfg.get("preferences", {})
    query = " ".join((prefs.get("roles") or [])[:1] + (prefs.get("keywords") or [])) or "software engineer"
    data = http.get_json(URL, params={"resultsToTake": 20, "keywords": query}, auth=(key, ""))
    jobs = []
    for i in (data.get("results") or []):
        if not (i.get("employerName") and i.get("jobTitle") and i.get("jobUrl")):
            continue
        try:
            posted = datetime.strptime(i.get("date", ""), "%d/%m/%Y").replace(tzinfo=timezone.utc).isoformat()
        except (TypeError, ValueError):
            posted = None
        jobs.append(normalize({
            "source": NAME, "company": i["employerName"], "title": i["jobTitle"],
            "url": i["jobUrl"], "source_url": i["jobUrl"], "location": i.get("locationName"),
            "description": i.get("description"), "posted_at": posted,
            "salary_min": i.get("minimumSalary"), "salary_max": i.get("maximumSalary"),
            "salary_currency": i.get("currency"),
        }))
    return jobs
