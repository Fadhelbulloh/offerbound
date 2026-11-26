import json
from pathlib import Path

import pytest

from offerbound import db, http
from offerbound.sources import SOURCES, fetch_enabled

FIXTURES = Path(__file__).parent / "fixtures"
ROUTES = [
    ("himalayas.app", "himalayas.json"),
    ("remoteok.com", "remoteok.json"),
    ("remotive.com", "remotive.json"),
    ("weworkremotely.com", "weworkremotely.xml"),
    ("arbeitnow.com", "arbeitnow.json"),
    ("jobicy.com", "jobicy.json"),
    ("aidevboard.com", "aidevboard.json"),
    ("reed.co.uk", "reed.json"),
    ("japan-dev.com/jobs/", "japandev_job.html"),
    ("japan-dev.com", "japandev.html"),
    ("https://x/feed", "weworkremotely.xml"),
]

def _fixture_for(url):
    for needle, name in ROUTES:
        if needle in url:
            return (FIXTURES / name).read_text()
    raise AssertionError("unexpected url " + url)

@pytest.fixture
def requested():
    return []

@pytest.fixture
def stub_http(monkeypatch, requested):
    def get_text(url):
        requested.append(url)
        return _fixture_for(url)

    def get_json(url, params=None, **kwargs):
        requested.append(url)
        return json.loads(_fixture_for(url))

    monkeypatch.setattr(http, "get_text", get_text)
    monkeypatch.setattr(http, "get_json", get_json)
    return requested

@pytest.fixture
def stub_http_failing_remotive(monkeypatch, stub_http):
    real = http.get_json

    def get_json(url, params=None):
        if "remotive.com" in url:
            raise RuntimeError("boom")
        return real(url, params)

    monkeypatch.setattr(http, "get_json", get_json)
    return stub_http

@pytest.fixture
def conn():
    c = db.connect()
    yield c
    c.close()

def cfg_all_on():
    return {"sources": {"enabled": {}, "feeds": []}}

def test_registry_keys():
    assert list(SOURCES) == ["himalayas", "remoteok", "remotive", "weworkremotely", "arbeitnow", "japandev", "jobicy", "aidevboard", "reed"]
    for name, mod in SOURCES.items():
        assert mod.NAME == name and mod.LABEL and mod.HOME and mod.TOS_NOTE

@pytest.mark.parametrize("name", list(SOURCES))
def test_parse_fixture(name, stub_http):
    jobs = (SOURCES[name].fetch({"sources": {"keys": {"reed": {"api_key": "fictional-key"}}}})
            if name == "reed" else SOURCES[name].fetch())
    assert jobs and all(j.company and j.title and j.url for j in jobs)
    assert all(j.source == name for j in jobs)

def test_remotive_source_url(stub_http):
    jobs = SOURCES["remotive"].fetch()
    assert all(j.source_url and "remotive.com" in j.source_url for j in jobs)

def test_one_source_failure_isolated(conn, stub_http_failing_remotive):
    jobs = fetch_enabled(conn, cfg_all_on())
    assert jobs
    runs = db.last_source_runs(conn)
    assert runs["remotive"]["ok"] == 0
    assert "RuntimeError: boom" in runs["remotive"]["error"]
    assert runs["remoteok"]["ok"] == 1 and runs["remoteok"]["count"] == 2

def test_disabled_not_called(conn, stub_http):
    cfg = cfg_all_on()
    cfg["sources"]["enabled"]["remoteok"] = False
    jobs = fetch_enabled(conn, cfg)
    assert jobs
    assert not any("remoteok.com" in u for u in stub_http)
    assert "remoteok" not in db.last_source_runs(conn)

def test_user_feed(conn, stub_http):
    cfg = cfg_all_on()
    cfg["sources"]["enabled"] = {name: False for name in SOURCES}
    cfg["sources"]["feeds"] = [
        {"url": "https://x/feed", "label": "X", "enabled": True},
        {"url": "https://x/off", "label": "Off", "enabled": False},
    ]
    jobs = fetch_enabled(conn, cfg)
    assert jobs and all(j.source == "feed:https://x/feed" for j in jobs)
    assert "https://x/off" not in stub_http
    assert db.last_source_runs(conn)["feed:https://x/feed"]["count"] == len(jobs)

_CARD = (
    '<li class="job-item"><a href="/jobs/{slug}" class="job-item__title">{title}</a>'
    '<div class="job-item__contract-type">{company}</div><ul>'
    '<li><span>Apply from Abroad</span></li><li><span>{tag}</span></li></ul></li>'
)

def _listing(*cards):
    return "<ul>" + "".join(_CARD.format(**c) for c in cards) + "</ul>"

def _stub_japandev(monkeypatch, listing, detail):
    monkeypatch.setattr(http, "get_text", lambda url: listing if url.endswith("relocation") else detail(url))

def test_japandev_tags_beyond_first_li(monkeypatch):
    listing = _listing(
        {"slug": "a", "title": "A", "company": "Co", "tag": "Japanese Required"},
        {"slug": "b", "title": "B", "company": "Co", "tag": "Full Remote"},
    )
    _stub_japandev(monkeypatch, listing, lambda url: "")
    jobs = SOURCES["japandev"].fetch()
    assert [j.title for j in jobs] == ["B"]
    assert jobs[0].remote_type == "remote"

def test_japandev_detail_failure_isolated(monkeypatch):
    listing = _listing(
        {"slug": "a", "title": "A", "company": "Co", "tag": "x"},
        {"slug": "b", "title": "B", "company": "Co", "tag": "x"},
    )

    def detail(url):
        if url.endswith("/a"):
            raise RuntimeError("boom")
        return (FIXTURES / "japandev_job.html").read_text()

    _stub_japandev(monkeypatch, listing, detail)
    jobs = SOURCES["japandev"].fetch()
    assert [j.title for j in jobs] == ["A", "B"]
    assert jobs[0].location == "Japan, Japan" and jobs[1].location == "Tokyo, Japan"

def test_japandev_joblocation_list(monkeypatch):
    listing = _listing({"slug": "a", "title": "A", "company": "Co", "tag": "x"})
    detail = ('<script type="application/ld+json">{"@type": "JobPosting", "jobLocation": '
              '[{"address": {"addressLocality": "Osaka"}}]}</script>')
    _stub_japandev(monkeypatch, listing, lambda url: detail)
    assert SOURCES["japandev"].fetch()[0].location == "Osaka, Japan"
