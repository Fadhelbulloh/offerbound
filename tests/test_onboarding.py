import copy
import http.client
import json
import time
from urllib.parse import urlencode

import pytest
from test_web import Resp, _poll, get, httpd, srv  # noqa: F401

from offerbound import config, db, llm, paths, pipeline, watch
from offerbound.web import onboarding


@pytest.fixture
def cfg():
    c = copy.deepcopy(config.DEFAULTS)
    c["llm"]["default"] = {"base_url": "http://llm.test/v1", "api_key": "sk-secret-abcd", "model": "m"}
    config.save(c)
    return c


@pytest.fixture
def stub_ping_fail(monkeypatch):
    monkeypatch.setattr(llm, "ping", lambda c: (False, "boom"))


def _post_raw(srv, path, body, ctype, headers=None):
    _, port, _ = srv
    c = http.client.HTTPConnection("127.0.0.1", port)
    c.request("POST", path, body=body, headers={"Host": f"127.0.0.1:{port}", "Content-Type": ctype, **(headers or {})})
    return Resp(c.getresponse())


def post_form(srv, path, fields, token=True):
    data = {**fields, "ob_token": srv[2]} if token else fields
    return _post_raw(srv, path, urlencode(data, doseq=True).encode(), "application/x-www-form-urlencoded")


def post_multipart(srv, path, fields, files):
    b = "xxBOUNDARYxx"
    out = b""
    for k, v in {**fields, "ob_token": srv[2]}.items():
        for one in (v if isinstance(v, list) else [v]):
            out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{one}\r\n'.encode()
    for k, (fn, data) in files.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\n'.encode()
        out += b"Content-Type: application/octet-stream\r\n\r\n" + data + b"\r\n"
    out += f"--{b}--\r\n".encode()
    return _post_raw(srv, path, out, f"multipart/form-data; boundary={b}")


def _done():
    return config.load()["onboarding"]["done_steps"]


def test_redirects_to_first_incomplete(srv):
    assert get(srv, "/").headers["Location"] == "/onboarding/1"


def test_step_pages_render(srv):
    for n in range(1, 9):
        r = get(srv, f"/onboarding/{n}")
        assert r.status == 200 and f"/onboarding/{n}" in r.body
    assert get(srv, "/onboarding/9").status == 404


def test_form_post_without_token_403(srv):
    assert post_form(srv, "/onboarding/2", {}, token=False).status == 403


def test_step3_ping_failure_shows_error_not_saved(srv, stub_ping_fail):
    r = post_form(srv, "/onboarding/3", {"base_url": "http://x/v1", "api_key": "k", "model": "m"})
    assert r.status == 200 and "Connection failed" in r.body and "boom" in r.body
    assert 3 not in _done()
    assert config.load()["llm"]["default"]["base_url"] == "http://llm.test/v1"


def test_step3_ping_ok_keeps_key_when_blank(srv, monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "ping", lambda c: seen.append(c) or (True, "ok"))
    r = post_form(srv, "/onboarding/3", {"base_url": "http://y/v1", "api_key": "", "model": "m2"})
    assert r.status == 302 and r.headers["Location"] == "/onboarding/4"
    d = config.load()["llm"]["default"]
    assert d == {"base_url": "http://y/v1", "api_key": "sk-secret-abcd", "model": "m2"}
    assert seen == [d] and _done() == [3]


def test_ping_only_when_connection_changed(srv, monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "ping", lambda c: seen.append(c["model"]) or (c["model"] != "bad", "nope"))
    form = {"base_url": "http://y/v1", "api_key": "", "model": "m2"}
    assert post_form(srv, "/onboarding/3", form).status == 302
    assert post_form(srv, "/onboarding/3", form).status == 302
    assert seen == ["m2"]
    assert "sk-secret" not in json.dumps(config.load()["onboarding"]["pinged"])
    # step 4 "same" uses the verified connection: no ping; a new model is pinged; a failed ping is retried next save
    assert post_form(srv, "/onboarding/4", {}).status == 302 and seen == ["m2"]
    assert post_form(srv, "/onboarding/4", {"rank_mode": "model", "rank_model": "bad"}).status == 200
    assert post_form(srv, "/onboarding/4", {"rank_mode": "model", "rank_model": "bad"}).status == 200
    assert seen == ["m2", "bad", "bad"]
    assert post_form(srv, "/onboarding/3", {**form, "model": "m3"}).status == 302 and seen[-1] == "m3"


