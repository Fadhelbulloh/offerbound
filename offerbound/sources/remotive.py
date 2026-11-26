from offerbound import http
from offerbound.normalize import normalize

NAME = "remotive"
LABEL = "Remotive"
HOME = "https://remotive.com"
TOS_NOTE = "Public API, link back to Remotive job page required"
URL = "https://remotive.com/api/remote-jobs"

def fetch():
    return [
        normalize({
            "source": NAME,
            "company": i.get("company_name"),
            "title": i.get("title"),
            "url": i.get("url"),
            "source_url": i.get("url"),
            "location": i.get("candidate_required_location"),
            "remote_type": "remote",
            "description": i.get("description"),
            "posted_at": i.get("publication_date"),
        })
        for i in (http.get_json(URL, params={"limit": 200}).get("jobs") or [])
        if i.get("company_name") and i.get("title")
    ]
