import pytest

from offerbound import normalize


def test_normalize_company_strips_legal_suffixes():
    assert normalize.normalize_company("Adyen N.V.") == "adyen"
    assert normalize.normalize_company("Adyen NV") == "adyen"
    assert normalize.normalize_company("Booking.com B.V.") == "bookingcom"
    assert normalize.normalize_company("Monzo Bank Limited") == "monzo bank"
    assert normalize.normalize_company("Zalando SE GmbH") == "zalando se"
    assert normalize.normalize_company("  ACME   Inc.  ") == "acme"


def test_normalize_company_keeps_meaningful_words():
    assert normalize.normalize_company("Co-operative Group") == "cooperative group"
    assert normalize.normalize_company("Spotify") == "spotify"
    assert normalize.normalize_company(None) == ""


def test_fingerprint_is_stable_across_sources():
    a = normalize.make_fingerprint("Adyen N.V.", "Backend Engineer")
    b = normalize.make_fingerprint("adyen nv", "backend engineer")
    assert a == b
    assert a != normalize.make_fingerprint("Adyen", "Frontend Engineer")
    assert len(a) == 64


def test_strip_html():
    assert normalize.strip_html("<p>Hello <b>world</b></p>") == "Hello world"
    assert normalize.strip_html("a\n\n\n  b") == "a b"
    assert normalize.strip_html(None) == ""


def test_strip_html_decodes_entities():
    assert normalize.strip_html("<p>Visa&nbsp;sponsorship &amp; relocation &#62; remote</p>") == "Visa sponsorship & relocation > remote"
    assert normalize.strip_html("&lt;b&gt;literal&lt;/b&gt;") == "<b>literal</b>"


def test_strip_html_handles_quoted_attributes():
    assert normalize.strip_html('<p title="a > b">Visa</p><p>sponsorship</p>') == "Visa sponsorship"
    assert normalize.strip_html("a<b>b</b>c<br/>d<!-- comment -->e") == "a b c d e"
    assert normalize.strip_html("a < 3 &amp; b > 2") == "a < 3 & b > 2"


def test_normalize_builds_job_and_fills_missing():
    job = normalize.normalize({
        "source": "arbeitnow",
        "company": "Adyen N.V.",
        "title": "Backend Engineer",
        "description": "<p>We offer visa sponsorship</p>",
    })
    assert job.company == "Adyen N.V."
    assert job.description == "We offer visa sponsorship"
    assert job.location is None
    assert job.source_url is None
    assert job.sponsor_signal is None
    assert job.score is None
    assert job.fingerprint == normalize.make_fingerprint("Adyen N.V.", "Backend Engineer")


def test_normalize_defaults_source_and_optional_fields():
    job = normalize.normalize({"company": "C", "title": "T"})
    assert job.source == "unknown"
    for name in ("url", "source_url", "location", "remote_type", "description", "posted_at", "score", "score_reason", "lane", "eligibility"):
        assert getattr(job, name) is None, name
    tagged = normalize.normalize({"company": "C", "title": "T", "lane": "remote", "eligibility": "confirmed", "source_url": "https://x/jobs"})
    assert (tagged.lane, tagged.eligibility, tagged.source_url) == ("remote", "confirmed", "https://x/jobs")
    assert (tagged.salary_min, tagged.salary_currency, tagged.salary_period) == (None, None, None)
    paid = normalize.normalize({"company": "C", "title": "T", "salary_min": "60000.0", "salary_max": 0, "salary_currency": "eur", "salary_period": "Annual"})
    assert (paid.salary_min, paid.salary_max, paid.salary_currency, paid.salary_period) == (60000, None, "EUR", "annual")
    assert normalize.normalize({"company": "C", "title": "T", "salary_min": "abc"}).salary_min is None


@pytest.mark.parametrize("bad", [
    {"source": "x", "title": "T"},
    {"source": "x", "company": "C"},
    {"company": " \t\n", "title": "T"},
    {"company": "C", "title": " \t\n"},
])
def test_normalize_rejects_incomplete(bad):
    with pytest.raises(ValueError):
        normalize.normalize(bad)


def test_dedupe_keeps_first():
    raw = {"source": "a", "company": "Adyen NV", "title": "Backend Engineer"}
    same = {"source": "b", "company": "Adyen N.V.", "title": "Backend Engineer"}
    other = {"source": "c", "company": "Adyen", "title": "Data Engineer"}
    jobs = [normalize.normalize(r) for r in (raw, same, other)]
    result = normalize.dedupe(jobs)
    assert len(result) == 2
    assert result[0].source == "a"

def test_epoch_iso():
    assert normalize.epoch_iso(0) == "1970-01-01T00:00:00+00:00"
    assert normalize.epoch_iso("x") is None and normalize.epoch_iso(None) is None


def test_html_to_markdown_preserves_structure():
    html = "<h2>About Us</h2><p>We build robots.</p><h3>Requirements</h3><ul><li>Go</li><li>Kafka</li></ul><script>alert(1)</script>"
    md = normalize.html_to_markdown(html)
    assert "## About Us" in md and "We build robots." in md
    assert "## Requirements" in md and "- Go" in md and "- Kafka" in md
    assert "alert(1)" not in md
    job = normalize.normalize({"source": "x", "company": "Acme", "title": "Dev", "description": html})
    assert "\n" in job.description and "- Go" in job.description
