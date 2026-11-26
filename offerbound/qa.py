import json
import re
from datetime import datetime, timezone
from html import escape

import markdown

from . import db, email_draft, llm, paths
from .rank import cv_text

_MAX_DESCRIPTION = 8000
_MAX_QUESTIONS = 20
_SALARY_RE = re.compile(
    r"\b(salary|compensation|remuneration|pay expectation|expected pay|(?:hourly|daily|day) rate|rate expectation)\b",
    re.IGNORECASE,
)
_SYSTEM = "You answer job application form questions for a candidate. Reply with a single JSON object and nothing else."
_ESTIMATE_SYSTEM = "You estimate a realistic base salary band for one job and one candidate. Reply with a single JSON object and nothing else."
_PERIOD = {"year": "year", "annual": "year", "yearly": "year", "month": "month", "monthly": "month", "hour": "hour", "hourly": "hour"}


def split_questions(text):
    questions = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        line = re.sub(r"^(?:\d+[.)]|[-*•])\s+", "", line)
        if questions and (line[:1].islower() or re.match(r"^[(\[]?[a-dA-D][.)\]]\s", line)):
            questions[-1] += " " + line
        else:
            questions.append(line)
    return questions[:_MAX_QUESTIONS]


def asks_salary(questions):
    return any(_SALARY_RE.search(q) for q in questions)


def profile_facts(profile):
    keep = ("name", "email", "phone", "links", "location_country", "work_authorization", "needs_sponsorship", "notice_period")
    lines = []
    for k in keep:
        v = profile.get(k)
        if isinstance(v, bool):
            v = "yes" if v else "no"
        elif isinstance(v, list):
            v = ", ".join(v)
        if v:
            lines.append("- " + k.replace("_", " ") + ": " + str(v))
    return "\n".join(lines) or "(no profile on file)"


def salary_answer(estimate, floor, floor_currency=None):
    mid = (estimate["low"] + estimate["high"]) / 2
    if floor_currency and floor_currency.upper() != str(estimate["currency"]).upper():
        floor = None
    return "%s %s per %s" % (estimate["currency"], format(int(max(mid, floor or 0)), ","), _PERIOD.get(estimate["period"], estimate["period"]))


def _job_fields(job):
    return {
        "{company}": job["company"] or "unknown",
        "{title}": job["title"] or "unknown",
        "{location}": job["location"] or "unspecified",
        "{description}": (job["description"] or "")[:_MAX_DESCRIPTION],
    }


def _fill(name, job, cv, facts, **extra):
    text = llm.prompt(name).replace("{cv}", cv).replace("{profile}", facts)
    for k, v in {**_job_fields(job), **extra}.items():
        text = text.replace(k, v)
    return text


def estimate(job, cv, facts):
    try:
        p = llm.complete_json("qa", _fill("salary", job, cv, facts), system=_ESTIMATE_SYSTEM, max_tokens=600)
        low, high = int(float(p["low"])), int(float(p["high"]))
        currency = str(p.get("currency") or "").upper()[:3]
    except Exception:
        return None
    if not (currency and 0 < low <= high):
        return None
    return {"currency": currency, "low": low, "high": high, "period": str(p.get("period") or "year").lower()}


def parse_answers(payload, count):
    by_n = {}
    for item in payload.get("answers") or ():
        try:
            n = int(item.get("n"))
        except (TypeError, ValueError, AttributeError):
            continue
        if 1 <= n <= count and n not in by_n:
            by_n[n] = str(item.get("answer") or "").strip()
    missing = [n for n in range(1, count + 1) if n not in by_n]
    if missing:
        raise ValueError("model skipped questions " + ", ".join(map(str, missing)))
    return [by_n[n] for n in range(1, count + 1)]


_QA_CSS = """
:root {
  --bg: #f4f5f7; --panel: #ffffff; --subtle: #eceef2;
  --ink: #121316; --ink-2: #484d58; --muted: #5a606c;
  --line: #e2e5eb; --accent: #c9431d; --warn-bg: #fef3e2; --warn-border: #d9822b; --warn-ink: #8a4b08;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #0c0d10; --panel: #14161a; --subtle: #1b1e24;
    --ink: #f2f3f5; --ink-2: #b4b9c4; --muted: #8b919e;
    --line: #232730; --accent: #f0653c; --warn-bg: #2a2012; --warn-border: #b86f1c; --warn-ink: #f6c478;
  }
}
*, *::before, *::after { box-sizing: border-box; }
html, body { margin: 0; overflow-x: clip; }
body {
  background: var(--bg); color: var(--ink);
  font: 15px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", sans-serif;
  padding: 2rem 1.25rem 3.5rem;
}
main { max-width: 780px; margin: 0 auto; min-width: 0; overflow-wrap: anywhere; }
h1 { font-size: 1.35rem; line-height: 1.3; margin: 0 0 .25rem; letter-spacing: -.02em; }
h1 + p { color: var(--muted); font-size: .92rem; margin: 0 0 1.4rem; }
h2 {
  font-size: .98rem; color: var(--accent); margin: 1.35rem 0 .5rem; padding-top: 1rem;
  border-top: 1px solid var(--line); line-height: 1.4;
}
blockquote {
  margin: 0 0 1.15rem; padding: .7rem .95rem; background: var(--warn-bg);
  border: 1px solid var(--warn-border); border-radius: 8px; color: var(--warn-ink); font-size: .88rem;
}
blockquote p { margin: 0; }
p, li { color: var(--ink); margin: 0 0 .65rem; }
h2 + p {
  background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: .85rem 1rem;
}
ul { padding-left: 1.25rem; margin: 0 0 .75rem; }
pre {
  background: var(--subtle); border: 1px solid var(--line); border-radius: 8px; padding: .9rem;
  white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word; font-size: .86rem; line-height: 1.55; max-width: 100%;
}
@media print {
  body { background: #fff; color: #111; padding: 0; }
  h1 + p { color: #444; }
  h2 { color: #111; border-top-color: #ccc; }
  blockquote, h2 + p, pre { background: #fff; color: #111; border-color: #999; }
}
""".strip()


