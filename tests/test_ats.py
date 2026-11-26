import pytest

from offerbound import ats, http
from offerbound.normalize import Job

def test_kinds():
    assert ats.KINDS == ("greenhouse", "lever", "ashby", "smartrecruiters", "workable")

def test_detect_greenhouse():
    assert ats.detect("https://boards.greenhouse.io/airbnb") == ("greenhouse", "airbnb")
    assert ats.detect("https://boards.greenhouse.io/airbnb/jobs/12345") == ("greenhouse", "airbnb")
    assert ats.detect("https://job-boards.greenhouse.io/stripe") == ("greenhouse", "stripe")

def test_detect_lever():
    assert ats.detect("https://jobs.lever.co/netflix") == ("lever", "netflix")
    assert ats.detect("https://jobs.lever.co/netflix/abc-123-def") == ("lever", "netflix")

def test_detect_ashby():
    assert ats.detect("https://jobs.ashbyhq.com/ramp") == ("ashby", "ramp")
    assert ats.detect("https://jobs.ashbyhq.com/ramp/some-uuid") == ("ashby", "ramp")

def test_detect_workable_and_smartrecruiters():
    assert ats.detect("https://apply.workable.com/acme/") == ("workable", "acme")
    assert ats.detect("https://jobs.smartrecruiters.com/AcmeCorp") == ("smartrecruiters", "AcmeCorp")

def test_detect_ignores_unknown_and_aggregators():
    for url in (
        "https://example.com/careers",
        "https://www.linkedin.com/jobs/view/12345",
        "https://indeed.com/viewjob?jk=abc",
        "https://adyen.com/careers",
        "https://boards.greenhouse.io/embed",
        "https://boards.greenhouse.io/",
        "https://blog.example.com/post?ref=boards.greenhouse.io/acme",
        "https://myjobs.lever.co/x",
        "",
        None,
    ):
        assert ats.detect(url) is None, repr(url)

def test_board_url_shapes():
    assert ats.board_url("greenhouse", "airbnb") == (
        "https://boards-api.greenhouse.io/v1/boards/airbnb/jobs?content=true"
    )
    assert ats.board_url("lever", "netflix") == "https://api.lever.co/v0/postings/netflix?mode=json"
    assert ats.board_url("ashby", "ramp") == (
        "https://api.ashbyhq.com/posting-api/job-board/ramp?includeCompensation=false"
    )
    assert "acme" in ats.board_url("workable", "acme")
    assert "AcmeCorp" in ats.board_url("smartrecruiters", "AcmeCorp")

def test_board_url_rejects_unknown_kind():
    with pytest.raises(ValueError):
        ats.board_url("mystery", "x")

GREENHOUSE = {"jobs": [
    {"absolute_url": "https://boards.greenhouse.io/acme/jobs/1", "title": "Backend Engineer",
     "location": {"name": "Amsterdam"}, "content": "<p>Go &amp; Python</p>", "updated_at": "2026-01-01"},
    {"absolute_url": "https://boards.greenhouse.io/acme/jobs/2", "title": ""},
]}
LEVER = [{"hostedUrl": "https://jobs.lever.co/acme/abc", "text": "Data Engineer",
          "categories": {"location": "Remote", "commitment": "Full-time"},
          "descriptionPlain": "Spark", "createdAt": 1700000000000}]
ASHBY = {"name": "Acme Inc", "jobs": [{"jobUrl": "https://jobs.ashbyhq.com/acme/u1", "title": "SRE",
                                        "location": "Berlin", "isRemote": True, "descriptionHtml": "<b>k8s</b>"}]}
WORKABLE = {"name": "Acme", "jobs": [{"url": "https://apply.workable.com/acme/j/X1", "title": "QA",
                                       "location": {"city": "Lisbon"}, "telecommuting": True, "description": "test"}]}
SMART = {"content": [{"ref": {"jobAd": "https://jobs.smartrecruiters.com/Acme/1"}, "name": "PM",
                      "company": {"name": "Acme Corp"}, "location": {"city": "Paris", "remote": True},
                      "releasedDate": "2026-02-01"}]}

@pytest.fixture
def boards(monkeypatch):
    calls = []
    def fake(url, params=None):
        calls.append(url)
        for key, payload in (("greenhouse", GREENHOUSE), ("lever", LEVER), ("ashby", ASHBY),
                             ("workable", WORKABLE), ("smartrecruiters", SMART)):
            if key in url:
                return payload
        raise AssertionError(url)
    monkeypatch.setattr(http, "get_json", fake)
    return calls

def test_fetch_board_greenhouse(boards):
    jobs = ats.fetch_board("greenhouse", "acme", company_hint="Acme BV")
    assert len(jobs) == 1
    j = jobs[0]
    assert isinstance(j, Job)
    assert (j.source, j.company, j.title, j.location) == ("watch:greenhouse", "Acme BV", "Backend Engineer", "Amsterdam")
    assert j.description == "Go & Python"
    assert j.url == "https://boards.greenhouse.io/acme/jobs/1"

def test_fetch_board_lever(boards):
    j = ats.fetch_board("lever", "acme")[0]
    assert (j.company, j.title, j.remote_type) == ("acme", "Data Engineer", "Full-time")
    assert j.posted_at.startswith("2023-11-14")

def test_fetch_board_ashby_workable_smart(boards):
    a = ats.fetch_board("ashby", "acme")[0]
    assert (a.company, a.remote_type, a.description) == ("Acme Inc", "remote", "k8s")
    w = ats.fetch_board("workable", "acme")[0]
    assert (w.company, w.location, w.remote_type) == ("Acme", "Lisbon", "remote")
    s = ats.fetch_board("smartrecruiters", "acme")[0]
    assert (s.company, s.title, s.location, s.remote_type, s.url) == (
        "Acme Corp", "PM", "Paris", "remote", "https://jobs.smartrecruiters.com/Acme/1")

def test_detect_smartrecruiters_careers_host():
    assert ats.detect("https://careers.smartrecruiters.com/AcmeCorp/x") == ("smartrecruiters", "AcmeCorp")

@pytest.mark.parametrize("kind,payload", [
    ("greenhouse", None), ("greenhouse", []), ("lever", {"jobs": []}), ("lever", None),
    ("ashby", "x"), ("workable", []), ("smartrecruiters", None),
])
def test_fetch_board_bad_payload(monkeypatch, kind, payload):
    monkeypatch.setattr(http, "get_json", lambda url, params=None: payload)
    assert ats.fetch_board(kind, "acme") == []

def test_fetch_one_bad_payload(monkeypatch):
    monkeypatch.setattr(http, "get_json", lambda url, params=None: None)
    assert ats.fetch_one("https://boards.greenhouse.io/acme/jobs/1") is None

def test_fetch_board_unknown_kind(boards):
    with pytest.raises(ValueError):
        ats.fetch_board("mystery", "x")

def test_fetch_one(boards):
    j = ats.fetch_one("https://boards.greenhouse.io/acme/jobs/1")
    assert j.title == "Backend Engineer"
    assert ats.fetch_one("https://boards.greenhouse.io/acme/jobs/999") is None
    assert ats.fetch_one("https://example.com/x") is None
    assert boards.count(ats.board_url("greenhouse", "acme")) == 2