def test_step2_max_rank_per_run(srv):
    base = {"roles": "", "keywords": "", "min_score": "70", "daily_fetch": "07:00"}
    assert "max_rank_per_run" in get(srv, "/onboarding/2").body and "tokens" in get(srv, "/onboarding/2").body
    assert post_form(srv, "/onboarding/2", {**base, "max_rank_per_run": "25"}).status == 302
    assert config.load()["preferences"]["max_rank_per_run"] == 25
    r = post_form(srv, "/onboarding/2", {**base, "max_rank_per_run": "0"})
    assert r.status == 200 and "1-1000" in r.body and config.load()["preferences"]["max_rank_per_run"] == 25


def test_step4_pings_distinct_configs(srv, monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "ping", lambda c: seen.append(c) or (True, "ok"))
    r = post_form(srv, "/onboarding/4", {"rank_mode": "model", "rank_model": "small", "qa_mode": "model", "qa_model": "small"})
    assert r.status == 302
    assert len(seen) == 2
    assert config.load()["llm"]["features"]["rank"] == {"model": "small"}
    assert config.load()["llm"]["features"]["tailor"] == {}


def test_step4_modes(srv, cfg, monkeypatch):
    monkeypatch.setattr(llm, "ping", lambda c: (True, "ok"))
    cfg["llm"]["features"]["rank"] = {"base_url": "http://old/v1", "api_key": "k-old", "model": "old"}
    config.save(cfg)
    # same -> override cleared, even though stale field values are posted
    r = post_form(srv, "/onboarding/4", {"rank_mode": "same", "rank_model": "ignored", "rank_base_url": "http://ignored/v1"})
    assert r.status == 302 and config.load()["llm"]["features"]["rank"] == {}
    # same provider, different model -> only model stored
    r = post_form(srv, "/onboarding/4", {"tailor_mode": "model", "tailor_model": "big", "tailor_base_url": "http://x/v1", "tailor_api_key": "zz"})
    assert r.status == 302 and config.load()["llm"]["features"]["tailor"] == {"model": "big"}
    # custom -> all three
    r = post_form(srv, "/onboarding/4", {"qa_mode": "custom", "qa_model": "q", "qa_base_url": "http://q/v1", "qa_api_key": "k-q"})
    assert r.status == 302 and config.load()["llm"]["features"]["qa"] == {"base_url": "http://q/v1", "api_key": "k-q", "model": "q"}
    # custom with blank key keeps stored key
    r = post_form(srv, "/onboarding/4", {"qa_mode": "custom", "qa_model": "q2", "qa_base_url": "http://q/v1", "qa_api_key": ""})
    assert r.status == 302 and config.load()["llm"]["features"]["qa"]["api_key"] == "k-q"
    # model required for non-same modes; failed ping reported per feature
    r = post_form(srv, "/onboarding/4", {"qa_mode": "model", "qa_model": ""})
    assert r.status == 200 and "qa: model name is required" in r.body
    monkeypatch.setattr(llm, "ping", lambda c: (c.get("model") != "bad", "nope"))
    r = post_form(srv, "/onboarding/4", {"rank_mode": "model", "rank_model": "bad"})
    assert r.status == 200 and "rank: Connection failed: nope" in r.body


def test_step4_render_cards(srv, cfg):
    body = get(srv, "/onboarding/4").body
    assert "<details" not in body and "advanced-overrides" not in body
    for f, (title, purpose, load) in onboarding._FEATURE_CARDS.items():
        assert title in body and purpose in body and load in body
        assert f'name="{f}_mode" value="same" checked' in body
    assert "Use the same connection as step 3 (m at llm.test)" in body
    assert "sk-secret" not in body
    cfg["llm"]["features"]["tailor"] = {"model": "big"}
    cfg["llm"]["features"]["qa"] = {"base_url": "http://q/v1", "api_key": "k-q", "model": "q"}
    config.save(cfg)
    body = get(srv, "/onboarding/4").body
    assert 'name="tailor_mode" value="model" checked' in body
    assert 'name="qa_mode" value="custom" checked' in body and "k-q" not in body


