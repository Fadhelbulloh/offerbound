import html
import json
import re

from offerbound import http
from offerbound.normalize import normalize

NAME = "japandev"
LABEL = "Japan Dev"
HOME = "https://japan-dev.com"
TOS_NOTE = "Public listing pages, no API"
URL = HOME + "/japan-jobs-relocation"
MAX_DETAIL = 60  # ponytail: one page of cards; raise with a seen-URL cache

_CARD_RE = re.compile(r'<li class="job-item".*?(?=<li class="job-item"|</ul>)', re.S)
_HREF_RE = re.compile(r'href="(/jobs/[^"]+)"')
_TITLE_RE = re.compile(r'class="job-item__title">([^<]*)')
_COMPANY_RE = re.compile(r'job-item__contract-type">([^<]*)')
_LD_RE = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)

def _posting(page):
    for block in _LD_RE.findall(page):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        if data.get("@type") == "JobPosting":
            return data
    return {}

def _address(posting):
    loc = posting.get("jobLocation") or {}
    if isinstance(loc, list):
        loc = next((x for x in loc if isinstance(x, dict)), {})
    return loc.get("address") or {} if isinstance(loc, dict) else {}

def fetch():
    jobs = []
    for chunk in _CARD_RE.findall(http.get_text(URL))[:MAX_DETAIL]:
        if "Japanese Required" in chunk:
            continue
        href, title, company = _HREF_RE.search(chunk), _TITLE_RE.search(chunk), _COMPANY_RE.search(chunk)
        if not (href and title and company):
            continue
        url = HOME + href.group(1)
        try:
            posting = _posting(http.get_text(url))
        except Exception:
            posting = {}
        address = _address(posting)
        jobs.append(normalize({
            "source": NAME,
            "company": html.unescape(company.group(1)).split("・")[0],
            "title": html.unescape(title.group(1)),
            "url": url,
            "source_url": url,
            "location": (address.get("addressLocality") or "Japan") + ", Japan",
            "remote_type": "remote" if "Full Remote" in chunk else "onsite",
            "description": posting.get("description"),
            "posted_at": posting.get("datePosted"),
            "lane": "relocation",
            "eligibility": "confirmed",
        }))
    return jobs
