import pytest

from offerbound import db, llm, normalize, paths, qa
from offerbound.config import DEFAULTS

PROFILE = {**DEFAULTS["profile"], "name": "Jane Doe", "email": "jane@example.com", "location_country": "Indonesia",
           "work_authorization": ["Indonesia"], "notice_period": "1 month", "salary_floor": 999999, "salary_currency": "EUR"}
CFG = {**DEFAULTS, "profile": PROFILE}
EST = {"currency": "EUR", "low": 60000, "high": 70000, "period": "year"}


@pytest.fixture
def conn():
    c = db.connect()
    yield c
    c.close()


@pytest.fixture
def jid(conn):
    p = paths.file("cv", "cv.md")
    p.parent.mkdir(parents=True)
    p.write_text("# Jane Doe\nSenior Go engineer. Fixed a Redis outage at Acme in 2023.")
    job = normalize.Job(fingerprint="f", source="remotive", company="Acme & Co", title="Backend <Engineer>",
                        location="Remote", description="Go services. Contact jobs@acme.io to apply.")
    return db.upsert_job(conn, job)[0]


class Capture:
    def __init__(self):
        self.prompts, self.json_replies, self.text_reply = [], [], "I build Go services.\n\nCV attached."

    def complete_json(self, feature, prompt, system=None, **kw):
        assert feature == "qa"
        self.prompts += [prompt, system or ""]
        return self.json_replies.pop(0)

    def complete(self, feature, prompt, system=None, **kw):
        assert feature == "qa"
        self.prompts += [prompt, system or ""]
        return self.text_reply


@pytest.fixture
def capture_llm(monkeypatch):
    c = Capture()
    monkeypatch.setattr(llm, "complete_json", c.complete_json)
    monkeypatch.setattr(llm, "complete", c.complete)
    return c


def test_split_questions_handles_numbering_and_continuations():
    text = """1. Expected salary (in USD)?
2) Do you currently hold a valid Swiss work permit?
- Why are you interested in this job?
Tell us what you owned and describe one backend failure.
a) 150 words max
  continuation line here

What is your proudest project?"""
    assert qa.split_questions(text) == [
        "Expected salary (in USD)?",
        "Do you currently hold a valid Swiss work permit?",
        "Why are you interested in this job?",
        "Tell us what you owned and describe one backend failure. a) 150 words max continuation line here",
        "What is your proudest project?",
    ]
    assert qa.split_questions("") == [] and qa.split_questions(None) == []
    assert len(qa.split_questions("\n".join("Q%d" % i for i in range(50)))) == qa._MAX_QUESTIONS


def test_asks_salary():
    for q in ("Expected salary?", "What is your hourly rate?", "Expected compensation?", "Pay expectation?"):
        assert qa.asks_salary([q]), q
    for q in ("What rate limit did you implement?", "Describe your pay-per-use billing work", "Notice period?"):
        assert not qa.asks_salary([q]), q


def test_salary_answer_respects_floor():
    assert "90,000" in qa.salary_answer({"currency": "EUR", "low": 60000, "high": 70000, "period": "year"}, 90000)
    assert qa.salary_answer(EST, None) == "EUR 65,000 per year"
    assert qa.salary_answer(EST, 10000) == "EUR 65,000 per year"
    assert qa.salary_answer({"currency": "USD", "low": 50, "high": 70, "period": "hourly"}, None) == "USD 60 per hour"

def test_salary_answer_floor_only_in_matching_currency():
    assert qa.salary_answer(EST, 90000, "EUR") == "EUR 90,000 per year"
    assert qa.salary_answer(EST, 90000, "eur") == "EUR 90,000 per year"
    assert qa.salary_answer(EST, 90000, "USD") == "EUR 65,000 per year"

def test_run_ignores_floor_in_other_currency(conn, jid, capture_llm):
    capture_llm.json_replies = [EST, {"answers": [{"n": 1, "answer": "SALARY"}]}]
    out = qa.run(conn, {**CFG, "profile": {**PROFILE, "salary_currency": "USD"}}, jid, "Expected salary?")
    assert out["answers"] == ["EUR 65,000 per year"]


def test_profile_facts_omit_floor():
    text = qa.profile_facts(PROFILE)
    assert "Jane Doe" in text and "1 month" in text and "Indonesia" in text
    assert "999999" not in text and "floor" not in text and "cv_file" not in text


def test_floor_not_in_any_prompt(conn, jid, capture_llm):
    capture_llm.json_replies = [EST, {"answers": [{"n": 1, "answer": "SALARY"}]}]
    qa.run(conn, CFG, jid, "Expected salary?")
    assert len(capture_llm.prompts) == 4
    assert all("999999" not in p for p in capture_llm.prompts)


