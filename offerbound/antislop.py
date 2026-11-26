"""Deterministic blocking checks for generated CVs and letters.

Passing is not proof of factual grounding: numbers can be reused in false
claims, and these checks cannot establish technologies, companies,
experience, or achievements.
"""

import re
from dataclasses import dataclass
from decimal import Decimal

@dataclass(frozen=True)
class Violation:
    rule: str
    detail: str

BUZZWORDS = (
    "seamless", "cutting-edge", "cutting edge", "revolutionary", "robust",
    "game-changer", "game changer", "next-level", "next level", "unlock",
    "elevate", "empower", "leverage", "passionate about", "proven track record",
    "synergy", "world-class", "industry-leading", "state-of-the-art",
)
_PATTERNS = (
    ("OPENER", r"\bi am writing to express\b"),
    ("OPENER", r"\bi am (?:excited|thrilled|delighted) to apply\b"),
    ("OPENER", r"\bi am reaching out (?:to|regarding)\b"),
    ("HYPE", r"\bperfect fit\b|\bdream (?:job|role|company)\b"),
    ("HYPE", r"\bi would love the opportunity\b|\bideal candidate\b"),
    ("CLOSER", r"\blook forward to hearing from you\b|\bat your earliest convenience\b"),
    ("CLOSER", r"\bthank you for your (?:time and )?consideration\b"),
    ("CHAT", r"\bi hope this helps\b|\blet me know if\b|\bfeel free to (?:ask|reach out)\b"),
    ("META", r"\bas an ai\b|(?:^|[.!?]\s+)(?:certainly|sure)[!,.]"),
    ("META", r"(?:^|[.!?]\s+)here (?:is|are) (?:the|your|an?)\b"),
    ("RHYTHM", r"\b\w+,\s+\w+,\s+and\s+results-oriented\b"),
    ("RHYTHM", r"\bnot just\s+[^.!?]{1,60}\bbut\b"),
    ("RHYTHM", r"\bnot only\s+[^.!?]{1,60}\bbut also\b"),
)
_ACRONYMS = frozenset("API APIs REST HTTP HTTPS SQL AWS IAM GCP SDK TCP IP UDP DNS TLS SSL SSH CI CD CPU GPU RAM UI UX HTML CSS JSON XML YAML RPC CRUD ETL SRE IT DB QA ML AI LLM SaaS JWT TTL URL URLs ACID PHP IDR".split())
_CURRENCIES = frozenset("USD EUR GBP CHF SGD AUD CAD JPY INR IDR MYR AED SEK NOK DKK PLN CZK NZD HKD".split())
_HEADINGS = frozenset(("WORK EXPERIENCE", "PROFESSIONAL EXPERIENCE", "EXPERIENCE", "EDUCATION", "TECHNICAL SKILLS", "SKILLS", "SKILLS & TOOLS", "PROFESSIONAL SUMMARY", "SUMMARY", "PROJECTS", "SELECTED PROJECTS", "CERTIFICATIONS", "LANGUAGES", "CONTACT", "AWARDS", "PUBLICATIONS", "VOLUNTEER EXPERIENCE"))
_NUMBER_RE = re.compile(r"(?<!\d)(?:\d{1,3}(?:,\d{3})+(?!\d)|\d+)(?:\.\d+)*|(?<![\w.])\.\d+")
_SMALL = dict(zip(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety".split(),
    list(range(20)) + list(range(20, 100, 10)),
))
_SCALES = {"hundred": 100, "thousand": 1000, "million": 1000000, "billion": 1000000000}
_WORD_NUMBER_RE = re.compile(
    r"\b(?:" + "|".join((*_SMALL, *_SCALES)) + r")\b", re.I
)

def check_characters(text):
    found = []
    if "\u2014" in text:
        found.append(Violation("R-02", "em dash present; use a comma, period, colon, or parentheses"))
    # Only numeric and recognisable date endpoints exempt an en dash.
    month = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    without_ranges = re.sub(
        r"\b\d+(?:\.\d+)?\s*\u2013\s*(?:" + month + r"\s+\d{4}\b|\d+(?:\.\d+)?\b|Present\b|Current\b)",
        "", text, flags=re.I,
    )
    if "\u2013" in without_ranges:
        found.append(Violation("R-02", "en dash used as a connector; use a comma or period"))
    # A markdown horizontal rule (a line of three or more dashes) is
    # structural, not a double hyphen used as a slop dash mid sentence.
    without_hr = re.sub(r"(?m)^-{3,}\s*$", "", text)
    if "--" in without_hr:
        found.append(Violation("R-02", "double hyphen present; use a comma or period"))
    return found

def check_buzzwords(text):
    text = " ".join(text.lower().split())
    return [Violation("R-16", "buzzword: " + word) for word in BUZZWORDS
            if re.search(r"\b" + re.escape(word) + r"\b", text)]

