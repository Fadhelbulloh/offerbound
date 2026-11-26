from offerbound.web.onboarding import _clean_cv_text

RAW = """JANE DOE
Springfield, Example   |   jane@example.com

EXPERIENCE
Acme Corp — Backend Engineer
• Built  the   billing service in Go
● Cut latency by 40% across
the public API
▪ Mentored two
juniors
–  Led migration to Postgres.
*   Odd star bullet
-Dash bullet without space



EDUCATION
Example University, BSc Computer Science.
Page 1

Confidential CV
\fSecond page starts here.
Page 2

Confidential CV
"""


def test_clean_cv_text_heading_name_bullets_wraps():
    out = _clean_cv_text(RAW)
    assert out.startswith("# Jane Doe\n")
    assert "## Experience" in out and "## Education" in out
    assert "- Built the billing service in Go" in out
    assert "- Cut latency by 40% across the public API" in out
    assert "- Mentored two juniors" in out
    assert "- Led migration to Postgres." in out
    assert "- Odd star bullet" in out and "- Dash bullet without space" in out
    assert "\n\n\n" not in out
    assert "Page 1" not in out and "Page 2" not in out


def test_clean_cv_text_drops_repeated_header_footer():
    out = _clean_cv_text(RAW)
    assert "Confidential CV" not in out


def test_clean_cv_text_keeps_sentence_lines_and_short_proper_lines():
    out = _clean_cv_text("Ada Example\nSenior Engineer\nWorked at Acme.\nShipped things.\n")
    assert out == "# Ada Example\nSenior Engineer\nWorked at Acme.\nShipped things."
    assert _clean_cv_text("") == ""
