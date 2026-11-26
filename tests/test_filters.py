import pytest

from offerbound import filters, normalize
from offerbound.filters import Verdict, screen, sponsor_signal

P = {"needs_sponsorship": True, "work_authorization": ["indonesia"], "location_country": "indonesia"}
PREFS = {"lanes": ["relocation", "remote"], "countries": [], "roles": [], "keywords": []}


def job(description="", title="Backend Engineer", company="Adyen N.V.", location=None, remote_type=None):
    return normalize.normalize({
        "source": "test", "company": company, "title": title,
        "description": description, "location": location, "remote_type": remote_type,
    })


def test_no_sponsor_ok_when_not_needed():
    j = job(description="We do not sponsor visas")
    assert screen(j, {**P, "needs_sponsorship": False}, PREFS).passed


def test_uk_only_ok_for_uk_authorised():
    assert screen(job(location="UK only"), {**P, "work_authorization": ["united kingdom"]}, PREFS).passed


def test_authorised_aliases_and_eu():
    us = {**P, "work_authorization": ["USA"]}
    assert screen(job(description="Must be authorized to work in the United States"), us, PREFS).passed
    assert screen(job(description="Must be authorized to work in the US"), us, PREFS).passed
    assert screen(job(description="Must be authorized to work in Canada. Come join us today"), us, PREFS).passed is False
    assert screen(job(location="United States only"), us, PREFS).passed
    assert screen(job(location="EU only"), {**P, "work_authorization": ["european union"]}, PREFS).passed
    assert not screen(job(description="Must be authorized to work in the United States"), {**P, "work_authorization": ["uk"]}, PREFS).passed
    de = {**P, "work_authorization": ["germany"]}
    assert screen(job(description="This role is restricted to EU residents only"), de, PREFS).passed
    assert screen(job(location="EU only"), de, PREFS).passed
    assert not screen(job(location="EU only"), {**P, "work_authorization": ["switzerland"]}, PREFS).passed


def test_remote_ignores_sponsorship_refusal():
    text = "We are unable to sponsor visas. Fully remote team."
    assert screen(job(description=text, remote_type="remote"), P, PREFS).passed is True
    assert screen(job(description=text, remote_type="onsite"), P, PREFS).passed is False
    assert screen(job(description=text), P, PREFS).passed is False
    locked = "Fully remote. Must be authorized to work in the United States"
    assert screen(job(description=locked, remote_type="remote"), P, PREFS).passed is False


@pytest.mark.parametrize("text", [
    "Must be authorized to work in the United States",
    "Must be legally authorised to work in the UK",
    "US only, no sponsorship available",
    "Applicants must have the right to work in the UK",
    "This role is restricted to EU residents only",
    "We are unable to sponsor visas at this time",
    "No visa sponsorship provided",
])
def test_screen_rejects(text):
    verdict = screen(job(description=text), P, PREFS)
    assert verdict.passed is False
    assert verdict.reason


@pytest.mark.parametrize("text", [
    "We offer visa sponsorship and relocation support",
    "Fully remote, hire anywhere in the world",
    "Join our Amsterdam office, relocation package included",
    "", None,
])
def test_screen_passes(text):
    assert screen(job(description=text), P, PREFS) == Verdict(True)


def test_seniority():
    for title in (
        "Engineering Intern", "Junior Developer Internship",
        "Working Student", "Apprentice", "VP of Engineering", "Vice President",
        "Head of Engineering", "Engineering Director", "Chief Technology Officer",
        "CTO", "CEO",
    ):
        verdict = screen(job(title=title), P, PREFS)
        assert verdict.passed is False and verdict.reason, title
    for title in (
        "Senior Backend Engineer", "Backend Engineer", "Staff Software Engineer",
        "Lead Go Developer", "Internal Tools Engineer", "Junior Go Developer", "Graduate Software Engineer",
    ):
        assert screen(job(title=title), P, PREFS).passed is True, title


def test_location():
    for location in (
        "United States only", "USA only", "US only", "U.S. only", "Canada only",
        "United Kingdom only", "UK only", "Europe only", "EU only",
    ):
        verdict = screen(job(location=location), P, PREFS)
        assert verdict.passed is False and verdict.reason, location
    for location in ("Worldwide", "Amsterdam", "United States", "USA", "U.S.", "Canada", None):
        assert screen(job(location=location), P, PREFS).passed is True, location


