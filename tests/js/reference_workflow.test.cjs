const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const script = fs.readFileSync(path.join(__dirname, '../../webapp/static/webapp/js/reference_workflow.js'), 'utf8');

function setup(fetch) {
  const timers = [], events = {};
  const project = {value: 'project', addEventListener() {}};
  const form = {querySelector: () => project, addEventListener() {}};
  const workspace = {dataset: {statusUrl: '/status/', state: 'processing', signature: 'old'},
    open: false, innerHTML: 'original', querySelector(s) { return this.open && s.includes('[open]') ? {} : null; }};
  const label = {};
  const row = {dataset: {statusUrl: '/status/', state: 'processing', signature: 'old'},
    querySelector(s) { return s === '[data-group-progress]' ? label : {hidden: true}; }};
  const document = {
    querySelector(s) {
      if (s === '#reference-group-form') return form;
      if (s === '#reference-suggestions') return {textContent: '{}'};
      if (s === '#reference-workspace') return workspace;
      if (s === '#panel-suggestions' || s === '#vertical-suggestions') return {replaceChildren() {}};
      return null;
    },
    querySelectorAll(s) {
      if (s === '#reference-workspace, .reference-group-row[data-status-url]') return [workspace, row];
      if (s === '[data-status-url]') return [row];
      return [];
    },
    addEventListener(name, handler) { events[name] = handler; }
  };
  vm.runInNewContext(script, {document, fetch, URL, location: {href: 'http://localhost/?group=1'},
    window: {setTimeout(fn) { timers.push(fn); }}});
  return {timers, events, workspace, row, label};
}

test('one status request serves both surfaces and stops at completion', async () => {
  let calls = 0;
  const page = setup(async () => {
    calls++;
    return {ok: true, json: async () => ({state: 'completed', signature: 'new', completed: 4, total: 4,
      html: 'workspace', detail_html: 'details'})};
  });
  page.workspace.open = true;
  await page.timers.shift()();
  assert.equal(calls, 1);
  assert.equal(page.workspace.innerHTML, 'original');
  assert.equal(page.row.dataset.state, 'completed');
  assert.equal(page.label.textContent, 'Completed · 4 of 4');
  page.workspace.open = false;
  page.events.toggle({target: {matches: () => true, open: false,
    closest: () => page.workspace}});
  assert.equal(page.workspace.innerHTML, 'workspace');
  await page.timers.shift()();
  assert.equal(calls, 1);
});

test('temporary network failures reconnect on the next interval', async () => {
  let calls = 0;
  const page = setup(async () => {
    if (++calls === 1) throw new Error('offline');
    return {ok: true, json: async () => ({state: 'completed', signature: 'new', completed: 1, total: 1,
      html: 'workspace', detail_html: 'details'})};
  });
  await page.timers.shift()();
  await page.timers.shift()();
  assert.equal(calls, 2);
  assert.equal(page.workspace.dataset.state, 'completed');
});