def test_hand_broken_config_recovers(srv):
    paths.file("config.json").write_text("{bad")
    assert get(srv, "/").status == 302


def test_salary_floor_saved_locally_only(srv):
    r = post_form(srv, "/onboarding/1", {"cv_text": "# Ada\nGo dev", "name": "Ada", "salary_floor": "5000",
                                         "work_authorization": ["Indonesia", "EU"], "needs_sponsorship": "on", "links": ["a", "b"]})
    assert r.status == 302 and r.headers["Location"] == "/onboarding/2"
    p = config.load()["profile"]
    assert p["salary_floor"] == 5000 and p["salary_currency"] == "USD" and p["name"] == "Ada" and p["needs_sponsorship"] is True
    assert p["work_authorization"] == ["indonesia", "eu"] and p["links"] == ["a", "b"]
    assert paths.file("cv", "cv.md").read_text().startswith("# Ada")
    assert _done() == [1]

def test_links_rows_repeated_field(srv):
    base = {"cv_text": "# Ada", "name": "Ada"}
    r = post_form(srv, "/onboarding/1", {**base, "links": ["https://a.example", "", "  ", "https://b.example"]})
    assert r.status == 302 and config.load()["profile"]["links"] == ["https://a.example", "https://b.example"]
    r = post_form(srv, "/onboarding/1", {**base, "links": "https://only.example"})
    assert r.status == 302 and config.load()["profile"]["links"] == ["https://only.example"]
    r = post_multipart(srv, "/onboarding/1", {**base, "links": ["https://m1.example", "https://m2.example"]}, {})
    assert r.status == 302 and config.load()["profile"]["links"] == ["https://m1.example", "https://m2.example"]
    body = get(srv, "/onboarding/1").body
    assert body.count('name="links"') == 3 and 'value="https://m2.example"' in body
    assert "<template" in body and 'aria-label="Remove link"' in body and "+ Add link" in body
    assert 'value="<script>"' not in post_form(srv, "/onboarding/1", {"cv_text": "", "links": ["<script>"]}).body

def test_country_rows_validated(srv):
    base = {"cv_text": "# Ada", "name": "Ada"}
    r = post_form(srv, "/onboarding/1", {**base, "work_authorization": ["germany", "Germany", "", "south korea"]})
    assert r.status == 302 and config.load()["profile"]["work_authorization"] == ["germany", "south korea"]
    r = post_form(srv, "/onboarding/1", {**base, "work_authorization": ["Germany", "Germani<b>"]})
    assert r.status == 200 and "Unknown country: Germani&lt;b&gt;" in r.body and 'value="Germani&lt;b&gt;"' in r.body
    assert config.load()["profile"]["work_authorization"] == ["germany", "south korea"]
    body = get(srv, "/onboarding/1").body
    assert '<datalist id="ob-countries">' in body and '<option value="Germany">' in body and '<option value="EU">' in body
    assert 'list="ob-countries"' in body and 'value="Germany"' in body and 'value="South Korea"' in body

def test_step2_country_rows(srv):
    base = {"roles": "", "keywords": "", "min_score": "70", "daily_fetch": "07:00"}
    r = post_form(srv, "/onboarding/2", {**base, "countries": ["Netherlands", "EU"]})
    assert r.status == 302 and config.load()["preferences"]["countries"] == ["netherlands", "eu"]
    r = post_form(srv, "/onboarding/2", {**base, "countries": ["Nederland"]})
    assert r.status == 200 and "Unknown country: Nederland" in r.body
    assert config.load()["preferences"]["countries"] == ["netherlands", "eu"]
    assert 'list="ob-countries"' in get(srv, "/onboarding/2").body