def test_run_answers_salary_locally(conn, jid, capture_llm):
    capture_llm.json_replies = [EST, {"answers": [{"n": 1, "answer": "One month."}, {"n": 2, "answer": "SALARY"}]}]
    out = qa.run(conn, CFG, jid, "Notice period?\nExpected salary?")
    assert out["questions"] == ["Notice period?", "Expected salary?"]
    assert out["answers"] == ["One month.", "EUR 999,999 per year"]
    assert out["estimate"] == EST and out["email"] is None
    assert out["path"] == paths.file("out", str(jid), "qa.html") and out["path"].exists()
    html = out["path"].read_text()
    assert "One month." in html and "EUR 999,999 per year" in html and "Backend &lt;Engineer&gt;" in html
    assert "EUR 60,000 to 70,000 per year" in html
    answers_prompt = capture_llm.prompts[2]
    assert "Redis outage" in answers_prompt and "Acme &amp; Co" not in answers_prompt and "Acme & Co" in answers_prompt
    assert "1. Notice period?\n2. Expected salary?" in answers_prompt


def test_run_keeps_model_text_when_estimate_invalid(conn, jid, capture_llm):
    capture_llm.json_replies = [{"currency": "", "low": 5, "high": 1}, {"answers": [{"n": 1, "answer": "Open to market rate."}]}]
    out = qa.run(conn, CFG, jid, "Salary?")
    assert out["estimate"] is None and out["answers"] == ["Open to market rate."]


def test_run_without_salary_question_skips_estimate(conn, jid, capture_llm):
    capture_llm.json_replies = [{"answers": [{"n": 1, "answer": "Because Go."}]}]
    out = qa.run(conn, CFG, jid, "Why us?")
    assert out["estimate"] is None and len(capture_llm.prompts) == 2


def test_run_drafts_email_when_address_given(conn, jid, capture_llm):
    capture_llm.json_replies = [{"answers": [{"n": 1, "answer": "Because Go."}]}]
    capture_llm.text_reply = "I build Go services.\n\n```\n<b>x</b>\n```"
    out = qa.run(conn, CFG, jid, "Why us?\nSend to hr@acme.io, cc Jane@Example.com and HR@acme.io")
    assert out["questions"] == ["Why us?"]
    assert out["email"]["to"] == ["hr@acme.io", "jobs@acme.io"]
    assert out["email"]["subject"] == "Application for Backend <Engineer>: Jane Doe"
    assert out["email"]["body"].startswith("Dear Acme & Co Hiring Team,\n\nI build Go services.")
    html = out["path"].read_text()
    assert "hr@acme.io" in html and "I build Go services." in html
    assert "```\n&lt;b&gt;x&lt;/b&gt;\n```" in html and "<b>x</b>" not in html
    assert "Redis outage" in capture_llm.prompts[2]


def test_run_rejects_bad_input(conn, jid, capture_llm):
    with pytest.raises(ValueError):
        qa.run(conn, CFG, 999, "Q?")
    with pytest.raises(ValueError):
        qa.run(conn, CFG, jid, "  \n")
    capture_llm.json_replies = [{"answers": [{"n": 1, "answer": "only one"}]}]
    with pytest.raises(ValueError):
        qa.run(conn, CFG, jid, "A?\nB?")


def test_qa_html_is_complete_styled_sandbox_safe_document(conn, jid, capture_llm):
    bad_est = {"currency": "EUR", "low": 60000, "high": 70000, "period": "<img src=x onerror=1>"}
    capture_llm.json_replies = [bad_est, {"answers": [{"n": 1, "answer": "SALARY"}]}]
    out = qa.run(conn, CFG, jid, "Expected salary?")
    html = out["path"].read_text(encoding="utf-8")
    assert html.startswith("<!DOCTYPE html>")
    assert '<meta name="viewport"' in html
    assert "<style>" in html and "@media print" in html
    assert "overflow-wrap: anywhere" in html
    assert "<script" not in html.lower()
    assert "<img src=x" not in html and "&lt;img src=x onerror=1&gt;" in html
    saved = qa.load_saved(jid)
    assert saved is not None and saved["questions"] == ["Expected salary?"] and saved["question_text"] == "Expected salary?"
    assert "#1a1e1d" not in html


def test_default_questions_prefills_role_and_email(conn, jid):
    job = db.get_job(conn, jid)
    qs = qa.default_questions(job, CFG)
    assert any("Acme & Co" in q and "Backend <Engineer>" in q for q in qs)
    assert any("salary" in q.lower() for q in qs)
    assert any("notice period" in q.lower() for q in qs)
    assert any("jobs@acme.io" in q for q in qs)

