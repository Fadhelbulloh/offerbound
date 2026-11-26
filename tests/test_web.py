import copy
import hashlib
import http.client
import json
import threading
import time

import pytest

from offerbound import config, db, normalize, paths, pipeline, tailor
from offerbound.web import server


class Resp:
    def __init__(self, r):
        self.status = r.status
        self.headers = r.headers
        self.body = r.read().decode()


def get(srv, path, headers=None):
    base, port, _ = srv
    c = http.client.HTTPConnection("127.0.0.1", port)
    c.request("GET", path, headers={"Host": f"127.0.0.1:{port}", **(headers or {})})
    return Resp(c.getresponse())


def post(srv, path, payload, token=None):
    base, port, _ = srv
    headers = {"Host": f"127.0.0.1:{port}", "Content-Type": "application/json"}
    if token:
        headers["X-OB-Token"] = token
    c = http.client.HTTPConnection("127.0.0.1", port)
    c.request("POST", path, body=json.dumps(payload), headers=headers)
    return Resp(c.getresponse())


@pytest.fixture
def cfg():
    c = copy.deepcopy(config.DEFAULTS)
    c["onboarding"]["done_steps"] = list(range(1, config.ONBOARDING_STEPS + 1))
    c["llm"]["default"]["api_key"] = "sk-secret-abcd"
    config.save(c)
    return c


@pytest.fixture
def httpd(cfg):
    s = server.make_server(0)
    t = threading.Thread(target=s.serve_forever, daemon=True)
    t.start()
    yield s
    s.shutdown()
    s.conn.close()


@pytest.fixture
def srv(httpd):
    port = httpd.server_address[1]
    return f"http://127.0.0.1:{port}", port, server.TOKEN


@pytest.fixture
def conn(httpd):
    return httpd.conn


def _seed(conn, company="Acme Corp", title="Backend Engineer", source="remotive", **kw):
    job = normalize.Job(fingerprint=normalize.make_fingerprint(company, title), source=source, company=company,
                        title=title, location="Berlin", url="https://acme.example/jobs/1", **kw)
    return db.upsert_job(conn, job)[0]


@pytest.fixture
def ranked_job(conn):
    jid = _seed(conn)
    db.set_rank(conn, jid, 85, "Strong Go match", "remote", "likely", "Visa support mentioned")
    return jid


def test_bad_host_403(srv):
    r = get(srv, "/", headers={"Host": "evil.com"})
    assert r.status == 403 and server.TOKEN not in r.body


def test_post_without_token_403(srv):
    assert post(srv, "/api/status", {"id": 1, "status": "applied"}).status == 403


def test_post_with_token_sets_status(srv, conn, ranked_job):
    r = post(srv, "/api/status", {"id": ranked_job, "status": "applied"}, token=srv[2])
    assert r.status == 200 and json.loads(r.body)["ok"] is True
    assert db.get_job(conn, ranked_job)["status"] == "applied"


def test_out_traversal_rejected(srv):
    assert get(srv, "/out/../config.json").status in (400, 404)
    assert get(srv, "/out/%2e%2e/config.json").status in (400, 404)
    assert get(srv, "/out/%00x").status == 404


def test_digest_shows_attribution(srv, ranked_job):
    body = get(srv, "/").body
    assert "via Remotive" in body
    assert "Acme Corp" in body
    assert server.TOKEN in body


def test_api_key_never_in_html(srv):
    body = get(srv, "/settings").body
    assert "sk-secret" not in body
    assert "abcd" in body


def test_redirects_to_onboarding_when_incomplete(srv, cfg):
    cfg["onboarding"]["done_steps"] = [1, 2]
    config.save(cfg)
    r = get(srv, "/")
    assert r.status == 302 and r.headers["Location"] == "/onboarding/3"


def test_unknown_route_404(srv):
    assert get(srv, "/nope").status == 404


def test_job_page_and_note(srv, ranked_job):
    r = post(srv, "/api/note", {"id": ranked_job, "text": "<b>called</b>"}, token=srv[2])
    assert r.status == 200
    body = get(srv, f"/job/{ranked_job}").body
    assert "&lt;b&gt;called&lt;/b&gt;" in body and "<b>called</b>" not in body