def test_salary_currency(srv):
    base = {"cv_text": "# Ada", "name": "Ada"}
    r = post_form(srv, "/onboarding/1", {**base, "salary_floor": "70000", "salary_currency": "EUR"})
    assert r.status == 302
    p = config.load()["profile"]
    assert p["salary_floor"] == 70000 and p["salary_currency"] == "EUR"
    body = get(srv, "/onboarding/1").body
    assert '<option value="EUR" selected>' in body and 'name="salary_currency"' in body and 'value="70000"' in body
    r = post_form(srv, "/onboarding/1", {**base, "salary_floor": "", "salary_currency": "XXX"})
    assert r.status == 200 and "Unknown currency" in r.body and config.load()["profile"]["salary_currency"] == "EUR"
    r = post_form(srv, "/onboarding/1", {**base, "salary_floor": "", "salary_currency": "IDR"})
    assert r.status == 302 and config.load()["profile"]["salary_floor"] is None
    assert config.load()["profile"]["salary_currency"] == "IDR"

def test_ai_cleanup_button_and_action(srv, cfg, monkeypatch):
    assert "ai_cleanup" not in get(srv, "/onboarding/1").body
    cfg["onboarding"]["done_steps"] = [1, 2, 3]
    cfg["profile"]["salary_floor"] = 424242
    config.save(cfg)
    assert "ai_cleanup" not in get(srv, "/onboarding/1").body
    paths.file("cv").mkdir(parents=True, exist_ok=True)
    paths.file("cv", "cv.md").write_text("JANE EXAMPLE\nraw text", encoding="utf-8")
    assert 'value="ai_cleanup"' in get(srv, "/onboarding/1").body
    seen = {}
    def fake(feature, prompt, system=None, max_tokens=0, **kw):
        seen.update(feature=feature, prompt=prompt, max_tokens=max_tokens)
        return "```markdown\n# Jane Example\n\n- clean <b>\n```"
    monkeypatch.setattr(llm, "complete", fake)
    r = post_form(srv, "/onboarding/1", {"action": "ai_cleanup", "cv_text": "JANE EXAMPLE\nraw text", "name": "Jane"})
    assert r.status == 200 and "Cleaning up in the background…" in r.body
    import re
    task = re.search(r'data-poll-task="([^"]+)"', r.body)[1]
    rec = _poll(srv, task)
    assert rec["state"] == "done" and rec["result"] == {"cv_markdown": "# Jane Example\n\n- clean <b>"}
    assert rec["kind"] == "cleanup" and rec["feature"] == "extract" and rec["job"] == "cv"
    assert 'id="cleanup-error"' in r.body and 'name="cv_text"' in r.body
    assert "sk-secret-abcd" not in get(srv, "/api/tasks").body
    assert seen["feature"] == "extract" and "raw text" in seen["prompt"] and "424242" not in seen["prompt"]
    assert seen["max_tokens"] == 4096 and 'class="notice-ok"' in r.body
    assert paths.file("cv", "cv.md").read_text() == "JANE EXAMPLE\nraw text" and _done() == [1, 2, 3]
    def boom(*a, **kw):
        raise llm.LLMError("401 Unauthorized")
    monkeypatch.setattr(llm, "complete", boom)
    r = post_form(srv, "/onboarding/1", {"action": "ai_cleanup", "cv_text": "raw"})
    task = re.search(r'data-poll-task="([^"]+)"', r.body)[1]
    rec = _poll(srv, task)
    assert rec["state"] == "error" and "AI clean-up failed" in rec["error"] and "API key was rejected" in rec["error"]
    r = post_form(srv, "/onboarding/1", {"action": "ai_cleanup", "cv_text": ""})
    assert r.status == 200 and "CV text is required" in r.body