def default_questions(job, cfg=None):
    company = (job["company"] or "this company").strip()
    title = (job["title"] or "this role").strip()
    profile = (cfg or {}).get("profile") or {}
    questions = [
        f"Why do you want to join {company} as a {title}?",
        "What relevant experience makes you a strong fit for this role?",
        "What is your expected annual salary?",
    ]
    lane = job["lane"] if "lane" in job.keys() else None
    if profile.get("needs_sponsorship") or lane == "relocation":
        questions.append("Do you require visa sponsorship or relocation support?")
    if profile.get("notice_period"):
        questions.append("What is your notice period and earliest start date?")
    desc = job["description"] if "description" in job.keys() else ""
    addrs = email_draft.extract_recipients(desc or "")
    if addrs:
        questions.append(f"Send application email to {addrs[0]}")
    return questions


def load_saved(job_id):
    p = paths.file("out", str(job_id), "qa.json")
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def render(job, questions, answers, est, email):
    e = lambda s: escape(str(s or ""), quote=False)
    title_txt = "%s at %s" % (e(job["title"]), e(job["company"]))
    md = "# %s\n\n%s · %s\n\n" % (e(job["title"]), e(job["company"]), e(job["location"] or "unspecified"))
    if est:
        md += "> salary: model estimate, not from the posting. %s %s to %s per %s\n\n" % (
            e(est["currency"]), format(est["low"], ","), format(est["high"], ","), e(_PERIOD.get(est["period"], est["period"])))
    for i, (q, a) in enumerate(zip(questions, answers), 1):
        md += "## %d. %s\n\n%s\n\n" % (i, e(q), e(a))
    if email:
        md += "## Email draft\n\nAttach CV and cover letter PDFs before sending.\n\n- To: %s\n- Subject: %s\n\n<pre>%s</pre>\n" % (
            e(", ".join(email["to"]) or "(no address found)"), e(email["subject"]), e(email["body"]))
    body = markdown.markdown(md)
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="theme-color" content="#f4f5f7">'
        f"<title>Application Q&amp;A: {title_txt}</title><style>{_QA_CSS}</style></head>"
        f"<body><main>{body}</main></body></html>"
    )


def run(conn, cfg, job_id, question_text):
    job = db.get_job(conn, job_id)
    if job is None:
        raise ValueError("no job with id " + str(job_id))
    questions = [q for q in split_questions(question_text) if not email_draft.extract_recipients(q)]
    recipients = email_draft.extract_recipients(question_text)
    if not questions:
        raise ValueError("no questions given")
    cv, facts = cv_text(), profile_facts(cfg["profile"])
    est = estimate(job, cv, facts) if asks_salary(questions) else None
    numbered = "\n".join("%d. %s" % (i, q) for i, q in enumerate(questions, 1))
    payload = llm.complete_json("qa", _fill("qa", job, cv, facts, **{"{questions}": numbered}), system=_SYSTEM, max_tokens=4000)
    answers = parse_answers(payload, len(questions))
    if est:
        local = salary_answer(est, cfg["profile"].get("salary_floor"), cfg["profile"].get("salary_currency"))
        answers = [local if _SALARY_RE.search(q) else a for q, a in zip(questions, answers)]
    email = None
    if recipients:
        body = llm.complete("qa", email_draft.body_prompt(job, cv, facts), system=_SYSTEM.replace("a single JSON object", "plain text"))
        email = email_draft.build(job, body, cfg)
        email["to"] = email_draft.recipients(recipients + email["to"], cfg)
    path = paths.file("out", str(job_id), "qa.html")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(job, questions, answers, est, email), encoding="utf-8")
    paths.file("out", str(job_id), "qa.json").write_text(
        json.dumps({
            "question_text": question_text.strip(),
            "questions": questions,
            "answers": answers,
            "estimate": est,
            "email": email,
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }),
        encoding="utf-8",
    )
    return {"questions": questions, "answers": answers, "estimate": est, "email": email, "path": path}
