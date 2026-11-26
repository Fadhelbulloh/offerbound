import pytest

from offerbound import ats, db, http, watch
from offerbound.normalize import normalize

def job(company, title):
    return normalize({"source": "watch:greenhouse", "company": company, "title": title})

@pytest.fixture
def stub_page_without_ats(monkeypatch):
    monkeypatch.setattr(http, "get_text", lambda url: "<html><a href='/about'>About</a></html>")

@pytest.fixture
def stub_page_with_ats(monkeypatch):
    calls = []
    def fake(url):
        calls.append(url)
        return '<html><script src="https://boards.greenhouse.io/embed/job_board/js?for=acme"></script>' \
               '<a href="https://jobs.lever.co/acme">Jobs</a></html>'
    monkeypatch.setattr(http, "get_text", fake)
    return calls

def test_resolve_blocked():
    with pytest.raises(watch.Unsupported):
        watch.resolve("https://www.linkedin.com/company/x/jobs")

def test_resolve_no_ats(stub_page_without_ats):
    with pytest.raises(watch.Unsupported):
        watch.resolve("https://example.com/careers")

def test_resolve_direct_ats(monkeypatch):
    monkeypatch.setattr(http, "get_text", lambda url: pytest.fail("should not fetch"))
    assert watch.resolve("https://jobs.lever.co/acme") == ("lever", "acme")

def test_resolve_sniffs_page(stub_page_with_ats):
    assert watch.resolve("https://example.com/careers") == ("lever", "acme")
    assert stub_page_with_ats == ["https://example.com/careers"]

def test_resolve_page_fetch_error(monkeypatch):
    def boom(url):
        raise RuntimeError("500")
    monkeypatch.setattr(http, "get_text", boom)
    with pytest.raises(watch.Unsupported):
        watch.resolve("https://example.com/careers")

def test_fetch_watched(monkeypatch):
    conn = db.connect()
    db.add_watch(conn, "Acme", "https://x", "greenhouse", "acme")
    off = db.add_watch(conn, "Off", "https://y", "lever", "off")
    db.set_watch_enabled(conn, off, False)
    db.add_watch(conn, "Broken", "https://z", "ashby", "broken")

    def fake_board(kind, board_id, company_hint=None):
        if board_id == "broken":
            raise RuntimeError("down")
        return [job(company_hint, "Engineer"), job(company_hint, "Designer")]
    monkeypatch.setattr(ats, "fetch_board", fake_board)

    jobs = watch.fetch_watched(conn)
    assert [j.company for j in jobs] == ["Acme", "Acme"]
    runs = db.last_source_runs(conn)
    assert (runs["watch:Acme"]["ok"], runs["watch:Acme"]["count"], runs["watch:Acme"]["error"]) == (1, 2, None)
    assert (runs["watch:Broken"]["ok"], runs["watch:Broken"]["count"], runs["watch:Broken"]["error"]) == (0, 0, "RuntimeError: down")
    assert "watch:Off" not in runs