def test_cleanup_dedupes_and_cancels(srv, httpd, monkeypatch):
    import re
    import threading
    started, release = threading.Event(), threading.Event()

    def complete(*a, **kw):
        started.set()
        release.wait(3)
        llm.check_cancel()
        return "# Clean"

    monkeypatch.setattr(llm, "complete", complete)
    try:
        a = post_form(srv, "/onboarding/1", {"action": "ai_cleanup", "cv_text": "raw"})
        tid = re.search(r'data-poll-task="([^"]+)"', a.body)[1]
        assert started.wait(1)
        b = post_form(srv, "/onboarding/1", {"action": "ai_cleanup", "cv_text": "raw again"})
        assert f'data-poll-task="{tid}"' in b.body and len(httpd.tasks) == 1
        httpd.cancel(tid)
    finally:
        release.set()
    assert _poll(srv, tid)["state"] == "cancelled"

def test_step1_requires_cv(srv):
    r = post_form(srv, "/onboarding/1", {"cv_text": "", "name": "Ada"})
    assert r.status == 200 and "CV" in r.body and _done() == []


def test_pdf_upload_shows_text_not_saved(srv, monkeypatch):
    monkeypatch.setattr(onboarding, "_pdf_text", lambda data: "CV text from pdf")
    r = post_multipart(srv, "/onboarding/1", {"name": "Ada"}, {"cv_file": ("cv.pdf", b"%PDF-1.4")})
    assert r.status == 200 and "CV text from pdf" in r.body and 'value="Ada"' in r.body
    assert not paths.file("cv", "cv.md").exists() and _done() == []


def test_md_upload_multipart(srv):
    r = post_multipart(srv, "/onboarding/1", {}, {"cv_file": ("cv.md", "# Héllo".encode())})
    assert r.status == 200 and "# Héllo" in r.body


def test_step2_preferences(srv):
    r = post_form(srv, "/onboarding/2", {"countries": ["Germany", "Netherlands"], "lane_remote": "on", "roles": "backend",
                                         "keywords": "go", "min_score": "70", "daily_fetch": "07:00"})
    assert r.status == 302
    p = config.load()["preferences"]
    assert p == {"countries": ["germany", "netherlands"], "lanes": ["remote"], "roles": ["backend"], "keywords": ["go"], "min_score": 70, "max_rank_per_run": 100}


def test_step5_sources_and_watch(srv, httpd, monkeypatch):
    monkeypatch.setattr(watch, "resolve", lambda url: ("lever", "acme"))
    r = post_form(srv, "/onboarding/5", {"src_remotive": "on", "watch_company": "Acme",
                                         "watch_url": "https://acme.example/careers"})
    assert r.status == 302
    en = config.load()["sources"]["enabled"]
    assert en["remotive"] is True and en["remoteok"] is False
    rows = db.watches(httpd.conn)
    assert len(rows) == 1 and rows[0]["kind"] == "lever" and rows[0]["board_id"] == "acme"


def test_step5_unsupported_watch(srv, monkeypatch):
    def boom(url):
        raise watch.Unsupported("No supported ATS found")

    monkeypatch.setattr(watch, "resolve", boom)
    r = post_form(srv, "/onboarding/5", {"watch_company": "Acme", "watch_url": "https://acme.example/careers"})
    assert r.status == 200 and "No supported ATS" in r.body and 5 not in _done()


def test_step6_skip(srv):
    r = post_form(srv, "/onboarding/6", {"action": "skip", "bot_token": "t", "chat_id": "c"})
    assert r.status == 302 and _done() == [6]
    assert config.load()["telegram"]["bot_token"] == ""


def test_step6_send_test(srv, monkeypatch):
    class T:
        @staticmethod
        def send_test(token, chat_id):
            return True, f"sent to {chat_id}"

    monkeypatch.setattr(onboarding, "telegram", T)
    r = post_form(srv, "/onboarding/6", {"action": "test", "bot_token": "t", "chat_id": "42"})
    assert r.status == 200 and "sent to 42" in r.body and _done() == []
    r = post_form(srv, "/onboarding/6", {"bot_token": "t", "chat_id": "42", "enabled": "on"})
    assert r.status == 302 and config.load()["telegram"] == {"enabled": True, "bot_token": "t", "chat_id": "42"}


def test_step7_pdf_status(srv):
    assert get(srv, "/onboarding/7").status == 200
    assert post_form(srv, "/onboarding/7", {}).status == 302 and _done() == [7]


