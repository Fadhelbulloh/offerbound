from . import db, llm, paths

_MAX_DESCRIPTION = 6000
_TAIL_DESCRIPTION = 2000
_MAX_CV = 8000
_MAX_REASON = 300
_MAX_EVIDENCE = 200
_LANES = ("remote", "relocation")
_ELIGIBILITY = ("confirmed", "ineligible")


def cv_text():
    try:
        return paths.file("cv", "cv.md").read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def system_prompt(profile):
    authorised = ", ".join(profile.get("work_authorization") or ()) or "not stated"
    return (
        llm.prompt("rank")
        .replace("{location_country}", profile.get("location_country") or "not stated")
        .replace("{work_authorization}", authorised)
        .replace("{needs_sponsorship}", "needs" if profile.get("needs_sponsorship") else "does not need")
    )


def build_prompt(job, cv_text, profile, prefs):
    description = job["description"] or ""
    if len(description) > _MAX_DESCRIPTION + _TAIL_DESCRIPTION:
        description = description[:_MAX_DESCRIPTION] + "\n[...]\n" + description[-_TAIL_DESCRIPTION:]
    return (
        "candidate cv:\n" + cv_text[:_MAX_CV]
        + "\n\ncandidate lives in: " + (profile.get("location_country") or "not stated")
        + "\npreferred roles: " + (", ".join(prefs.get("roles") or ()) or "any")
        + "\ntarget countries: " + (", ".join(prefs.get("countries") or ()) or "any")
        + "\nlanes: " + (", ".join(prefs.get("lanes") or ()) or "any")
        + "\nkeywords: " + (", ".join(prefs.get("keywords") or ()) or "any")
        + "\n\njob\ncompany: " + (job["company"] or "unknown")
        + "\ntitle: " + (job["title"] or "unknown")
        + "\nlocation: " + (job["location"] or "unspecified")
        + "\nremote: " + (job["remote"] or "not stated")
        + "\nsponsor signal: " + (job["sponsor_signal"] or "none")
        + "\ndescription:\n" + description + "\n\n"
        "Score the match from 0 to 100. Weigh technical overlap most, then domain and stack relevance, "
        "then whether the candidate could realistically be hired given visa and location constraints. "
        "Seniority labels do not matter, the candidate accepts any level. For sponsorship, relocation, and "
        "worldwide remote, use only what the job location and description explicitly state; if they are "
        "silent, say 'not stated' and treat it as uncertain, never as offered. A sponsor signal of none "
        "means no evidence, not a refusal. Reply with the JSON object only."
    )


def parse(payload):
    score = payload.get("score")
    if score is None or isinstance(score, bool):
        raise ValueError("model payload has no score")
    try:
        score = max(0, min(100, int(float(score))))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("score is not numeric") from exc
    reason = str(payload.get("reason") or "")[:_MAX_REASON]
    lane = payload.get("lane") if payload.get("lane") in _LANES else None
    eligibility = payload.get("eligibility") if payload.get("eligibility") in _ELIGIBILITY else None
    evidence = str(payload.get("evidence") or "").strip()[:_MAX_EVIDENCE] or None
    # A claim without a quote is not evidence.
    if not evidence:
        eligibility = None
    return score, reason, lane, eligibility, evidence if eligibility else None


def rank_pending(conn, cfg, limit=None, progress=None):
    pending = db.pending_rank(conn, limit or cfg["preferences"].get("max_rank_per_run", 100))
    if not pending:
        return 0
    cv, profile, prefs = cv_text(), cfg["profile"], cfg["preferences"]
    system = system_prompt(profile)
    ranked = 0
    for i, row in enumerate(pending):
        llm.check_cancel()
        if progress:
            progress(f"ranked {i}/{len(pending)}")
        try:
            payload = llm.complete_json("rank", build_prompt(row, cv, profile, prefs), system=system, max_tokens=800)
            db.set_rank(conn, row["id"], *parse(payload))
            ranked += 1
        except llm.Cancelled:
            raise
        except Exception as exc:
            db.set_rank_error(conn, row["id"], str(exc)[:200])
    if progress:
        progress(f"ranked {len(pending)}/{len(pending)}")
    return ranked
