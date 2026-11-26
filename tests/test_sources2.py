import base64
import copy
import json
from pathlib import Path
from urllib.parse import quote

import pytest

from offerbound import config, db, http
from offerbound.sources import SOURCES, fetch_enabled
from offerbound.web import onboarding, pages

FIXTURES = Path(__file__).parent / "fixtures"

@pytest.fixture(autouse=True)
def clear_jobicy_cache(monkeypatch):
    from offerbound.sources import jobicy
    jobicy._cache.clear()
    monkeypatch.setattr(jobicy, "_last_request", 0)
    monkeypatch.setattr(jobicy.time, "sleep", lambda seconds: None)


def only(name):
    cfg = copy.deepcopy(config.DEFAULTS)
    cfg["sources"]["enabled"] = {n: n == name for n in SOURCES}
    cfg["preferences"].update(roles=["Backend Engineer"], keywords=["python"], countries=["canada"])
    return cfg


@pytest.mark.parametrize("name", ["jobicy", "aidevboard", "reed"])
def test_new_source_maps_fictional_fixture(monkeypatch, name):
    cfg = only(name)
    cfg["sources"].setdefault("keys", {})[name] = {"api_key": "private-reed-token"}
    calls = []

    def get_json(url, params=None, **kwargs):
        calls.append((url, params, kwargs))
        if params == {"get": "locations"}:
            return {"locations": [{"geoName": "Canada", "geoSlug": "canada"}]}
        return json.loads((FIXTURES / (name + ".json")).read_text())

    monkeypatch.setattr(http, "get_json", get_json)
    jobs = SOURCES[name].fetch(cfg)
    assert len(jobs) == 1
    job = jobs[0]
    assert (job.source, job.company, job.title) == (name, "Acme", "Backend Engineer")
    assert job.description.startswith("Build Python") and "<p>" not in job.description
    assert job.source_url == ("https://example.com/jobs/acme-backend" if name == "jobicy" else "https://example.com/job/acme-1" if name == "aidevboard" else "https://example.com/jobs/1")
    assert job.salary_min in (80000, 100000) and job.salary_max in (100000, 140000)
    assert job.posted_at.startswith("2026-11-25")
    assert len(calls) == (2 if name == "jobicy" else 1)
    params = calls[-1][1]
    if name == "jobicy":
        assert params == {"count": 20, "industry": "engineering", "tag": "Backend Engineer", "geo": "canada"}
        assert job.remote_type == "remote" and job.eligibility is None
    elif name == "aidevboard":
        assert params == {"limit": 20, "q": "Backend Engineer", "tags": "python", "location": "canada"}
        assert job.url == "https://example.com/apply/1" and job.eligibility is None
    else:
        assert params == {"resultsToTake": 20, "keywords": "Backend Engineer python"}
        assert calls[0][2] == {"auth": ("private-reed-token", "")}
        assert job.salary_currency == "GBP" and job.remote_type is None


def test_key_source_skips_without_key_and_records_note(monkeypatch):
    cfg = only("reed")
    monkeypatch.setattr(http, "get_json", lambda *a, **kw: pytest.fail("missing key made network request"))
    assert SOURCES["reed"].fetch(cfg) == []
    conn = db.connect()
    try:
        assert fetch_enabled(conn, cfg) == []
        run = db.last_source_runs(conn)["reed"]
        assert run["error"] == "API key not set" and run["count"] == 0
    finally:
        conn.close()


def test_default_disabled_key_source_is_not_fetched(monkeypatch):
    cfg = only("reed")
    cfg["sources"]["enabled"].pop("reed")
    cfg["sources"].setdefault("keys", {})["reed"] = {"api_key": "private-token"}
    monkeypatch.setattr(http, "get_json", lambda *a, **kw: pytest.fail("default key source enabled"))
    conn = db.connect()
    try:
        assert fetch_enabled(conn, cfg) == []
        assert "reed" not in db.last_source_runs(conn)
    finally:
        conn.close()


def test_error_redacts_plain_encoded_and_basic_auth_key(monkeypatch):
    cfg = only("reed")
    key = "secret/with?punctuation=abcd"
    cfg["sources"].setdefault("keys", {})["reed"] = {"api_key": key}
    basic = base64.b64encode((key + ":").encode()).decode()

    def fail(*args, **kwargs):
        raise RuntimeError(key + " " + quote(key, safe="") + " Basic " + basic)

    monkeypatch.setattr(http, "get_json", fail)
    conn = db.connect()
    try:
        assert fetch_enabled(conn, cfg) == []
        error = db.last_source_runs(conn)["reed"]["error"]
        assert key not in error and quote(key, safe="") not in error and basic not in error
        assert "RuntimeError" in error
    finally:
        conn.close()