def test_step8_runs_first_fetch(srv, httpd, cfg, monkeypatch):
    calls = []
    monkeypatch.setattr(pipeline, "run_daily", lambda conn, c, **kw: calls.append(1) or pipeline.FetchResult())
    cfg["onboarding"]["done_steps"] = list(range(1, 8))
    config.save(cfg)
    r = post_form(srv, "/onboarding/8", {})
    assert r.status == 302 and r.headers["Location"] == "/?first=1"
    assert _done() == list(range(1, 9))
    for _ in range(50):
        if calls:
            break
        time.sleep(0.02)
    assert calls == [1]
    assert db.get_meta(httpd.conn, "last_daily")
    assert "First fetch running" in get(srv, "/?first=1").body


_WALK = {
    1: {"cv_text": "# Ada", "name": "Ada"},
    2: {"roles": "", "keywords": "", "min_score": "70", "daily_fetch": "07:00"},
    3: {"base_url": "http://x/v1", "api_key": "k", "model": "m"},
    4: {}, 5: {}, 6: {"action": "skip"}, 7: {}, 8: {},
}


def _walk(srv, start, limit=12):
    trail, loc = [], start
    for _ in range(limit):
        if not loc.startswith("/onboarding/"):
            return trail, loc
        n = int(loc.rsplit("/", 1)[1])
        r = post_form(srv, loc, _WALK[n])
        trail.append(n)
        assert r.status == 302, (n, r.body[:400])
        loc = r.headers["Location"]
    raise AssertionError(f"wizard loops: {trail}")


def test_wizard_skips_done_steps_after_jump_ahead(srv, cfg, monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "ping", lambda c: (True, "ok"))
    monkeypatch.setattr(pipeline, "run_daily", lambda conn, c, **kw: calls.append(1) or pipeline.FetchResult())
    cfg["onboarding"]["done_steps"] = []
    config.save(cfg)
    for n in (1, 2, 3):
        assert post_form(srv, f"/onboarding/{n}", _WALK[n]).headers["Location"] == f"/onboarding/{n + 1}"
    assert _done() == [1, 2, 3]
    # user clicks "6. Telegram" in the step nav and skips it
    r = post_form(srv, "/onboarding/6", _WALK[6])
    assert r.headers["Location"] == "/onboarding/7"
    trail, end = _walk(srv, "/onboarding/7")
    assert trail == [7, 4, 5, 8] and end == "/?first=1"
    assert get(srv, "/").status == 200 and sorted(_done()) == list(range(1, 9))
    time.sleep(0.1)
    assert calls == [1]


def test_finish_requires_other_steps(srv, cfg, monkeypatch):
    monkeypatch.setattr(pipeline, "run_daily", lambda conn, c, **kw: 1 / 0)
    cfg["onboarding"]["done_steps"] = [1, 2, 3]
    config.save(cfg)
    r = post_form(srv, "/onboarding/8", {})
    assert r.status == 200 and "remaining steps" in r.body and 8 not in _done()


def test_edit_from_settings_returns_to_settings(srv, cfg):
    cfg["onboarding"]["done_steps"] = list(range(1, 9))
    config.save(cfg)
    assert "Save and return to Settings" in get(srv, "/onboarding/2").body
    r = post_form(srv, "/onboarding/2", _WALK[2])
    assert r.status == 302 and r.headers["Location"] == "/settings"
    r = post_form(srv, "/onboarding/6", {"action": "skip"})
    assert r.headers["Location"] == "/settings"


def test_settings_links_steps(srv, cfg):
    cfg["onboarding"]["done_steps"] = list(range(1, 9))
    config.save(cfg)
    body = get(srv, "/settings").body
    assert "/onboarding/3" in body and "sk-secret" not in body and "abcd" in body
    assert "Clean up CV with AI" not in body
    paths.file("cv").mkdir(parents=True, exist_ok=True)
    paths.file("cv", "cv.md").write_text("# Ada", encoding="utf-8")
    assert "Clean up CV with AI" in get(srv, "/settings").body


