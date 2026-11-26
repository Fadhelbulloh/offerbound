import importlib.util

from . import ats, db, filters, http, llm, normalize, sponsors
from .normalize import strip_html

_MAX_PAGE = 12000
_MIN_TEXT = 200
_REMOTE = ("remote", "hybrid", "onsite")


def playwright_available():
    return importlib.util.find_spec("playwright") is not None



def build_extraction_prompt(page_text, url):
    return "URL: " + str(url or "") + "\n\nJOB TEXT:\n" + (page_text or "")[:_MAX_PAGE]


def parse_extraction_payload(payload, url, tier="manual"):
    if not isinstance(payload, dict):
        raise ValueError("extraction payload is not an object")
    remote = str(payload.get("remote") or "").lower()
    return dict(
        source=tier, url=url or payload.get("apply_url"), source_url=url,
        company=payload.get("company"), title=payload.get("title"), location=payload.get("location"),
        remote_type=remote if remote in _REMOTE else None, description=payload.get("description"),
        posted_at=payload.get("posted_at"), salary_min=payload.get("salary_min"),
        salary_max=payload.get("salary_max"), salary_currency=payload.get("currency"),
        salary_period=payload.get("period"),
    )


def _llm_extract(text, url):
    payload = llm.complete_json("extract", build_extraction_prompt(text, url), system=llm.prompt("extract"),
                                max_tokens=2000)
    return normalize.normalize(parse_extraction_payload(payload, url))


def extract_readability(url):
    from readability import Document

    html = http.get_text(url)
    try:
        text = strip_html(Document(html).summary())
    except Exception:
        text = ""
    if len(text) < _MIN_TEXT:
        text = strip_html(html)
    return _llm_extract(text, url) if len(text) >= _MIN_TEXT else None


def extract_playwright(url):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage"])
        try:
            page = browser.new_page()
            page.goto(url, timeout=45000, wait_until="domcontentloaded")
            page.wait_for_timeout(2500)
            text = page.inner_text("body")
        finally:
            browser.close()
    return _llm_extract(text, url) if len(text or "") >= _MIN_TEXT else None


def _from_url(cfg, url):
    if ats.detect(url):
        job = ats.fetch_one(url)
        if job:
            job.source = "manual"
            return job
    job = extract_readability(url)
    if job is None and playwright_available() and cfg.get("browser", {}).get("enabled"):
        job = extract_playwright(url)
    if job is None:
        raise ValueError("Could not extract job text; paste it instead")
    return job


def validate(url, text):
    if url is not None and not isinstance(url, str) or text is not None and not isinstance(text, str):
        raise ValueError("URL and job text must be strings")
    url, text = (url or "").strip() or None, (text or "").strip() or None
    if not url and not text:
        raise ValueError("Provide a job URL or paste the job text")
    if url and http.is_blocked(url) and not text:
        raise ValueError("Paste the job text for LinkedIn/Wellfound jobs")
    return url, text


def add(conn, cfg, url, text):
    url, text = validate(url, text)
    job = _llm_extract(text, url) if text else _from_url(cfg, url)
    llm.check_cancel()
    job.sponsor_signal = filters.sponsor_signal(job, sponsors.load())
    job_id, _ = db.upsert_job(conn, job)
    return job_id