def test_signal():
    registers = {"uk": {"monzo bank"}, "nl": {"adyen"}}
    for company, text, expected in (
        ("Adyen N.V.", "We provide visa sponsorship", "register:nl"),
        ("Monzo Bank Ltd", "Great team", "register:uk"),
        ("Unknown Corp", "We sponsor work visas", "text"),
        ("Unknown Corp", "Sponsorship is available", "text"),
        ("Unknown Corp", "Highly skilled migrant", "text"),
        ("Unknown Corp", "Blue card", "text"),
        ("Unknown Corp", "Skilled worker visa", "text"),
        ("Unknown Corp", "Work permit support", "text"),
        ("Unknown Corp", "Relocation package offered", None),
        ("Unknown Corp", "Visa support", None),
        ("Unknown Corp", "Remote friendly team", None),
        ("Unknown Corp", None, None),
        ("ADYEN NV", "VISA SPONSORSHIP", "register:nl"),
    ):
        assert sponsor_signal(job(company=company, description=text), registers) == expected, (company, text)
    assert sponsor_signal(job(), {}) is None
    assert sponsor_signal(job(description="Visa sponsorship"), {}) == "text"


def test_refusal_overrides():
    for text in (
        "We cannot sponsor visas", "We can not sponsor visas",
        "We do not sponsor", "This employer does not sponsor visas",
        "We are not able to sponsor", "We are unable to sponsor",
        "We do not offer sponsorship", "We do not provide sponsorship",
        "No visa sponsorship", "No sponsorship is available",
        "Must work without sponsorship", "Must work without visa sponsorship",
    ):
        j = job(description=text + ". Relocation package and visa sponsorship mentioned elsewhere.")
        assert sponsor_signal(j, {"nl": {"adyen"}}) is None, text
        verdict = screen(j, P, PREFS)
        assert verdict.passed is False and verdict.reason, text


def test_review_refusals():
    for text in (
        "We do not provide visa sponsorship",
        "We do not offer visa sponsorship",
        "Visa sponsorship is not available",
        "Visa sponsorship is not provided",
        "Visa sponsorship is not offered",
        "Visa sponsorship is not currently available",
        "We cannot provide visa sponsorship", "We cannot offer visa sponsorship",
        "We are unable to provide visa sponsorship",
    ):
        for registers in ({}, {"nl": {"adyen"}}):
            j = job(description=text)
            assert sponsor_signal(j, registers) is None, text
            assert screen(j, P, PREFS).passed is False, text
    for text in (
        "Visa sponsorship is available", "We provide visa sponsorship",
        "Visa sponsorship is provided", "We offer visa sponsorship",
        "Visa sponsorship is offered. Relocation is not available",
        "We can provide visa sponsorship", "We can offer visa sponsorship",
        "Visa sponsorship is currently available",
        "We cannot provide relocation. Visa sponsorship is available",
    ):
        j = job(description=text)
        assert screen(j, P, PREFS).passed is True, text
        assert sponsor_signal(j, {}) == "text", text
        assert sponsor_signal(j, {"nl": {"adyen"}}) == "register:nl", text


def test_review_locations():
    for location in (
        "Worldwide (excluding United States)", "Worldwide except USA",
        "Global, excluding United States and Canada",
        "Indonesia, United States", "United States / Indonesia",
        "United States, Germany", "USA or Indonesia",
        "Indonesia (excluding United States)", "Worldwide, United States",
        "United States, Netherlands", "United States, Worldwide",
        "Remote - United States", "New York, United States", "United States, California",
        "United States (excluding California)",
    ):
        assert screen(job(location=location), P, PREFS).passed is True, location
    for location in (
        "United States only", "US only", "UK only", "EU only", "Europe only",
        "United Kingdom only", "USA / US only", "US only, UK only",
        "Worldwide (excluding Indonesia)",
    ):
        assert screen(job(location=location), P, PREFS).passed is False, location
    assert screen(job(location="Worldwide", description="US only"), P, PREFS).passed is False


def test_country_alternatives():
    for location in (
        "United States, France", "United States / Australia",
        "United States, Brazil", "United States or Japan",
        "United States, Trinidad and Tobago", "United States, South Africa",
        "United States, New Zealand", "United States, Cote d'Ivoire",
        "United States and Indonesia", "United States and Germany", "Trinidad and Tobago",
    ):
        assert screen(job(location=location, description="Visa sponsorship is available"), P, PREFS).passed, location
    for location in ("Franceville / US only", "California and US only"):
        assert not screen(job(location=location), P, PREFS).passed, location


def test_profile_without_home_country():
    bare = {"needs_sponsorship": True, "work_authorization": [], "location_country": ""}
    assert screen(job(location="Worldwide (excluding Indonesia)"), bare, PREFS).passed
    assert not screen(job(location="US only"), bare, PREFS).passed

def test_country_names_canonical():
    names = filters.COUNTRY_NAMES
    assert names == sorted(names) and len(names) == len(set(names))
    for n in ("Germany", "South Korea", "United States", "EU", "Vietnam", "Czechia", "Hong Kong", "Cote D'Ivoire"):
        assert n in names, n
    for n in ("Korea, Republic Of", "Viet Nam", "Czech Republic", "United States Of America", "Brunei Darussalam", "Russian Federation"):
        assert n not in names, n
    assert all(n == "EU" or n.lower() in filters._COUNTRIES for n in names)
