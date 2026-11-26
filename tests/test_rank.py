import pytest

from offerbound import db, llm, normalize, paths, rank
from offerbound.config import DEFAULTS

P = {**DEFAULTS["profile"], "location_country": "Indonesia", "work_authorization": ["Indonesia"], "needs_sponsorship": True}
PREFS = dict(DEFAULTS["preferences"])


@pytest.fixture
def conn():
    c = db.connect()
    yield c
    c.close()


def _cfg():
    return {"profile": dict(P), "preferences": dict(PREFS), "llm": DEFAULTS["llm"], "sources": {"enabled": {}, "feeds": []}}


def _row(conn, title="Backend Engineer", company="Acme", description="Build things"):
    job = normalize.Job(fingerprint=normalize.make_fingerprint(company, title), source="remotive",
                        company=company, title=title, location="Amsterdam", description=description)
    job_id, _ = db.upsert_job(conn, job)
    return db.get_job(conn, job_id)


def test_prompt_uses_profile_country(conn):
    text = rank.build_prompt(_row(conn), "cv", {**P, "location_country": "Brazil"}, PREFS)
    assert "Brazil" in text
    assert "Indonesia" not in text


def test_prompt_never_has_salary_floor(conn):
    assert "123456" not in rank.build_prompt(_row(conn), "cv", {**P, "salary_floor": 123456}, PREFS)


def test_prompt_includes_cv_and_job(conn):
    text = rank.build_prompt(_row(conn, description="Rust and Go"), "I write Rust", P, PREFS)
    assert "I write Rust" in text and "Acme" in text and "Rust and Go" in text


def test_system_prompt_injects_authorization():
    text = rank.system_prompt({**P, "work_authorization": ["Germany", "Austria"], "needs_sponsorship": False})
    assert "Germany, Austria" in text
    assert "{location_country}" not in text and "{" in text


def test_parse_clamps():
    assert rank.parse({"score": 140, "reason": "r"})[0] == 100
    assert rank.parse({"score": -3, "reason": "r"})[0] == 0
    assert rank.parse({"score": "72.4", "reason": "r"})[0] == 72


def test_parse_rejects_missing_score():
    with pytest.raises(ValueError):
        rank.parse({"reason": "r"})
    with pytest.raises(ValueError):
        rank.parse({"score": True})


def test_parse_lane_and_eligibility():
    out = rank.parse({"score": 80, "reason": "r", "lane": "remote", "eligibility": "confirmed", "evidence": "hire worldwide"})
    assert out == (80, "r", "remote", "confirmed", "hire worldwide")
    assert rank.parse({"score": 80, "lane": "onsite", "eligibility": "confirmed"})[2:] == (None, None, None)
    assert rank.parse({"score": 80, "eligibility": "nope", "evidence": "x"})[3:] == (None, None)


def test_cv_text_missing_is_empty():
    assert rank.cv_text() == ""
    p = paths.file("cv", "cv.md")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# Me")
    assert rank.cv_text() == "# Me"


def test_rank_pending_sets_rank(conn, monkeypatch):
    first = _row(conn)
    monkeypatch.setattr(llm, "complete_json", lambda *a, **k: {"score": 77, "reason": "good", "lane": "remote"})
    assert rank.rank_pending(conn, _cfg()) == 1
    row = db.get_job(conn, first["id"])
    assert (row["score"], row["reason"], row["lane"], row["rank_error"]) == (77, "good", "remote", None)
    assert rank.rank_pending(conn, _cfg()) == 0


def test_bad_llm_output_sets_error(conn, monkeypatch):
    bad = _row(conn, title="Bad One")
    good = _row(conn, title="Good One")
    calls = []

    def fake(feature, prompt, **kw):
        calls.append(feature)
        if "Bad One" in prompt:
            raise llm.BadOutput("model output is not a JSON object")
        return {"score": 55, "reason": "ok"}

    monkeypatch.setattr(llm, "complete_json", fake)
    assert rank.rank_pending(conn, _cfg()) == 1
    assert calls == ["rank", "rank"]
    assert db.get_job(conn, bad["id"])["rank_error"] == "model output is not a JSON object"
    assert db.get_job(conn, bad["id"])["score"] is None
    assert db.get_job(conn, good["id"])["score"] == 55


def test_rank_pending_respects_cap_and_retry_limit(conn, monkeypatch):
    for i in range(3):
        _row(conn, title=f"Role {i}")
    calls = []
    monkeypatch.setattr(llm, "complete_json", lambda *a, **k: calls.append(1) or (_ for _ in ()).throw(llm.BadOutput("x")))
    cfg = _cfg()
    cfg["preferences"]["max_rank_per_run"] = 2
    seen = []
    assert rank.rank_pending(conn, cfg, progress=seen.append) == 0 and len(calls) == 2
    assert seen == ["ranked 0/2", "ranked 1/2", "ranked 2/2"]
    totals = []
    for _ in range(4):
        rank.rank_pending(conn, cfg)
        totals.append(len(calls))
    assert totals == [4, 5, 6, 6]  # 3 jobs x MAX_RANK_ATTEMPTS, then nothing


def test_rank_pending_handles_parse_error(conn, monkeypatch):
    row = _row(conn)
    monkeypatch.setattr(llm, "complete_json", lambda *a, **k: {"reason": "no score"})
    assert rank.rank_pending(conn, _cfg()) == 0
    assert "score" in db.get_job(conn, row["id"])["rank_error"]

def test_prompt_includes_preferences(conn):
    prefs = {**PREFS, "countries": ["Netherlands", "Germany"], "lanes": ["remote"], "keywords": ["go", "kafka"]}
    text = rank.build_prompt(_row(conn), "cv", P, prefs)
    assert "target countries: Netherlands, Germany" in text
    assert "lanes: remote" in text and "keywords: go, kafka" in text
    empty = rank.build_prompt(_row(conn), "cv", P, {**PREFS, "countries": [], "lanes": [], "keywords": []})
    assert "target countries: any" in empty and "lanes: any" in empty and "keywords: any" in empty
