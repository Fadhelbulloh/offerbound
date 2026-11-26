from offerbound import email_draft
from offerbound.config import DEFAULTS

PROFILE = {**DEFAULTS["profile"], "name": "Jane Doe", "email": "jane@example.com", "phone": "+1-555-123-4567",
           "links": ["https://github.com/jane"], "salary_floor": 999999}


def test_extracts_unique_addresses():
    text = "Questions go to Jobs@Example.com before Friday. Ignore repeated jobs@example.com. Access: access@example.org."
    assert email_draft.extract_recipients(text) == ["Jobs@Example.com", "access@example.org"]


def test_extract_handles_empty_text():
    assert email_draft.extract_recipients("") == []
    assert email_draft.extract_recipients(None) == []


def test_extract_does_not_return_fragments_of_invalid_addresses():
    text = "Bad: bad@example.com@other.org and bad@example.com..org; valid: ok@example.org"
    assert email_draft.extract_recipients(text) == ["ok@example.org"]


def test_rejects_addresses_beyond_rfc_length_limits():
    long_local = "a" * 65 + "@example.com"
    long_total = "a@" + ".".join(["b" * 60] * 5) + ".com"
    assert email_draft.extract_recipients("Write to " + long_local + " or " + long_total + " today") == []
    assert email_draft.extract_recipients("a" * 64 + "@example.com") == ["a" * 64 + "@example.com"]


def test_build_wraps_body_with_identity():
    job = {"title": "Backend Engineer", "company": "Acme", "description": "Apply at jobs@acme.io or JANE@example.com"}
    out = email_draft.build(job, "I build Go services.\n\nCV attached.", {"profile": PROFILE})
    assert out["to"] == ["jobs@acme.io"]
    assert out["subject"] == "Application for Backend Engineer: Jane Doe"
    assert out["body"].startswith("Dear Acme Hiring Team,\n\nI build Go services.\n\nCV attached.\n\nBest regards,\nJane Doe\n")
    assert "jane@example.com" in out["body"] and "+1-555-123-4567" in out["body"] and "https://github.com/jane" in out["body"]
    assert "999999" not in out["body"]


def test_build_without_contact_or_recipients():
    out = email_draft.build({"title": "X", "company": None, "description": None}, "Body.", {"profile": DEFAULTS["profile"]})
    assert out["to"] == []
    assert out["body"] == "Dear Hiring Team,\n\nBody.\n\nBest regards,\n"