def check_patterns(text, cv_source=""):
    prose = " ".join(text.split())
    found = [Violation("PATTERN-" + rule, "matched: " + match.group())
             for rule, pattern in _PATTERNS
             if (match := re.search(pattern, prose, re.I))]
    # Reuse exact structured labels, never arbitrary uppercase source tokens.
    labels = set()
    section = ""
    for line in cv_source.splitlines():
        label = line.strip().strip("#*_ ")
        if label.upper() in _HEADINGS:
            section = label.upper()
        elif (section in {"WORK EXPERIENCE", "PROFESSIONAL EXPERIENCE", "EXPERIENCE"}
              and (re.match(r"(?:Company|Employer):\s+\S", label)
                   or (line.startswith("### ") and re.match(r"[^,]+\b(?:Engineer|Developer|Manager|Lead)\b[^,]*,\s+\S", label)))):
            labels.add((section, label))
        elif section in {"PROJECTS", "SELECTED PROJECTS"} and line.startswith("### ") and re.match(r"[^,]+,\s+\S", label):
            labels.add((section, label))
        elif section == "EDUCATION" and re.match(r"(?:Politeknik|Polytechnic|University|College)\s+", label):
            labels.add((section, label))
    section = ""
    for line in text.splitlines():
        label = line.strip().strip("#*_ ")
        if label.upper() in _HEADINGS:
            section = label.upper()
            continue
        if (section, label) in labels:
            continue
        line = re.sub(r"\bhttps?://[^\s<>]+", "", line, flags=re.I)
        line = re.sub(r"(?<!\w)(?:ASP\.NET|\.NET|EF Core)\b", "", line)
        for match in re.finditer(r"\b[A-Z]{2,}(?:[ /]+[A-Z]{2,})*\b", line):
            if any(word not in _ACRONYMS | _CURRENCIES | {"PIC", "QRIS", "PPOB", "GHCR", "OTP", "LINQ"}
                   for word in re.split(r"[ /]+", match.group())):
                found.append(Violation("PATTERN-CAPS", "all caps emphasis: " + match.group()))
    # ponytail: repeated inline emphasis is heuristic; tune only with reviewed examples.
    for paragraph in re.split(r"\n\s*\n", text):
        if len(re.findall(r"\*\*[^*\n]+\*\*|__[^_\n]+__", paragraph)) >= 3:
            found.append(Violation("PATTERN-BOLD", "repeated bold terms in a paragraph"))
    if re.search(r"[\U0001F1E6-\U0001FAFF\u2600-\u27BF\uFE0F\u20E3]", text):
        found.append(Violation("PATTERN-EMOJI", "emoji present"))
    return found

def extract_numbers(text):
    numbers = set()
    for match in _NUMBER_RE.finditer(text):
        raw = match.group().replace(",", "")
        prefix = text[:match.start()]
        sign = ""
        if prefix.endswith(("+", "-")):
            before = prefix[:-1]
            # A sign after a numeric endpoint is a range/date separator.
            if (not before or (not re.search(r"[\w.+-]$", before)
                               and not re.search(r"\d\s*$", before))):
                sign = prefix[-1]
        if raw.count(".") > 1:
            numbers.add(sign + raw)
        else:
            normalized = format(Decimal(raw), "f")
            numbers.add(sign + (normalized.rstrip("0").rstrip(".") if "." in normalized else normalized))
    matches = list(_WORD_NUMBER_RE.finditer(text))
    index = 0
    while index < len(matches):
        start = index
        end = matches[index].end()
        words = [matches[index].group().lower()]
        index += 1
        while index < len(matches):
            gap = text[end:matches[index].start()]
            word = matches[index].group().lower()
            previous = words[-1]
            if not re.fullmatch(r"(?:[\s-]+|\s+and\s+)", gap):
                break
            if word not in _SCALES and previous not in _SCALES:
                if not (_SMALL.get(previous, 0) >= 20 and 0 < _SMALL.get(word, 0) < 10
                        and "and" not in gap.lower()):
                    break
            words.append(word)
            end = matches[index].end()
            index += 1
        # "one of" and "no one" are pronouns, not quantitative claims.
        if words == ["one"] and (re.search(r"\bno\s+$", text[:matches[start].start()], re.I)
                                  or re.match(r"\s+of\b", text[end:], re.I)):
            continue
        total = current = 0
        for word in words:
            if word in _SMALL:
                current += _SMALL[word]
            elif word == "hundred":
                current = (current or 1) * 100
            else:
                total += (current or 1) * _SCALES[word]
                current = 0
        numbers.add(str(total + current))
    return numbers

def check_numbers(text, cv_source):
    return [Violation("R-17", "number not present in the source CV: " + number)
            for number in sorted(extract_numbers(text) - extract_numbers(cv_source))]

def check(text, cv_source):
    if not isinstance(text, str) or not isinstance(cv_source, str):
        raise TypeError("generated text and source CV must be strings")
    found = []
    if not text.strip():
        found.append(Violation("INPUT", "generated text is empty"))
    if not cv_source.strip():
        found.append(Violation("INPUT", "source CV is empty"))
    return (found + check_characters(text) + check_buzzwords(text)
            + check_patterns(text, cv_source) + check_numbers(text, cv_source))

def format_violations(violations):
    return "\n".join("%d. [%s] %s" % (index, v.rule, v.detail)
                     for index, v in enumerate(violations, start=1))
