import datetime
import hashlib
import re
from dataclasses import dataclass
from html.parser import HTMLParser

_LEGAL_SUFFIXES = (
    "bv", "b v", "nv", "n v", "ltd", "limited", "gmbh", "inc", "llc",
    "plc", "ag", "sa", "oy", "ab", "as", "pte", "pty", "corp", "co",
)

_WS_RE = re.compile(r"\s+")
_PUNCT_RE = re.compile(r"[^\w\s]")


def normalize_company(name):
    if not name:
        return ""
    text = _PUNCT_RE.sub("", name.lower())
    text = _WS_RE.sub(" ", text).strip()
    changed = True
    while changed:
        changed = False
        for suffix in _LEGAL_SUFFIXES:
            if text.endswith(" " + suffix):
                text = text[: -(len(suffix) + 1)].strip()
                changed = True
    return text


def make_fingerprint(company, title):
    key = normalize_company(company) + "|" + _WS_RE.sub(" ", (title or "").lower()).strip()
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


class _TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        self.parts.append(" ")

    def handle_endtag(self, tag):
        self.parts.append(" ")

    def handle_comment(self, data):
        self.parts.append(" ")


_HSPACE_RE = re.compile(r"[^\S\n]+")
_BLANK_RE = re.compile(r"\n{3,}")
_HTML_TAG_RE = re.compile(r"<[a-zA-Z!/][^>]*>")


class _MarkdownParser(HTMLParser):
    _HEADINGS = frozenset(("h1", "h2", "h3", "h4"))
    _BLOCKS = frozenset(("p", "div", "section", "article", "header", "footer", "ul", "ol", "table", "tr", "blockquote"))
    _SKIP = frozenset(("script", "style"))

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in self._SKIP:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if t in self._HEADINGS:
            self.parts.append("\n\n## ")
        elif t == "li":
            self.parts.append("\n- ")
        elif t == "br":
            self.parts.append("\n")
        elif t in self._BLOCKS:
            self.parts.append("\n\n")

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in self._SKIP:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth:
            return
        if t in self._HEADINGS or t in self._BLOCKS:
            self.parts.append("\n\n")
        elif t == "li":
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip_depth:
            self.parts.append(data)


def html_to_markdown(text):
    if not text:
        return ""
    raw = str(text).replace("\r\n", "\n").replace("\r", "\n")
    if _HTML_TAG_RE.search(raw):
        parser = _MarkdownParser()
        parser.feed(raw)
        parser.close()
        raw = "".join(parser.parts)
    lines = [_HSPACE_RE.sub(" ", ln).strip() for ln in raw.split("\n")]
    out = []
    for ln in lines:
        if ln in ("##", "-"):
            continue
        out.append(ln)
    return _BLANK_RE.sub("\n\n", "\n".join(out)).strip()


def strip_html(text):
    if not text:
        return ""
    parser = _TextParser()
    parser.feed(text)
    parser.close()
    return _WS_RE.sub(" ", "".join(parser.parts)).strip()


@dataclass
class Job:
    fingerprint: str
    source: str
    company: str
    title: str
    url: str | None = None
    source_url: str | None = None
    location: str | None = None
    remote_type: str | None = None
    description: str | None = None
    posted_at: str | None = None
    sponsor_signal: str | None = None
    score: int | None = None
    score_reason: str | None = None
    lane: str | None = None
    eligibility: str | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    salary_currency: str | None = None
    salary_period: str | None = None


def normalize(raw):
    company = (raw.get("company") or "").strip()
    title = (raw.get("title") or "").strip()
    if not company or not title:
        raise ValueError("job requires both company and title, got: " + repr(raw)[:200])
    return Job(
        fingerprint=make_fingerprint(company, title),
        source=raw.get("source") or "unknown",
        company=company,
        title=title,
        url=raw.get("url") or None,
        source_url=raw.get("source_url") or None,
        location=(raw.get("location") or "").strip() or None,
        remote_type=raw.get("remote_type") or None,
        description=html_to_markdown(raw.get("description")) or None,
        posted_at=raw.get("posted_at") or None,
        lane=raw.get("lane") or None,
        eligibility=raw.get("eligibility") or None,
        salary_min=_int_or_none(raw.get("salary_min")),
        salary_max=_int_or_none(raw.get("salary_max")),
        salary_currency=(str(raw.get("salary_currency") or "").upper()[:3] or None),
        salary_period=(str(raw.get("salary_period") or "").lower() or None),
    )


def epoch_iso(value):
    try:
        return datetime.datetime.fromtimestamp(int(value), datetime.timezone.utc).isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        return None

def _int_or_none(value):
    try:
        number = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number > 0 else None


def dedupe(jobs):
    seen = set()
    result = []
    for job in jobs:
        if job.fingerprint not in seen:
            seen.add(job.fingerprint)
            result.append(job)
    return result
