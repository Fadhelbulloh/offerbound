import json
from datetime import datetime, timezone
from html import escape
from urllib.parse import urlencode, urlparse

from .. import config, db, paths
from ..sources import SOURCES

_LANES = {"remote": "Global Remote", "relocation": "Relocation", "local": "Local"}
_ELIG = {
    "confirmed": ("Confirmed", "chip-ok"),
    "likely": ("Likely", "chip-warn"),
    "unclear": ("Unclear", "chip-muted"),
    "ineligible": ("Ineligible", "chip-err"),
}
_NAV = (
    ("digest", "Digest", "/"),
    ("all", "All Jobs", "/all"),
    ("applied", "Applied", "/applied"),
    ("sources", "Sources", "/sources"),
    ("settings", "Settings", "/settings"),
)
_STAGES = ("applied", "screening", "offer", "rejected")
_STATUS_LABELS = {
    "new": "Move to New",
    "shortlist": "Shortlist",
    "applied": "Mark Applied",
    "screening": "Screening",
    "offer": "Offer",
    "rejected": "Reject",
}
_FILE_LABELS = {
    "cv.pdf": "Tailored CV (PDF)",
    "cv.html": "Tailored CV (HTML)",
    "cv.md": "Tailored CV (Markdown)",
    "cover.pdf": "Cover Letter (PDF)",
    "cover.html": "Cover Letter (HTML)",
    "cover.md": "Cover Letter (Markdown)",
    "qa.html": "Application Q&A (HTML)",
}
_DAYS_OPTIONS = (("1", "Last 24 hours"), ("7", "Last 7 days"), ("30", "Last 30 days"), ("90", "Last 90 days"), ("all", "All time"))
_PAGE_SIZE = 25

