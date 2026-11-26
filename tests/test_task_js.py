import json
import shutil
import subprocess

import pytest

from offerbound.web.pages import _JS


@pytest.mark.skipif(not shutil.which("node"), reason="Node needed to execute browser JS")
@pytest.mark.parametrize("scenario", ["add", "cleanup", "error", "cancelled", "queued", "disconnected", "reconnected"])
def test_task_completion_in_browser_js(scenario):
    script = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
const scenario = SCENARIO;
const field = {value: 'original CV'}, error = {hidden: true}, timers = [], handlers = {};
const notice = {dataset: {pollTask: 'task-id'}, hasAttribute: () => true,
  querySelector: () => field};
const location = {pathname: '/', href: '', reload() {throw Error('must not reload')}};
let requests = [];
const document = {
  hidden: false,
  querySelector: s => s === '[data-poll-task]' && scenario !== 'add' ? notice : null,
  getElementById: id => id === 'cleanup-error' ? error : null,
  addEventListener: (name, fn) => handlers[name] = fn,
};
const task = {state: scenario === 'error' ? 'error' : scenario === 'cancelled' ? 'cancelled'
  : scenario === 'queued' ? 'queued' : 'done', result: {id: 7, cv_markdown: '# Clean <b>'}, error: 'Friendly error'};