def test_four_character_key_is_not_leaked_in_source_error():
    from offerbound.sources import _redact
    cfg = only("reed")
    cfg["sources"]["keys"]["reed"] = {"api_key": "xyzz"}
    assert "xyzz" not in _redact("token xyzz", cfg)


def test_sources_and_onboarding_mask_keys_and_default_toggles(monkeypatch):
    monkeypatch.setattr(onboarding, "CTX", {})
    cfg = copy.deepcopy(config.DEFAULTS)
    cfg["sources"].setdefault("keys", {})["reed"] = {"api_key": "private-key-abcd"}
    for body in (pages.sources(cfg, {}, []), onboarding.sources_render(cfg, None)):
        assert "private-key" not in body and "Key set: ••••abcd" in body
        assert 'type="password"' in body and "Get an API key" in body
        assert SOURCES["reed"].KEY_URL in body
        assert 'target="_blank" rel="noopener"' in body
        for name in ("jobicy", "aidevboard", "reed"):
            assert SOURCES[name].TOS_URL in body
    body = onboarding.sources_render(cfg, None)
    assert 'name="src_reed" checked' not in body
    assert 'name="src_aidevboard" checked' in body
    assert 'name="src_jobicy" checked' in body
    assert 'type="button" data-source-keys="reed"' in body


def test_onboarding_saves_key_and_blank_keeps():
    cfg = copy.deepcopy(config.DEFAULTS)
    cfg["sources"]["enabled"] = {"remoteok": True}
    assert onboarding.sources_save(cfg, {"src_reed": "on", "reed_api_key": "private-abcd"}) == []
    assert cfg["sources"]["keys"]["reed"]["api_key"] == "private-abcd"
    assert cfg["sources"]["enabled"]["reed"] is True
    assert onboarding.sources_save(cfg, {"src_reed": "on", "reed_api_key": ""}) == []
    assert cfg["sources"]["keys"]["reed"]["api_key"] == "private-abcd"


def test_http_json_forwards_basic_auth_and_honest_user_agent(monkeypatch):
    import requests

    def get(url, **kwargs):
        assert url == "https://example.com/api"
        assert kwargs["auth"] == ("private-key", "")
        assert kwargs["headers"] == http.HEADERS and "offerbound/" in kwargs["headers"]["User-Agent"]
        response = requests.Response()
        response.status_code = 200
        response._content = b'{"jobs": []}'
        return response

    monkeypatch.setattr(requests, "get", get)
    assert http.get_json("https://example.com/api", auth=("private-key", "")) == {"jobs": []}


@pytest.mark.parametrize("key", ["xyz", "xyzz"])
def test_short_key_is_not_rendered(monkeypatch, key):
    monkeypatch.setattr(onboarding, "CTX", {})
    cfg = copy.deepcopy(config.DEFAULTS)
    cfg["sources"]["keys"]["reed"] = {"api_key": key}
    for body in (pages.sources(cfg, {}, []), onboarding.sources_render(cfg, None)):
        assert "Key set: ••••" in body and key not in body


def test_jobicy_limits_repeated_requests(monkeypatch):
    from offerbound.sources import jobicy
    calls, waits = [], []
    monkeypatch.setattr(jobicy.time, "monotonic", lambda: 10)
    monkeypatch.setattr(jobicy.time, "sleep", waits.append)
    monkeypatch.setattr(http, "get_json", lambda url, params=None: calls.append(params) or {"jobs": []})
    jobicy.fetch()
    jobicy.fetch()
    jobicy._get(jobicy.URL + "/status", {"ids": "1"})
    assert len(calls) == 2 and waits == [0, 1]


