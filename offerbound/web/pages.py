import json
from datetime import datetime, timezone
from html import escape
from urllib.parse import urlparse

from .. import config
from ..sources import SOURCES

_LANES = {"remote": "Global Remote", "relocation": "Relocation"}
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
document.addEventListener('click',function(e){
var p=e.target.closest('button[data-preset-url]');
if(p){var f=p.closest('form');if(!f)return;
var u=f.querySelector('input[name="base_url"]'),m=f.querySelector('input[name="model"]'),k=f.querySelector('input[name="api_key"]');
if(u)u.value=p.dataset.presetUrl;if(m)m.value=p.dataset.presetModel||'';if(k&&p.dataset.presetKey&&!k.value)k.value=p.dataset.presetKey;return}
var b=e.target.closest('button[data-api]');if(!b)return;
call(b.dataset.api,JSON.parse(b.dataset.body||'{}'),b)});
document.addEventListener('change',function(e){var c=e.target.closest('input[data-api]');if(!c)return;
var body=JSON.parse(c.dataset.body||'{}');body.enabled=c.checked;call(c.dataset.api,body,c)});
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
    if source in SOURCES:
        return SOURCES[source].LABEL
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


def layout(title, body, token, current="", sub="", onboarding_mode=False):
    if onboarding_mode:
        nav_html = '<div class="meta">Guided setup</div>'
    else:
        items = "".join(
            f'<a href="{h}" aria-current="page">{n}</a>' if n == current else f'<a href="{h}">{n}</a>'
            for n, h in _NAV
        )
        nav_html = f'<nav aria-label="Primary">{items}</nav>'
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="theme-color" content="#1a1e1d">'
        f'<meta name="ob-token" content="{_a(token)}"><title>offerbound {_e(title)}</title>'
        '<link rel="stylesheet" href="/static/style.css"></head><body>'
        '<a class="skip-link" href="#main-content">Skip to content</a>'
        f'<header><div class="header-inner"><div class="brand-block"><h1>offerbound {_e(title)}</h1>'
        f'<div class="meta">{_e(sub)}</div></div>{nav_html}</div></header>'
        f'<main id="main-content"><div id="live-status" class="status-bar" role="status" aria-live="polite" hidden></div>'
        f'{body}</main><script>{_JS}</script></body></html>'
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
    add = ('<details class="add-job"><summary>Add a job</summary><form data-api="/api/add">'
           '<label>Job URL<input type="url" name="url"></label>'
           '<label>Or paste the job text<textarea name="text" rows="4"></textarea></label>'
           '<button type="submit">add</button></form></details>')
    return layout(title, f"{note}{add}<h2>{_e(window_label)}</h2>{cards}", token, current=title,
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


def _run_cells(r):
    if not r:
        return "<td>never</td><td></td>"
    result = f'<span class="chip chip-err">{_e(r["error"])}</span>' if r["error"] else f'{r["count"]} jobs'
    return f"<td>{local_time(r['ran_at'])}</td><td>{result}</td>"


def _toggle(api, body, on, label):
    return (f'<input type="checkbox" aria-label="{_a(label)}" data-api="{api}" data-body="{_a(json.dumps(body))}"'
            f'{" checked" if on else ""}>')


def sources(cfg, runs, watches, token=""):
    enabled = cfg["sources"].get("enabled", {})
    boards = "".join(
        f'<tr><td><a href="{_a(m.HOME)}" target="_blank" rel="noopener">{_e(m.LABEL)}</a></td>'
        f'<td class="meta">{_e(m.TOS_NOTE)}</td>{_run_cells(runs.get(n))}'
        f'<td>{_toggle("/api/source/toggle", {"name": n}, enabled.get(n, True), "enable " + m.LABEL)}</td></tr>'
        for n, m in SOURCES.items()
    )
    feeds = "".join(
        f'<tr><td>{_e(f.get("label") or f["url"])}</td><td class="meta">{_e(f["url"])}</td>'
        f'{_run_cells(runs.get("feed:" + f["url"]))}<td>{_btn("remove", "/api/feed/remove", {"url": f["url"]})}</td></tr>'
        for f in cfg["sources"].get("feeds", [])
    ) or "<tr><td colspan=5>none yet</td></tr>"
    watched = "".join(
        f'<tr><td>{_e(w["company"])}</td><td class="meta">{_e(w["career_url"])}</td><td>{_e(w["kind"])}</td>'
        f'{_run_cells(runs.get("watch:" + w["company"]))}'
        f'<td>{_toggle("/api/watch/toggle", {"id": w["id"]}, w["enabled"], "enable " + w["company"])}'
        f'{_btn("remove", "/api/watch/remove", {"id": w["id"]})}</td></tr>'
        for w in watches
    ) or "<tr><td colspan=6>none yet</td></tr>"
    body = (
        "<h2>Job boards</h2><table><tr><th>source</th><th>terms</th><th>last run</th><th>result</th><th>on</th></tr>"
        f"{boards}</table>{_btn('fetch now', '/api/fetch', {}, 'primary')}"
        "<h2>Your feeds</h2><table><tr><th>label</th><th>url</th><th>last run</th><th>result</th><th></th></tr>"
        f"{feeds}</table>"
        '<form data-api="/api/feed/add"><label>Feed URL<input type="url" name="url" required></label>'
        '<label>Label<input type="text" name="label"></label><button type="submit">add feed</button></form>'
        "<h2>Watched companies</h2><table><tr><th>company</th><th>careers page</th><th>kind</th><th>last run</th>"
        f"<th>result</th><th></th></tr>{watched}</table>"
        '<form data-api="/api/watch/add"><label>Company<input type="text" name="company" required></label>'
        '<label>Careers page URL<input type="url" name="career_url" required>'
        '<small class="meta">Greenhouse, Lever, Ashby and similar boards are detected automatically</small></label>'
        '<button type="submit">watch</button></form>'
    )
    return layout("sources", body, token, current="sources")
