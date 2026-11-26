import io
import re
from datetime import datetime

from .. import config, db, llm, paths, pipeline, render, sources, watch
from .pages import _a, _e, layout

try:
    from .. import telegram
except ImportError:
    telegram = None

CTX = {}
_LANES = (("relocation", "Relocation"), ("remote", "Remote"), ("local", "Local"))


def _inp(name, label, value="", kind="text", hint=""):
    h = f'<small class="meta">{_e(hint)}</small>' if hint else ""
    return f'<label>{_e(label)}<input type="{kind}" name="{name}" value="{_a(value)}">{h}</label>'


def _ta(name, label, value="", rows=10, hint=""):
    h = f'<small class="meta">{_e(hint)}</small>' if hint else ""
    return f'<label>{_e(label)}<textarea name="{name}" rows="{rows}">{_e(value)}</textarea>{h}</label>'


def _chk(name, label, on, hint=""):
    h = f' <small class="meta">{_e(hint)}</small>' if hint else ""
    return f'<label class="check"><input type="checkbox" name="{name}"{" checked" if on else ""}> {_e(label)}{h}</label>'


def _csv(s):
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def _lines(s):
    return [x.strip() for x in (s or "").splitlines() if x.strip()]


def _val(form, key, default):
    return form[key] if form and key in form else default


def _pdf_text(data):
    from pypdf import PdfReader
    return "\n\n".join((p.extract_text() or "").strip() for p in PdfReader(io.BytesIO(data)).pages)


def _cv_text():
    p = paths.file("cv", "cv.md")
    return p.read_text(encoding="utf-8") if p.exists() else ""


def you_render(cfg, form):
    p = cfg["profile"]
    v = lambda k, d: _val(form, k, d)
    return (
        _ta("cv_text", "CV (Markdown or plain text)", v("cv_text", _cv_text()), 14)
        + '<label>Or upload .md / .txt / .pdf<input type="file" name="cv_file" accept=".md,.txt,.pdf">'
        '<small class="meta">PDF text is extracted and shown above for review before saving.</small></label>'
        + _inp("name", "Name", v("name", p["name"])) + _inp("email", "Email", v("email", p["email"]), "email")
        + _inp("phone", "Phone", v("phone", p["phone"]))
        + _ta("links", "Links (one per line)", v("links", "\n".join(p["links"])), 3)
        + _inp("location_country", "Country you live in", v("location_country", p["location_country"]))
        + _inp("work_authorization", "Authorised to work in (comma separated)",
               v("work_authorization", ", ".join(p["work_authorization"])))
        + _chk("needs_sponsorship", "I need visa sponsorship for onsite roles abroad",
               "needs_sponsorship" in form if form else p["needs_sponsorship"])
        + _inp("notice_period", "Notice period", v("notice_period", p["notice_period"]))
        + _inp("salary_floor", "Salary floor (private, never sent to the LLM)",
               v("salary_floor", "" if p["salary_floor"] is None else p["salary_floor"]), "number")
    )


