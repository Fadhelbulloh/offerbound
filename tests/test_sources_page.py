import json

import pytest
from test_web import cfg, get, httpd, post as _post, srv  # noqa: F401

from offerbound import config, db, http, watch
from offerbound.sources import SOURCES

RSS = '<rss version="2.0"><channel><title>t</title><item><title>Acme: Dev</title><link>https://a/1</link></item></channel></rss>'
EMPTY = '<rss version="2.0"><channel><title>t</title></channel></rss>'


def post(srv, path, payload):
    return _post(srv, path, payload, token=srv[2])


@pytest.fixture
def stub_resolve_unsupported(monkeypatch):
    def boom(url):
        raise watch.Unsupported("No supported ATS found")

    monkeypatch.setattr(watch, "resolve", boom)


@pytest.fixture
def stub_resolve_ok(monkeypatch):
    monkeypatch.setattr(watch, "resolve", lambda url: ("lever", "acme"))


def test_toggle_persists(srv):
    post(srv, "/api/source/toggle", {"name": "remoteok", "enabled": False})
    assert config.load()["sources"]["enabled"]["remoteok"] is False


def test_toggle_unknown_400(srv):
    assert post(srv, "/api/source/toggle", {"name": "nope", "enabled": True}).status == 400

def test_key_source_toggle_requires_key(srv):
    r = post(srv, "/api/source/toggle", {"name": "reed", "enabled": True})
    assert r.status == 400 and json.loads(r.body) == {"error": "Add the API key first"}
    assert not config.load()["sources"]["enabled"].get("reed")

def test_source_key_save_blank_keeps_and_token_required(srv):
    payload = {"name": "reed", "api_key": "private-key-abcd"}
    assert _post(srv, "/api/source/keys", payload).status == 403
    r = post(srv, "/api/source/keys", payload)
    assert r.status == 200 and "private-key" not in r.body
    assert config.load()["sources"]["keys"]["reed"] == {"api_key": "private-key-abcd"}
    assert post(srv, "/api/source/keys", {"name": "reed", "api_key": " "}).status == 200
    assert config.load()["sources"]["keys"]["reed"]["api_key"] == "private-key-abcd"
    assert post(srv, "/api/source/toggle", {"name": "reed", "enabled": True}).status == 200
    for path in ("/sources", "/onboarding/5"):
        body = get(srv, path).body
        assert "private-key" not in body and "Key set: ••••abcd" in body

@pytest.mark.parametrize("payload", [{"name": "nope"}, {"name": "remoteok", "api_key": "x"},
                                     {"name": "reed", "api_key": ["bad"]}, {"name": "reed", "api_key": "a\nb"}])
def test_source_key_save_validates_boundary(srv, payload):
    assert post(srv, "/api/source/keys", payload).status == 400


def test_feed_add_rejects_linkedin(srv):
    r = post(srv, "/api/feed/add", {"url": "https://linkedin.com/x"})
    assert r.status == 400 and "not supported" in json.loads(r.body)["error"]


def test_feed_add_rejects_bad_scheme(srv):
    assert json.loads(post(srv, "/api/feed/add", {"url": "ftp://x/y"}).body)["error"]


def test_feed_add_ok_and_dedupe(srv, monkeypatch):
    monkeypatch.setattr(http, "get_text", lambda url: RSS)
    r = post(srv, "/api/feed/add", {"url": "https://x.test/jobs.rss", "label": "X"})
    assert r.status == 200
    assert config.load()["sources"]["feeds"] == [{"url": "https://x.test/jobs.rss", "label": "X"}]
    assert post(srv, "/api/feed/add", {"url": "https://x.test/jobs.rss"}).status == 400
    assert "X" in get(srv, "/sources").body


def test_feed_add_rejects_empty_feed(srv, monkeypatch):
    monkeypatch.setattr(http, "get_text", lambda url: EMPTY)
    r = post(srv, "/api/feed/add", {"url": "https://x.test/e.rss"})
    assert r.status == 400 and "No entries" in json.loads(r.body)["error"]
    assert config.load()["sources"]["feeds"] == []


def test_feed_remove(srv, monkeypatch):
    monkeypatch.setattr(http, "get_text", lambda url: RSS)
    post(srv, "/api/feed/add", {"url": "https://x.test/jobs.rss"})
    assert post(srv, "/api/feed/remove", {"url": "https://x.test/jobs.rss"}).status == 200
    assert config.load()["sources"]["feeds"] == []


def test_watch_add_unsupported(srv, stub_resolve_unsupported):
    r = post(srv, "/api/watch/add", {"company": "Acme", "career_url": "https://acme.example/careers"})
    assert r.status == 400 and "No supported ATS" in json.loads(r.body)["error"]


def test_watch_add_toggle_remove(srv, httpd, stub_resolve_ok):
    r = post(srv, "/api/watch/add", {"company": "Acme", "career_url": "https://acme.example/careers"})
    assert r.status == 200
    assert post(srv, "/api/watch/add", {"company": "Acme", "career_url": "https://acme.example/careers"}).status == 400
    wid = json.loads(r.body)["id"]
    assert "Acme" in get(srv, "/sources").body
    post(srv, "/api/watch/toggle", {"id": wid, "enabled": False})
    assert db.watches(httpd.conn)[0]["enabled"] == 0
    post(srv, "/api/watch/remove", {"id": wid})
    assert db.watches(httpd.conn) == []


def test_page_lists_all_sources(srv, httpd):
    db.record_source_run(httpd.conn, "remoteok", False, 0, "HTTPError: 503")
    body = get(srv, "/sources").body
    assert all(m.LABEL in body for m in SOURCES.values())
    assert all(m.HOME in body for m in SOURCES.values())
    assert "HTTPError: 503" in body and "/api/source/toggle" in body
    assert 'class="resp-table"' in body and 'class="switch"' in body


def test_sources_destructive_buttons_have_confirm(srv, httpd, monkeypatch, stub_resolve_ok):
    monkeypatch.setattr(http, "get_text", lambda url: RSS)
    post(srv, "/api/feed/add", {"url": "https://x.test/jobs.rss", "label": "MyFeed"})
    post(srv, "/api/watch/add", {"company": "Acme", "career_url": "https://acme.example/careers"})
    body = get(srv, "/sources").body
    assert "data-confirm=" in body
