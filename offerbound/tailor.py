import re
from datetime import date

from . import antislop, db, llm, paths, rank, render

_MAX_DESCRIPTION = 6000
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_FENCE_OPEN_RE = re.compile(r"^```[a-zA-Z]*[ \t]*\n")
_FENCE_CLOSE_RE = re.compile(r"\n```[ \t]*$")
_SYSTEM = (
    "You are an editor tailoring job application documents. You never invent "
    "facts. You never use em dashes. You write plain professional English "
    "that does not read as machine generated. You output only the requested "
    "document, with no preamble and no commentary."
)

def _slug(text):
    return _SLUG_RE.sub("-", (text or "").lower()).strip("-")[:40] or "unknown"

def _field(job, key):
    try:
        return job[key]
    except (KeyError, IndexError):
        return None

def _fill(template, job, cv):
    return (
        template.replace("{cv}", cv)
        .replace("{company}", str(_field(job, "company") or "unknown"))
        .replace("{title}", str(_field(job, "title") or "unknown"))
        .replace("{location}", str(_field(job, "location") or "unspecified"))
        .replace("{description}", (_field(job, "description") or "")[:_MAX_DESCRIPTION])
    )

def _strip_fence(text):
    stripped = text.strip()
    stripped = _FENCE_OPEN_RE.sub("", stripped, count=1)
    return _FENCE_CLOSE_RE.sub("", stripped, count=1).strip()

def generate(kind, job, cv, extra_instruction=None):
    prompt = _fill(llm.prompt(f"tailor_{kind}"), job, cv)
    if extra_instruction:
        prompt += "\n\n" + extra_instruction
    return _strip_fence(llm.complete("tailor", prompt, system=_SYSTEM, max_tokens=16000, temperature=0.4))

def generate_checked(kind, job, cv):
    text = generate(kind, job, cv)
    if not text.strip():
        text = generate(kind, job, cv, extra_instruction="Your previous response was empty. Output the complete document now.")
        if not text.strip():
            raise llm.BadOutput(f"model returned an empty {kind} document")
    violations = antislop.check(text, cv)
    if not violations:
        return text, []
    retry_note = (
        "Your previous attempt broke these rules:\n" + antislop.format_violations(violations)
        + "\n\nWrite it again and break none of them. Every number must appear "
        "in the SOURCE CV. Output only the document."
    )
    retry_text = generate(kind, job, cv, extra_instruction=retry_note)
    if not retry_text.strip():
        raise llm.BadOutput(f"model returned an empty {kind} document on retry")
    return retry_text, antislop.check(retry_text, cv)

def _strip_dup_name(text, name):
    clean_name = (name or "").strip().lower()
    if not clean_name:
        return text
    lines = text.splitlines()
    if lines and lines[0].lstrip("#").strip().lower() == clean_name:
        return "\n".join(lines[1:]).lstrip("\n")
    return text

def contact_header(profile):
    bits = [profile.get("email"), profile.get("phone"), *(profile.get("links") or ()), profile.get("location_country")]
    return "# " + (profile.get("name") or "") + "\n\n" + " · ".join(b for b in bits if b)

def tailor(conn, cfg, job_id):
    job = db.get_job(conn, job_id)
    if not job:
        raise ValueError(f"no job with id {job_id}")
    cv = rank.cv_text()
    if not cv.strip():
        raise ValueError("Upload your CV first")
    profile = cfg["profile"]
    header = contact_header(profile)
    outputs, remaining = {}, []
    for kind in ("cv", "cover"):
        outputs[kind], violations = generate_checked(kind, job, cv)
        remaining += [f"{kind}: [{v.rule}] {v.detail}" for v in violations]
    today = date.today()
    outputs["cv"] = header + "\n\n---\n\n" + _strip_dup_name(outputs["cv"], profile.get("name"))
    outputs["cover"] = (
        header + "\n\n---\n\n"
        + f"{today.day} {today.strftime('%B %Y')}\n\n"
        + f"Re: {job['title']}, {job['company']}\n\n"
        + f"Dear {job['company']} Hiring Team,\n\n"
        + outputs["cover"]
        + "\n\nSincerely,\n\n" + (profile.get("name") or "")
    )
    folder = paths.file("out", f"{job_id}-{_slug((job['company'] or '') + '-' + (job['title'] or ''))}")
    folder.mkdir(parents=True, exist_ok=True)
    result = {"violations": remaining}
    for kind in ("cv", "cover"):
        (folder / f"{kind}.md").write_text(outputs[kind], encoding="utf-8")
        result[kind] = render.to_file(outputs[kind], folder / kind, kind)
    result["format"] = result["cv"].suffix[1:]
    return result