def you_save(cfg, form):
    f = form.get("cv_file")
    if isinstance(f, tuple) and f[0] and f[1]:
        name, data = f
        ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
        if ext not in ("pdf", "md", "txt"):
            return ["Upload a .pdf, .md or .txt file."]
        if ext == "pdf":
            try:
                form["cv_text"] = _pdf_text(data)
            except Exception as exc:
                return [f"Could not read PDF: {type(exc).__name__}"]
        else:
            form["cv_text"] = data.decode("utf-8", "replace")
        return ["Extracted text from the upload. Check it below, fix anything odd, then save."]
    text = (form.get("cv_text") or "").strip()
    if not text:
        return ["CV text is required."]
    floor = (form.get("salary_floor") or "").strip()
    if floor and not floor.isdigit():
        return ["Salary floor must be a whole number."]
    out = paths.file("cv", "cv.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text + "\n", encoding="utf-8")
    cfg["profile"].update(
        name=form.get("name", "").strip(), email=form.get("email", "").strip(), phone=form.get("phone", "").strip(),
        links=_lines(form.get("links")), location_country=form.get("location_country", "").strip(),
        work_authorization=[x.lower() for x in _csv(form.get("work_authorization"))],
        needs_sponsorship="needs_sponsorship" in form, notice_period=form.get("notice_period", "").strip(),
        salary_floor=int(floor) if floor else None, cv_file="cv/cv.md",
    )
    return []


def prefs_render(cfg, form):
    p = cfg["preferences"]
    v = lambda k, d: _val(form, k, d)
    lanes = "".join(_chk(f"lane_{k}", label, f"lane_{k}" in form if form else k in p["lanes"]) for k, label in _LANES)
    return (
        _inp("countries", "Target countries (comma separated)", v("countries", ", ".join(p["countries"])))
        + f"<fieldset><legend>Lanes</legend>{lanes}</fieldset>"
        + _inp("roles", "Roles (comma separated)", v("roles", ", ".join(p["roles"])))
        + _inp("keywords", "Keywords (comma separated)", v("keywords", ", ".join(p["keywords"])))
        + _inp("min_score", "Minimum digest score (0-100)", v("min_score", p["min_score"]), "number")
        + _inp("daily_fetch", "Daily fetch time (HH:MM, local)", v("daily_fetch", cfg["schedule"]["daily_fetch"]))
    )


def prefs_save(cfg, form):
    score = (form.get("min_score") or "").strip()
    if not score.isdigit() or int(score) > 100:
        return ["Minimum score must be 0-100."]
    at = (form.get("daily_fetch") or "").strip()
    m = re.fullmatch(r"(\d{2}):(\d{2})", at)
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        return ["Daily fetch time must be HH:MM"]
    cfg["schedule"]["daily_fetch"] = at
    cfg["preferences"].update(countries=_csv(form.get("countries")), lanes=[k for k, _ in _LANES if f"lane_{k}" in form],
                              roles=_csv(form.get("roles")), keywords=_csv(form.get("keywords")), min_score=int(score))
    return []


def _llm_fields(prefix, cur, form, label):
    v = lambda k, d: _val(form, prefix + k, d)
    key_hint = f"stored: {config.mask(cur.get('api_key', ''))}, leave blank to keep" if cur.get("api_key") else ""
    return (
        _inp(prefix + "base_url", f"{label} base URL", v("base_url", cur.get("base_url", "")), "url")
        + _inp(prefix + "api_key", f"{label} API key", "", "password", key_hint)
        + _inp(prefix + "model", f"{label} model", v("model", cur.get("model", "")))
    )


def llm_render(cfg, form):
    return _llm_fields("", cfg["llm"]["default"], form, "Default")


def llm_save(cfg, form):
    d = cfg["llm"]["default"]
    d.update(base_url=form.get("base_url", "").strip(), model=form.get("model", "").strip(),
             api_key=form.get("api_key", "").strip() or d["api_key"])
    if not d["base_url"] or not d["model"]:
        return ["Base URL and model are required."]
    ok, msg = llm.ping(d)
    return [] if ok else [f"Connection failed: {msg}"]


def models_render(cfg, form):
    feats = cfg["llm"]["features"]
    return "<p>Optional per-feature overrides. Blank fields inherit the default.</p>" + "".join(
        f"<fieldset><legend>{f}</legend>{_llm_fields(f + '_', feats.get(f, {}), form, f)}</fieldset>" for f in config.FEATURES
    )


def models_save(cfg, form):
    feats = cfg["llm"]["features"]
    for f in config.FEATURES:
        cur = feats.get(f, {})
        new = {k: form.get(f"{f}_{k}", "").strip() for k in ("base_url", "model")}
        new["api_key"] = form.get(f"{f}_api_key", "").strip() or cur.get("api_key", "")
        feats[f] = {k: v for k, v in new.items() if v}
    errors, seen = [], set()
    for f in config.FEATURES:
        eff = config.llm_for(cfg, f)
        key = tuple(sorted(eff.items()))
        if key in seen:
            continue
        seen.add(key)
        ok, msg = llm.ping(eff)
        if not ok:
            errors.append(f"{f}: Connection failed: {msg}")
    return errors


def sources_render(cfg, form):
    enabled = cfg["sources"].get("enabled", {})
    boxes = "".join(
        _chk(f"src_{n}", m.LABEL, f"src_{n}" in form if form else enabled.get(n, True), m.TOS_NOTE)
        for n, m in sources.SOURCES.items()
    )
    conn = CTX["server"].conn if "server" in CTX else None
    rows = db.watches(conn) if conn else []
    existing = "".join(f"<li>{_e(r['company'])} ({_e(r['kind'])}: {_e(r['board_id'])})</li>" for r in rows)
    return (
        f"<fieldset><legend>Sources</legend>{boxes}</fieldset>"
        + f'<h3>Career pages to watch</h3><ul>{existing or "<li>none yet</li>"}</ul>'
        + _inp("watch_company", "Company", _val(form, "watch_company", ""))
        + _inp("watch_url", "Careers page URL", _val(form, "watch_url", ""), "url", "Greenhouse, Lever, Ashby and similar boards are detected automatically")
    )


def sources_save(cfg, form):
    cfg["sources"]["enabled"] = {n: f"src_{n}" in form for n in sources.SOURCES}
    url, company = form.get("watch_url", "").strip(), form.get("watch_company", "").strip()
    if url:
        if not company:
            return ["Company name is required for a watched page."]
        try:
            watch.add(CTX["server"].conn, company, url)
        except watch.Unsupported as exc:
            return [f"Unsupported careers page: {exc}"]
        except ValueError as exc:
            return [str(exc)]
    return []


def telegram_render(cfg, form):
    t = cfg["telegram"]
    test = '<button type="submit" name="action" value="test">Send test</button>' if telegram else ""
    return (
        _inp("bot_token", "Bot token", "", "password", f"stored: {config.mask(t['bot_token'])}" if t["bot_token"] else "")
        + _inp("chat_id", "Chat ID", _val(form, "chat_id", t["chat_id"]))
        + _chk("enabled", "Enable Telegram notifications", "enabled" in form if form else t["enabled"])
        + f'<div class="actions">{test}<button type="submit" name="action" value="skip">Skip</button></div>'
    )


def telegram_save(cfg, form):
    if form.get("action") == "skip":
        return []
    t = cfg["telegram"]
    token, chat = form.get("bot_token", "").strip() or t["bot_token"], form.get("chat_id", "").strip()
    if form.get("action") == "test":
        if telegram is None:
            return ["Telegram module not available."]
        ok, msg = telegram.send_test(token, chat)
        return [("Test sent: " if ok else "Test failed: ") + msg]
    enabled = "enabled" in form
    if enabled and not (token and chat):
        return ["Bot token and chat ID are required when enabled."]
    t.update(enabled=enabled, bot_token=token, chat_id=chat)
    return []


def pdf_render(cfg, form):
    ok, msg = render.pdf_available()
    if ok:
        return '<p class="notice">PDF output available (WeasyPrint found).</p>'
    return (f"<p class=\"notice\">PDF output unavailable: {_e(msg)}</p>"
            "<p>Documents will be saved as HTML instead. To enable PDF, install pango "
            "(<code>brew install pango</code> on macOS, <code>apt install libpango-1.0-0</code> on Debian/Ubuntu) "
            "and restart.</p>")


def finish_render(cfg, form):
    return "<p>Everything is set. Saving runs the first fetch and ranking in the background, then opens the digest.</p>"


def finish_save(cfg, form):
    srv = CTX["server"]
    db.set_meta(srv.conn, "last_daily", datetime.now().isoformat())
    srv.enqueue(lambda: pipeline.run_daily(srv.conn, cfg))
    return []


STEPS = [
    ("you", "About you", you_render, you_save),
    ("preferences", "Job preferences", prefs_render, prefs_save),
    ("llm", "LLM connection", llm_render, llm_save),
    ("models", "Models per feature", models_render, models_save),
    ("sources", "Sources", sources_render, sources_save),
    ("telegram", "Telegram", telegram_render, telegram_save),
    ("pdf", "PDF check", pdf_render, lambda cfg, form: []),
    ("finish", "Finish", finish_render, finish_save),
]


def page(cfg, n, token, form=None, errors=()):
    slug, title, render_step, _ = STEPS[n - 1]
    done = set(cfg["onboarding"]["done_steps"])
    nav = "".join(
        f"<li>{'<strong>' if i == n else ''}<a href=\"/onboarding/{i}\">{i}. {_e(t)}{' ✓' if i in done else ''}</a>"
        f"{'</strong>' if i == n else ''}</li>" for i, (_, t, _, _) in enumerate(STEPS, 1)
    )
    msgs = "".join(f"<p class=\"error\">{_e(m)}</p>" for m in errors)
    enc = ' enctype="multipart/form-data"' if slug == "you" else ""
    label = "Finish and fetch" if slug == "finish" else "Save and continue"
    body = (
        f'<ol class="steps">{nav}</ol><h2>{_e(title)}</h2>{msgs}'
        f'<form method="post" action="/onboarding/{n}"{enc}><input type="hidden" name="ob_token" value="{_a(token)}">'
        f'{render_step(cfg, form)}<button type="submit" class="primary">{label}</button></form>'
    )
    return layout(f"setup {n}/{len(STEPS)}", body, token, current="settings", sub=title)
