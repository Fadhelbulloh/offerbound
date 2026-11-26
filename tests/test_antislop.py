from offerbound import antislop

CV = """Backend Engineer with 6 years of experience.
Worked at Sirclo from 2019 to 2022 on Go and Node.js services.
Reduced checkout latency by 40 percent. Managed a team of 4 engineers.
Technologies: Go, Python, PostgreSQL, Kubernetes, gRPC.
"""

def rules(violations):
    return {v.rule for v in violations}

def test_characters():
    for text in ("work\u2014shipped", "work \u2013 shipped", "work\u2013shipped",
                 "work--shipped", "--work", "work--", "--", "work -- shipped"):
        assert "R-02" in rules(antislop.check_characters(text)), text
    for text in ("I led the team, shipped the service. Range 10-20.",
                 "2019\u20132022", "2019 \u2013 2022", "2019\u2013Present",
                 "Jan 2019 \u2013 Mar 2022", "Node.js, C++, C#, CI/CD, gRPC",
                 "Summary\n\n---\n\nExperience", "---", "----"):
        assert not antislop.check_characters(text), text

def test_buzzwords():
    for word in ("seamless", "cutting-edge", "revolutionary", "robust",
                 "game-changer", "next-level", "unlock", "elevate", "empower",
                 "leverage", "passionate about", "proven track record",
                 "cutting edge", "game changer", "next level"):
        for variant in (word, word.upper(), word.replace(" ", "\n")):
            assert "R-16" in rules(antislop.check_buzzwords(variant)), variant
    assert not antislop.check_buzzwords("Empowerment is not a technology name.")

def test_patterns():
    for text in (
        "I am writing to express my interest in the Backend Engineer role.",
        "I am excited to apply for this position.", "This role is a perfect fit for me.",
        "This is my dream job.", "I would love the opportunity to contribute.",
        "I look forward to hearing from you at your earliest convenience.",
        "I hope this helps.", "Let me know if you need anything else.",
        "As an AI language model, I can assist.", "Here is the cover letter you requested.",
        "Certainly! Below is the draft.", "I am passionate, driven, and results-oriented.",
        "This is not just a job, but a calling.", "Not just backend work, but a calling.",
        "We need to MOVE FAST on this opportunity.", "MOVE FAST on this opportunity.",
        "I am writing\nto express my interest.", "I built services. Certainly! Here is a draft.",
        "I used **Go**, **Python**, and **PostgreSQL** in production.",
        "I used __Go__, __Python__, and __PostgreSQL__ in production.",
        "Shipped it \U0001f680", "Shipped it \u2705",
    ):
        assert antislop.check_patterns(text), text

def test_legitimate_prose_and_identifiers():
    for text in (
        "I spent three years building payment services in Go at Sirclo. "
        "Your posting mentions gRPC and Kubernetes. I cut latency by 40 percent.",
        "I built REST API services over HTTP using SQL and AWS IAM.",
        "Node.js, C++, C#, PostgreSQL, gRPC, CI/CD, OAuth2 and S3.",
        "## WORK EXPERIENCE\n\n**Backend Engineer**\n\nI built services.",
        "**Go**\n\n**Python**\n\n**PostgreSQL**",
        "The service is not just-in-time compiled.",
        "I fixed one of the services. No one was blocked.",
    ):
        assert not antislop.check_patterns(text), text
        assert not antislop.check_buzzwords(text), text
        assert not antislop.check_characters(text), text

def test_extract_numbers():
    assert antislop.extract_numbers("4 people, 40%, since 2019.") == {"4", "40", "2019"}
    assert antislop.extract_numbers("1,000 users; 40.00%; 0.5 seconds; .5 seconds") == {"1000", "40", "0.5"}
    assert antislop.extract_numbers("4, 6, and 10.") == {"4", "6", "10"}
    assert antislop.extract_numbers("six years; twenty-five engineers; eighty percent") == {"6", "25", "80"}
    assert antislop.extract_numbers("one hundred and twenty clients; two thousand users") == {"120", "2000"}
    assert antislop.extract_numbers("Go 1.21; Python 3.12.3; 2019\u20132022") == {"1.21", "3.12.3", "2019", "2022"}
    assert antislop.extract_numbers("No one was blocked. I fixed one of the services.") == set()

