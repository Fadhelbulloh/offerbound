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
