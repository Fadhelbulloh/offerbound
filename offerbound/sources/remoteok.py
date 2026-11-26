from offerbound import http
from offerbound.normalize import epoch_iso, normalize

NAME = "remoteok"
LABEL = "Remote OK"
HOME = "https://remoteok.com"
TOS_NOTE = "Public API, link back required"
URL = "https://remoteok.com/api"

def fetch():
    payload = http.get_json(URL)
    return [
        normalize({
            "source": NAME,
            "company": i.get("company"),
            "title": i.get("position"),
            "url": i.get("url") or i.get("apply_url"),
            "source_url": i.get("url"),
            "location": i.get("location"),
            "remote_type": "remote",
            "description": i.get("description"),
            "posted_at": epoch_iso(i.get("epoch")),
        })
        for i in (payload[1:] if isinstance(payload, list) else [])
        if i.get("company") and i.get("position")
    ]