def test_number_gate():
    for text in ("25 engineers and 80 percent", "twenty-five engineers and eighty percent",
                 "500 clients", "5.5 years", "1,000 users", "Python 3.12.3"):
        assert "R-17" in rules(antislop.check_numbers(text, CV)), text
    details = " ".join(v.detail for v in antislop.check_numbers("25 engineers and 80 percent", CV))
    assert "25" in details and "80" in details
    assert not antislop.check_numbers("4 engineers, 40%, six years since 2019", CV)
    assert not antislop.check_numbers("1,000 users and 40.00%", "1000 users and 40 percent")
    assert antislop.check_numbers("120 clients", "1 client and 20 users")
    assert antislop.check_numbers("Python 3.12.4", "Python 3.12.3")
    assert not antislop.check_numbers(CV, CV)

def test_number_lists_and_caps():
    assert antislop.extract_numbers("one and two engineers") == {"1", "2"}
    assert antislop.extract_numbers("one two three") == {"1", "2", "3"}
    assert antislop.extract_numbers("twenty five engineers") == {"25"}
    assert antislop.extract_numbers("one hundred and twenty-five engineers") == {"125"}
    assert antislop.check_patterns("I delivered EXCEPTIONAL service.")
    assert not antislop.check_patterns("I built APIs with SQL and AWS.")

def test_technical_caps_regression():
    for text in ("JWT authentication over TCP/IP with Redis TTL.",
                 "HTTPS URLs: HTTPS://EXAMPLE.COM/API/JWT", "PHP services with ACID transactions.",
                 "Costs are denominated in IDR."):
        assert not antislop.check_patterns(text), text
    for text in ("I built EXCEPTIONAL services with JWT.", "MOVE FAST with Redis TTL.",
                 "HTTPS://EXAMPLE.COM/API is EXCEPTIONAL."):
        assert "PATTERN-CAPS" in rules(antislop.check_patterns(text)), text
    assert "PATTERN-CAPS" in rules(antislop.check("I am EXCEPTIONAL.", "EXCEPTIONAL"))

def test_signed_numbers_regression():
    assert antislop.extract_numbers("-0.5%, +0.5%, 0.5%") == {"-0.5", "+0.5", "0.5"}
    for output in ("+0.5%", "0.5%"):
        assert antislop.check_numbers(output, "-0.5%"), output
    assert antislop.check_numbers("-0.5%", "+0.5%")
    assert not antislop.check_numbers("-0.50%", "-0.5 percent")
    assert antislop.extract_numbers("(-.5), +.50, -1,000, +4") == {"-0.5", "+0.5", "-1000", "+4"}
    assert antislop.extract_numbers("2019-2022; 2019 - 2022; 10-20; 10 - 20") == {"2019", "2022", "10", "20"}
    assert antislop.extract_numbers("2022-01-03; Go 1.21; Python 3.12.3") == {"2022", "1", "3", "1.21", "3.12.3"}
    assert antislop.extract_numbers("-0.5 to +0.5; -0.5-0.5") == {"-0.5", "+0.5", "0.5"}
    assert antislop.extract_numbers("C++17; OAuth2; S3") == {"17", "2", "3"}
    assert not antislop.check_numbers("2019-2022; Go 1.21", "2019 to 2022; Go 1.21")

