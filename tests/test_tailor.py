import pytest

from offerbound import db, llm, normalize, paths, render, tailor
from offerbound.config import DEFAULTS

CV = "## EXPERIENCE\n### Backend Engineer, Acme\n- Built Go services for 4 years.\n"
CFG = {**DEFAULTS, "profile": {**DEFAULTS["profile"], "name": "Jane Doe", "email": "jane@example.com",
                                "phone": "+1 555", "links": ["https://example.com/jane"], "location_country": "Brazil"}}

@pytest.fixture
def conn():
    c = db.connect()
    yield c
    c.close()

@pytest.fixture
def stub_llm_seq(monkeypatch):
    calls = []

    def install(outputs):
        it = iter(outputs)

        def fake(feature, prompt, **kw):
            calls.append((feature, prompt, kw))
            return next(it)

        monkeypatch.setattr(llm, "complete", fake)
        return calls

    return install

@pytest.fixture
def job_id(conn):
    job = normalize.Job(fingerprint=normalize.make_fingerprint("Acme Corp", "Backend Engineer"), source="remotive",
                        company="Acme Corp", title="Backend Engineer", location="Berlin", description="Go and Kubernetes")
    return db.upsert_job(conn, job)[0]

@pytest.fixture
def cv():
    p = paths.file("cv", "cv.md")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(CV)
    return p

@pytest.fixture(autouse=True)
def _no_pdf(monkeypatch):
    def boom():
        raise OSError("pango")
    monkeypatch.setattr(render, "_import_weasyprint", boom)

def test_tailor_requires_cv(conn, job_id):
    with pytest.raises(ValueError, match="Upload your CV first"):
        tailor.tailor(conn, CFG, job_id)

def test_tailor_unknown_job(conn, cv):
    with pytest.raises(ValueError):
        tailor.tailor(conn, CFG, 999)

def test_generate_checked_retries_once(stub_llm_seq):
    calls = stub_llm_seq(["Built seamless Go services.", "Built Go services at Acme."])
    job = {"company": "Acme Corp", "title": "Backend Engineer", "location": "Berlin", "description": "Go"}
    text, violations = tailor.generate_checked("cover", job, CV)
    assert text == "Built Go services at Acme." and violations == []
    assert len(calls) == 2
    assert calls[0][0] == "tailor" and calls[0][2]["system"]
    assert "[R-16] buzzword: seamless" in calls[1][1]

def test_generate_strips_fence(stub_llm_seq):
    stub_llm_seq(["```markdown\n## EXPERIENCE\n- Built Go services.\n```"])
    assert tailor.generate("cv", {"company": "A"}, CV) == "## EXPERIENCE\n- Built Go services."

def test_tailor_retries_once_on_violation(conn, job_id, cv, stub_llm_seq):
    calls = stub_llm_seq(["## EXPERIENCE\n- Built seamless Go services.", "## EXPERIENCE\n- Built Go services at Acme.",
                          "Your Go platform matches the services I built at Acme."])
    out = tailor.tailor(conn, CFG, job_id)
    assert len(calls) == 3
    assert out["violations"] == [] and out["format"] == "html"
    folder = paths.file("out", f"{job_id}-acme-corp-backend-engineer")
    assert out["cv"] == folder / "cv.html" and out["cover"] == folder / "cover.html"
    cv_md = (folder / "cv.md").read_text()
    assert cv_md.startswith("# Jane Doe\n") and "jane@example.com" in cv_md and "+1 555" in cv_md
    assert "https://example.com/jane" in cv_md and "Built Go services at Acme." in cv_md
    cover_md = (folder / "cover.md").read_text()
    assert "Re: Backend Engineer, Acme Corp" in cover_md and "Dear Acme Corp Hiring Team," in cover_md
    assert cover_md.rstrip().endswith("Jane Doe") and "Your Go platform" in cover_md
    assert "<h1>Jane Doe</h1>" in out["cv"].read_text()

def test_tailor_reports_remaining_violations(conn, job_id, cv, stub_llm_seq):
    stub_llm_seq(["Built seamless services.", "Built robust services.", "Shipped it."])
    out = tailor.tailor(conn, CFG, job_id)
    assert out["violations"] == ["cv: [R-16] buzzword: robust"]
    assert out["cv"].exists()


def test_tailor_retries_empty_output_and_strips_duplicate_name(conn, job_id, cv, stub_llm_seq):
    calls = stub_llm_seq(["   ", "# Jane Doe\n\n## EXPERIENCE\n- Built Go services.", "Dear team, built Go services."])
    out = tailor.tailor(conn, CFG, job_id)
    assert len(calls) == 3
    assert calls[0][2]["max_tokens"] == 16000
    cv_md = (paths.file("out", f"{job_id}-acme-corp-backend-engineer") / "cv.md").read_text()
    assert cv_md.count("# Jane Doe") == 1
    assert "## EXPERIENCE" in cv_md

    stub_llm_seq(["", "   "])
    with pytest.raises(llm.BadOutput):
        tailor.generate_checked("cv", {"company": "Acme"}, CV)
