import json
from datetime import datetime, timezone
from html import escape
from urllib.parse import urlparse

from .. import db, config, sources

_LANES = {"remote": "Global Remote", "relocation": "Relocation", "remote_id": "Remote ID"}
_ELIG = {"confirmed": ("Confirmed", "chip-ok"), "likely": ("Likely", "chip-warn"), "unclear": ("Unclear", "chip-muted"),
         "ineligible": ("Ineligible", "chip-err")}
_NAV = (("digest", "/"), ("all", "/all"), ("applied", "/applied"), ("sources", "/sources"), ("settings", "/settings"))
_STAGES = ("applied", "screening", "offer", "rejected")

_JS = """
var tok=document.querySelector('meta[name=ob-token]').content;
function call(api,body,b){b.disabled=true;var old=b.textContent;b.textContent='working';
fetch(api,{method:'POST',headers:{'Content-Type':'application/json','X-OB-Token':tok},body:JSON.stringify(body)})
.then(function(r){return r.json()}).then(function(j){
if(j.error){b.textContent='failed: '+j.error;return}
if(j.queued){return poll(j.task,b)}location.reload()})
.catch(function(){b.textContent='failed'})}
function poll(id,b){fetch('/api/task/'+id).then(function(r){return r.json()}).then(function(t){
if(t.state==='done'){b.textContent='done';location.reload()}
else if(t.state==='error'){b.textContent='failed: '+t.error}
else setTimeout(function(){poll(id,b)},1000)})}
document.addEventListener('click',function(e){var b=e.target.closest('button[data-api]');if(!b)return;
call(b.dataset.api,JSON.parse(b.dataset.body||'{}'),b)});
document.addEventListener('submit',function(e){var f=e.target.closest('form[data-api]');if(!f)return;e.preventDefault();
var body={};new FormData(f).forEach(function(v,k){body[k]=v});call(f.dataset.api,body,f.querySelector('button'))});
"""


def _a(v):
    return escape(str(v or ""), quote=True)


def _e(v):
    return escape(str(v or ""), quote=False)


def local_time(iso):
    try:
        dt = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone().strftime("%Y-%m-%d %H:%M")


def source_label(source, cfg=None):
    source = source or ""
    if source in sources.SOURCES:
        return sources.SOURCES[source].LABEL
    if source.startswith("watch:"):
        return "Company site"
    if source == "manual":
        return "Manual"
    if source.startswith("feed:"):
        url = source[5:]
        for f in (cfg or {}).get("sources", {}).get("feeds", []):
            if f.get("url") == url and f.get("label"):
                return f["label"]
        return urlparse(url).hostname or url
    return source or "Unknown"


def layout(title, body, token, current="", sub=""):
    nav = "".join(f"<strong>{n}</strong>" if n == current else f'<a href="{h}">{n}</a>' for n, h in _NAV)
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<meta name="ob-token" content="{_a(token)}"><title>offerbound {_e(title)}</title>'
        '<link rel="stylesheet" href="/static/style.css"></head><body>'
        '<a class="skip-link" href="#main-content">Skip to content</a>'
        f'<header><div class="header-inner"><div class="brand-block"><h1>offerbound {_e(title)}</h1>'
        f'<div class="meta">{_e(sub)}</div></div><nav aria-label="Primary">{nav}</nav></div></header>'
        f'<main id="main-content">{body}</main><script>{_JS}</script></body></html>'
    )


def _btn(label, api, body, cls=""):
    return (f'<button type="button" class="{cls}" data-api="{api}" data-body="{_a(json.dumps(body))}">'
            f"{_e(label)}</button>")


def _chips(row):
    chips = []
    elig = (row["eligibility"] or "").lower()
    if elig in _ELIG:
        label, cls = _ELIG[elig]
        chips.append(f'<span class="chip {cls}">{label}</span>')
    if row["salary_text"]:
        chips.append(f'<span class="chip chip-sal">{_e(row["salary_text"])}</span>')
    if row["lane"]:
        chips.append(f'<span class="chip chip-lane">{_e(_LANES.get(row["lane"], row["lane"]))}</span>')
    if row["sponsor_signal"]:
        chips.append(f'<span class="chip chip-muted">Sponsor: {_e(row["sponsor_signal"])}</span>')
    return f'<div class="signal-chips">{"".join(chips)}</div>' if chips else ""


def _status_buttons(row, statuses):
    return [_btn(s, "/api/status", {"id": row["id"], "status": s}, f"stage-btn-{s}") for s in statuses if s != row["status"]]


def card(row, cfg=None, applied_page=False):
    score = row["score"]
    high = score is not None and score >= 75
    cls = f'card stage-{row["status"]}' if applied_page else ("card job-card high" if high else "card job-card")
    score_html = f'<span class="score{" score-high" if high else ""}">{"unranked" if score is None else score}</span>'
    link = row["source_url"] or row["url"]
    via = f"via {_e(source_label(row['source'], cfg))}"
    if link:
        via = f'<a href="{_a(link)}" target="_blank" rel="noopener">{via}</a>'
    tags = [f'id {row["id"]}', via, f'status {_e(row["status"])}']
    if row["posted_at"] and local_time(row["posted_at"]):
        tags.append("posted " + local_time(row["posted_at"]))
    if applied_page and row["applied_at"]:
        tags.append("applied " + local_time(row["applied_at"]))
    actions = [f'<a href="/job/{row["id"]}">detail</a>']
    if row["url"]:
        actions.append(f'<a href="{_a(row["url"])}" target="_blank" rel="noopener">posting</a>')
    actions.append(_btn("tailor", "/api/tailor", {"id": row["id"]}, "primary"))
    actions += _status_buttons(row, _STAGES if applied_page else ("shortlist", "applied", "rejected"))
    reason = f'<div class="reason">{_e(row["reason"])}</div>' if row["reason"] else ""
    evidence = f'<div class="evidence">evidence: {_e(row["evidence"])}</div>' if row["evidence"] else ""
    loc = f' . {_e(row["location"])}' if row["location"] else ""
    return (
        f'<article class="{cls}"><div class="row"><span class="title">{_e(row["title"])}</span>{score_html}</div>'
        f'<div class="company">{_e(row["company"])}{loc}</div>{_chips(row)}{reason}{evidence}'
        f'<div class="card-foot"><div class="tags">{" . ".join(tags)}</div>'
        f'<div class="actions">{"".join(actions)}</div></div></article>'
    )