def test_meta_regression():
    for text in ("Here is a draft.", "Certainly. I built backend services.",
                 "Here is an updated cover letter.", "I built services. Here is a draft."):
        assert "PATTERN-META" in rules(antislop.check_patterns(text)), text
    for text in ("The draft here is a design proposal.", "I certainly built backend services.",
                 "Here is where I implemented the payment service.",
                 "The lesson here is that retries need limits."):
        assert not antislop.check_patterns(text), text

def test_structural_headings():
    for heading in ("WORK EXPERIENCE", "EDUCATION", "TECHNICAL SKILLS", "PROFESSIONAL SUMMARY", "PROJECTS"):
        for text in (heading, heading + "\n========", heading + "\n--------", "## " + heading):
            assert not antislop.check_patterns(text), text
    for text in ("MOVE FAST", "MOVE FAST\n========", "## MOVE FAST", "**MOVE FAST**",
                 "I have WORK EXPERIENCE in this field.", "Here is a draft.\nEDUCATION"):
        assert antislop.check_patterns(text), text

def test_source_identifier_contexts():
    text = "Backend: .NET, ASP.NET, EF Core, LINQ, OTP.\nPIC for QRIS and PPOB integrations using GHCR and USD."
    assert not antislop.check_patterns(text)
    for text in ("I am NET positive.", "EF delivered EXCEPTIONAL work."):
        assert antislop.check_patterns(text), text
    source = "WORK EXPERIENCE\nCompany: ACME LABS\nBackend Engineer\nEDUCATION\nPoliteknik STMI Jakarta, Indonesia"
    for text in ("WORK EXPERIENCE\nCompany: ACME LABS\nBackend Engineer",
                 "EDUCATION\nPoliteknik STMI Jakarta, Indonesia"):
        assert not antislop.check(text, source), text
    for text in ("Company: OTHER LABS", "I am ACME LABS and EXCEPTIONAL.",
                 "Company: ACME LABS MOVE FAST", "Here is a draft.\nCompany: ACME LABS"):
        assert antislop.check(text, source), text
    assert antislop.check("Company: MOVE FAST", "I always MOVE FAST.")
    source = "## EXPERIENCE\n### Backend Engineer, ACME (ACMECO)\n## SELECTED PROJECTS\n### WIDGET, Payment Service\n## SKILLS & TOOLS"
    assert not antislop.check(source, source)
    assert antislop.check("## EXPERIENCE\n### Backend Engineer, OTHERCO", source)
    assert antislop.check("## EXPERIENCE\n### MOVE FAST", "## EXPERIENCE\n### MOVE FAST")
    source = "## EXPERIENCE\n### Senior Backend Engineer (Team Lead), PT Example"
    assert not antislop.check(source, source)
    source = "## EXPERIENCE\n### Senior Backend Engineer for Payments, PT Example"
    assert not antislop.check(source, source)

def test_combined_gate():
    text = "I am writing to express my interest\u2014I am passionate about seamless platforms for 500 clients."
    found = rules(antislop.check(text, CV))
    assert {"R-02", "R-16", "R-17", "PATTERN-OPENER"} <= found
    good = "I spent six years on backend services in Go at Sirclo from 2019. I cut latency by 40 percent and led 4 engineers."
    assert antislop.check(good, CV) == []
    for text in ("", " \n"):
        assert antislop.check(text, CV), "empty output must block"
        assert antislop.check(good, text), "empty source must block"
    for text, source in ((None, CV), (good, None), ([], CV), (good, 4)):
        try:
            antislop.check(text, source)
        except (TypeError, ValueError):
            pass
        else:
            assert False, "invalid gate input accepted"

def test_format_and_contract():
    violation = antislop.Violation("R-17", "number not present in the source CV: 25")
    assert violation.rule == "R-17" and "25" in violation.detail
    assert antislop.format_violations([violation]) == "1. [R-17] number not present in the source CV: 25"
    text = antislop.format_violations(antislop.check("A seamless\u2014solution", CV))
    assert "1." in text and "2." in text and "seamless" in text
    assert antislop.format_violations([]) == ""
