import io
import re
from datetime import datetime
from urllib.parse import urlparse

from .. import config, db, filters, llm, paths, pipeline, render, sources, watch
from .pages import _a, _e, layout, source_keys

try:
    from .. import telegram
except ImportError:
    telegram = None

CTX = {}
_LANES = (
    ("relocation", "Relocation", "Onsite or hybrid abroad with visa or relocation support"),
    ("remote", "Global Remote", "Work remotely from your current country"),
    ("local", "Local", "Roles based in the country where you currently live"),
)
_LLM_PRESETS = (
    ("OpenAI", "https://api.openai.com/v1", "gpt-4o-mini", ""),
    ("OpenRouter", "https://openrouter.ai/api/v1", "openai/gpt-4o-mini", ""),
    ("Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash", ""),
    ("Ollama (Local)", "http://127.0.0.1:11434/v1", "llama3.1:8b", "ollama"),
)


CURRENCIES = ("USD", "EUR", "GBP", "JPY", "SGD", "AUD", "CAD", "CHF", "NZD", "IDR", "MYR", "INR", "AED")


class Notice(str):
    """Non-error status message shown on onboarding step before advancing."""


def _inp(name, label, value="", kind="text", hint="", placeholder="", autocomplete=""):
    h = f'<small class="meta">{_e(hint)}</small>' if hint else ""
    ph = f' placeholder="{_a(placeholder)}"' if placeholder else ""
    ac = f' autocomplete="{_a(autocomplete)}"' if autocomplete else ""
    sc = ' spellcheck="false"' if kind in ("url", "email", "password") or autocomplete == "off" else ""
    return f'<label>{_e(label)}<input type="{kind}" name="{name}" value="{_a(value)}"{ph}{ac}{sc}>{h}</label>'


def _ta(name, label, value="", rows=10, hint="", placeholder=""):
    h = f'<small class="meta">{_e(hint)}</small>' if hint else ""
    ph = f' placeholder="{_a(placeholder)}"' if placeholder else ""
    return f'<label>{_e(label)}<textarea name="{name}" rows="{rows}"{ph}>{_e(value)}</textarea>{h}</label>'


def _sel(name, label, value, options):
    opts = "".join(f'<option value="{_a(o)}"{" selected" if o == value else ""}>{_e(o)}</option>' for o in options)
    return f'<label>{_e(label)}<select name="{name}">{opts}</select></label>'


def _chk(name, label, on, hint=""):
    h = f' <small class="meta">{_e(hint)}</small>' if hint else ""
    return f'<label class="check"><input type="checkbox" name="{name}"{" checked" if on else ""}> <span>{_e(label)}{h}</span></label>'


def _csv(s):
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def _val(form, key, default):
    return form[key] if form and key in form else default


def _many(form, key, default=()):
    v = _val(form, key, list(default))
    return [x.strip() for x in (v if isinstance(v, list) else [v]) if x and x.strip()]


def _rows(name, label, values, hint="", placeholder="", extra="", item="item"):
    def row(v):
        return (f'<div class="row-item"><input type="text" name="{name}" value="{_a(v)}"{ph}{extra} aria-label="{_a(label)}">'
                f'<button type="button" class="row-remove" aria-label="Remove {_a(item)}">&times;</button></div>')
    ph = f' placeholder="{_a(placeholder)}"' if placeholder else ""
    h = f'<small class="meta">{_e(hint)}</small>' if hint else ""
    return (f'<fieldset class="rows" data-rows><legend>{_e(label)}</legend>{"".join(row(v) for v in values or [""])}'
            f'<template>{row("")}</template><button type="button" class="row-add">+ Add {_e(item)}</button>{h}</fieldset>')


_COUNTRY_BY_LOWER = {c.lower(): c for c in filters.COUNTRY_NAMES}