def test_applied_page(srv, conn, ranked_job):
    db.set_status(conn, ranked_job, "applied")
    assert "Acme Corp" in get(srv, "/applied").body
    assert "Acme Corp" not in get(srv, "/").body


def test_out_serves_file(srv):
    p = paths.file("out", "1", "qa.html")
    p.parent.mkdir(parents=True)
    p.write_text("<p>hi</p>")
    r = get(srv, "/out/1/qa.html")
    assert r.status == 200 and r.body == "<p>hi</p>" and r.headers["Content-Type"].startswith("text/html")


def test_static_css(srv):
    assert get(srv, "/static/style.css").status == 200
    assert get(srv, "/static/../server.py").status in (400, 404)


def _poll(srv, task):
    for _ in range(50):
        rec = json.loads(get(srv, f"/api/task/{task}").body)
        if rec["state"] in ("done", "error", "cancelled"):
            return rec
        time.sleep(0.02)
    raise AssertionError("task never finished")


def test_fetch_queued(srv, monkeypatch):
    monkeypatch.setattr(pipeline, "run_daily", lambda conn, cfg, **kw: pipeline.FetchResult(fetched=3, inserted=2))
    r = post(srv, "/api/fetch", {}, token=srv[2])
    assert r.status == 200
    body = json.loads(r.body)
    assert body["queued"] is True
    rec = _poll(srv, body["task"])
    assert rec["state"] == "done" and rec["result"]["inserted"] == 2


def test_tailor_queued_paths_become_urls(srv, ranked_job, monkeypatch):
    def fake(conn, cfg, job_id):
        folder = paths.file("out", f"{job_id}-acme")
        folder.mkdir(parents=True)
        (folder / "cv.pdf").write_bytes(b"%PDF")
        return {"cv": folder / "cv.pdf", "cover": folder / "cover.pdf", "violations": [], "format": "pdf"}

    monkeypatch.setattr(tailor, "tailor", fake)
    body = json.loads(post(srv, "/api/tailor", {"id": ranked_job}, token=srv[2]).body)
    rec = _poll(srv, body["task"])
    assert rec["state"] == "done" and rec["result"]["cv"] == f"/out/{ranked_job}-acme/cv.pdf"


def test_task_error_no_traceback(srv, ranked_job, monkeypatch):
    def boom(conn, cfg, job_id):
        raise ValueError("Upload your CV first")

    monkeypatch.setattr(tailor, "tailor", boom)
    body = json.loads(post(srv, "/api/tailor", {"id": ranked_job}, token=srv[2]).body)
    rec = _poll(srv, body["task"])
    assert rec["state"] == "error" and rec["error"] == "Upload your CV first"


def test_tasks_endpoint_shape_no_secrets(srv, cfg, ranked_job, monkeypatch):
    cfg["llm"]["default"].update(base_url="http://llm.test/v1", model="gpt-x")
    cfg["llm"]["features"]["tailor"] = {"model": "big", "api_key": "sk-tailor-zzzz"}
    config.save(cfg)
    monkeypatch.setattr(tailor, "tailor", lambda conn, c, jid: {"cv": "x", "cover": "y"})
    body = json.loads(post(srv, "/api/tailor", {"id": ranked_job}, token=srv[2]).body)
    _poll(srv, body["task"])
    raw = get(srv, "/api/tasks").body
    assert "sk-" not in raw and "zzzz" not in raw and "abcd" not in raw
    t = json.loads(raw)["tasks"][0]
    assert t["id"] == body["task"] and t["kind"] == "tailor" and t["feature"] == "tailor"
    assert t["label"] == "Tailor CV for Acme Corp — Backend Engineer" and t["model"] == "big" and t["host"] == "llm.test"
    assert t["state"] == "done" and t["started_at"] and t["finished_at"] and "elapsed" in t
    assert "fn" not in t and "cancel" not in t and "api_key" not in raw
    one = json.loads(get(srv, f"/api/task/{body['task']}").body)
    assert "fn" not in one and one["state"] == "done"


