import pytest
import requests

from offerbound import __version__, http

def test_blocked():
    assert http.is_blocked("https://www.linkedin.com/jobs/view/1")
    assert http.is_blocked("https://wellfound.com/x")
    assert http.is_blocked("https://ANGEL.co/")
    assert not http.is_blocked("https://notlinkedin.com")
    assert not http.is_blocked("not a url")

def test_get_raises_blocked_before_network():
    with pytest.raises(http.Blocked):
        http.get_json("https://linkedin.com/api")
    with pytest.raises(http.Blocked):
        http.get_text("https://jobs.wellfound.com/")
    assert issubclass(http.Blocked, RuntimeError)

def _resp(body: bytes, status=200):
    r = requests.Response()
    r.status_code = status
    r.reason = "OK" if status == 200 else "Bad"
    r._content = body
    r.url = "https://example.com"
    return r

def test_get_json_sends_ua_and_timeout(monkeypatch):
    seen = {}

    def fake_get(url, **kw):
        seen.update(url=url, **kw)
        return _resp(b'{"ok": true}')

    monkeypatch.setattr(requests, "get", fake_get)
    assert http.get_json("https://example.com/api", params={"q": 1}) == {"ok": True}
    assert seen["params"] == {"q": 1}
    assert seen["timeout"] == 20
    assert seen["headers"]["User-Agent"] == f"offerbound/{__version__} (+https://github.com/Fadhelbulloh/offerbound)"

def test_get_text_raises_on_http_error(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda url, **kw: _resp(b"nope", 500))
    with pytest.raises(requests.HTTPError):
        http.get_text("https://example.com/page")
    monkeypatch.setattr(requests, "get", lambda url, **kw: _resp(b"<p>hi</p>"))
    assert http.get_text("https://example.com/page") == "<p>hi</p>"