vm.runInNewContext(SOURCE, {document, location, window: {innerWidth: 1000},
  FormData: class {forEach(fn) {fn('posting', 'text')}},
  setTimeout: fn => timers.push(fn), clearTimeout() {},
  fetch: async (url, options) => {
    requests.push([url, options]);
    if(scenario === 'disconnected'||scenario === 'reconnected'&&requests.length===1) throw Error('offline');
    return {ok: true, json: async () => url === '/api/add' ? {queued: true, task: 'task-id'} : task};
  },
});
const flush = () => new Promise(resolve => setImmediate(resolve));
(async () => {
  if(scenario === 'add') {
    const button = {textContent: 'Add job'};
    handlers.submit({target: {closest: () => ({dataset: {api: '/api/add'}, querySelector: () => button})}, preventDefault() {}});
    await flush();
    assert.equal(location.href, '/job/7');
  } else {
    await flush();
    if(scenario === 'cleanup') assert.equal(field.value, '# Clean <b>');
    else assert.equal(field.value, 'original CV');
    if(['error', 'cancelled', 'disconnected'].includes(scenario)) {
      assert.equal(error.hidden, false);
      assert.ok(error.textContent.length);
    }
    if(scenario === 'queued') {
      for(let i = 0; i < 125; i++) {
        assert.ok(timers.length, 'cleanup must keep polling while queued');
        timers.shift()();
        await flush();
      }
    }
    if(scenario === 'reconnected') {
      assert.equal(error.hidden, false);
      timers.shift()();
      await flush();
      assert.equal(field.value, '# Clean <b>');
      assert.equal(error.hidden, true);
    }
    assert.equal(location.href, '');
    assert.ok(requests.every(([url, options]) => !options), 'cleanup must not save');
  }
})().catch(e => {console.error(e); process.exitCode = 1});
"""
    result = subprocess.run(["node"], input=script.replace("SCENARIO", json.dumps(scenario)).replace("SOURCE", json.dumps(_JS)),
                            text=True, capture_output=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(not shutil.which("node"), reason="Node needed to execute browser JS")
def test_inbox_seen_and_theme_toggle_in_browser_js():
    script = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
const handlers = {};
function mkEl(tag, ds) {
  const classes = new Set();
  return {
    tagName: tag, dataset: ds || {}, hidden: false, textContent: '', disabled: false,
    attrs: {},
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k] || null; },
    classList: {
      add(c) { classes.add(c); },
      remove(c) { classes.delete(c); },
      toggle(c, on) { on ? classes.add(c) : classes.delete(c); },
      contains(c) { return classes.has(c); },
    },
    closest() { return null; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
  };
}
const row1 = mkEl('BUTTON', {selectJob: '1', seen: '0'});
const row2 = mkEl('BUTTON', {selectJob: '2', seen: '0'});
const panel1 = mkEl('ARTICLE', {jobPanel: '1'});
const panel2 = mkEl('ARTICLE', {jobPanel: '2'});
panel2.hidden = true;
const seenLabel2 = mkEl('SPAN', {seenLabel: '2'});
const seenBtn2 = mkEl('BUTTON', {toggleSeen: '2', nextSeen: '1'});
panel2.querySelector = s => s === '[data-seen-label]' ? seenLabel2 : s === '[data-toggle-seen]' ? seenBtn2 : null;
const badge = mkEl('SPAN', {unseenBadge: ''});
const themeBtn = mkEl('BUTTON', {themeToggle: ''});
const docEl = {dataset: {theme: 'light'}, setAttribute(k, v) { if (k === 'data-theme') this.dataset.theme = v; }};
const calls = [];
const document = {
  hidden: false,
  documentElement: docEl,
  querySelector: s => {
    if (s === 'meta[name=ob-token]') return {content: 'tok123'};
    if (s === '[data-select-job="2"]') return row2;
    if (s === '[data-job-panel="2"]') return panel2;
    return null;
  },
  querySelectorAll: s => {
    if (s === '[data-select-job]') return [row1, row2];
    if (s === '[data-job-panel]') return [panel1, panel2];
    if (s === '[data-unseen-badge]') return [badge];
    if (s === '[data-theme-toggle]') return [themeBtn];
    return [];
  },
  getElementById: () => null,
  addEventListener: (name, fn) => { (handlers[name] = handlers[name] || []).push(fn); },
};
const localStorage = { setItem() { throw new Error('SecurityError'); }, getItem() { return null; } };
vm.runInNewContext(SOURCE, {
  document, location: {pathname: '/', href: '', reload() {}},
  window: {innerWidth: 1200}, localStorage,
  setTimeout() {}, clearTimeout() {},
  fetch: async (url, opts) => {
    const body = opts && opts.body ? JSON.parse(opts.body) : null;
    calls.push([url, body]);
    const unseen = body && body.seen ? 1 : 2;
    return {ok: true, json: async () => ({ok: true, id: body && body.id, seen: !!(body && body.seen), seen_at: body && body.seen ? '2026-11-26T08:00:00Z' : null, unseen_digest: unseen})};
  },
});
const flush = () => new Promise(resolve => setImmediate(resolve));
function fireClick(target) {
  (handlers.click || []).forEach(fn => fn({target, preventDefault() {}}));
}
(async () => {
  // 1. Click unseen row 2 -> switches panel & marks seen
  row2.closest = s => s === '[data-select-job]' ? row2 : null;
  fireClick(row2);
  await flush();
  assert.equal(panel1.hidden, true);
  assert.equal(panel2.hidden, false);
  assert.equal(calls[0][0], '/api/seen');
  assert.deepEqual(calls[0][1], {id: 2, seen: true});
  assert.equal(row2.dataset.seen, '1');
  assert.equal(badge.textContent, '1 new');
  assert.equal(seenBtn2.dataset.nextSeen, '0');

  // 2. Click manual toggle -> marks unread
  seenBtn2.closest = s => s === '[data-toggle-seen]' ? seenBtn2 : null;
  fireClick(seenBtn2);
  await flush();
  assert.equal(calls[1][0], '/api/seen');
  assert.deepEqual(calls[1][1], {id: 2, seen: false});
  assert.equal(row2.dataset.seen, '0');
  assert.equal(badge.textContent, '2 new');

  // 3. Click theme toggle despite SecurityError in localStorage
  themeBtn.closest = s => s === '[data-theme-toggle]' ? themeBtn : null;
  fireClick(themeBtn);
  assert.equal(docEl.dataset.theme, 'dark');
  fireClick(themeBtn);
  assert.equal(docEl.dataset.theme, 'light');
})().catch(e => {console.error(e); process.exitCode = 1;});
"""
    result = subprocess.run(["node"], input=script.replace("SOURCE", json.dumps(_JS)),
                            text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
