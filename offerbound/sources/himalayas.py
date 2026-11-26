from offerbound import http
from offerbound.normalize import epoch_iso, normalize

NAME = "himalayas"
LABEL = "Himalayas"
HOME = "https://himalayas.app"
TOS_NOTE = "Public JSON API, attribution required"
URL = "https://himalayas.app/jobs/api/search"
QUERIES = ("software engineer", "backend")
MAX_PAGES = 5

def _row(i):
    restrictions = i.get("locationRestrictions") or []
    if isinstance(restrictions, str):
        restrictions = [restrictions]
    return normalize({
        "source": NAME,
        "company": i.get("companyName"),
        "title": i.get("title"),
        "url": i.get("applicationLink") or i.get("guid"),
        "source_url": i.get("guid") or i.get("applicationLink"),
        "location": ", ".join(map(str, restrictions)) or "Worldwide",
        "remote_type": "remote",
        "description": i.get("description") or i.get("excerpt"),
        "posted_at": epoch_iso(i.get("pubDate")),
        "eligibility": None if restrictions else "confirmed",
        "salary_min": i.get("minSalary"),
        "salary_max": i.get("maxSalary"),
        "salary_currency": i.get("currency"),
        "salary_period": i.get("salaryPeriod"),
    })

def fetch():
    jobs, seen = [], set()
    for q in QUERIES:
        for page in range(1, MAX_PAGES + 1):
            items = http.get_json(URL, params={"q": q, "page": page}).get("jobs") or []
            for i in items:
                key = i.get("guid") or i.get("applicationLink")
                if key in seen or not (i.get("companyName") and i.get("title")):
                    continue
                seen.add(key)
                jobs.append(_row(i))
            if len(items) < 20:
                break
    return jobs
