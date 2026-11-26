from urllib.parse import urlsplit

import feedparser

from offerbound import http
from offerbound.normalize import normalize

def validate(url):
    if urlsplit(url).scheme not in ("http", "https"):
        raise ValueError("Feed URL must start with http:// or https://")
    if http.is_blocked(url):
        raise ValueError("LinkedIn/Wellfound feeds are not supported")
    try:
        parsed = feedparser.parse(http.get_text(url))
    except Exception as exc:
        raise ValueError(f"Could not fetch feed: {exc}")
    if not parsed.entries:
        raise ValueError("No entries found in feed")


def fetch_feed(url, source, label):
    parsed = feedparser.parse(http.get_text(url))
    if not parsed.version:
        raise ValueError("not an RSS/Atom feed: " + url)
    jobs = []
    for e in parsed.entries:
        raw = e.get("title") or ""
        # ponytail: "Company: Role" convention (WWR); other feeds fall back to author/label
        company, _, title = raw.partition(":") if ":" in raw else (e.get("author") or label, "", raw)
        if not company.strip() or not title.strip():
            continue
        jobs.append(normalize({
            "source": source,
            "company": company,
            "title": title,
            "url": e.get("link"),
            "source_url": e.get("link"),
            "location": e.get("region"),
            "remote_type": "remote",
            "description": e.get("summary"),
            "posted_at": e.get("published"),
        }))
    return jobs
