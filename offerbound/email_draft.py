import re

from . import llm

_EMAIL_RE = re.compile(
    r"(?<![\w.+@-])"
    r"[A-Z0-9_%+-]+(?:\.[A-Z0-9_%+-]+)*@"
    r"[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?"
    r"(?:\.[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?)+"
    r"(?![\w@-]|\.[\w.-])",
    re.IGNORECASE | re.ASCII,
)


def extract_recipients(text):
    found, seen = [], set()
    for m in _EMAIL_RE.finditer(" ".join(str(text or "").split())):
        a = m.group(0)
        # RFC 5321: local part at most 64 octets, whole address at most 254.
        if a.lower() in seen or len(a) > 254 or len(a.partition("@")[0]) > 64:
            continue
        seen.add(a.lower())
        found.append(a)
    return found


def recipients(addresses, cfg):
    seen, out = {(cfg["profile"].get("email") or "").lower()}, []
    for a in addresses:
        if a.lower() not in seen:
            seen.add(a.lower())
            out.append(a)
    return out


def body_prompt(job, cv, facts):
    return (
        llm.prompt("email")
        .replace("{company}", job["company"] or "the company")
        .replace("{title}", job["title"] or "the role")
        .replace("{description}", (job["description"] or "")[:6000])
        .replace("{cv}", cv[:8000])
        .replace("{profile}", facts)
    )


def build(job, body, cfg):
    p = cfg["profile"]
    contact = " · ".join(x for x in (p.get("email"), p.get("phone")) if x)
    signoff = "\n".join(x for x in ["Best regards,", p.get("name"), contact, *(p.get("links") or ())] if x)
    greeting = "Dear " + ((job["company"] + " ") if job["company"] else "") + "Hiring Team,"
    return {
        "to": recipients(extract_recipients(job["description"]), cfg),
        "subject": "Application for " + (job["title"] or "the role") + ": " + (p.get("name") or ""),
        "body": "\n\n".join([greeting, body.strip(), signoff]) + "\n",
    }