_JS = """
(function(){
var meta=document.querySelector('meta[name=ob-token]');
var tok=meta?meta.content:'';
var bar=document.getElementById('live-status');
function announce(msg,kind,links){
  if(!bar)return;
  bar.className='status-bar'+(kind?' '+kind:'');
  bar.textContent='';
  var sp=document.createElement('span');
  sp.textContent=msg;
  bar.appendChild(sp);
  if(links&&links.length){
    var wrap=document.createElement('span');
    links.forEach(function(item){
      if(!item||!item.href)return;
      var a=document.createElement('a');
      a.href=item.href;
      a.textContent=item.label;
      if(item.blank){a.target='_blank';a.rel='noopener';}
      wrap.appendChild(a);
    });
    bar.appendChild(wrap);
  }
  bar.hidden=false;
}
function outLink(u,label){
  return (typeof u==='string'&&u.indexOf('/out/')===0)?{href:u,label:label,blank:true}:null;
}
function doneLinks(res,jobId){
  var links=[];
  if(res){
    if(res.cv)links.push(outLink(res.cv,'Open CV'));
    if(res.cover)links.push(outLink(res.cover,'Open Cover Letter'));
    if(res.path)links.push(outLink(res.path,'Open Q&A'));
  }
  if(jobId)links.push({href:'/job/'+encodeURIComponent(jobId),label:'View Job',blank:false});
  return links.filter(Boolean);
}
function poll(id,b,old,api,body){
  fetch('/api/task/'+id).then(function(r){return r.json()}).then(function(t){
    if(t.state==='done'){
      if(api==='/api/add'&&t.result&&t.result.id){location.href='/job/'+encodeURIComponent(t.result.id);return;}
      if(api==='/api/tailor'&&location.pathname.indexOf('/job/')!==0){
        if(b){b.disabled=false;b.textContent='Tailored ✓';}
        announce('Tailored documents ready:','is-ok',doneLinks(t.result,body&&body.id));
        return;
      }
      location.reload();
    }else if(t.state==='error'||t.state==='cancelled'){
      if(b){b.disabled=false;b.textContent=old;}
      announce(t.state==='cancelled'?'Cancelled.':'Action failed: '+String(t.error||'unknown error'),t.state==='cancelled'?'':'is-err');
    }else{
      setTimeout(function(){poll(id,b,old,api,body)},1000);
    }
  }).catch(function(){
    if(b){b.disabled=false;b.textContent=old;}
    announce('Lost connection to local server. Check terminal and retry.','is-err');
  });
}
function call(api,body,b){
  var old=b?b.textContent:'';
  if(b){b.disabled=true;b.textContent='Working…';}
  announce('Working…','');
  fetch(api,{method:'POST',headers:{'Content-Type':'application/json','X-OB-Token':tok},body:JSON.stringify(body)})
  .then(function(r){return r.json()}).then(function(j){
    if(j.error){
      if(b){b.disabled=false;b.textContent=old;}
      announce('Could not complete action: '+String(j.error),'is-err');
      return;
    }
    if(j.queued){pollTasks();return poll(j.task,b,old,api,body);}
    if(api==='/api/add'&&j.id){location.href='/job/'+encodeURIComponent(j.id);return;}
    location.reload();
  }).catch(function(){
    if(b){b.disabled=false;b.textContent=old;}
    announce('Request failed. Make sure offerbound is still running.','is-err');
  });
}
document.addEventListener('click',function(e){
  var saveKeys=e.target.closest('button[data-source-keys]');
  if(saveKeys){
    var fields=saveKeys.closest('[data-source-key-fields]'),keyBody={name:saveKeys.dataset.sourceKeys};
    fields.querySelectorAll('input[type="password"]').forEach(function(input){keyBody[input.name.slice(keyBody.name.length+1)]=input.value;});
    call('/api/source/keys',keyBody,saveKeys);
    return;
  }
  var add=e.target.closest('.row-add');
  if(add){
    var fs=add.closest('[data-rows]'),tpl=fs.querySelector('template');
    var node=tpl.content.firstElementChild.cloneNode(true);
    fs.insertBefore(node,tpl);
    node.querySelector('input').focus();
    return;
  }
  var rm=e.target.closest('.row-remove');
  if(rm){
    var box=rm.closest('[data-rows]'),item=rm.closest('.row-item');
    var items=box.querySelectorAll(':scope > .row-item');
    if(items.length>1){
      var next=item.nextElementSibling&&item.nextElementSibling.classList.contains('row-item')?item.nextElementSibling:item.previousElementSibling;
      item.remove();
      (next&&next.querySelector('input')||box.querySelector('.row-add')).focus();
    }else{item.querySelector('input').value='';item.querySelector('input').focus();}
    return;
  }
  var p=e.target.closest('button[data-preset-url]');
  if(p){
    var f=p.closest('form');if(!f)return;
    var u=f.querySelector('input[name="base_url"]'),m=f.querySelector('input[name="model"]'),k=f.querySelector('input[name="api_key"]');
    if(u)u.value=p.dataset.presetUrl;
    if(m)m.value=p.dataset.presetModel||'';
    if(k&&p.dataset.presetKey&&!k.value)k.value=p.dataset.presetKey;
    announce('Filled '+p.textContent.replace(/^Use\\s+/,'')+' defaults. Add your API key and save.','is-ok');
    return;
  }
  var b=e.target.closest('button[data-api]');
  if(!b)return;
  if(b.dataset.confirm&&!window.confirm(b.dataset.confirm))return;
  call(b.dataset.api,JSON.parse(b.dataset.body||'{}'),b);
});
document.addEventListener('change',function(e){
  var c=e.target.closest('input[data-api]');
  if(!c)return;
  var body=JSON.parse(c.dataset.body||'{}');
  body.enabled=c.checked;
  c.disabled=true;
  fetch(c.dataset.api,{method:'POST',headers:{'Content-Type':'application/json','X-OB-Token':tok},body:JSON.stringify(body)})
  .then(function(r){return r.json()}).then(function(j){
    c.disabled=false;
    if(j.error){c.checked=!c.checked;announce('Could not update source: '+String(j.error),'is-err');return;}
    announce('Saved source setting.','is-ok');
  }).catch(function(){
    c.disabled=false;c.checked=!c.checked;
    announce('Could not save source setting.','is-err');
  });
});
document.addEventListener('submit',function(e){
  var f=e.target.closest('form[data-api]');
  if(!f)return;
  e.preventDefault();
  var body={};
  new FormData(f).forEach(function(v,k){body[k]=v});
  call(f.dataset.api,body,f.querySelector('button[type="submit"],button'));
});
var firstNotice=document.querySelector('[data-poll-task]');
if(firstNotice&&firstNotice.dataset.pollTask){
  (function waitFirst(tid,tries,errs){
    if(!firstNotice.hasAttribute('data-cleanup')&&(tries>120||errs>3))return;
    fetch('/api/task/'+encodeURIComponent(tid)).then(function(r){
      if(!r.ok)throw new Error('status');
      return r.json();
    }).then(function(t){
      if(firstNotice.hasAttribute('data-cleanup')){
        document.getElementById('cleanup-error').hidden=true;
        if(t.state==='done'){
          firstNotice.querySelector('textarea[name="cv_text"]').value=t.result.cv_markdown;
          announce('Cleaned up with AI. Review the Markdown, then click Save.','is-ok');
          return;
        }
        if(t.state==='error'||t.state==='cancelled'){
          var err=document.getElementById('cleanup-error');
          err.textContent=t.state==='cancelled'?'Clean-up cancelled.':String(t.error||'AI clean-up failed');
          err.hidden=false;
          return;
        }
      }else if(t.state==='done'||t.state==='error'||t.state==='cancelled'){location.href='/';return;}
      if(t.state)setTimeout(function(){waitFirst(tid,tries+1,0)},1500);
    }).catch(function(){
      if(firstNotice.hasAttribute('data-cleanup')){
        var err=document.getElementById('cleanup-error');
        err.textContent='Lost connection to local server. Waiting to reconnect…';
        err.hidden=false;
      }
      setTimeout(function(){waitFirst(tid,tries+1,errs+1)},2000);
    });
  })(firstNotice.dataset.pollTask,0,0);
}
var tb=document.getElementById('task-bar');
function fmtElapsed(s){return s>=60?Math.floor(s/60)+'m '+(s%60)+'s':s+'s';}
function taskLine(t){
  var li=document.createElement('li');
  li.className='task task-'+t.state;
  var txt=document.createElement('span');
  var bits=[t.label];
  if(t.state==='running'){
    bits.unshift('Running:');
    if(t.feature)bits.push(t.feature+' on '+(t.model||'?')+(t.host?' @ '+t.host:''));
    if(t.progress)bits.push(t.progress);
    if(t.elapsed!=null)bits.push(fmtElapsed(t.elapsed));
  }else if(t.state==='queued'){bits.unshift('Queued:');}
  else if(t.state==='done'){bits.unshift('Done:');if(t.elapsed!=null)bits.push(fmtElapsed(t.elapsed));}
  else if(t.state==='error'){bits.unshift('Failed:');bits.push(String(t.error||'unknown error'));}
  else if(t.state==='cancelled'){bits.unshift('Cancelled:');}
  txt.textContent=bits.join(' · ');
  li.appendChild(txt);
  if(t.state==='done'){
    doneLinks(t.result,t.kind==='add'?t.result&&t.result.id:t.kind==='cleanup'?null:t.job).forEach(function(l){
      var a=document.createElement('a');a.href=l.href;a.textContent=l.label;
      if(l.blank){a.target='_blank';a.rel='noopener';}
      li.appendChild(a);
    });
  }
  if(t.state==='queued'||t.state==='running'){
    var c=document.createElement('button');
    c.type='button';c.textContent='Cancel';c.className='task-cancel';
    c.setAttribute('aria-label','Cancel '+t.label);
    c.onclick=function(){
      c.disabled=true;
      fetch('/api/task/'+encodeURIComponent(t.id)+'/cancel',{method:'POST',headers:{'Content-Type':'application/json','X-OB-Token':tok},body:'{}'}).then(pollTasks);
    };
    li.appendChild(c);
  }
  return li;
}
var tasksTimer=null,lastTasks='';
function pollTasks(){
  clearTimeout(tasksTimer);
  if(!tb||document.hidden)return;
  fetch('/api/tasks').then(function(r){return r.json()}).then(function(j){
    var list=j.tasks||[];
    var active=list.some(function(t){return t.state==='queued'||t.state==='running'});
    var key=JSON.stringify(list);
    if(key!==lastTasks){
      lastTasks=key;
      tb.textContent='';
      if(list.length){
        var ul=document.createElement('ul');
        list.forEach(function(t){ul.appendChild(taskLine(t))});
        tb.appendChild(ul);
      }
      tb.hidden=!list.length;
      tb.classList.toggle('is-active',active);
    }
    tasksTimer=setTimeout(pollTasks,active?2000:15000);
  }).catch(function(){tasksTimer=setTimeout(pollTasks,15000)});
}
document.addEventListener('visibilitychange',function(){if(document.hidden)clearTimeout(tasksTimer);else pollTasks();});
pollTasks();
var fd=document.querySelector('details.filter-disclosure');
if(fd&&window.innerWidth<=860&&fd.dataset.hasFilters==='0')fd.removeAttribute('open');
})();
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
            f'<a href="{h}" aria-current="page">{label}</a>' if key == current else f'<a href="{h}">{label}</a>'
            for key, label, h in _NAV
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
        f'{body}</main><div id="task-bar" class="task-bar" role="status" aria-live="polite" hidden></div>'
        f'<script>{_JS}</script></body></html>'
    )


def _btn(label, api, body, cls="", confirm=""):
    cf = f' data-confirm="{_a(confirm)}"' if confirm else ""
    c = f' class="{cls}"' if cls else ""
    return (
        f'<button type="button"{c} data-api="{api}" data-body="{_a(json.dumps(body))}"{cf}>'
        f"{_e(label)}</button>"
    )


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
    return [
        _btn(_STATUS_LABELS.get(s, s.title()), "/api/status", {"id": row["id"], "status": s}, f"stage-btn-{s}")
        for s in statuses if s != row["status"]
    ]


def card(row, cfg=None, applied_page=False, detail_page=False):
    score = row["score"]
    high = score is not None and score >= 75
    stage_cls = f' stage-{row["status"]}' if row["status"] in ("shortlist", "applied", "screening", "offer", "rejected") else ""
    cls = f"card{stage_cls}" if applied_page else (f"card job-card high{stage_cls}" if high else f"card job-card{stage_cls}")
    score_html = f'<span class="score{" score-high" if high else ""}">{"unranked" if score is None else score}</span>'
    link = row["source_url"] or row["url"]
    via = f"via {_e(source_label(row['source'], cfg))}"
    if link:
        via = f'<a href="{_a(link)}" target="_blank" rel="noopener">{via}</a>'
    tags = [f'#{row["id"]}', via, f'status: {_e(row["status"])}']
    if "unavailable" in row.keys() and row["unavailable"]:
        tags.append("No longer available" if row["unavailable"] == 1 else "Availability unconfirmed")
    if row["posted_at"] and local_time(row["posted_at"]):
        tags.append("posted " + local_time(row["posted_at"]))
    if applied_page and row["applied_at"]:
        tags.append("applied " + local_time(row["applied_at"]))
    actions = []
    if not detail_page:
        actions.append(f'<a href="/job/{row["id"]}">View Details</a>')
    if row["url"]:
        actions.append(f'<a href="{_a(row["url"])}" target="_blank" rel="noopener">Open Posting</a>')
    actions.append(_btn("Tailor CV", "/api/tailor", {"id": row["id"]}, "primary"))
    if detail_page:
        target_statuses = db.STATUSES
    elif applied_page:
        target_statuses = _STAGES
    else:
        target_statuses = ("shortlist", "applied", "rejected")
    actions += _status_buttons(row, target_statuses)
    reason = f'<div class="reason">{_e(row["reason"])}</div>' if row["reason"] else ""
    evidence = f'<div class="evidence">Evidence: {_e(row["evidence"])}</div>' if row["evidence"] else ""
    loc = f' · {_e(row["location"])}' if row["location"] else ""
    title_html = _e(row["title"]) if detail_page else f'<a href="/job/{row["id"]}">{_e(row["title"])}</a>'
    return (
        f'<article class="{cls}"><div class="row"><span class="title">{title_html}</span>{score_html}</div>'
        f'<div class="company">{_e(row["company"])}{loc}</div>{_chips(row)}{reason}{evidence}'
        f'<div class="card-foot"><div class="tags">{" · ".join(tags)}</div>'
        f'<div class="actions">{"".join(actions)}</div></div></article>'
    )


def _add_job_box():
    return (
        '<details class="disclosure add-job"><summary>Add a job manually (URL or pasted description)</summary>'
        '<form data-api="/api/add">'
        '<label>Public job URL (optional)<input type="url" name="url" placeholder="https://boards.greenhouse.io/…" autocomplete="off">'
        '<small class="meta">For LinkedIn or Wellfound roles, leave URL blank or include it alongside the pasted posting text below (those sites block automated fetching).</small></label>'
        '<label>Or paste the full job posting text<textarea name="text" rows="5" placeholder="Paste role title, company, and requirements…"></textarea></label>'
        '<button type="submit" class="primary">Add Job</button></form></details>'
    )


def digest(rows, window_label, cfg=None, token="", title="digest", notice="", shortlist_count=0, poll_task=None, nav=None, selected_id=None):
    empty = (
        '<div class="empty-state">'
        '<p>No new jobs matched your digest score threshold in the last 24 hours.</p>'
        '<div class="actions">'
        f'{_btn("Fetch Jobs Now", "/api/fetch", {}, "primary")}'
        '<a href="/all">Browse All Jobs</a>'
        '<a href="/onboarding/2">Adjust Preferences</a>'
        '</div></div>'
    )
    cards = "".join(card(r, cfg) for r in rows) or empty
    poll_attr = f' data-poll-task="{_a(poll_task)}"' if poll_task else ""
    note = f'<p class="notice" role="status"{poll_attr}>{_e(notice)}</p>' if notice else ""
    shortlist_link = (
        f'<a class="btn" href="/all?status=shortlist">Shortlisted ({shortlist_count})</a>'
        if shortlist_count else '<a class="btn" href="/all?status=shortlist">View Shortlist</a>'
    )
    toolbar = (
        f'<div class="toolbar-row"><h2>{_e(window_label)}</h2>'
        f'<div class="actions">{shortlist_link}{_btn("Fetch Jobs Now", "/api/fetch", {})}</div></div>'
    )
    return layout(title, f"{note}{_add_job_box()}{toolbar}{cards}", token, current=title,
                  sub=f"{len(rows)} jobs, {window_label}")


def _select(name, label, options, current):
    opts = "".join(
        f'<option value="{_a(val)}"{" selected" if val == current else ""}>{_e(text)}</option>'
        for val, text in options
    )
    return f'<label>{_e(label)}<select name="{name}">{opts}</select></label>'


def _page_href(qs, page_num):
    params = {k: v for k, v in qs.items() if v and k != "page"}
    params["page"] = str(page_num)
    return "/all?" + urlencode(params)


def all_jobs(rows, qs=None, cfg=None, token="", nav=None):
    qs = qs or {}
    q = qs.get("q", "").strip()
    status = qs.get("status", "")
    lane = qs.get("lane", "")
    elig = qs.get("eligibility", "")
    min_score = qs.get("min_score", "").strip()
    days = qs.get("days", "30") or "30"
    has_filters = any([q, status, lane, elig, min_score, days != "30"])

    total = len(rows)
    total_pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
    try:
        page_num = max(1, min(total_pages, int(qs.get("page") or 1)))
    except ValueError:
        page_num = 1
    start = (page_num - 1) * _PAGE_SIZE
    page_rows = rows[start:start + _PAGE_SIZE]

    status_opts = [("", "All statuses")] + [(s, s.title()) for s in db.STATUSES]
    lane_opts = [("", "All work setups")] + [(k, v) for k, v in _LANES.items()]
    elig_opts = [("", "All visa signals")] + [(k, v[0]) for k, v in _ELIG.items()]
    rail = (
        '<aside class="filter-rail">'
        f'<details class="filter-disclosure" open data-has-filters="{"1" if has_filters else "0"}">'
        '<summary><h2>Filter &amp; Search</h2></summary>'
        '<form method="get" action="/all" class="filter-group">'
        f'<label>Keyword or company<input type="search" name="q" value="{_a(q)}" placeholder="Search title, company, stack…" autocomplete="off"></label>'
        + _select("status", "Application status", status_opts, status)
        + _select("lane", "Work setup (lane)", lane_opts, lane)
        + _select("eligibility", "Eligibility", elig_opts, elig)
        + f'<label>Minimum score<input type="number" name="min_score" min="0" max="100" value="{_a(min_score)}" placeholder="Any score…"></label>'
        + _select("days", "Seen within", _DAYS_OPTIONS, days)
        + '<div class="filter-actions"><button type="submit" class="primary">Apply Filters</button>'
        '<a class="btn" href="/all">Reset</a></div>'
        '</form></details></aside>'
    )

    if page_rows:
        cards = "".join(card(r, cfg, applied_page=r["status"] in _STAGES) for r in page_rows)
    elif has_filters:
        cards = (
            '<div class="empty-state"><p>No jobs match your active filters.</p>'
            '<div class="actions"><a href="/all">Reset Filters</a></div></div>'
        )
    else:
        cards = (
            '<div class="empty-state"><p>No jobs stored yet. Run a fetch or add a job manually above.</p>'
            f'<div class="actions">{_btn("Fetch Jobs Now", "/api/fetch", {}, "primary")}</div></div>'
        )

    pager = ""
    if total_pages > 1:
        prev_btn = f'<a class="btn" href="{_a(_page_href(qs, page_num - 1))}">Previous</a>' if page_num > 1 else '<span></span>'
        next_btn = f'<a class="btn" href="{_a(_page_href(qs, page_num + 1))}">Next</a>' if page_num < total_pages else '<span></span>'
        pager = f'<nav class="pager" aria-label="Pagination">{prev_btn}<span class="meta">Page {page_num} of {total_pages} ({total} jobs)</span>{next_btn}</nav>'

    days_label = dict(_DAYS_OPTIONS).get(days, "Last 30 days")
    heading = f"{total} matching jobs ({days_label.lower()})"
    main_col = f'<section class="workspace-main">{_add_job_box()}<div class="toolbar-row"><h2>{_e(heading)}</h2></div>{cards}{pager}</section>'
    return layout("all", f'<div class="workspace">{rail}{main_col}</div>', token, current="all", sub=heading)


def applied(rows, cfg=None, token="", nav=None):
    empty = (
        '<div class="empty-state">'
        '<p>No tracked applications yet. Mark any role as Applied from your Digest or All Jobs to track interviews and offers here.</p>'
        '<div class="actions"><a href="/">Open Digest</a><a href="/all?status=shortlist">View Shortlist</a></div>'
        '</div>'
    )
    cards = "".join(card(r, cfg, applied_page=True) for r in rows) or empty
    counts = " · ".join(f"{sum(r['status'] == s for r in rows)} {s}" for s in ("applied", "screening", "offer"))
    return layout("applied", f"<h2>Tracked Applications</h2>{cards}", token, current="applied", sub=counts)


def _file_label(url):
    name = url.rsplit("/", 1)[-1]
    return _FILE_LABELS.get(name, name)


def job(row, cfg=None, token="", files=(), nav=None):
    notes = json.loads(row["notes"] or "[]")
    notes_html = "".join(f'<li><span class="meta">{local_time(n["at"])}</span> {_e(n["text"])}</li>' for n in notes)
    files_html = "".join(
        f'<li><a href="{_a(u)}" target="_blank" rel="noopener">{_e(_file_label(u))}</a></li>'
        for u in files
    )
    body = (
        '<p><a class="btn" href="/all">Back to All Jobs</a></p>'
        + card(row, cfg, detail_page=True)
        + f'<h2>Generated Documents</h2><ul class="file-list">{files_html or "<li class=\"meta\">No documents generated yet. Click Tailor CV above or generate Q&amp;A answers below.</li>"}</ul>'
        + '<h2>Application Questions &amp; Email Draft</h2>'
        + f'<form data-api="/api/qa"><input type="hidden" name="id" value="{row["id"]}">'
        '<label>Paste application form questions (one per line, optionally include hiring email address to draft an email)'
        '<textarea name="questions" rows="6" required placeholder="Why do you want to work here?\nWhat is your expected annual salary?\nSend to careers@company.com…"></textarea></label>'
        '<button type="submit" class="primary">Generate Answers</button></form>'
        + f'<h2>Notes</h2><ul class="notes">{notes_html or "<li class=\"meta\">No notes yet.</li>"}</ul>'
        + f'<form data-api="/api/note"><input type="hidden" name="id" value="{row["id"]}">'
        '<label>Add private note<textarea name="text" rows="2" required placeholder="Recruiter screen scheduled, referral name, follow-up date…"></textarea></label>'
        '<button type="submit">Save Note</button></form>'
        + f'<h2>Job Description</h2><pre class="desc">{_e(row["description"]) or "(No description text stored)"}</pre>'
    )
    return layout(f"job {row['id']}", body, token, sub=f"{row['title']} at {row['company']}")


def _masked_llm(cfg):
    rows = [("default", cfg["llm"]["default"])] + [(f, v) for f, v in cfg["llm"]["features"].items() if v]
    return "".join(
        f'<tr><td data-label="Scope">{_e(name)}</td><td data-label="Base URL">{_e(v.get("base_url") or "Not set")}</td>'
        f'<td data-label="Model">{_e(v.get("model") or "Not set")}</td>'
        f'<td data-label="API Key">{_e(config.mask(v.get("api_key", "")) or "Not set")}</td></tr>'
        for name, v in rows
    )


def _kv(items):
    return '<dl class="kv-list">' + "".join(f"<dt>{_e(k)}</dt><dd>{_e(v)}</dd>" for k, v in items) + "</dl>"


def _country(x):
    return x.upper() if len(x) <= 3 else x.title()


def settings(cfg, token="", nav=None):
    from . import onboarding

    done = set(cfg["onboarding"]["done_steps"])
    steps = "".join(
        f'<li><a href="/onboarding/{i}" class="{"is-done" if i in done else ""}">{i}. {_e(t)}{" ✓" if i in done else ""}</a></li>'
        for i, (_, t, _, _) in enumerate(onboarding.STEPS, 1)
    )
    p = cfg["profile"]
    pref = cfg["preferences"]
    tg = cfg["telegram"]
    cv_exists = paths.file("cv", "cv.md").exists()

    ai = '<a href="/onboarding/1">Clean up CV with AI</a>' if cv_exists and 3 in done else ""
    profile_card = (
        '<section class="settings-card"><div class="row"><h3>Candidate Profile</h3>'
        f'<div class="actions"><a href="/onboarding/1">Edit Profile</a>{ai}</div></div>'
        + _kv([
            ("Name", p.get("name") or "Not set"),
            ("Email", p.get("email") or "Not set"),
            ("Phone", p.get("phone") or "Not set"),
            ("Country", p.get("location_country") or "Not set"),
            ("Work auth", ", ".join(_country(x) for x in p.get("work_authorization", [])) or "Not set"),
            ("Needs sponsorship", "Yes" if p.get("needs_sponsorship") else "No"),
            ("Notice period", p.get("notice_period") or "Not set"),
            ("Salary floor", f"Saved locally (private, {p.get('salary_currency') or 'USD'})" if p.get("salary_floor") is not None else "Not set"),
            ("Master CV", "Ready (cv/cv.md)" if cv_exists else "Missing"),
        ])
        + "</section>"
    )
    prefs_card = (
        '<section class="settings-card"><div class="row"><h3>Preferences &amp; Schedule</h3>'
        '<div class="actions"><a href="/onboarding/2">Edit Preferences</a></div></div>'
        + _kv([
            ("Work setups", ", ".join(_LANES.get(x, x) for x in pref.get("lanes", [])) or "None selected"),
            ("Target countries", ", ".join(_country(x) for x in pref.get("countries", [])) or "Any"),
            ("Target roles", ", ".join(pref.get("roles", [])) or "Any"),
            ("Keywords", ", ".join(pref.get("keywords", [])) or "None"),
            ("Minimum score", str(pref.get("min_score", 70))),
            ("Daily fetch", cfg.get("schedule", {}).get("daily_fetch", "07:00") + " local"),
            ("Telegram digest", ("Enabled (" + (tg.get("chat_id") or "no chat ID") + ")") if tg.get("enabled") else "Disabled"),
        ])
        + "</section>"
    )
    body = (
        f'<h2>Setup Wizard Steps</h2><ol class="steps">{steps}</ol>'
        f'<div class="settings-grid">{profile_card}{prefs_card}</div>'
        '<div class="toolbar-row"><h2>LLM Connections</h2>'
        '<div class="actions"><a href="/onboarding/3">Edit Default LLM</a><a href="/onboarding/4">Edit Models per Feature</a></div></div>'
        '<table class="resp-table"><thead><tr><th>Scope</th><th>Base URL</th><th>Model</th><th>API Key</th></tr></thead>'
        f'<tbody>{_masked_llm(cfg)}</tbody></table>'
    )
    return layout("settings", body, token, current="settings", sub="Local profile, preferences, and model configuration")


def _run_cells(r):
    if not r:
        return '<td data-label="Last Run">Never</td><td data-label="Result" class="meta">Not fetched yet</td>'
    result = f'<span class="chip chip-err">{_e(r["error"])}</span>' if r["error"] else f'{r["count"]} jobs'
    return f'<td data-label="Last Run">{local_time(r["ran_at"])}</td><td data-label="Result">{result}</td>'


def _toggle(api, body, on, label):
    return (
        f'<label class="switch"><input type="checkbox" aria-label="{_a(label)}" data-api="{api}" '
        f'data-body="{_a(json.dumps(body))}"{" checked" if on else ""}><span>Enabled</span></label>'
    )

def source_keys(cfg, name, mod, embedded=False):
    terms = (f' <a href="{_a(mod.TOS_URL)}" target="_blank" rel="noopener">Terms</a>'
             if getattr(mod, "TOS_URL", "") else "")
    fields = getattr(mod, "KEY_FIELDS", ())
    if not fields:
        return terms
    keys = cfg["sources"].get("keys", {}).get(name, {})
    inputs = "".join(
        f'<label>{_e(field)} <span class="meta">{_e("Key set: " + (config.mask(keys[field]) if len(keys[field]) > 4 else "••••") if keys.get(field) else "No key")}</span>'
        f'<input type="password" name="{_a(name + "_" + field if embedded else field)}" autocomplete="off" value="" placeholder="Leave blank to keep stored key"></label>'
        for field in fields
    )
    link = terms + f' <a href="{_a(mod.KEY_URL)}" target="_blank" rel="noopener">Get an API key</a>'
    if embedded:
        return f'<div data-source-key-fields>{link}{inputs}<button type="button" data-source-keys="{_a(name)}">Save key</button></div>'
    return (f'{link}<form data-api="/api/source/keys"><input type="hidden" name="name" value="{_a(name)}">'
            f'{inputs}<button type="submit">Save</button></form>')


def sources(cfg, runs, watches, token="", nav=None):
    enabled = cfg["sources"].get("enabled", {})
    boards = "".join(
        f'<tr><td data-label="Source"><a href="{_a(m.HOME)}" target="_blank" rel="noopener">{_e(m.LABEL)}</a></td>'
        f'<td data-label="Terms" class="meta">{_e(m.TOS_NOTE)}{source_keys(cfg, n, m)}</td>{_run_cells(runs.get(n))}'
        f'<td data-label="Active" class="cell-actions">{_toggle("/api/source/toggle", {"name": n}, enabled.get(n, getattr(m, "DEFAULT_ENABLED", True)), "Enable " + m.LABEL)}</td></tr>'
        for n, m in SOURCES.items()
    )
    feeds = "".join(
        f'<tr><td data-label="Label">{_e(f.get("label") or f["url"])}</td><td data-label="URL" class="meta">{_e(f["url"])}</td>'
        f'{_run_cells(runs.get("feed:" + f["url"]))}'
        f'<td data-label="Actions" class="cell-actions">{_btn("Remove", "/api/feed/remove", {"url": f["url"]}, "danger", "Remove feed " + (f.get("label") or f["url"]) + "?")}</td></tr>'
        for f in cfg["sources"].get("feeds", [])
    ) or '<tr><td colspan="5" class="meta">No custom RSS or Atom feeds added yet.</td></tr>'
    watched = "".join(
        f'<tr><td data-label="Company">{_e(w["company"])}</td><td data-label="Careers Page" class="meta">{_e(w["career_url"])}</td>'
        f'<td data-label="ATS">{_e(w["kind"])}</td>{_run_cells(runs.get("watch:" + w["company"]))}'
        f'<td data-label="Actions" class="cell-actions"><div class="actions">'
        f'{_toggle("/api/watch/toggle", {"id": w["id"]}, w["enabled"], "Enable " + w["company"])}'
        f'{_btn("Remove", "/api/watch/remove", {"id": w["id"]}, "danger", "Stop watching " + w["company"] + "?")}</div></td></tr>'
        for w in watches
    ) or '<tr><td colspan="6" class="meta">No company career pages watched yet.</td></tr>'
    body = (
        '<div class="toolbar-row"><h2>Public Job Boards</h2>'
        f'<div class="actions">{_btn("Fetch Jobs Now", "/api/fetch", {}, "primary")}</div></div>'
        '<table class="resp-table"><thead><tr><th>Source</th><th>Terms</th><th>Last Run</th><th>Result</th><th>Status</th></tr></thead>'
        f'<tbody>{boards}</tbody></table>'
        "<h2>Custom RSS &amp; Atom Feeds</h2>"
        '<table class="resp-table"><thead><tr><th>Label</th><th>URL</th><th>Last Run</th><th>Result</th><th>Actions</th></tr></thead>'
        f'<tbody>{feeds}</tbody></table>'
        '<form data-api="/api/feed/add"><div class="form-grid">'
        '<label>Feed URL<input type="url" name="url" required placeholder="https://example.com/jobs.rss…" autocomplete="off"></label>'
        '<label>Display label (optional)<input type="text" name="label" placeholder="e.g. Golang Weekly…" autocomplete="off"></label>'
        '</div><button type="submit">Add RSS Feed</button></form>'
        "<h2>Watched Company Career Pages</h2>"
        '<table class="resp-table"><thead><tr><th>Company</th><th>Careers Page</th><th>ATS</th><th>Last Run</th><th>Result</th><th>Actions</th></tr></thead>'
        f'<tbody>{watched}</tbody></table>'
        '<form data-api="/api/watch/add"><div class="form-grid">'
        '<label>Company name<input type="text" name="company" required placeholder="e.g. Linear…" autocomplete="off"></label>'
        '<label>Careers page URL<input type="url" name="career_url" required placeholder="https://boards.greenhouse.io/…" autocomplete="off">'
        '<small class="meta">Greenhouse, Lever, Ashby, Workable, Recruitee, and Personio boards are detected automatically.</small></label>'
        '</div><button type="submit">Watch Company</button></form>'
    )
    return layout("sources", body, token, current="sources", sub="Manage job boards, RSS feeds, and company career pages")