def test_duplicate_enqueue_returns_existing_task(srv, httpd, ranked_job, monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(tailor, "tailor", lambda conn, c, jid: gate.wait(5) or {"cv": "x", "cover": "y"})
    monkeypatch.setattr(pipeline, "run_daily", lambda conn, cfg, **kw: pipeline.FetchResult())
    a = json.loads(post(srv, "/api/tailor", {"id": ranked_job}, token=srv[2]).body)
    b = json.loads(post(srv, "/api/tailor", {"id": ranked_job}, token=srv[2]).body)
    assert b == {"queued": True, "task": a["task"], "duplicate": True}
    f1 = json.loads(post(srv, "/api/fetch", {}, token=srv[2]).body)
    f2 = json.loads(post(srv, "/api/fetch", {}, token=srv[2]).body)
    assert f2["duplicate"] is True and f2["task"] == f1["task"]
    assert httpd.enqueue_fetch(config.load())["duplicate"] is True  # onboarding finish / scheduler share the guard
    assert len([t for t in httpd.tasks.values()]) == 2
    gate.set()
    _poll(srv, a["task"])
    _poll(srv, f1["task"])
    c = json.loads(post(srv, "/api/tailor", {"id": ranked_job}, token=srv[2]).body)
    assert "duplicate" not in c and c["task"] != a["task"]


def test_task_bar_on_every_page(srv, cfg):
    for path in ("/", "/settings", "/onboarding/4"):
        body = get(srv, path).body
        assert 'id="task-bar" class="task-bar" role="status" aria-live="polite"' in body and "/api/tasks" in body


def test_cancel_queued_task(srv, httpd, monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(pipeline, "run_daily", lambda conn, cfg, **kw: gate.wait(5) or pipeline.FetchResult())
    first = json.loads(post(srv, "/api/fetch", {}, token=srv[2]).body)["task"]
    httpd.tasks[first]["kind"] = "other"  # so the second fetch is not deduped against it
    second = json.loads(post(srv, "/api/fetch", {}, token=srv[2]).body)["task"]
    assert json.loads(get(srv, "/api/tasks").body)["tasks"][1]["state"] == "queued"
    assert post(srv, f"/api/task/{second}/cancel", {}).status == 403
    r = post(srv, f"/api/task/{second}/cancel", {}, token=srv[2])
    assert r.status == 200 and json.loads(r.body)["state"] == "cancelled"
    gate.set()
    assert _poll(srv, first)["state"] == "done"
    assert json.loads(get(srv, f"/api/task/{second}").body)["state"] == "cancelled"
    assert post(srv, "/api/task/nope/cancel", {}, token=srv[2]).status == 404


def test_cancel_running_rank_stops_before_next_job(srv, httpd, conn, monkeypatch):
    from offerbound import llm, rank
    for i in range(3):
        _seed(conn, title=f"Role {i}")
    started, calls = threading.Event(), []
    paths.file("cv").mkdir(parents=True, exist_ok=True)
    paths.file("cv", "cv.md").write_text("# Ada")

    def fake(feature, prompt, **kw):
        calls.append(1)
        started.set()
        time.sleep(0.05)
        return {"score": 50, "reason": "ok"}

    monkeypatch.setattr(llm, "complete_json", fake)
    monkeypatch.setattr(pipeline, "run_fetch", lambda conn, cfg: pipeline.FetchResult())
    tid = json.loads(post(srv, "/api/fetch", {}, token=srv[2]).body)["task"]
    assert started.wait(2)
    r = post(srv, f"/api/task/{tid}/cancel", {}, token=srv[2])
    assert json.loads(r.body)["state"] == "running"
    rec = _poll(srv, tid)
    assert rec["state"] == "cancelled" and len(calls) == 1
    assert len(db.pending_rank(conn)) == 2
    tasks = json.loads(get(srv, "/api/tasks").body)["tasks"]
    assert tasks[0]["state"] == "cancelled" and tasks[0]["progress"] is None


def test_api_bad_status_json_error(srv, ranked_job):
    r = post(srv, "/api/status", {"id": ranked_job, "status": "bogus"}, token=srv[2])
    assert r.status == 400 and json.loads(r.body)["error"]

def test_digest_has_add_form(srv):
    body = get(srv, "/").body
    assert 'data-api="/api/add"' in body and 'name="text"' in body

def test_api_add(srv, monkeypatch):
    from offerbound import extract
    seen = []
    monkeypatch.setattr(extract, "add", lambda conn, cfg, url, text: seen.append((url, text)) or 7)
    r = post(srv, "/api/add", {"url": "https://acme.example/j", "text": ""}, token=srv[2])
    body = json.loads(r.body)
    assert r.status == 200 and body["queued"] is True
    rec = _poll(srv, body["task"])
    assert rec["state"] == "done" and rec["result"] == {"id": 7}
    assert (rec["kind"], rec["label"], rec["feature"]) == ("add", "Add job: acme.example", "extract")
    assert "sk-secret-abcd" not in get(srv, "/api/tasks").body
    assert seen == [("https://acme.example/j", None)]


@pytest.mark.parametrize("body", [{}, {"text": "  "}, {"url": "https://www.linkedin.com/jobs/view/1"}])
def test_api_add_validation_before_enqueue(srv, httpd, body, monkeypatch):
    from offerbound import extract
    monkeypatch.setattr(extract, "add", lambda *a: pytest.fail("must validate before extraction"))
    assert post(srv, "/api/add", body, token=srv[2]).status == 400
    assert not httpd.tasks


@pytest.mark.parametrize("payload,key,label", [
    ({"url": "https://acme.example/j"}, "https://acme.example/j", "acme.example"),
    ({"text": "job text"}, hashlib.sha1(b"job text").hexdigest()[:12], "pasted text"),
])
def test_api_add_dedupes(srv, httpd, monkeypatch, payload, key, label):
    from offerbound import extract
    gate = threading.Event()
    monkeypatch.setattr(extract, "add", lambda *a: gate.wait(3) and 7)
    try:
        a = json.loads(post(srv, "/api/add", payload, token=srv[2]).body)
        b = json.loads(post(srv, "/api/add", payload, token=srv[2]).body)
        assert b == {"queued": True, "task": a["task"], "duplicate": True}
        assert httpd.tasks[a["task"]]["job"] == key
        assert httpd.tasks[a["task"]]["label"] == "Add job: " + label
    finally:
        gate.set()
    assert _poll(srv, a["task"])["result"] == {"id": 7}


def test_enqueue_prunes_only_finished_older_than_hour(srv, httpd):
    for tid, state, age in [("old", "done", 3601), ("failed", "error", 3601),
                            ("cancelled", "cancelled", 3601), ("recent", "done", 3599),
                            ("active", "running", 7200)]:
        httpd.tasks[tid] = {"id": tid, "state": state, "_t1": time.monotonic() - age,
                            "kind": "test", "job": tid}
    task = httpd.enqueue(lambda t: None)
    assert set(httpd.tasks) == {"recent", "active", task["task"]}


def test_telegram_add_uses_same_queue(srv, httpd, cfg, monkeypatch):
    from offerbound import extract, telegram
    gate, sent = threading.Event(), []
    monkeypatch.setattr(extract, "add", lambda *a: gate.wait(3) and 7)
    monkeypatch.setattr(telegram, "send", lambda cfg, text: sent.append(text))
    try:
        assert telegram.handle(httpd.conn, cfg, "add", "job text", server=httpd) == "Queued, I'll message you when done"
        task = next(iter(httpd.tasks))
        res = json.loads(post(srv, "/api/add", {"text": "job text"}, token=srv[2]).body)
        assert res == {"queued": True, "task": task, "duplicate": True}
        assert not sent
    finally:
        gate.set()
    assert _poll(srv, task)["result"] == {"id": 7}
    assert sent == ["Added. /show 7"]


def test_add_cancel_does_not_save_job(srv, httpd, monkeypatch):
    from offerbound import llm
    started, release = threading.Event(), threading.Event()

    def complete(*a, **kw):
        started.set()
        release.wait(3)
        return {"company": "Acme", "title": "Engineer", "description": "Job"}

    monkeypatch.setattr(llm, "complete_json", complete)
    try:
        tid = json.loads(post(srv, "/api/add", {"text": "job text"}, token=srv[2]).body)["task"]
        assert started.wait(1)
        assert post(srv, f"/api/task/{tid}/cancel", {}, token=srv[2]).status == 200
    finally:
        release.set()
    assert _poll(srv, tid)["state"] == "cancelled"
    assert httpd.conn.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0

def test_out_is_sandboxed(srv):
    p = paths.file("out", "1", "qa.html")
    p.parent.mkdir(parents=True)
    p.write_text("<p>hi</p>")
    assert get(srv, "/out/1/qa.html").headers["Content-Security-Policy"] == "sandbox"
    assert get(srv, "/").headers.get("Content-Security-Policy") is None


def test_design_doc_and_favicon_and_css_tokens(srv):
    from pathlib import Path
    import re

    root = Path(__file__).resolve().parent.parent
    design = (root / "DESIGN.md").read_text(encoding="utf-8")
    assert "Morning Signal Studio" in design
    for hex_tok in ("#f4f5f7", "#e04f26", "#0c0d10", "#f0653c"):
        assert hex_tok in design, hex_tok

    fav = get(srv, "/favicon.ico")
    assert fav.status == 200 and "<svg" in fav.body
    svg = get(srv, "/static/favicon.svg")
    assert svg.status == 200 and "<svg" in svg.body
    assert 'rel="icon"' in get(srv, "/").body

    css = get(srv, "/static/style.css").body
    assert "prefers-reduced-motion: reduce" in css
    assert '[data-theme="dark"]' in css
    for sel in (".app-shell", ".sidebar", ".inbox-split", ".filter-bar", ".job-row",
                ".task-bar", ".feature-card", ".row-item", ".status-bar", ".notice-ok", ".switch"):
        assert sel in css, sel
    for var in ("--page", "--panel", "--rail", "--accent", "--accent-soft", "--ok", "--warn", "--err"):
        assert re.search(rf"{re.escape(var)}:\s*#", css), var


def test_all_jobs_filters_shortlist_and_pagination(srv, conn):
    j1 = _seed(conn, company="Alpha Go", title="Go Engineer")
    db.set_rank(conn, j1, 88, "Strong Go", "remote", "confirmed", "Remote worldwide")
    db.set_status(conn, j1, "shortlist")

    j2 = _seed(conn, company="Beta Java", title="Java Developer")
    db.set_rank(conn, j2, 52, "Partial match", "relocation", "ineligible", "EU citizens only")
    db.set_status(conn, j2, "rejected")

    # Digest links to shortlisted jobs
    digest_body = get(srv, "/").body
    assert "/all?status=shortlist" in digest_body

    # Filter by status=shortlist
    short_body = get(srv, "/all?status=shortlist").body
    assert "Alpha Go" in short_body and "Beta Java" not in short_body

    # Filter by search query q=Java
    q_body = get(srv, "/all?q=Java").body
    assert "Beta Java" in q_body and "Alpha Go" not in q_body

    # Filter by lane & eligibility
    lane_body = get(srv, "/all?lane=remote&eligibility=confirmed").body
    assert "Alpha Go" in lane_body and "Beta Java" not in lane_body

    # Pagination slices >25 jobs
    for i in range(28):
        jid = _seed(conn, company=f"PagedCo {i}", title=f"Role {i}")
        db.set_rank(conn, jid, 70, "Fit", "remote", "likely", "")
    p1 = get(srv, "/all?page=1").body
    p2 = get(srv, "/all?page=2").body
    assert "page=2" in p1 and "Page 2 of" in p2


def test_settings_human_summary_aria_and_empty_states(srv, conn, cfg, ranked_job):
    cfg["profile"]["name"] = "Ada Lovelace"
    cfg["preferences"]["roles"] = ["Backend Engineer"]
    config.save(cfg)

    s_body = get(srv, "/settings").body
    assert "Ada Lovelace" in s_body and "Backend Engineer" in s_body
    # Raw json.dumps keys must be gone from /settings
    assert '"location_country":' not in s_body and '"needs_sponsorship":' not in s_body
    assert 'aria-current="page"' in s_body and 'aria-live="polite"' in s_body

    # Manual add form warns about LinkedIn / Wellfound pasted text fallback
    d_body = get(srv, "/").body
    assert "LinkedIn" in d_body and "Wellfound" in d_body

    # Applied empty state offers next action instead of bare "No applications yet."
    a_body = get(srv, "/applied").body
    assert 'href="/"' in a_body and "No applications yet." not in a_body

    # Job detail page lets user move status back to new/shortlist
    db.set_status(conn, ranked_job, "applied")
    j_body = get(srv, f"/job/{ranked_job}").body
    assert "&quot;status&quot;: &quot;shortlist&quot;" in j_body
    assert "&quot;status&quot;: &quot;new&quot;" in j_body
    assert "Move to New" in j_body and "Shortlist" in j_body

    # Superscript/huge min_score on /all never 500s
    assert get(srv, "/all?min_score=%C2%B2").status == 200
    assert get(srv, "/all?min_score=99999999999999999999999999").status == 200
    assert "innerHTML" not in j_body


def test_api_seen_and_mark_all_seen(srv, conn, ranked_job):
    assert post(srv, "/api/seen", {"id": ranked_job, "seen": True}).status == 403
    r = post(srv, "/api/seen", {"id": ranked_job, "seen": True}, token=srv[2])
    body = json.loads(r.body)
    assert r.status == 200 and body["ok"] is True and body["seen"] is True and body["seen_at"]
    assert body["unseen_digest"] == 0
    r2 = post(srv, "/api/seen", {"id": ranked_job, "seen": False}, token=srv[2])
    body2 = json.loads(r2.body)
    assert r2.status == 200 and body2["seen"] is False and body2["seen_at"] is None
    assert body2["unseen_digest"] == 1
    assert post(srv, "/api/seen", {"id": 999999, "seen": True}, token=srv[2]).status == 404
    assert post(srv, "/api/seen", {"id": "abc", "seen": True}, token=srv[2]).status == 400

    assert post(srv, "/api/seen/all", {}).status == 403
    assert post(srv, "/api/seen/all", {"ids": ["bad"]}, token=srv[2]).status == 400
    assert post(srv, "/api/seen/all", {"ids": "not-a-list"}, token=srv[2]).status == 400
    r3 = post(srv, "/api/seen/all", {"ids": [ranked_job]}, token=srv[2])
    body3 = json.loads(r3.body)
    assert r3.status == 200 and body3["updated"] == 1 and body3["unseen_digest"] == 0


def test_all_jobs_seen_filter(srv, conn):
    j1 = _seed(conn, company="FreshCo", title="Go Dev")
    db.set_rank(conn, j1, 88, "Fit", "remote", "confirmed", "")
    j2 = _seed(conn, company="SeenCo", title="Py Dev")
    db.set_rank(conn, j2, 82, "Fit", "remote", "confirmed", "")
    db.set_seen(conn, j2, True)
    unseen_html = get(srv, "/all?seen=unseen").body
    assert "FreshCo" in unseen_html and "SeenCo" not in unseen_html
    seen_html = get(srv, "/all?seen=seen").body
    assert "SeenCo" in seen_html and "FreshCo" not in seen_html


def test_digest_split_inbox_groups_unseen_seen_and_fallback_selection(srv, conn):
    j_unseen = _seed(conn, company="AlphaPay", title="Senior Go", posted_at=None)
    db.set_rank(conn, j_unseen, 94, "Strong Go fit", "relocation", "confirmed", "Visa mentioned")
    j_seen = _seed(conn, company="BetaCloud", title="Staff Dev")
    db.set_rank(conn, j_seen, 80, "Good fit", "remote", "likely", "")
    db.set_seen(conn, j_seen, True)

    html = get(srv, "/?job=99999").body
    assert "brand-word" in html and "offerbound" in html
    assert "inbox-split" in html and 'data-group="unseen"' in html and 'data-group="seen"' in html
    assert html.index("AlphaPay") < html.index("BetaCloud")
    assert "Fetched " in html
    assert f'data-job-panel="{j_unseen}"' in html and f'data-job-panel="{j_seen}"' in html
    assert "data-mark-all-seen" in html and "data-theme-toggle" in html
    assert "innerHTML" not in html

    from datetime import datetime, timezone
    from offerbound.web import pages
    now = datetime(2026, 11, 26, 10, 0, tzinfo=timezone.utc).astimezone()
    assert pages.format_stamp(now.isoformat(), now=now).startswith("Today · ")
    assert pages.format_stamp("not-a-date", now=now) == ""


def test_redesigned_pages_have_no_double_sidebar_or_nested_cards(srv, conn, ranked_job):
    all_html = get(srv, "/all").body
    assert 'class="filter-bar"' in all_html
    assert 'class="filter-rail"' not in all_html
    assert 'href="/all?seen=unseen"' in all_html

    job_html = get(srv, f"/job/{ranked_job}").body
    assert 'class="detail-layout"' in job_html
    assert "data-toggle-seen" in job_html

    onb_html = get(srv, "/onboarding/4").body
    assert 'class="step-progress"' in onb_html
    assert 'class="feature-card"' in onb_html

    fin_html = get(srv, "/onboarding/8").body
    assert '<div class="card">' not in fin_html


def test_job_detail_status_pill_markdown_desc_and_inline_qa(srv, conn, cfg):
    desc = (
        "Acme builds distributed systems for global logistics. "
        "About the Role: Design Go microservices and own reliability. "
        "Requirements: • 5+ years in Go • Kafka & PostgreSQL. "
        "Contact hiring@acme.io. <script>alert(1)</script>"
    )
    jid = _seed(conn, company="Acme Robotics", title="Senior Go Engineer", description=desc)
    db.set_rank(conn, jid, 91, "Strong match", "relocation", "confirmed", "")
    db.set_status(conn, jid, "screening")

    html = get(srv, f"/job/{jid}").body
    # Visual status pill & stage border
    assert 'class="status-pill status-screening" data-job-status="screening"' in html
    assert 'class="detail-main stage-screening"' in html
    # Structured Markdown JD + XSS safe
    assert 'class="desc-md"' in html
    assert "<h4>About the Role</h4>" in html and "<h4>Requirements</h4>" in html
    assert "<li>5+ years in Go</li>" in html
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    # Pre-filled questions in textarea
    assert "Why do you want to join Acme Robotics as a Senior Go Engineer?" in html
    assert "Send application email to hiring@acme.io" in html

    # Saved Q&A renders inline with copy button and hides qa.json from Generated Documents
    out_dir = paths.file("out", str(jid))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "qa.html").write_text("<html></html>", encoding="utf-8")
    (out_dir / "qa.json").write_text(json.dumps({
        "question_text": "Why Acme?",
        "questions": ["Why Acme?"],
        "answers": ["Strong distributed systems team."],
        "estimate": {"currency": "EUR", "low": 80000, "high": 95000, "period": "year"},
        "email": {"to": ["hiring@acme.io"], "subject": "Application", "body": "Hello team"},
        "updated_at": "2026-11-26T10:00:00+00:00",
    }), encoding="utf-8")
    html2 = get(srv, f"/job/{jid}").body
    assert 'class="qa-results"' in html2 and "Strong distributed systems team." in html2
    assert 'data-copy-text="Strong distributed systems team."' in html2
    assert "EUR 80,000" in html2 and "Email Draft" in html2 and "Regenerate Answers" in html2
    assert "qa.json" not in html2

    # Onboarding step 2 renders interactive country combobox
    step2 = get(srv, "/onboarding/2").body
    assert "data-country-combo" in step2 and 'class="country-toggle"' in step2 and 'class="country-menu"' in step2
