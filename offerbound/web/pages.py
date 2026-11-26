import json
import re
from datetime import datetime, timezone
from html import escape
from urllib.parse import urlencode, urlparse

import markdown

from .. import config, db, paths, qa
from ..sources import SOURCES

_LANES = {"remote": "Global Remote", "relocation": "Relocation", "local": "Local"}
_ELIG = {
    "confirmed": ("Confirmed", "chip-ok"),
    "likely": ("Likely", "chip-warn"),
    "unclear": ("Unclear", "chip-muted"),
    "ineligible": ("Ineligible", "chip-err"),
}
_STATUS_BADGE = {
    "new": ("New", "status-new"),
    "shortlist": ("Shortlisted", "status-shortlist"),
    "applied": ("Applied", "status-applied"),
    "screening": ("Screening", "status-screening"),
    "offer": ("Offer", "status-offer"),
    "rejected": ("Rejected", "status-rejected"),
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
var qsa=document.querySelectorAll?function(s,root){return (root||document).querySelectorAll(s);}:function(){return [];};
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
function syncThemeUI(){
  var de=document.documentElement;
  if(!de||!de.dataset)return;
  var dark=de.dataset.theme==='dark';
  qsa('[data-theme-toggle]').forEach(function(btn){
    if(btn.setAttribute)btn.setAttribute('aria-pressed',dark?'true':'false');
    var lbl=btn.querySelector?btn.querySelector('[data-theme-label]'):null;
    if(lbl)lbl.textContent=dark?'Light mode':'Dark mode';
  });
}
function toggleTheme(){
  var de=document.documentElement;
  if(!de||!de.dataset)return;
  var next=de.dataset.theme==='dark'?'light':'dark';
  de.setAttribute('data-theme',next);
  try{if(typeof localStorage!=='undefined')localStorage.setItem('ob-theme',next);}catch(e){}
  syncThemeUI();
}
syncThemeUI();
function setDrawer(open){
  var sb=document.getElementById('app-sidebar');
  var bd=document.querySelector('[data-drawer-close]');
  var ws=document.querySelector('.workspace-col');
  var wasOpen=!!(sb&&sb.classList&&sb.classList.contains('is-open'));
  if(sb)sb.classList.toggle('is-open',open);
  if(bd)bd.hidden=!open;
  if(ws&&'inert' in ws)ws.inert=!!open;
  qsa('[data-drawer-toggle]').forEach(function(b){if(b.setAttribute)b.setAttribute('aria-expanded',open?'true':'false');});
  if(open&&sb&&sb.querySelector){
    var first=sb.querySelector('a,button');
    if(first&&first.focus)first.focus();
  }else if(!open&&wasOpen){
    var trig=document.querySelector('[data-drawer-toggle]');
    if(trig&&trig.focus)trig.focus();
  }
}
function updateUnseenCounts(n){
  if(typeof n!=='number')return;
  qsa('[data-unseen-badge]').forEach(function(el){
    el.textContent=n+' new';
    el.hidden=n<=0;
  });
  qsa('[data-unseen-summary]').forEach(function(el){
    el.textContent=n+' unseen';
  });
  qsa('[data-mark-all-seen]').forEach(function(el){
    el.hidden=n<=0;
  });
}
function applySeenUI(id,seen,unseenDigest){
  var sid=String(id);
  var row=document.querySelector('[data-select-job="'+sid+'"]');
  if(row){
    row.dataset.seen=seen?'1':'0';
    if(row.classList)row.classList.toggle('is-seen',seen);
    var targetGrp=document.querySelector('[data-group="'+(seen?'seen':'unseen')+'"]');
    if(targetGrp&&row.parentNode!==targetGrp&&targetGrp.appendChild){
      targetGrp.appendChild(row);
    }
  }
  var panel=document.querySelector('[data-job-panel="'+sid+'"]');
  var root=panel||document;
  var lbl=root.querySelector?root.querySelector('[data-seen-label]'):null;
  if(lbl){
    var posted=lbl.dataset&&lbl.dataset.posted?(' · '+lbl.dataset.posted):'';
    lbl.textContent=(seen?'Seen just now':'Unseen role')+posted;
  }
  var btn=root.querySelector?root.querySelector('[data-toggle-seen]'):null;
  if(btn){
    btn.dataset.nextSeen=seen?'0':'1';
    btn.textContent=seen?'Mark unread':'Mark seen';
  }
  var rows=qsa('[data-select-job]');
  if(rows&&rows.length){
    var u=0,s=0;
    rows.forEach(function(r){if(r.dataset&&r.dataset.seen==='1')s++;else u++;});
    qsa('[data-group-count="unseen"]').forEach(function(el){el.textContent=String(u);});
    qsa('[data-group-count="seen"]').forEach(function(el){el.textContent=String(s);});
    var ug=document.querySelector('[data-group="unseen"]');
    var sg=document.querySelector('[data-group="seen"]');
    if(ug)ug.hidden=u===0;
    if(sg)sg.hidden=s===0;
  }
  if(typeof unseenDigest==='number')updateUnseenCounts(unseenDigest);
}
function sendSeen(id,seen,btn){
  if(btn)btn.disabled=true;
  return fetch('/api/seen',{method:'POST',headers:{'Content-Type':'application/json','X-OB-Token':tok},body:JSON.stringify({id:Number(id),seen:!!seen})})
  .then(function(r){return r.json().then(function(j){return {ok:r.ok,j:j}})})
  .then(function(res){
    if(btn)btn.disabled=false;
    if(res.ok&&res.j&&res.j.ok){applySeenUI(id,!!res.j.seen,res.j.unseen_digest);}
    else{announce('Could not update seen status: '+String((res.j&&res.j.error)||'server error'),'is-err');}
    return res.j;
  }).catch(function(){
    if(btn)btn.disabled=false;
    announce('Could not update seen status. Check that offerbound is running.','is-err');
  });
}
function selectJob(row){
  var id=row.dataset.selectJob;
  qsa('[data-select-job]').forEach(function(r){if(r.classList)r.classList.toggle('is-selected',r===row);});
  var activePanel=null;
  qsa('[data-job-panel]').forEach(function(p){
    var match=p.dataset&&p.dataset.jobPanel===id;
    p.hidden=!match;
    if(match)activePanel=p;
  });
  if(activePanel&&typeof window!=='undefined'&&window.innerWidth<1024&&activePanel.scrollIntoView){
    var reduced=window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    activePanel.scrollIntoView({behavior:reduced?'auto':'smooth',block:'start'});
  }
  if(row.dataset.seen==='0'){sendSeen(id,true,null);}
}
function copyText(text,btn){
  var done=function(){
    if(btn){
      var old=btn.dataset.copyLabel||btn.textContent;
      btn.dataset.copyLabel=old;
      btn.textContent='Copied ✓';
      setTimeout(function(){btn.textContent=old;},1400);
    }
    announce('Copied to clipboard.','is-ok');
  };
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(text).then(done).catch(function(){announce('Could not copy to clipboard.','is-err');});
    return;
  }
  var ta=document.createElement('textarea');
  ta.value=text;ta.style.position='fixed';ta.style.opacity='0';
  document.body.appendChild(ta);ta.select();
  try{document.execCommand('copy');done();}catch(e){announce('Could not copy to clipboard.','is-err');}
  ta.remove();
}
var countryCache=null;
function countryList(){
  if(countryCache)return countryCache;
  var dl=document.getElementById('ob-countries');
  if(!dl||!dl.querySelectorAll)return [];
  countryCache=Array.prototype.map.call(dl.querySelectorAll('option'),function(o){return o.value;}).filter(Boolean);
  return countryCache;
}
function closeCountryMenus(except){
  qsa('[data-country-combo]').forEach(function(box){
    if(box===except)return;
    var menu=box.querySelector('.country-menu');
    var inp=box.querySelector('input');
    if(menu)menu.hidden=true;
    if(inp)inp.setAttribute('aria-expanded','false');
  });
}
function openCountryMenu(box,showAll){
  var inp=box.querySelector('input');
  var menu=box.querySelector('.country-menu');
  if(!inp||!menu)return;
  if(inp.hasAttribute('list'))inp.removeAttribute('list');
  var all=countryList();
  if(!all.length)return;
  closeCountryMenus(box);
  var q=showAll?'':String(inp.value||'').trim().toLowerCase();
  var starts=[],contains=[];
  all.forEach(function(c){
    var lc=c.toLowerCase();
    if(!q){starts.push(c);}
    else if(lc.indexOf(q)===0){starts.push(c);}
    else if(lc.indexOf(q)!==-1){contains.push(c);}
  });
  var matches=starts.concat(contains).slice(0,40);
  menu.textContent='';
  if(!matches.length){
    var empty=document.createElement('li');
    empty.className='country-empty';
    empty.textContent='No matching country';
    menu.appendChild(empty);
  }else{
    matches.forEach(function(c,idx){
      var li=document.createElement('li');
      li.className='country-opt'+(idx===0?' is-active':'');
      li.setAttribute('role','option');
      li.dataset.countryVal=c;
      li.textContent=c;
      menu.appendChild(li);
    });
  }
  menu.hidden=false;
  inp.setAttribute('aria-expanded','true');
}
function selectCountryOpt(box,val){
  var inp=box.querySelector('input');
  var menu=box.querySelector('.country-menu');
  if(inp){inp.value=val;inp.setAttribute('aria-expanded','false');}
  if(menu)menu.hidden=true;
}
document.addEventListener('focusin',function(e){
  if(!e.target||!e.target.closest)return;
  var box=e.target.closest('[data-country-combo]');
  if(box&&e.target.tagName==='INPUT'){openCountryMenu(box,false);}
});
document.addEventListener('input',function(e){
  if(!e.target||!e.target.closest)return;
  var box=e.target.closest('[data-country-combo]');
  if(box&&e.target.tagName==='INPUT'){openCountryMenu(box,false);}
});
document.addEventListener('mousedown',function(e){
  if(!e.target||!e.target.closest)return;
  var opt=e.target.closest('.country-opt');
  if(opt){
    e.preventDefault();
    var box=opt.closest('[data-country-combo]');
    if(box)selectCountryOpt(box,opt.dataset.countryVal||opt.textContent);
    return;
  }
  var tog=e.target.closest('.country-toggle');
  if(tog){
    e.preventDefault();
    var cbox=tog.closest('[data-country-combo]');
    var menu=cbox&&cbox.querySelector('.country-menu');
    if(menu&&!menu.hidden){closeCountryMenus(null);}
    else if(cbox){var inp=cbox.querySelector('input');if(inp)inp.focus();openCountryMenu(cbox,true);}
    return;
  }
  if(!e.target.closest('[data-country-combo]')){closeCountryMenus(null);}
});
function poll(id,b,old,api,body){
  fetch('/api/task/'+id).then(function(r){return r.json()}).then(function(t){
    if(t.state==='done'){
      if(api==='/api/add'&&t.result&&t.result.id){location.href='/job/'+encodeURIComponent(t.result.id);return;}
      if(api==='/api/tailor'&&location.pathname.indexOf('/job/')!==0){
        if(b){b.disabled=false;b.textContent='Tailored ✓';}
        announce('Tailored documents ready:','is-ok',doneLinks(t.result,body&&body.id));
        return;
      }
      if(api==='/api/qa'&&location.pathname.indexOf('/job/')===0){
        location.hash='qa-section';
        location.reload();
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
  if(!e.target||!e.target.closest)return;
  var themeBtn=e.target.closest('[data-theme-toggle]');
  if(themeBtn){toggleTheme();return;}
  var drawerBtn=e.target.closest('[data-drawer-toggle]');
  if(drawerBtn){
    var sb=document.getElementById('app-sidebar');
    setDrawer(!(sb&&sb.classList&&sb.classList.contains('is-open')));
    return;
  }
  if(e.target.closest('[data-drawer-close]')){setDrawer(false);return;}
  var sel=e.target.closest('[data-select-job]');
  if(sel){selectJob(sel);return;}
  var tSeen=e.target.closest('[data-toggle-seen]');
  if(tSeen){sendSeen(tSeen.dataset.toggleSeen,tSeen.dataset.nextSeen==='1',tSeen);return;}
  var allSeen=e.target.closest('[data-mark-all-seen]');
  if(allSeen){
    allSeen.disabled=true;
    var ids=JSON.parse(allSeen.dataset.ids||'[]');
    fetch('/api/seen/all',{method:'POST',headers:{'Content-Type':'application/json','X-OB-Token':tok},body:JSON.stringify({ids:ids})})
    .then(function(r){return r.json().then(function(j){return {ok:r.ok,j:j}})})
    .then(function(res){
      allSeen.disabled=false;
      if(res.ok&&res.j&&res.j.ok){
        qsa('[data-select-job]').forEach(function(r){applySeenUI(r.dataset.selectJob,true,null);});
        updateUnseenCounts(res.j.unseen_digest);
        announce('All digest roles marked as seen.','is-ok');
      }else{
        announce('Could not mark all seen: '+String((res.j&&res.j.error)||'server error'),'is-err');
      }
    }).catch(function(){
      allSeen.disabled=false;
      announce('Could not mark all seen. Check that offerbound is running.','is-err');
    });
    return;
  }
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
  var copyBtn=e.target.closest('[data-copy-text]');
  if(copyBtn){copyText(copyBtn.dataset.copyText||'',copyBtn);return;}
  var b=e.target.closest('button[data-api]');
  if(!b)return;
  if(b.dataset.confirm&&!window.confirm(b.dataset.confirm))return;
  call(b.dataset.api,JSON.parse(b.dataset.body||'{}'),b);
});
document.addEventListener('keydown',function(e){
  var cbox=e.target&&e.target.closest&&e.target.closest('[data-country-combo]');
  if(cbox&&e.target.tagName==='INPUT'){
    var menu=cbox.querySelector('.country-menu');
    if(e.key==='Escape'){closeCountryMenus(null);return;}
    if(e.key==='ArrowDown'||e.key==='ArrowUp'){
      e.preventDefault();
      if(menu&&menu.hidden)openCountryMenu(cbox,false);
      var opts=menu?Array.prototype.slice.call(menu.querySelectorAll('.country-opt')):[];
      if(!opts.length)return;
      var cur=opts.findIndex(function(o){return o.classList.contains('is-active');});
      var nxt=cur<0?0:(cur+(e.key==='ArrowDown'?1:-1)+opts.length)%opts.length;
      opts.forEach(function(o,i){o.classList.toggle('is-active',i===nxt);});
      if(opts[nxt]&&opts[nxt].scrollIntoView)opts[nxt].scrollIntoView({block:'nearest'});
      return;
    }
    if(e.key==='Enter'&&menu&&!menu.hidden){
      var act=menu.querySelector('.country-opt.is-active');
      if(act){e.preventDefault();selectCountryOpt(cbox,act.dataset.countryVal||act.textContent);return;}
    }
    return;
  }
  if(e.key==='Escape'){setDrawer(false);closeCountryMenus(null);return;}
  var tag=e.target&&e.target.tagName;
  if(tag==='INPUT'||tag==='TEXTAREA'||tag==='SELECT'||e.metaKey||e.ctrlKey||e.altKey)return;
  if(e.key==='j'||e.key==='k'||e.key==='ArrowDown'||e.key==='ArrowUp'){
    var items=Array.prototype.slice.call(qsa('[data-select-job]'));
    if(!items.length)return;
    var idx=-1;
    items.forEach(function(it,i){if(it.classList&&it.classList.contains('is-selected'))idx=i;});
    var step=(e.key==='j'||e.key==='ArrowDown')?1:-1;
    var next=items[Math.max(0,Math.min(items.length-1,(idx<0?0:idx+step)))];
    if(next&&next!==items[idx]){
      e.preventDefault();
      selectJob(next);
      if(next.focus)next.focus();
    }
  }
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
})();
"""


_THEME_INIT = (
    "<script>(function(){try{var t=localStorage.getItem('ob-theme');"
    "if(t==='dark'||t==='light')document.documentElement.setAttribute('data-theme',t);}catch(e){}})();</script>"
)
_FONTS_LINK = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
    '<link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,700&family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">'
)
_BRAND_HTML = (
    '<a class="brand" href="/">'
    '<span class="brand-mark" aria-hidden="true">'
    '<svg width="14" height="14" viewBox="0 0 16 16" fill="none">'
    '<path d="M2.5 8.5L7.5 3.5L13.5 2.5L12.5 8.5L7.5 13.5L2.5 8.5Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>'
    '<circle cx="8" cy="8" r="1.35" fill="currentColor"/>'
    '</svg></span>'
    '<span class="brand-word">offerbound</span></a>'
)


def _a(v):
    return escape(str(v or ""), quote=True)


def _e(v):
    return escape(str(v or ""), quote=False)


def _parse_local(iso):
    try:
        dt = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone()


def local_time(iso):
    dt = _parse_local(iso)
    return dt.strftime("%Y-%m-%d %H:%M") if dt else ""


def format_stamp(iso, now=None):
    dt = _parse_local(iso)
    if dt is None:
        return ""
    ref = (now or datetime.now().astimezone()).astimezone()
    delta_days = (ref.date() - dt.date()).days
    if delta_days == 0:
        return f"Today · {dt:%H:%M}"
    if delta_days == 1:
        return f"Yesterday · {dt:%H:%M}"
    if dt.year == ref.year:
        return f"{dt.day} {dt:%b} · {dt:%H:%M}"
    return f"{dt.day} {dt:%b %Y} · {dt:%H:%M}"


def job_stamp(row, now=None):
    if row["posted_at"]:
        short = format_stamp(row["posted_at"], now=now)
        if short:
            return f"Posted {short}", f"Posted {local_time(row['posted_at'])}"
    if row["first_seen"]:
        short = format_stamp(row["first_seen"], now=now)
        if short:
            return f"Fetched {short}", f"Fetched {local_time(row['first_seen'])}"
    return "", ""


def _unavailable_text(row):
    if "unavailable" not in row.keys() or not row["unavailable"]:
        return ""
    return "No longer available" if row["unavailable"] == 1 else "Availability unconfirmed"


def _via_html(row, cfg=None):
    link = row["source_url"] or row["url"]
    via = f"via {_e(source_label(row['source'], cfg))}"
    return f'<a href="{_a(link)}" target="_blank" rel="noopener">{via}</a>' if link else via


def _score_pill(score, full=False):
    if score is None:
        return '<span class="score-pill is-unranked tnum">—</span>'
    cls = " is-fire" if score >= 85 else (" is-good" if score >= 75 else "")
    suffix = " / 100" if full else ""
    return f'<span class="score-pill{cls} tnum">{score}{suffix}</span>'


def _status_badge(status):
    key = (status or "new").lower()
    label, cls = _STATUS_BADGE.get(key, (key.title(), "status-new"))
    return f'<span class="status-pill {cls}" data-job-status="{_a(key)}"><span class="status-dot" aria-hidden="true"></span>{_e(label)}</span>'


_JD_HEADINGS = (
    "About the Role", "About the Company", "About the Team", "About Us",
    "The Role", "The Opportunity", "Role Overview", "Job Summary", "Position Summary",
    "What You'll Do", "What You Will Do", "What you'll do", "Your Role",
    "Key Responsibilities", "Core Responsibilities", "Your Responsibilities", "Responsibilities",
    "What You'll Bring", "What You Bring", "What you'll bring", "What We're Looking For", "Who You Are",
    "Minimum Qualifications", "Basic Qualifications", "Preferred Qualifications", "Qualifications",
    "Requirements", "Required Skills", "Must-Have", "Must Have",
    "Nice to Have", "Nice-to-Have", "Bonus Points", "Preferred Skills",
    "Tech Stack", "Technology Stack", "Our Tech Stack", "Our Stack",
    "Benefits & Perks", "What We Offer", "Benefits", "Perks", "Compensation", "Salary & Benefits",
    "How to Apply", "Interview Process", "Hiring Process", "Why Join Us", "Equal Opportunity",
)
_JD_HEADING_RE = re.compile(
    r"(^|[.!?:)]\s+)(" + "|".join(re.escape(h) for h in _JD_HEADINGS) + r")(?::\s*|\s+(?=[A-Z0-9]))"
)
_BULLET_GLYPH_RE = re.compile(r"\s*[•▪◦●]\s+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")
_MD_H123_RE = re.compile(r"^(#{1,3})\s+", re.MULTILINE)


def _structure_flat_description(text):
    t = _BULLET_GLYPH_RE.sub("\n- ", text)
    t = _JD_HEADING_RE.sub(lambda m: f"{m.group(1).rstrip()}\n\n#### {m.group(2)}\n\n", t)
    chunks = []
    for block in re.split(r"\n{2,}", t):
        block = block.strip()
        if not block:
            continue
        if block.startswith("#### ") or "\n- " in block or block.startswith("- ") or len(block) <= 440:
            chunks.append(block)
            continue
        sentences = _SENTENCE_SPLIT_RE.split(block)
        if len(sentences) <= 3:
            chunks.append(block)
            continue
        for i in range(0, len(sentences), 3):
            chunks.append(" ".join(sentences[i:i + 3]))
    return "\n\n".join(chunks)


def _format_description(text):
    raw = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not raw:
        return '<p class="meta">(No description text stored)</p>'
    if "\n" not in raw:
        raw = _structure_flat_description(raw)
    safe = escape(raw, quote=False)
    safe = _MD_H123_RE.sub("#### ", safe)
    return markdown.markdown(safe, extensions=["nl2br", "sane_lists"])


def _render_qa_inline(saved, qa_url=""):
    if not saved or not saved.get("questions"):
        return ""
    parts = []
    est = saved.get("estimate")
    if est:
        period = {"year": "year", "month": "month", "hour": "hour"}.get(est.get("period"), est.get("period") or "year")
        low = format(est["low"], ",") if isinstance(est.get("low"), (int, float)) else str(est.get("low") or "")
        high = format(est["high"], ",") if isinstance(est.get("high"), (int, float)) else str(est.get("high") or "")
        parts.append(
            '<div class="qa-estimate">'
            f'<strong>Salary estimate (model, not from posting):</strong> '
            f'<span class="tnum">{_e(est.get("currency", ""))} {_e(low)} – {_e(high)} / {_e(period)}</span>'
            '</div>'
        )
    cards = []
    for i, (q, a) in enumerate(zip(saved.get("questions") or [], saved.get("answers") or []), 1):
        cards.append(
            '<article class="qa-card">'
            f'<div class="qa-card-head"><span class="qa-q">{i}. {_e(q)}</span>'
            f'<button type="button" class="btn-sm qa-copy" data-copy-text="{_a(a)}">Copy</button></div>'
            f'<p class="qa-a">{_e(a)}</p>'
            '</article>'
        )
    parts.append('<div class="qa-list">' + "".join(cards) + '</div>')
    email = saved.get("email")
    if email:
        to_txt = ", ".join(email.get("to") or []) or "(no address found)"
        subj = email.get("subject") or ""
        body = email.get("body") or ""
        full_copy = f"To: {to_txt}\nSubject: {subj}\n\n{body}"
        parts.append(
            '<div class="qa-email">'
            '<div class="qa-card-head"><strong>Email Draft</strong>'
            f'<button type="button" class="btn-sm qa-copy" data-copy-text="{_a(full_copy)}">Copy Email</button></div>'
            '<p class="meta">Attach your tailored CV and cover letter PDFs before sending.</p>'
            f'<dl class="qa-email-meta"><dt>To</dt><dd>{_e(to_txt)}</dd><dt>Subject</dt><dd>{_e(subj)}</dd></dl>'
            f'<pre class="qa-email-body">{_e(body)}</pre>'
            '</div>'
        )
    foot_bits = []
    if saved.get("updated_at"):
        foot_bits.append(f'<span class="meta tnum">Updated {local_time(saved["updated_at"])}</span>')
    if qa_url:
        foot_bits.append(f'<a class="meta" href="{_a(qa_url)}" target="_blank" rel="noopener">Open print view ↗</a>')
    foot = f'<div class="qa-foot">{" · ".join(foot_bits)}</div>' if foot_bits else ""
    return f'<div class="qa-results">{"".join(parts)}{foot}</div>'


def _seen_bar(row, now=None):
    is_seen = bool("seen_at" in row.keys() and row["seen_at"])
    stamp_short, _ = job_stamp(row, now=now)
    if is_seen:
        seen_s = format_stamp(row["seen_at"], now=now)
        state_txt = f"Seen {seen_s}" if seen_s else "Seen"
    else:
        state_txt = "Unseen role"
    full_txt = f"{state_txt} · {stamp_short}" if stamp_short else state_txt
    next_val = "0" if is_seen else "1"
    btn_txt = "Mark unread" if is_seen else "Mark seen"
    return (
        f'<div class="seen-bar">'
        f'<span class="seen-bar-text tnum" data-seen-label="{row["id"]}" data-posted="{_a(stamp_short)}">{_e(full_txt)}</span>'
        f'<button type="button" class="btn-sm" data-toggle-seen="{row["id"]}" data-next-seen="{next_val}">{btn_txt}</button>'
        f'</div>'
    )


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


def _theme_toggle_btn():
    return (
        '<button type="button" class="theme-toggle" data-theme-toggle aria-pressed="false">'
        '<span class="theme-dot" aria-hidden="true"></span>'
        '<span data-theme-label>Dark mode</span></button>'
    )


def _nav_badge(key, nav):
    if not nav:
        return ""
    if key == "digest":
        n = nav.get("unseen_digest", 0)
        return f'<span class="nav-badge tnum" data-unseen-badge{" hidden" if n <= 0 else ""}>{n} new</span>'
    if key == "all":
        return f'<span class="nav-count tnum">{nav.get("all_count", 0)}</span>'
    if key == "applied":
        return f'<span class="nav-count tnum">{nav.get("applied_count", 0)}</span>'
    return ""


def layout(title, body, token, current="", sub="", onboarding_mode=False, nav=None, topbar=""):
    head = (
        '<!DOCTYPE html><html lang="en" data-theme="light"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="theme-color" content="#f4f5f7">'
        f'<meta name="ob-token" content="{_a(token)}"><title>offerbound · {_e(title)}</title>'
        '<link rel="icon" type="image/svg+xml" href="/static/favicon.svg">'
        f'{_THEME_INIT}{_FONTS_LINK}'
        '<link rel="stylesheet" href="/static/style.css"></head><body>'
        '<a class="skip-link" href="#main-content">Skip to content</a>'
    )
    tail = (
        '<div id="task-bar" class="task-bar" role="status" aria-live="polite" hidden></div>'
        f'<script>{_JS}</script></body></html>'
    )
    if onboarding_mode:
        return (
            head
            + f'<header class="onb-header"><div class="onb-header-inner">{_BRAND_HTML}'
            f'<div class="onb-header-right"><span class="meta">Guided setup</span>{_theme_toggle_btn()}</div></div></header>'
            f'<main id="main-content" class="onb-main">'
            '<div id="live-status" class="status-bar" role="status" aria-live="polite" hidden></div>'
            f'{body}</main>'
            + tail
        )

    nav_links = "".join(
        f'<a href="{h}" class="nav-item"{" aria-current=\"page\"" if key == current else ""}>'
        f'<span>{label}</span>{_nav_badge(key, nav)}</a>'
        for key, label, h in _NAV
    )
    now_local = datetime.now().astimezone()
    today_full = now_local.strftime("%a, %d %b %Y")
    if nav and nav.get("last_fetch_at"):
        ft = format_stamp(nav["last_fetch_at"], now=now_local)
        ok, tot = nav.get("sources_ok", 0), nav.get("sources_total", 0)
        fetch_line = f"Fetched {ft} · {ok}/{tot} ok"
    else:
        fetch_line = "No fetch run yet"
    unseen_n = (nav or {}).get("unseen_digest", 0)
    mobile_badge = f'<span class="nav-badge tnum" data-unseen-badge{" hidden" if unseen_n <= 0 else ""}>{unseen_n} new</span>'
    default_topbar = (
        topbar if topbar else (
            f'<header class="page-topbar"><div class="topbar-left"><h1>{_e(title.title())}</h1>'
            f'{f"<span class=\"topbar-sub\">{_e(sub)}</span>" if sub else ""}</div></header>'
        )
    )
    shell = (
        '<div class="mobile-bar">'
        '<button type="button" class="menu-toggle" data-drawer-toggle aria-expanded="false" aria-controls="app-sidebar" aria-label="Toggle navigation">'
        '<svg width="18" height="18" viewBox="0 0 18 18" fill="none" aria-hidden="true">'
        '<path d="M2.5 4.5H15.5M2.5 9H15.5M2.5 13.5H15.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>'
        f'</button>{_BRAND_HTML}{mobile_badge}</div>'
        '<div class="drawer-backdrop" data-drawer-close hidden></div>'
        '<div class="app-shell">'
        f'<aside id="app-sidebar" class="sidebar"><div class="sidebar-brand">{_BRAND_HTML}</div>'
        f'<nav class="sidebar-nav" aria-label="Primary">{nav_links}</nav>'
        f'<div class="sidebar-foot tnum"><div class="foot-date">{_e(today_full)}</div>'
        f'<div class="foot-meta">{_e(fetch_line)}</div>{_theme_toggle_btn()}</div></aside>'
        f'<div class="workspace-col">{default_topbar}'
        '<main id="main-content" class="workspace-body">'
        '<div id="live-status" class="status-bar" role="status" aria-live="polite" hidden></div>'
        f'{body}</main></div></div>'
    )
    return head + shell + tail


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
        chips.append(f'<span class="chip chip-sal tnum">{_e(row["salary_text"])}</span>')
    if row["lane"]:
        chips.append(f'<span class="chip chip-lane">{_e(_LANES.get(row["lane"], row["lane"]))}</span>')
    if row["sponsor_signal"]:
        chips.append(f'<span class="chip chip-muted">Sponsor: {_e(row["sponsor_signal"])}</span>')
    unavail = _unavailable_text(row)
    if unavail:
        chips.append(f'<span class="chip chip-err">{_e(unavail)}</span>')
    return f'<div class="signal-chips">{"".join(chips)}</div>' if chips else ""


def _status_buttons(row, statuses):
    return [
        _btn(_STATUS_LABELS.get(s, s.title()), "/api/status", {"id": row["id"], "status": s}, f"btn-sec stage-btn-{s}")
        for s in statuses if s != row["status"]
    ]


def card(row, cfg=None, applied_page=False, detail_page=False):
    score = row["score"]
    high = score is not None and score >= 75
    stage_cls = f' stage-{row["status"]}' if row["status"] in ("shortlist", "applied", "screening", "offer", "rejected") else ""
    cls = f"card{stage_cls}" if applied_page else (f"card job-card high{stage_cls}" if high else f"card job-card{stage_cls}")
    score_html = _score_pill(score)
    via = _via_html(row, cfg)
    tags = [f'#{row["id"]}', via, f'status: {_e(row["status"])}']
    unavail = _unavailable_text(row)
    if unavail:
        tags.append(unavail)
    stamp_short, stamp_full = job_stamp(row)
    if stamp_short:
        tags.append(f'<span title="{_a(stamp_full)}">{_e(stamp_short)}</span>')
    if applied_page and row["applied_at"]:
        tags.append("applied " + local_time(row["applied_at"]))
    actions = []
    if not detail_page:
        actions.append(f'<a class="btn-sec" href="/job/{row["id"]}">View Details</a>')
    if row["url"]:
        actions.append(f'<a class="btn-sec" href="{_a(row["url"])}" target="_blank" rel="noopener">Open Posting</a>')
    actions.append(_btn("Tailor CV", "/api/tailor", {"id": row["id"]}, "btn-dark"))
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
        f'<div class="card-foot"><div class="tags tnum">{" · ".join(tags)}</div>'
        f'<div class="actions">{"".join(actions)}</div></div></article>'
    )


def _add_job_box():
    return (
        '<details class="add-job"><summary><span class="add-job-plus" aria-hidden="true">+</span> Add a job manually (URL or pasted description)</summary>'
        '<form data-api="/api/add" class="add-job-form">'
        '<label>Public job URL (optional)<input type="url" name="url" placeholder="https://boards.greenhouse.io/…" autocomplete="off">'
        '<small class="meta">For LinkedIn or Wellfound roles, leave URL blank or include it alongside the pasted posting text below (those sites block automated fetching).</small></label>'
        '<label>Or paste the full job posting text<textarea name="text" rows="4" placeholder="Paste role title, company, and requirements…"></textarea></label>'
        '<div class="actions"><button type="submit" class="btn-primary">Add Job</button></div></form></details>'
    )


def _inbox_row(row, cfg, selected_id, now):
    is_seen = bool("seen_at" in row.keys() and row["seen_at"])
    is_sel = row["id"] == selected_id
    cls = "inbox-item" + (" is-seen" if is_seen else "") + (" is-selected" if is_sel else "")
    stamp_short, stamp_full = job_stamp(row, now=now)
    meta_bits = [_e(row["company"])]
    if row["location"]:
        meta_bits.append(_e(row["location"]))
    if row["salary_text"]:
        meta_bits.append(f'<span class="inline-sal tnum">{_e(row["salary_text"])}</span>')
    time_bits = []
    if stamp_short:
        time_bits.append(f'<span title="{_a(stamp_full)}">{_e(stamp_short)}</span>')
    time_bits.append(f'via {_e(source_label(row["source"], cfg))}')
    unavail = _unavailable_text(row)
    if unavail:
        time_bits.append(_e(unavail))
    return (
        f'<button type="button" class="{cls}" data-select-job="{row["id"]}" data-seen="{"1" if is_seen else "0"}">'
        f'<span class="inbox-item-body">'
        f'<span class="inbox-item-title"><span class="unseen-dot" aria-hidden="true"></span><span>{_e(row["title"])}</span></span>'
        f'<span class="inbox-item-co">{" · ".join(meta_bits)}</span>'
        f'<span class="inbox-item-time tnum">{" · ".join(time_bits)}</span>'
        f'</span>{_score_pill(row["score"])}</button>'
    )


def _inbox_detail(row, cfg, selected_id, now):
    hidden = "" if row["id"] == selected_id else " hidden"
    stamp_short, stamp_full = job_stamp(row, now=now)
    loc = f' · {_e(row["location"])}' if row["location"] else ""
    elig = (row["eligibility"] or "").lower()
    elig_html = f'<span class="chip {_ELIG[elig][1]}">{_ELIG[elig][0]}</span>' if elig in _ELIG else ""
    lane_html = _e(_LANES.get(row["lane"], row["lane"])) if row["lane"] else ""
    visa_parts = [x for x in (elig_html, lane_html) if x]
    if row["sponsor_signal"]:
        visa_parts.append(f'<span class="meta">Sponsor: {_e(row["sponsor_signal"])}</span>')
    visa_val = " ".join(visa_parts) or '<span class="meta">Not specified</span>'
    sal_val = f'<strong class="inline-sal tnum">{_e(row["salary_text"])}</strong>' if row["salary_text"] else '<span class="meta">Not listed</span>'
    unavail = _unavailable_text(row)
    unavail_html = f'<p class="chip chip-err">{_e(unavail)}</p>' if unavail else ""
    reason_html = f'<div class="detail-section"><h3>Match summary</h3><p class="detail-why">{_e(row["reason"])}</p></div>' if row["reason"] else ""
    ev_html = f'<blockquote class="evidence-quote"><strong>Evidence:</strong> {_e(row["evidence"])}</blockquote>' if row["evidence"] else ""
    actions = [_btn("Tailor CV", "/api/tailor", {"id": row["id"]}, "btn-dark")]
    actions += _status_buttons(row, ("shortlist", "applied", "rejected"))
    if row["url"]:
        actions.append(f'<a class="btn-sec" href="{_a(row["url"])}" target="_blank" rel="noopener">Open Posting ↗</a>')
    actions.append(f'<a class="btn-ghost" href="/job/{row["id"]}">Full Page &amp; Q&amp;A →</a>')
    return (
        f'<article class="inbox-detail" data-job-panel="{row["id"]}"{hidden}>'
        f'<div class="detail-head"><div><h2><a href="/job/{row["id"]}">{_e(row["title"])}</a></h2>'
        f'<div class="detail-co">{_e(row["company"])}{loc}</div></div>'
        f'<div class="detail-head-badges">{_status_badge(row["status"])}{_score_pill(row["score"], full=True)}</div></div>'
        f'{_seen_bar(row, now=now)}{unavail_html}'
        f'<dl class="fact-strip tnum">'
        f'<div><dt>Timing</dt><dd title="{_a(stamp_full)}">{_e(stamp_short or "Unknown")}</dd></div>'
        f'<div><dt>Salary</dt><dd>{sal_val}</dd></div>'
        f'<div><dt>Visa &amp; Setup</dt><dd>{visa_val}</dd></div>'
        f'<div><dt>Source</dt><dd>{_via_html(row, cfg)} <span class="meta">#{row["id"]}</span></dd></div>'
        f'</dl>'
        f'{reason_html}{ev_html}'
        f'<div class="detail-actions">{"".join(actions)}</div></article>'
    )


def digest(rows, window_label, cfg=None, token="", title="digest", notice="", shortlist_count=0, poll_task=None, nav=None, selected_id=None):
    now = datetime.now().astimezone()
    unseen_rows = [r for r in rows if not ("seen_at" in r.keys() and r["seen_at"])]
    seen_rows = [r for r in rows if "seen_at" in r.keys() and r["seen_at"]]
    ordered = unseen_rows + seen_rows
    valid_ids = {r["id"] for r in ordered}
    if selected_id not in valid_ids:
        selected_id = ordered[0]["id"] if ordered else None

    scores = [r["score"] for r in rows if r["score"] is not None]
    top_score = max(scores) if scores else None
    today_short = now.strftime("%a, %d %b")
    today_dm = f"{now.day} {now:%b}"

    top_chip = (
        f'<span class="metric-chip tnum{" is-fire" if top_score >= 85 else ""}">Top match <b>{top_score}</b></span>'
        if top_score is not None else ""
    )
    shortlist_link = (
        f'<a class="btn-ghost tnum" href="/all?status=shortlist">Shortlist ({shortlist_count})</a>'
        if shortlist_count else '<a class="btn-ghost" href="/all?status=shortlist">Shortlist</a>'
    )
    mark_all_btn = (
        f'<button type="button" class="btn-ghost" data-mark-all-seen '
        f'data-ids="{_a(json.dumps([r["id"] for r in rows]))}"{" hidden" if not unseen_rows else ""}>Mark all seen</button>'
    )
    topbar = (
        '<header class="page-topbar">'
        f'<div class="topbar-left"><h1>Today\'s Digest</h1>'
        f'<span class="topbar-sub tnum">{_e(today_short)} · <span data-unseen-summary>{len(unseen_rows)} unseen</span> · {len(rows)} in {_e(window_label)}</span></div>'
        f'<div class="topbar-right">{top_chip}{shortlist_link}{mark_all_btn}{_btn("Fetch Jobs", "/api/fetch", {}, "btn-primary")}</div>'
        '</header>'
    )

    poll_attr = f' data-poll-task="{_a(poll_task)}"' if poll_task else ""
    note = f'<p class="notice" role="status"{poll_attr}>{_e(notice)}</p>' if notice else ""

    if ordered:
        unseen_sec = (
            f'<div class="inbox-group" data-group="unseen"{" hidden" if not unseen_rows else ""}>'
            f'<div class="inbox-group-head"><span>UNSEEN TODAY · <span class="tnum" data-group-count="unseen">{len(unseen_rows)}</span></span>'
            f'<span class="tnum">{_e(today_dm)}</span></div>'
            f'{"".join(_inbox_row(r, cfg, selected_id, now) for r in unseen_rows)}</div>'
        )
        seen_sec = (
            f'<div class="inbox-group" data-group="seen"{" hidden" if not seen_rows else ""}>'
            f'<div class="inbox-group-head"><span>SEEN EARLIER (24H) · <span class="tnum" data-group-count="seen">{len(seen_rows)}</span></span>'
            f'<span class="tnum">Last 24h</span></div>'
            f'{"".join(_inbox_row(r, cfg, selected_id, now) for r in seen_rows)}</div>'
        )
        details = "".join(_inbox_detail(r, cfg, selected_id, now) for r in ordered)
        content = f'<div class="inbox-split"><div class="inbox-list">{unseen_sec}{seen_sec}</div><div class="inbox-stage">{details}</div></div>'
    else:
        content = (
            '<div class="empty-state">'
            '<h2>All caught up for now</h2>'
            '<p>No new jobs matched your digest score threshold in the last 24 hours.</p>'
            '<div class="actions">'
            f'{_btn("Fetch Jobs Now", "/api/fetch", {}, "btn-primary")}'
            '<a class="btn-sec" href="/all">Browse All Jobs</a>'
            '<a class="btn-ghost" href="/onboarding/2">Adjust Preferences</a>'
            '</div></div>'
        )

    effective_nav = nav if nav is not None else {"unseen_digest": len(unseen_rows), "all_count": len(rows), "applied_count": 0}
    return layout(title, f"{note}{_add_job_box()}{content}", token, current=title,
                  sub=f"{len(rows)} jobs, {window_label}", nav=effective_nav, topbar=topbar)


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


def _job_row(row, cfg=None, applied_page=False):
    is_seen = bool("seen_at" in row.keys() and row["seen_at"])
    stage_cls = f' stage-{row["status"]}' if row["status"] in ("shortlist", "applied", "screening", "offer", "rejected") else ""
    cls = "job-row" + (" is-seen" if is_seen else "") + stage_cls
    stamp_short, stamp_full = job_stamp(row)
    via = _via_html(row, cfg)
    tags = [f'#{row["id"]}', via, f'status: {_e(row["status"])}']
    unavail = _unavailable_text(row)
    if unavail:
        tags.append(unavail)
    if stamp_short:
        tags.append(f'<span title="{_a(stamp_full)}">{_e(stamp_short)}</span>')
    if applied_page and row["applied_at"]:
        tags.append("applied " + local_time(row["applied_at"]))
    actions = [f'<a class="btn-sec" href="/job/{row["id"]}">View Details</a>']
    if row["url"]:
        actions.append(f'<a class="btn-sec" href="{_a(row["url"])}" target="_blank" rel="noopener">Open Posting</a>')
    actions.append(_btn("Tailor CV", "/api/tailor", {"id": row["id"]}, "btn-dark"))
    actions += _status_buttons(row, _STAGES if applied_page else ("shortlist", "applied", "rejected"))
    reason = f'<p class="job-row-reason">{_e(row["reason"])}</p>' if row["reason"] else ""
    evidence = f'<p class="job-row-evidence">Evidence: {_e(row["evidence"])}</p>' if row["evidence"] else ""
    loc = f' · {_e(row["location"])}' if row["location"] else ""
    return (
        f'<article class="{cls}">'
        f'<div class="job-row-head"><div class="job-row-title-wrap">'
        f'<span class="unseen-dot" aria-hidden="true"></span>'
        f'<a class="job-row-title" href="/job/{row["id"]}">{_e(row["title"])}</a></div>'
        f'<div class="detail-head-badges">{_status_badge(row["status"])}{_score_pill(row["score"])}</div></div>'
        f'<div class="job-row-co">{_e(row["company"])}{loc}</div>'
        f'{_chips(row)}{reason}{evidence}'
        f'<div class="job-row-foot"><div class="tags tnum">{" · ".join(tags)}</div>'
        f'<div class="actions">{"".join(actions)}</div></div></article>'
    )


def all_jobs(rows, qs=None, cfg=None, token="", nav=None):
    qs = qs or {}
    q = qs.get("q", "").strip()
    status = qs.get("status", "")
    seen = qs.get("seen", "").strip().lower()
    lane = qs.get("lane", "")
    elig = qs.get("eligibility", "")
    min_score = qs.get("min_score", "").strip()
    days = qs.get("days", "30") or "30"
    has_filters = any([q, status, seen, lane, elig, min_score, days != "30"])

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
    seen_opts = [("", "All seen states"), ("unseen", "Unseen only"), ("seen", "Seen only")]

    segs = [
        ("All", "/all", not status and not seen),
        ("Unseen", "/all?seen=unseen", seen == "unseen" and not status),
        ("Shortlist", "/all?status=shortlist", status == "shortlist"),
        ("Applied", "/all?status=applied", status == "applied"),
    ]
    seg_html = "".join(
        f'<a href="{href}" class="seg-link{" is-active" if active else ""}">{label}</a>'
        for label, href, active in segs
    )
    filter_bar = (
        '<form method="get" action="/all" class="filter-bar" aria-label="Filter jobs">'
        f'<div class="filter-top"><div class="seg-group" role="group" aria-label="Quick views">{seg_html}</div>'
        f'<div class="filter-search"><input type="search" name="q" value="{_a(q)}" aria-label="Keyword or company" '
        'placeholder="Search title, company, stack…" autocomplete="off"></div></div>'
        '<div class="filter-controls">'
        + _select("status", "Status", status_opts, status)
        + _select("seen", "Seen", seen_opts, seen)
        + _select("lane", "Work setup", lane_opts, lane)
        + _select("eligibility", "Eligibility", elig_opts, elig)
        + f'<label>Min score<input type="number" name="min_score" min="0" max="100" value="{_a(min_score)}" placeholder="Any"></label>'
        + _select("days", "Window", _DAYS_OPTIONS, days)
        + '<div class="filter-actions"><button type="submit" class="btn-primary">Apply</button>'
        + ('<a class="btn-ghost" href="/all">Reset</a>' if has_filters else "")
        + '</div></div></form>'
    )

    if page_rows:
        items = '<div class="job-list">' + "".join(_job_row(r, cfg, applied_page=r["status"] in _STAGES) for r in page_rows) + "</div>"
    elif has_filters:
        items = (
            '<div class="empty-state"><h2>No matching roles</h2><p>No jobs match your active filters.</p>'
            '<div class="actions"><a class="btn-sec" href="/all">Reset Filters</a></div></div>'
        )
    else:
        items = (
            '<div class="empty-state"><h2>No jobs stored yet</h2><p>Run a fetch or add a job manually above.</p>'
            f'<div class="actions">{_btn("Fetch Jobs Now", "/api/fetch", {}, "btn-primary")}</div></div>'
        )

    pager = ""
    if total_pages > 1:
        prev_btn = f'<a class="btn-sec" href="{_a(_page_href(qs, page_num - 1))}">Previous</a>' if page_num > 1 else '<span></span>'
        next_btn = f'<a class="btn-sec" href="{_a(_page_href(qs, page_num + 1))}">Next</a>' if page_num < total_pages else '<span></span>'
        pager = f'<nav class="pager" aria-label="Pagination">{prev_btn}<span class="meta tnum">Page {page_num} of {total_pages} ({total} jobs)</span>{next_btn}</nav>'

    days_label = dict(_DAYS_OPTIONS).get(days, "Last 30 days")
    heading = f"{total} matching jobs · {days_label.lower()}"
    topbar = (
        '<header class="page-topbar">'
        f'<div class="topbar-left"><h1>All Jobs</h1><span class="topbar-sub tnum">{_e(heading)}</span></div>'
        f'<div class="topbar-right">{_btn("Fetch Jobs", "/api/fetch", {}, "btn-primary")}</div></header>'
    )
    return layout("all", f"{_add_job_box()}{filter_bar}{items}{pager}", token, current="all", sub=heading, nav=nav, topbar=topbar)


def applied(rows, cfg=None, token="", nav=None):
    c_app = sum(r["status"] == "applied" for r in rows)
    c_scr = sum(r["status"] == "screening" for r in rows)
    c_off = sum(r["status"] == "offer" for r in rows)
    counts = f"{c_app} applied · {c_scr} screening · {c_off} offer"
    strip = (
        '<div class="pipeline-strip tnum">'
        f'<div class="pipe-stat"><span class="pipe-num">{c_app}</span><span class="pipe-lbl">Applied</span></div>'
        f'<div class="pipe-stat is-screening"><span class="pipe-num">{c_scr}</span><span class="pipe-lbl">Screening</span></div>'
        f'<div class="pipe-stat is-offer"><span class="pipe-num">{c_off}</span><span class="pipe-lbl">Offer</span></div>'
        '</div>'
    )
    empty = (
        '<div class="empty-state">'
        '<h2>No tracked applications yet</h2>'
        '<p>Mark any role as Applied from your Digest or All Jobs to track interviews and offers here.</p>'
        '<div class="actions"><a class="btn-primary" href="/">Open Digest</a><a class="btn-sec" href="/all?status=shortlist">View Shortlist</a></div>'
        '</div>'
    )
    listing = '<div class="job-list">' + "".join(_job_row(r, cfg, applied_page=True) for r in rows) + "</div>" if rows else empty
    topbar = (
        '<header class="page-topbar">'
        f'<div class="topbar-left"><h1>Tracked Applications</h1><span class="topbar-sub tnum">{_e(counts)}</span></div>'
        '<div class="topbar-right"><a class="btn-ghost" href="/all?status=shortlist">View Shortlist</a></div></header>'
    )
    return layout("applied", f"{strip}{listing}", token, current="applied", sub=counts, nav=nav, topbar=topbar)


def _file_label(url):
    name = url.rsplit("/", 1)[-1]
    return _FILE_LABELS.get(name, name)


def job(row, cfg=None, token="", files=(), nav=None, qa_data=None):
    now = datetime.now().astimezone()
    notes = json.loads(row["notes"] or "[]")
    notes_html = "".join(f'<li><span class="meta tnum">{local_time(n["at"])}</span> {_e(n["text"])}</li>' for n in notes)
    doc_files = [u for u in files if not u.endswith("/qa.html")]
    qa_url = next((u for u in files if u.endswith("/qa.html")), "")
    files_html = "".join(
        f'<li><a href="{_a(u)}" target="_blank" rel="noopener">{_e(_file_label(u))}</a></li>'
        for u in doc_files
    )
    saved_qa = qa_data if qa_data is not None else qa.load_saved(row["id"])
    prefill_q = (saved_qa or {}).get("question_text") or "\n".join(qa.default_questions(row, cfg))
    qa_inline_html = _render_qa_inline(saved_qa, qa_url=qa_url)
    qa_btn_label = "Regenerate Answers" if (saved_qa and saved_qa.get("questions")) else "Generate Answers"
    stamp_short, stamp_full = job_stamp(row, now=now)
    loc = f' · {_e(row["location"])}' if row["location"] else ""
    elig = (row["eligibility"] or "").lower()
    elig_html = f'<span class="chip {_ELIG[elig][1]}">{_ELIG[elig][0]}</span>' if elig in _ELIG else ""
    lane_html = _e(_LANES.get(row["lane"], row["lane"])) if row["lane"] else ""
    visa_parts = [x for x in (elig_html, lane_html) if x]
    if row["sponsor_signal"]:
        visa_parts.append(f'<span class="meta">Sponsor: {_e(row["sponsor_signal"])}</span>')
    visa_val = " ".join(visa_parts) or '<span class="meta">Not specified</span>'
    sal_val = f'<strong class="inline-sal tnum">{_e(row["salary_text"])}</strong>' if row["salary_text"] else '<span class="meta">Not listed</span>'
    unavail = _unavailable_text(row)
    unavail_html = f'<p class="chip chip-err">{_e(unavail)}</p>' if unavail else ""
    reason_html = f'<section class="detail-section"><h3>Match summary</h3><p class="detail-why">{_e(row["reason"])}</p></section>' if row["reason"] else ""
    ev_html = f'<blockquote class="evidence-quote"><strong>Evidence:</strong> {_e(row["evidence"])}</blockquote>' if row["evidence"] else ""
    stage_cls = f' stage-{row["status"]}' if row["status"] in ("shortlist", "applied", "screening", "offer", "rejected") else ""
    status_badge = _status_badge(row["status"])

    actions = [_btn("Tailor CV", "/api/tailor", {"id": row["id"]}, "btn-dark")]
    if row["url"]:
        actions.append(f'<a class="btn-sec" href="{_a(row["url"])}" target="_blank" rel="noopener">Open Posting ↗</a>')
    actions += _status_buttons(row, db.STATUSES)

    main_col = (
        f'<div class="detail-main{stage_cls}">'
        f'<div class="detail-head"><div><h2>{_e(row["title"])}</h2>'
        f'<div class="detail-co">{_e(row["company"])}{loc}</div></div>'
        f'<div class="detail-head-badges">{status_badge}{_score_pill(row["score"], full=True)}</div></div>'
        f'{_seen_bar(row, now=now)}{unavail_html}'
        f'<dl class="fact-strip tnum">'
        f'<div><dt>Timing</dt><dd title="{_a(stamp_full)}">{_e(stamp_short or "Unknown")}</dd></div>'
        f'<div><dt>Salary</dt><dd>{sal_val}</dd></div>'
        f'<div><dt>Visa &amp; Setup</dt><dd>{visa_val}</dd></div>'
        f'<div><dt>Source</dt><dd>{_via_html(row, cfg)} <span class="meta">#{row["id"]}</span></dd></div>'
        f'</dl>'
        f'<div class="detail-actions">{"".join(actions)}</div>'
        f'{reason_html}{ev_html}'
        f'<section class="detail-section"><h3>Job Description</h3><div class="desc-md">{_format_description(row["description"])}</div></section>'
        '</div>'
    )
    side_col = (
        '<aside class="detail-side">'
        f'<section class="side-section"><h3>Generated Documents</h3><ul class="file-list">{files_html or "<li class=\"meta\">No CV or cover letter generated yet. Click Tailor CV to generate them.</li>"}</ul></section>'
        '<section class="side-section qa-section" id="qa-section"><h3>Application Questions &amp; Email Draft</h3>'
        '<p class="meta qa-hint">Suggested questions are pre-filled below. Edit, add, or remove lines (or include a hiring email address), then click generate.</p>'
        f'<form data-api="/api/qa"><input type="hidden" name="id" value="{row["id"]}">'
        '<label>Questions (one per line)'
        f'<textarea name="questions" rows="5" required>{_e(prefill_q)}</textarea></label>'
        f'<div class="qa-form-actions"><button type="submit" class="btn-primary">{qa_btn_label}</button></div></form>'
        f'{qa_inline_html}</section>'
        f'<section class="side-section"><h3>Notes</h3><ul class="notes">{notes_html or "<li class=\"meta\">No notes yet.</li>"}</ul>'
        f'<form data-api="/api/note"><input type="hidden" name="id" value="{row["id"]}">'
        '<label>Add private note<textarea name="text" rows="2" required placeholder="Recruiter screen scheduled, referral name, follow-up date…"></textarea></label>'
        '<button type="submit" class="btn-sec">Save Note</button></form></section>'
        '</aside>'
    )
    topbar = (
        '<header class="page-topbar">'
        f'<div class="topbar-left"><h1>{_e(row["company"])}</h1>{status_badge}<span class="topbar-sub">{_e(row["title"])}</span></div>'
        '<div class="topbar-right"><a class="btn-ghost" href="/">← Digest</a><a class="btn-sec" href="/all">All Jobs</a></div></header>'
    )
    return layout(f"job {row['id']}", f'<div class="detail-layout">{main_col}{side_col}</div>', token,
                  sub=f"{row['title']} at {row['company']}", nav=nav, topbar=topbar)


def _masked_llm(cfg):
    rows = [("default", cfg["llm"]["default"])] + [(f, v) for f, v in cfg["llm"]["features"].items() if v]
    return "".join(
        f'<tr><td data-label="Scope">{_e(name)}</td><td data-label="Base URL">{_e(v.get("base_url") or "Not set")}</td>'
        f'<td data-label="Model">{_e(v.get("model") or "Not set")}</td>'
        f'<td data-label="API Key" class="tnum">{_e(config.mask(v.get("api_key", "")) or "Not set")}</td></tr>'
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

    ai = '<a class="btn-ghost" href="/onboarding/1">Clean up CV with AI</a>' if cv_exists and 3 in done else ""
    profile_sec = (
        '<section class="settings-section"><div class="section-head"><h3>Candidate Profile</h3>'
        f'<div class="actions"><a class="btn-sec" href="/onboarding/1">Edit Profile</a>{ai}</div></div>'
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
    prefs_sec = (
        '<section class="settings-section"><div class="section-head"><h3>Preferences &amp; Schedule</h3>'
        '<div class="actions"><a class="btn-sec" href="/onboarding/2">Edit Preferences</a></div></div>'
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
    topbar = (
        '<header class="page-topbar">'
        '<div class="topbar-left"><h1>Settings</h1><span class="topbar-sub">Local profile, preferences, and model configuration</span></div></header>'
    )
    body = (
        f'<section class="section-block"><h2>Setup Wizard Steps</h2><ol class="steps">{steps}</ol></section>'
        f'<div class="settings-grid">{profile_sec}{prefs_sec}</div>'
        '<section class="section-block"><div class="section-head"><h2>LLM Connections</h2>'
        '<div class="actions"><a class="btn-sec" href="/onboarding/3">Edit Default LLM</a><a class="btn-sec" href="/onboarding/4">Edit Models per Feature</a></div></div>'
        '<table class="resp-table"><thead><tr><th>Scope</th><th>Base URL</th><th>Model</th><th>API Key</th></tr></thead>'
        f'<tbody>{_masked_llm(cfg)}</tbody></table></section>'
    )
    return layout("settings", body, token, current="settings", sub="Local profile, preferences, and model configuration", nav=nav, topbar=topbar)


def _run_cells(r):
    if not r:
        return '<td data-label="Last Run" class="meta">Never</td><td data-label="Result" class="meta">Not fetched yet</td>'
    result = f'<span class="chip chip-err">{_e(r["error"])}</span>' if r["error"] else f'<span class="tnum">{r["count"]} jobs</span>'
    return f'<td data-label="Last Run" class="tnum">{local_time(r["ran_at"])}</td><td data-label="Result">{result}</td>'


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
    key_link = f'<a href="{_a(mod.KEY_URL)}" target="_blank" rel="noopener">Get an API key ↗</a>'
    if embedded:
        return (
            '<div data-source-key-fields class="source-key-fields">'
            f'<div class="source-key-head"><strong>{_e(mod.LABEL)} API credentials</strong>{key_link}</div>'
            f'{inputs}<button type="button" data-source-keys="{_a(name)}" class="btn-sm">Save key</button></div>'
        )
    link = terms + " " + key_link
    return (f'{link}<form data-api="/api/source/keys" class="source-key-form"><input type="hidden" name="name" value="{_a(name)}">'
            f'{inputs}<button type="submit" class="btn-sm">Save</button></form>')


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
        f'<td data-label="Actions" class="cell-actions">{_btn("Remove", "/api/feed/remove", {"url": f["url"]}, "btn-danger", "Remove feed " + (f.get("label") or f["url"]) + "?")}</td></tr>'
        for f in cfg["sources"].get("feeds", [])
    ) or '<tr><td colspan="5" class="meta">No custom RSS or Atom feeds added yet.</td></tr>'
    watched = "".join(
        f'<tr><td data-label="Company">{_e(w["company"])}</td><td data-label="Careers Page" class="meta">{_e(w["career_url"])}</td>'
        f'<td data-label="ATS">{_e(w["kind"])}</td>{_run_cells(runs.get("watch:" + w["company"]))}'
        f'<td data-label="Actions" class="cell-actions"><div class="actions">'
        f'{_toggle("/api/watch/toggle", {"id": w["id"]}, w["enabled"], "Enable " + w["company"])}'
        f'{_btn("Remove", "/api/watch/remove", {"id": w["id"]}, "btn-danger", "Stop watching " + w["company"] + "?")}</div></td></tr>'
        for w in watches
    ) or '<tr><td colspan="6" class="meta">No company career pages watched yet.</td></tr>'
    topbar = (
        '<header class="page-topbar">'
        '<div class="topbar-left"><h1>Sources</h1><span class="topbar-sub">Manage job boards, RSS feeds, and company career pages</span></div>'
        f'<div class="topbar-right">{_btn("Fetch Jobs Now", "/api/fetch", {}, "btn-primary")}</div></header>'
    )
    body = (
        '<section class="section-block"><h2>Public Job Boards</h2>'
        '<table class="resp-table"><thead><tr><th>Source</th><th>Terms</th><th>Last Run</th><th>Result</th><th>Status</th></tr></thead>'
        f'<tbody>{boards}</tbody></table></section>'
        '<section class="section-block"><h2>Custom RSS &amp; Atom Feeds</h2>'
        '<table class="resp-table"><thead><tr><th>Label</th><th>URL</th><th>Last Run</th><th>Result</th><th>Actions</th></tr></thead>'
        f'<tbody>{feeds}</tbody></table>'
        '<form data-api="/api/feed/add" class="inline-form"><div class="form-grid">'
        '<label>Feed URL<input type="url" name="url" required placeholder="https://example.com/jobs.rss…" autocomplete="off"></label>'
        '<label>Display label (optional)<input type="text" name="label" placeholder="e.g. Golang Weekly…" autocomplete="off"></label>'
        '</div><button type="submit" class="btn-sec">Add RSS Feed</button></form></section>'
        '<section class="section-block"><h2>Watched Company Career Pages</h2>'
        '<table class="resp-table"><thead><tr><th>Company</th><th>Careers Page</th><th>ATS</th><th>Last Run</th><th>Result</th><th>Actions</th></tr></thead>'
        f'<tbody>{watched}</tbody></table>'
        '<form data-api="/api/watch/add" class="inline-form"><div class="form-grid">'
        '<label>Company name<input type="text" name="company" required placeholder="e.g. Linear…" autocomplete="off"></label>'
        '<label>Careers page URL<input type="url" name="career_url" required placeholder="https://boards.greenhouse.io/…" autocomplete="off">'
        '<small class="meta">Greenhouse, Lever, Ashby, Workable, Recruitee, and Personio boards are detected automatically.</small></label>'
        '</div><button type="submit" class="btn-sec">Watch Company</button></form></section>'
    )
    return layout("sources", body, token, current="sources", sub="Manage job boards, RSS feeds, and company career pages", nav=nav, topbar=topbar)