def digest(rows, window_label, cfg=None, token="", title="digest", notice=""):
    cards = "".join(card(r, cfg) for r in rows) or '<div class="empty-state"><p>Nothing to show.</p></div>'
    note = f'<p class="notice">{_e(notice)}</p>' if notice else ""
    return layout(title, f"{note}<h2>{_e(window_label)}</h2>{cards}", token, current=title,
                  sub=f"{len(rows)} jobs, {window_label}")


def applied(rows, cfg=None, token=""):
    cards = "".join(card(r, cfg, applied_page=True) for r in rows) or '<div class="empty-state"><p>No applications yet.</p></div>'
    counts = " . ".join(f"{sum(r['status'] == s for r in rows)} {s}" for s in ("applied", "screening", "offer"))
    return layout("applied", f"<h2>Applied</h2>{cards}", token, current="applied", sub=counts)


def job(row, cfg=None, token="", files=()):
    notes = json.loads(row["notes"] or "[]")
    notes_html = "".join(f"<li><span class=\"meta\">{local_time(n['at'])}</span> {_e(n['text'])}</li>" for n in notes)
    files_html = "".join(f'<li><a href="{_a(u)}">{_e(u.rsplit("/", 1)[-1])}</a></li>' for u in files)
    body = (
        card(row, cfg)
        + f'<h2>Description</h2><pre class="desc">{_e(row["description"]) or "(none)"}</pre>'
        + f'<h2>Files</h2><ul>{files_html or "<li>none yet</li>"}</ul>'
        + f'<h2>Notes</h2><ul class="notes">{notes_html}</ul>'
        + f'<form data-api="/api/note"><input type="hidden" name="id" value="{row["id"]}">'
        '<textarea name="text" rows="2" required aria-label="Note"></textarea><button type="submit">add note</button></form>'
        + f'<h2>Form answers</h2><form data-api="/api/qa"><input type="hidden" name="id" value="{row["id"]}">'
        '<textarea name="questions" rows="6" required aria-label="Questions" placeholder="One question per line"></textarea>'
        '<button type="submit">answer</button></form>'
    )
    return layout(f"job {row['id']}", body, token, sub=f"{row['title']} at {row['company']}")


def _masked_llm(cfg):
    rows = [("default", cfg["llm"]["default"])] + [(f, v) for f, v in cfg["llm"]["features"].items() if v]
    return "".join(
        f"<tr><td>{_e(name)}</td><td>{_e(v.get('base_url', ''))}</td><td>{_e(v.get('model', ''))}</td>"
        f"<td>{_e(config.mask(v.get('api_key', '')))}</td></tr>"
        for name, v in rows
    )


def settings(cfg, token=""):
    from . import onboarding

    done = set(cfg["onboarding"]["done_steps"])
    steps = "".join(f'<li><a href="/onboarding/{i}">{_e(t)}</a>{" ✓" if i in done else ""}</li>'
                    for i, (_, t, _, _) in enumerate(onboarding.STEPS, 1))
    body = (
        f'<h2>Setup steps</h2><ol class="steps">{steps}</ol>'
        "<h2>LLM</h2><table><tr><th>scope</th><th>base_url</th><th>model</th><th>api_key</th></tr>"
        f"{_masked_llm(cfg)}</table>"
        f'<h2>Profile</h2><pre>{_e(json.dumps(cfg["profile"], indent=2))}</pre>'
        f'<h2>Preferences</h2><pre>{_e(json.dumps(cfg["preferences"], indent=2))}</pre>'
    )
    return layout("settings", body, token, current="settings")


def sources_page(runs, cfg, token=""):
    enabled = cfg["sources"].get("enabled", {})
    names = [(n, m.LABEL) for n, m in sources.SOURCES.items()] + \
            [("feed:" + f["url"], f.get("label") or f["url"]) for f in cfg["sources"].get("feeds", [])]
    rows = ""
    for name, label in names:
        r = runs.get(name)
        last = f"{local_time(r['ran_at'])} . {'ok' if r['ok'] else 'failed'} . {r['count']}" + (
            f" . {_e(r['error'])}" if r["error"] else "") if r else "never"
        rows += f"<tr><td>{_e(label)}</td><td>{'on' if enabled.get(name, True) else 'off'}</td><td>{last}</td></tr>"
    body = f"<h2>Sources</h2><table><tr><th>source</th><th>enabled</th><th>last run</th></tr>{rows}</table>" + \
        _btn("fetch now", "/api/fetch", {}, "primary")
    return layout("sources", body, token, current="sources")