def _country_rows(name, label, values, hint=""):
    def row(v):
        return (
            '<div class="row-item"><div class="country-combo" data-country-combo>'
            f'<input type="text" name="{name}" value="{_a(v)}" placeholder="Select or type a country…" '
            f'list="ob-countries" autocomplete="off" role="combobox" aria-expanded="false" aria-autocomplete="list" aria-label="{_a(label)}">'
            '<button type="button" class="country-toggle" aria-label="Show countries" tabindex="-1">&#9662;</button>'
            '<ul class="country-menu" role="listbox" hidden></ul></div>'
            '<button type="button" class="row-remove" aria-label="Remove country">&times;</button></div>'
        )
    opts = "".join(f'<option value="{_a(c)}">' for c in filters.COUNTRY_NAMES)
    values = [_COUNTRY_BY_LOWER.get(v.lower(), v) for v in values]
    h = f'<small class="meta">{_e(hint)}</small>' if hint else ""
    return (
        f'<fieldset class="rows" data-rows><legend>{_e(label)}</legend>{"".join(row(v) for v in values or [""])}'
        f'<template>{row("")}</template><button type="button" class="row-add">+ Add country</button>{h}</fieldset>'
        f'<datalist id="ob-countries">{opts}</datalist>'
    )


def _countries(form, key):
    out, errors = [], []
    for v in _many(form, key):
        if v.lower() not in _COUNTRY_BY_LOWER:
            errors.append(f"Unknown country: {v}")
        elif v.lower() not in out:
            out.append(v.lower())
    return out, errors


def _pdf_text(data):
    from pypdf import PdfReader
    out = []
    for p in PdfReader(io.BytesIO(data)).pages:
        try:
            out.append(p.extract_text(extraction_mode="layout") or "")
        except Exception:
            out.append(p.extract_text() or "")
    return "\f".join(out)


_BULLET_RE = re.compile(r"^[•●▪◦‣–\-*]\s*(?=\S)")
_PAGE_NO_RE = re.compile(r"(?:page\s*)?\d+(?:\s*(?:of|/)\s*\d+)?", re.I)


def _is_heading(line):
    letters = [c for c in line if c.isalpha()]
    return (0 < len(line) <= 40 and len(letters) >= 2 and line[-1] not in ".:;!?,"
            and sum(c.isupper() for c in letters) / len(letters) >= 0.8)


def _clean_cv_text(text):
    pages = [[re.sub(r"[ \t]+", " ", ln).strip() for ln in pg.splitlines()] for pg in text.split("\f")]
    pages = [[ln for ln in pg if not _PAGE_NO_RE.fullmatch(ln)] for pg in pages]
    common = set.intersection(*({ln for ln in pg if ln} for pg in pages)) if len(pages) > 1 else set()
    lines, name = [], None
    for ln in (ln for pg in pages for ln in pg if ln not in common):
        if ln and name is None:
            name = ln
            ln = "# " + (ln.title() if ln.isupper() else ln)
        elif _BULLET_RE.match(ln):
            ln = "- " + _BULLET_RE.sub("", ln)
        elif _is_heading(ln):
            ln = "## " + ln.title()
        if ln and lines and lines[-1] and lines[-1][0] != "#" and lines[-1][-1] not in ".:;!?" and ln[0].islower():
            lines[-1] += " " + ln
        elif ln or (lines and lines[-1]):
            lines.append(ln)
    return "\n".join(lines).strip()


def _pdf_markdown(data):
    return _clean_cv_text(_pdf_text(data))


def _cv_text():
    p = paths.file("cv", "cv.md")
    return p.read_text(encoding="utf-8") if p.exists() else ""


def _ai_cleanup(text):
    try:
        out = llm.complete("extract", llm.prompt("cv_markdown").replace("{cv}", text), max_tokens=4096)
        llm.check_cancel()
    except llm.Cancelled:
        raise
    except Exception as exc:
        return None, f"AI clean-up failed: {llm._friendly(exc)}"
    return re.sub(r"^```\w*\n|\n```$", "", out.strip()), None