def test_jobicy_unknown_is_hidden_not_claimed_closed_and_can_recover(monkeypatch):
    from offerbound.sources import jobicy
    from offerbound.normalize import normalize
    conn = db.connect()
    jid = db.upsert_job(conn, normalize({"source": "jobicy", "company": "Acme", "title": "Backend",
          "source_url": "https://jobicy.com/jobs/1-acme"}))[0]
    try:
        monkeypatch.setattr(http, "get_json", lambda *a, **kw: {"jobs": [{"id": 1, "status": "unknown"}]})
        jobicy.refresh(conn)
        assert db.list_jobs(conn, None, None, None, False) == []
        row = db.get_job(conn, jid)
        assert "Availability unconfirmed" in pages.card(row)
        jobicy._cache.clear()
        db.set_meta(conn, "jobicy_status_checked", 0)
        monkeypatch.setattr(http, "get_json", lambda *a, **kw: {"jobs": [{"id": 1, "status": "active"}]})
        jobicy.refresh(conn)
        assert db.list_jobs(conn, None, None, None, False)[0]["id"] == jid
    finally:
        conn.close()


def test_jobicy_status_sync_is_hourly_across_restart(monkeypatch):
    from offerbound.sources import jobicy
    from offerbound.normalize import normalize
    conn = db.connect()
    db.upsert_job(conn, normalize({"source": "jobicy", "company": "Acme", "title": "Backend",
                  "source_url": "https://jobicy.com/jobs/1-acme"}))
    calls = []
    monkeypatch.setattr(http, "get_json", lambda *a, **kw: calls.append(1) or {"jobs": [{"id": 1, "status": "active"}]})
    try:
        jobicy.refresh(conn)
        jobicy._cache.clear()
        jobicy.refresh(conn)
        assert len(calls) == 1
    finally:
        conn.close()


def test_onboarding_cannot_enable_key_source_without_key():
    cfg = copy.deepcopy(config.DEFAULTS)
    assert onboarding.sources_save(cfg, {"src_reed": "on"}) == ["Add the API key first"]
    assert not cfg["sources"]["enabled"].get("reed")


def test_jobicy_refresh_hides_closed_but_preserves_history(monkeypatch):
    conn = db.connect()
    mod = SOURCES.get("jobicy")
    assert mod is not None
    from offerbound.normalize import normalize
    ids = [db.upsert_job(conn, normalize({"source": "jobicy", "company": "Acme", "title": title,
            "source_url": f"https://jobicy.com/jobs/{i}-acme", "url": f"https://jobicy.com/jobs/{i}-acme"}))[0]
           for i, title in ((1, "Backend"), (2, "Frontend"))]
    try:
        monkeypatch.setattr(http, "get_json", lambda url, params=None: {"jobs": [{"id": 1, "status": "closed"}, {"id": 2, "status": "active"}]})
        mod.refresh(conn)
        assert [r["id"] for r in db.list_jobs(conn, None, None, None, False)] == [ids[1]]
        assert db.get_job(conn, ids[0])["unavailable"] == 1
        db.upsert_job(conn, normalize({"source": "jobicy", "company": "Acme", "title": "Backend",
                       "source_url": "https://jobicy.com/jobs/1-acme"}))
        assert db.get_job(conn, ids[0])["unavailable"] == 1
        db.set_status(conn, ids[0], "applied")
        assert db.list_jobs(conn, None, None, ("applied",), False)[0]["id"] == ids[0]
        assert "No longer available" in pages.card(db.get_job(conn, ids[0]))
    finally:
        conn.close()


def test_sources_handle_null_list_payloads(monkeypatch):
    from offerbound.sources import aidevboard, arbeitnow, himalayas, jobicy, reed, remotive
    monkeypatch.setattr(http, "get_json", lambda *a, **kw: {"jobs": None, "results": None, "data": None, "locations": None})
    cfg = copy.deepcopy(config.DEFAULTS)
    cfg["sources"]["keys"]["reed"] = {"api_key": "k"}
    assert aidevboard.fetch(cfg) == []
    assert reed.fetch(cfg) == []
    assert jobicy.fetch(cfg) == []
    assert arbeitnow.fetch() == []
    assert remotive.fetch() == []
    assert himalayas.fetch() == []


def test_onboarding_step5_groups_reed_api_key_inside_source_card(monkeypatch):
    monkeypatch.setattr(onboarding, "CTX", {})
    cfg = copy.deepcopy(config.DEFAULTS)
    html = onboarding.sources_render(cfg, None)
    assert 'class="source-item has-keys"' in html
    assert "Reed API credentials" in html
    reed_card = html.split('class="source-item has-keys"', 1)[1].split('<div class="source-item"', 1)[0].split('</fieldset>', 1)[0]
    assert 'name="src_reed"' in reed_card and 'data-source-keys="reed"' in reed_card