def test_corrupt_pdf_upload_shows_error(srv):
    r = post_multipart(srv, "/onboarding/1", {}, {"cv_file": ("cv.pdf", b"%PDF-1.4 garbage")})
    assert r.status == 200 and "Could not read PDF" in r.body and _done() == []


def test_unsupported_upload_extension(srv):
    r = post_multipart(srv, "/onboarding/1", {}, {"cv_file": ("cv.docx", b"PK")})
    assert r.status == 200 and "Upload a .pdf, .md or .txt file" in r.body


def test_step6_test_without_telegram_module(srv, monkeypatch):
    monkeypatch.setattr(onboarding, "telegram", None)
    r = post_form(srv, "/onboarding/6", {"action": "test", "bot_token": "t", "chat_id": "42"})
    assert r.status == 200 and _done() == []


def test_negative_content_length_400(srv):
    r = _post_raw(srv, "/onboarding/2", b"", "application/x-www-form-urlencoded", {"Content-Length": "-1"})
    assert r.status == 400

def test_step2_daily_fetch_time(srv):
    base = {"countries": "", "roles": "", "keywords": "", "min_score": "70"}
    r = post_form(srv, "/onboarding/2", {**base, "daily_fetch": "08:30"})
    assert r.status == 302 and config.load()["schedule"]["daily_fetch"] == "08:30"
    for bad in ("8:30", "25:00", "07:60", "abc"):
        r = post_form(srv, "/onboarding/2", {**base, "daily_fetch": bad})
        assert r.status == 200 and "Daily fetch time must be HH:MM" in r.body
    assert config.load()["schedule"]["daily_fetch"] == "08:30"
    assert 'name="daily_fetch"' in get(srv, "/onboarding/2").body


def test_onboarding_ux_focused_mode_presets_and_notices(srv, cfg, monkeypatch):
    # Incomplete setup hides main 5-tab nav so users stay focused on wizard
    r1 = get(srv, "/onboarding/1")
    assert 'href="/applied"' not in r1.body
    assert 'autocomplete="name"' in r1.body and 'autocomplete="email"' in r1.body
    assert 'type="tel"' in r1.body

    # PDF upload preview uses .notice-ok (not red .error) while still not marking step done
    monkeypatch.setattr(onboarding, "_pdf_text", lambda data: "Extracted CV body")
    up = post_multipart(srv, "/onboarding/1", {"name": "Ada"}, {"cv_file": ("cv.pdf", b"%PDF-1.4")})
    assert 'class="notice-ok"' in up.body and 'class="error"' not in up.body
    assert _done() == []

    # Step 3 offers 1-click LLM presets for general users
    r3 = get(srv, "/onboarding/3")
    for preset in ("OpenAI", "OpenRouter", "Gemini", "Ollama"):
        assert preset in r3.body
    assert "data-preset-url=" in r3.body

    # Step 4 shows one card per feature with a default "same connection" choice
    r4 = get(srv, "/onboarding/4")
    assert r4.body.count('class="feature-card"') == 4 and "<details" not in r4.body

    # Step 6 test success renders .notice-ok, test failure renders .error
    class T:
        @staticmethod
        def send_test(token, chat_id):
            return (chat_id == "ok", "delivered" if chat_id == "ok" else "bad chat")

    monkeypatch.setattr(onboarding, "telegram", T)
    ok_res = post_form(srv, "/onboarding/6", {"action": "test", "bot_token": "t", "chat_id": "ok"})
    assert 'class="notice-ok"' in ok_res.body and 'class="error"' not in ok_res.body
    err_res = post_form(srv, "/onboarding/6", {"action": "test", "bot_token": "t", "chat_id": "bad"})
    assert 'class="error"' in err_res.body

    # Completed setup visiting /onboarding/3 shows Back to Settings and main nav
    cfg["onboarding"]["done_steps"] = list(range(1, 9))
    config.save(cfg)
    edit3 = get(srv, "/onboarding/3")
    assert "/settings" in edit3.body and 'href="/applied"' in edit3.body