def you_render(cfg, form):
    p = cfg["profile"]
    v = lambda k, d: _val(form, k, d)
    ai = ('<div class="actions"><button type="submit" name="action" value="ai_cleanup">Clean up with AI</button>'
          '<small class="meta">Sends only the CV text above to your LLM and replaces it with tidy Markdown. Nothing is saved until you click Save.</small></div>'
          if 3 in cfg["onboarding"]["done_steps"] and _cv_text() else "")
    return (
        '<label>Upload CV file (.pdf, .md, or .txt)'
        '<input type="file" name="cv_file" accept=".md,.txt,.pdf" '
        'onchange="this.form.requestSubmit?this.form.requestSubmit():this.form.submit()">'
        '<small class="meta">Selecting a file extracts the text below so you can review and edit before saving.</small></label>'
        + _ta("cv_text", "Master CV text (Markdown or plain text)", v("cv_text", _cv_text()), 14,
              "Every tailored CV and cover letter only uses facts and numbers found here.",
              "Paste your full CV or upload a file above…")
        + ai
        + '<div class="form-grid">'
        + _inp("name", "Full name", v("name", p["name"]), placeholder="e.g. Jane Doe…", autocomplete="name")
        + _inp("email", "Email", v("email", p["email"]), "email", placeholder="e.g. jane@example.com…", autocomplete="email")
        + _inp("phone", "Phone", v("phone", p["phone"]), "tel", placeholder="e.g. +62 812 0000 0000…", autocomplete="tel")
        + _inp("location_country", "Country you live in", v("location_country", p["location_country"]),
               placeholder="e.g. Indonesia…", autocomplete="country-name")
        + "</div>"
        + _rows("links", "Portfolio & profile links", _many(form, "links", p["links"]),
                placeholder="https://github.com/username…", extra=' inputmode="url" spellcheck="false"', item="link")
        + _country_rows("work_authorization", "Countries authorised to work in",
                        _many(form, "work_authorization", p["work_authorization"]), "Used to flag visa eligibility per job.")
        + _inp("notice_period", "Notice period", v("notice_period", p["notice_period"]),
               placeholder="e.g. 1 month, Immediate…", autocomplete="off")
        + _chk("needs_sponsorship", "I need visa sponsorship for onsite roles abroad",
               "needs_sponsorship" in form if form else p["needs_sponsorship"])
        + '<div class="form-grid">'
        + _inp("salary_floor", "Minimum annual salary floor (optional, stays private)",
               v("salary_floor", "" if p["salary_floor"] is None else p["salary_floor"]), "number",
               "Whole number. Stored locally only and never sent to any LLM.", "e.g. 85000…", "off")
        + _sel("salary_currency", "Salary currency", v("salary_currency", p["salary_currency"]), CURRENCIES)
        + "</div>"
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
                form["cv_text"] = _pdf_markdown(data)
            except Exception as exc:
                return [f"Could not read PDF: {type(exc).__name__}"]
        else:
            form["cv_text"] = data.decode("utf-8", "replace")
        return [Notice("Extracted text from your upload. Review it below, adjust anything odd, then click Save and continue.")]
    text = (form.get("cv_text") or "").strip()
    if not text:
        return ["CV text is required."]
    if form.get("action") == "ai_cleanup":
        def cleanup(task):
            out, err = _ai_cleanup(text)
            if err:
                raise ValueError(err)
            return {"cv_markdown": out}

        res = CTX["server"].enqueue(cleanup, "cleanup", "Clean up CV", "extract", cfg, "cv")
        form["_cleanup_task"] = res["task"]
        return [Notice("Cleaning up in the background…")]
    floor = (form.get("salary_floor") or "").strip()
    if floor and not floor.isdigit():
        return ["Salary floor must be a whole number."]
    currency = (form.get("salary_currency") or "USD").strip().upper()
    if currency not in CURRENCIES:
        return [f"Unknown currency: {currency}"]
    auth, errors = _countries(form, "work_authorization")
    if errors:
        return errors
    out = paths.file("cv", "cv.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text + "\n", encoding="utf-8")
    cfg["profile"].update(
        name=form.get("name", "").strip(), email=form.get("email", "").strip(), phone=form.get("phone", "").strip(),
        links=_many(form, "links"), location_country=form.get("location_country", "").strip(),
        work_authorization=auth,
        needs_sponsorship="needs_sponsorship" in form, notice_period=form.get("notice_period", "").strip(),
        salary_floor=int(floor) if floor else None, salary_currency=currency, cv_file="cv/cv.md",
    )
    return []


def prefs_render(cfg, form):
    p = cfg["preferences"]
    v = lambda k, d: _val(form, k, d)
    lanes = "".join(
        _chk(f"lane_{k}", label, f"lane_{k}" in form if form else k in p["lanes"], desc)
        for k, label, desc in _LANES
    )
    return (
        f"<fieldset><legend>Work setup (lanes)</legend>{lanes}</fieldset>"
        + _country_rows("countries", "Target countries for relocation or timezone match",
                        _many(form, "countries", p["countries"]), "Leave blank if any country works.")
        + _inp("roles", "Target role titles (comma separated)", v("roles", ", ".join(p["roles"])),
               placeholder="e.g. Backend Engineer, Platform Engineer…", autocomplete="off")
        + _inp("keywords", "Skills & keywords to prioritise (comma separated)", v("keywords", ", ".join(p["keywords"])),
               placeholder="e.g. Go, Python, PostgreSQL, Kubernetes…", autocomplete="off")
        + '<div class="form-grid">'
        + _inp("min_score", "Minimum digest score (0 to 100)", v("min_score", p["min_score"]), "number",
               "Jobs below this score stay searchable in All Jobs.", "70…", "off")
        + _inp("daily_fetch", "Daily background fetch time (24h HH:MM)", v("daily_fetch", cfg["schedule"]["daily_fetch"]),
               hint="Local machine time, for example 07:00.", placeholder="07:00…", autocomplete="off")
        + "</div>"
        + _inp("max_rank_per_run", "Max jobs ranked per fetch", v("max_rank_per_run", p["max_rank_per_run"]), "number",
               "Each ranked job is one LLM call with your CV plus the posting (roughly 3k tokens). 100 jobs is about 300k tokens per fetch.",
               "100…", "off")
    )


def prefs_save(cfg, form):
    score = (form.get("min_score") or "").strip()
    if not score.isdigit() or int(score) > 100:
        return ["Minimum score must be 0-100."]
    cap = str(form.get("max_rank_per_run", cfg["preferences"]["max_rank_per_run"])).strip()
    if not cap.isdigit() or not 1 <= int(cap) <= 1000:
        return ["Max jobs ranked per fetch must be 1-1000."]
    at = (form.get("daily_fetch") or "").strip()
    m = re.fullmatch(r"(\d{2}):(\d{2})", at)
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        return ["Daily fetch time must be HH:MM"]
    countries, errors = _countries(form, "countries")
    if errors:
        return errors
    cfg["schedule"]["daily_fetch"] = at
    cfg["preferences"].update(countries=countries, lanes=[k for k, _, _ in _LANES if f"lane_{k}" in form],
                              roles=_csv(form.get("roles")), keywords=_csv(form.get("keywords")), min_score=int(score),
                              max_rank_per_run=int(cap))
    return []


def _llm_fields(prefix, cur, form, label):
    v = lambda k, d: _val(form, prefix + k, d)
    key_hint = (f"Stored key: {config.mask(cur.get('api_key', ''))}. Leave blank to keep it."
                if cur.get("api_key") else "Stored locally in config.json. Leave blank for local Ollama if not needed.")
    return (
        _inp(prefix + "base_url", f"{label} base URL", v("base_url", cur.get("base_url", "")), "url",
             placeholder="https://api.openai.com/v1…", autocomplete="off")
        + _inp(prefix + "api_key", f"{label} API key", "", "password", key_hint, "Paste API key…", "off")
        + _inp(prefix + "model", f"{label} model name", v("model", cur.get("model", "")),
               placeholder="e.g. gpt-4o-mini…", autocomplete="off")
    )


def llm_render(cfg, form):
    presets = "".join(
        f'<button type="button" data-preset-url="{_a(u)}" data-preset-model="{_a(m)}" data-preset-key="{_a(k)}">'
        f'Use {_e(name)}</button>'
        for name, u, m, k in _LLM_PRESETS
    )
    return (
        '<div class="preset-bar"><span class="meta">Quick fill any OpenAI-compatible provider, then paste your API key:</span>'
        f'{presets}</div>'
        + _llm_fields("", cfg["llm"]["default"], form, "Default")
    )


def llm_save(cfg, form):
    d = cfg["llm"]["default"]
    d.update(base_url=form.get("base_url", "").strip(), model=form.get("model", "").strip(),
             api_key=form.get("api_key", "").strip() or d["api_key"])
    if not d["base_url"] or not d["model"]:
        return ["Base URL and model are required."]
    ok, msg = _ping_once(cfg, d)
    return [] if ok else [f"Connection failed: {msg}"]


def _ping_once(cfg, cfg_llm):
    """Ping only connections not already verified; a success is remembered by hash (no key stored)."""
    pinged = cfg["onboarding"].setdefault("pinged", [])
    h = config.conn_hash(cfg_llm)
    if h in pinged:
        return True, "ok"
    ok, msg = llm.ping(cfg_llm)
    if ok:
        pinged.append(h)
    return ok, msg


_FEATURE_CARDS = {
    "extract": ("Job extraction",
                "Reads a pasted job post or URL and turns it into structured fields. Runs once per job you add manually "
                "(and for \"Clean up with AI\" on your CV).",
                "Load: light. One call, short output."),
    "rank": ("Job ranking",
             "Scores every new job against your CV. Runs automatically on each daily fetch, once per new job.",
             "Load: heaviest by volume. Many calls per day, up to 200 per fetch. A cheaper, faster model is a good fit."),
    "tailor": ("CV and cover letter tailoring",
               "Writes a tailored CV and cover letter for one job. Runs only when you click Tailor.",
               "Load: heavy per call. Long output, two documents, up to 2 attempts each. A stronger model gives better writing."),
    "qa": ("Application answers",
           "Answers application form questions and drafts an email. Runs only when you ask.",
           "Load: medium per call. Up to 3 calls: answers, salary estimate, email."),
}
_MODES = ("same", "model", "custom")


def _mode_of(over):
    return "custom" if over.get("base_url") or over.get("api_key") else "model" if over.get("model") else "same"


def models_render(cfg, form):
    feats, d = cfg["llm"]["features"], cfg["llm"]["default"]
    host = urlparse(d.get("base_url") or "").hostname or "unknown host"
    same = f"Use the same connection as step 3 ({d.get('model') or 'no model'} at {host})"
    labels = (same, "Same provider, different model", "Use a different model or provider")

    def radio(f, mode, label, cur):
        return (f'<label class="check"><input type="radio" name="{f}_mode" value="{mode}"'
                f'{" checked" if mode == cur else ""}> <span>{_e(label)}</span></label>')

    def card(f):
        title, purpose, load = _FEATURE_CARDS[f]
        cur = _val(form, f"{f}_mode", _mode_of(feats.get(f, {})))
        fields = _llm_fields(f + "_", feats.get(f, {}), form, title)
        return (f'<fieldset class="feature-card"><legend>{_e(title)}</legend><p>{_e(purpose)}</p>'
                f'<p class="meta">{_e(load)}</p>{"".join(radio(f, m, l, cur) for m, l in zip(_MODES, labels))}'
                f'<div class="override-fields">{fields}</div></fieldset>')

    return ("<p>Each feature uses your step 3 connection unless you pick something else here. "
            "Most users can click <strong>Save and continue</strong> right away.</p>"
            + "".join(card(f) for f in config.FEATURES))


def models_save(cfg, form):
    feats = cfg["llm"]["features"]
    errors = []
    for f in config.FEATURES:
        cur, mode = feats.get(f, {}), form.get(f"{f}_mode", "same")
        model = form.get(f"{f}_model", "").strip()
        if mode == "same":
            feats[f] = {}
            continue
        if not model:
            errors.append(f"{f}: model name is required.")
            continue
        feats[f] = {"model": model}
        if mode == "custom":
            feats[f].update(base_url=form.get(f"{f}_base_url", "").strip(),
                            api_key=form.get(f"{f}_api_key", "").strip() or cur.get("api_key", ""))
            feats[f] = {k: v for k, v in feats[f].items() if v}
    if errors:
        return errors
    seen = set()
    for f in config.FEATURES:
        eff = config.llm_for(cfg, f)
        key = tuple(sorted(eff.items()))
        if key in seen:
            continue
        seen.add(key)
        ok, msg = _ping_once(cfg, eff)
        if not ok:
            errors.append(f"{f}: Connection failed: {msg}")
    return errors


def sources_render(cfg, form):
    enabled = cfg["sources"].get("enabled", {})
    items = []
    for n, m in sources.SOURCES.items():
        on = f"src_{n}" in form if form else enabled.get(n, getattr(m, "DEFAULT_ENABLED", True))
        terms = (f'<a href="{_a(m.TOS_URL)}" target="_blank" rel="noopener">Terms</a>'
                 if getattr(m, "TOS_URL", "") else "")
        has_key_fields = bool(getattr(m, "KEY_FIELDS", ()))
        key_block = source_keys(cfg, n, m, embedded=True) if has_key_fields else ""
        items.append(
            f'<div class="source-item{" has-keys" if has_key_fields else ""}">'
            '<div class="source-item-head">'
            f'<label class="check"><input type="checkbox" name="src_{n}"{" checked" if on else ""}> '
            f'<span><strong>{_e(m.LABEL)}</strong> <small class="meta">{_e(m.TOS_NOTE)}</small></span></label>'
            f'<div class="source-item-links"><a href="{_a(m.HOME)}" target="_blank" rel="noopener">Site</a>{terms}</div>'
            f'</div>{key_block}</div>'
        )
    boxes = "".join(items)
    conn = CTX["server"].conn if "server" in CTX else None
    rows = db.watches(conn) if conn else []
    existing = "".join(f"<li>{_e(r['company'])} ({_e(r['kind'])}: {_e(r['board_id'])})</li>" for r in rows)
    return (
        f"<fieldset><legend>Public job boards</legend>{boxes}</fieldset>"
        + f'<h3>Optional: Watch a company careers page</h3><ul>{existing or "<li>None added yet</li>"}</ul>'
        + '<div class="form-grid">'
        + _inp("watch_company", "Company name", _val(form, "watch_company", ""), placeholder="e.g. Acme…", autocomplete="off")
        + _inp("watch_url", "Careers page URL", _val(form, "watch_url", ""), "url",
               "Greenhouse, Lever, Ashby, Workable, Recruitee, and Personio boards are detected automatically.",
               "https://boards.greenhouse.io/…", "off")
        + "</div>"
    )


def sources_save(cfg, form):
    for name, mod in sources.SOURCES.items():
        for field in getattr(mod, "KEY_FIELDS", ()):
            value = form.get(name + "_" + field, "")
            if not isinstance(value, str) or len(value) > 4096 or any(ord(c) < 32 or ord(c) == 127 for c in value):
                return ["Invalid API key"]
            if value.strip():
                cfg["sources"].setdefault("keys", {}).setdefault(name, {})[field] = value.strip()
    if any(f"src_{n}" in form and not sources.has_keys(cfg, n) for n in sources.SOURCES):
        return ["Add the API key first"]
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
    test = '<button type="submit" name="action" value="test">Send test message</button>' if telegram else ""
    return (
        "<p class=\"meta\">Optional daily digest notifications on Telegram. Create a bot via @BotFather, send it one message, or click Skip Telegram to use the web app only.</p>"
        + _inp("bot_token", "Bot token", "", "password",
               f"Stored: {config.mask(t['bot_token'])}" if t["bot_token"] else "", "123456:ABC-DEF…", "off")
        + _inp("chat_id", "Chat ID", _val(form, "chat_id", t["chat_id"]), placeholder="e.g. 123456789…", autocomplete="off")
        + _chk("enabled", "Enable daily Telegram digest notifications", "enabled" in form if form else t["enabled"])
        + f'<div class="actions">{test}<button type="submit" name="action" value="skip">Skip Telegram</button></div>'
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
        return [Notice(f"Test sent: {msg}")] if ok else [f"Test failed: {msg}"]
    enabled = "enabled" in form
    if enabled and not (token and chat):
        return ["Bot token and chat ID are required when enabled."]
    t.update(enabled=enabled, bot_token=token, chat_id=chat)
    return []


def pdf_render(cfg, form):
    ok, msg = render.pdf_available()
    if ok:
        return '<p class="notice-ok">PDF export is ready (WeasyPrint detected). Tailored CVs and cover letters will save as PDF and HTML.</p>'
    return (
        "<p class=\"notice\">PDF export is currently optional and unavailable on this machine. Documents will save as print-ready HTML instead.</p>"
        f"<pre>{_e(msg)}</pre>"
        "<p>To enable direct PDF files later, install Pango (<code>brew install pango</code> on macOS or <code>apt install libpango-1.0-0</code> on Debian/Ubuntu) and restart offerbound.</p>"
    )


def finish_render(cfg, form):
    return (
        '<div class="finish-summary"><p>Setup is complete. Clicking <strong>Finish and fetch jobs</strong> starts your first background fetch and ranking pass, then opens your Digest automatically.</p></div>'
    )


def finish_save(cfg, form):
    missing = [str(s) for s in range(1, len(STEPS)) if s not in cfg["onboarding"]["done_steps"]]
    if missing:
        return [f"Complete the remaining steps first: {', '.join(missing)}."]
    srv = CTX["server"]
    db.set_meta(srv.conn, "last_daily", datetime.now().isoformat())
    srv.enqueue_fetch(cfg)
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


def next_url(cfg, n, was_complete):
    """Where "Save and continue" goes: Settings when editing a finished setup, else the first unfinished step."""
    done = set(cfg["onboarding"]["done_steps"])
    last = len(STEPS)
    todo = [s for s in range(n + 1, last) if s not in done] + [s for s in range(1, n) if s not in done]
    if todo:
        return f"/onboarding/{todo[0]}"
    if last not in done:
        return f"/onboarding/{last}"
    return "/?first=1" if n == last else "/settings" if was_complete else "/"


def page(cfg, n, token, form=None, errors=(), nav=None):
    slug, title, render_step, _ = STEPS[n - 1]
    done = set(cfg["onboarding"]["done_steps"])
    incomplete = config.first_incomplete_step(cfg) is not None
    step_nav = "".join(
        f'<li><a href="/onboarding/{i}"'
        f'{" aria-current=\"step\"" if i == n else ""}'
        f'{" class=\"is-done\"" if i in done and i != n else ""}>'
        f'{i}. {_e(t)}{" ✓" if i in done else ""}</a></li>'
        for i, (_, t, _, _) in enumerate(STEPS, 1)
    )
    progress = "".join(
        f'<span class="step-seg{" is-current" if i == n else (" is-done" if i in done else "")}"></span>'
        for i in range(1, len(STEPS) + 1)
    )
    msgs = "".join(
        f'<p class="notice-ok" role="status">{_e(m)}</p>' if isinstance(m, Notice)
        else f'<p class="error" role="alert">{_e(m)}</p>'
        for m in errors
    )
    back = "" if incomplete else '<p><a class="btn-ghost" href="/settings">← Back to Settings</a></p>'
    enc = ' enctype="multipart/form-data"' if slug == "you" else ""
    label = "Finish and fetch jobs" if slug == "finish" else "Save and continue" if incomplete else "Save and return to Settings"
    poll = f' data-poll-task="{_a(form["_cleanup_task"])}" data-cleanup' if form and form.get("_cleanup_task") else ""
    cleanup_error = '<p id="cleanup-error" class="error" role="alert" hidden></p>' if poll else ""
    body = (
        '<div class="wizard-shell">'
        f'{back}<div class="step-progress" aria-hidden="true">{progress}</div>'
        f'<nav aria-label="Setup steps"><ol class="steps">{step_nav}</ol></nav>'
        f'<div class="wizard-head"><span class="meta tnum">Step {n} of {len(STEPS)}</span><h2>{_e(title)}</h2></div>{msgs}'
        f'<form method="post" action="/onboarding/{n}" class="wizard-form"{enc}{poll}><input type="hidden" name="ob_token" value="{_a(token)}">'
        f'{cleanup_error}{render_step(cfg, form)}'
        f'<div class="wizard-foot"><button type="submit" class="btn-primary">{label}</button></div></form></div>'
    )
    topbar = "" if incomplete else (
        '<header class="page-topbar">'
        f'<div class="topbar-left"><h1>Setup · {_e(title)}</h1><span class="topbar-sub tnum">Step {n} of {len(STEPS)}</span></div>'
        '<div class="topbar-right"><a class="btn-ghost" href="/settings">← Settings</a></div></header>'
    )
    return layout(f"setup {n}/{len(STEPS)}", body, token, current="settings", sub=title,
                  onboarding_mode=incomplete, nav=nav, topbar=topbar)
