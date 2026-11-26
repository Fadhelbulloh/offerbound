import pytest

from offerbound import ats, db, extract, http, llm, normalize
from offerbound.config import DEFAULTS

CFG = {"profile": dict(DEFAULTS["profile"]), "preferences": dict(DEFAULTS["preferences"]), "llm": DEFAULTS["llm"]}
PAYLOAD = {
    "company": "Acme", "title": "Backend Engineer", "location": "Berlin", "remote": "remote",
    "description": "Go services", "salary_min": 70000, "salary_max": 90000, "currency": "eur",
    "period": "year", "posted_at": None, "apply_url": "https://acme.example/apply",
}
LONG_HTML = "<html><body><article><h1>Backend Engineer</h1><p>" + "Build Go services at Acme. " * 20 + "</p></article></body></html>"


@pytest.fixture
def conn():
    c = db.connect()
    yield c
    c.close()


@pytest.fixture
def stub_llm(monkeypatch):
    calls = []

    def fake(feature, prompt, system=None, max_tokens=512):
        calls.append((feature, prompt))
        return dict(PAYLOAD)

    monkeypatch.setattr(llm, "complete_json", fake)
    return calls


@pytest.fixture
def spy_http(monkeypatch):
    class Spy:
        calls = []
        text = ""

    def get_text(url):
        Spy.calls.append(url)
        return Spy.text

    def get_json(url, params=None):
        Spy.calls.append(url)
        raise RuntimeError("get_json must not be called")

    monkeypatch.setattr(http, "get_text", get_text)
    monkeypatch.setattr(http, "get_json", get_json)
    return Spy


def test_linkedin_requires_text(conn):
    with pytest.raises(ValueError, match="Paste the job text"):
        extract.add(conn, CFG, "https://www.linkedin.com/jobs/view/1", None)


def test_linkedin_with_text_never_fetches(conn, stub_llm, spy_http):
    jid = extract.add(conn, CFG, "https://linkedin.com/jobs/view/1", "Backend Engineer at Acme ...")
    assert spy_http.calls == []
    row = db.get_job(conn, jid)
    assert row["url"] == "https://linkedin.com/jobs/view/1" and row["source"] == "manual"
    assert "Backend Engineer at Acme" in stub_llm[0][1]


def test_text_only(conn, stub_llm):
    jid = extract.add(conn, CFG, None, "Go engineer at Acme, Berlin")
    row = db.get_job(conn, jid)
    assert row["company"] == "Acme" and row["salary_text"] and row["url"] == "https://acme.example/apply"


def test_ats_url_uses_fetch_one(conn, stub_llm, spy_http, monkeypatch):
    url = "https://boards.greenhouse.io/acme/jobs/123"
    job = normalize.Job(fingerprint=normalize.make_fingerprint("Acme", "SRE"), source="watch:greenhouse",
                        company="Acme", title="SRE", url=url)
    monkeypatch.setattr(ats, "fetch_one", lambda u: job if u == url else None)
    jid = extract.add(conn, CFG, url, None)
    row = db.get_job(conn, jid)
    assert row["title"] == "SRE" and row["source"] == "manual"
    assert spy_http.calls == [] and stub_llm == []


def test_readability_path(conn, stub_llm, spy_http):
    spy_http.text = LONG_HTML
    jid = extract.add(conn, CFG, "https://acme.example/careers/1", None)
    assert spy_http.calls == ["https://acme.example/careers/1"]
    assert "Build Go services at Acme" in stub_llm[0][1]
    assert db.get_job(conn, jid)["url"] == "https://acme.example/careers/1"


def test_too_short_page_raises(conn, stub_llm, spy_http):
    spy_http.text = "<html><body>loading</body></html>"
    with pytest.raises(ValueError, match="paste it instead"):
        extract.add(conn, CFG, "https://acme.example/careers/1", None)
    assert stub_llm == []


def test_empty_page_raises(conn, stub_llm, spy_http):
    spy_http.text = ""
    with pytest.raises(ValueError, match="paste it instead"):
        extract.add(conn, CFG, "https://acme.example/careers/1", None)
    assert stub_llm == []


def test_playwright_available_false_without_package(monkeypatch):
    import importlib.util
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    assert extract.playwright_available() is False


def test_prompt_is_generic():
    text = llm.prompt("extract")
    for key in ("company", "title", "salary_min", "apply_url"):
        assert key in text
