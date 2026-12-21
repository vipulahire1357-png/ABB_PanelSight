const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

function createPage(elements, responses = []) {
  const requests = [], navigations = [], storage = new Map();
  const document = {
    querySelector: selector => {
      const found = elements[selector] || null;
      if (found && !found.addEventListener) found.addEventListener = () => {};
      return found;
    },
    querySelectorAll: selector => elements[selector] || [],
    addEventListener() {},
  };
  const context = vm.createContext({
    document, window: {addEventListener() {}}, Image: class {}, URL,
    FormData: class { constructor(form) { this.form = form; } },
    location: {href: 'http://localhost/setup/', assign: url => navigations.push(String(url))},
    sessionStorage: {
      getItem: key => storage.get(key) || null,
      setItem: (key, value) => storage.set(key, value),
      removeItem: key => storage.delete(key),
    },
    fetch: async (url, options) => {
      requests.push({url, body: typeof options.body === 'string' ? JSON.parse(options.body) : options.body});
      const data = responses.shift() || {ok: true, reference_id: 'reference-1'};
      return {ok: true, json: async () => data};
    },
  });
  function load(file) {
    const source = fs.readFileSync(path.join(__dirname, '../../webapp/static/webapp/js', file), 'utf8');
    vm.runInContext(source, context, {filename: file});
  }
  return {load, requests, navigations};
}

function element(properties = {}) {
  const handlers = {};
  return {...properties, handlers, addEventListener: (event, fn) => { handlers[event] = fn; }};
}

test('Submit Golden Reference requires one image review and sends the signed proposal', async () => {
  const button = element({dataset: {url: '/submit/'}, hasAttribute: name => name === 'data-wiring-required'});
  const review = {checked: false};
  const page = createPage({'#submit-reference': button, '[data-wiring-token]': {value: 'signed-token'},
    '[data-reference-image-review]': review});
  page.load('workflow.js');
  await button.handlers.click({currentTarget: button});
  assert.equal(page.requests.length, 0);
  review.checked = true;
  await button.handlers.click({currentTarget: button});
  assert.deepEqual(page.requests[0].body.wiring_approval, {
    token: 'signed-token', image_reviewed: true,
  });
  assert.equal(page.navigations.length, 1);
});

test('Edited OCR and one image review submit without a second review', async () => {
  const button = element({dataset: {url: '/submit/'}, hasAttribute: () => true});
  const correction = element({dataset: {url: '/correct/', revision: '1'}});
  const label = {dataset: {obs: 'D01-U01', field: 'text'}, value: 'X1'};
  const page = createPage({'#submit-reference': button, '#save-corrections': correction,
    '.edit-label': [label], '[data-wiring-token]': {value: 'old-token'},
    '[data-reference-image-review]': {checked: true}}, [{ok: true, revision: 2, wiring_token: 'new-token'}]);
  page.load('workflow.js');
  label.value = 'X2';
  await button.handlers.click({currentTarget: button});
  assert.equal(page.requests.length, 2);
  assert.deepEqual(page.requests[0].body.edits, {'D01-U01': {text: 'X2', status: 'ok'}});
  assert.equal(page.requests[0].body.refresh_wiring_token, true);
  assert.deepEqual(page.requests[1].body.wiring_approval, {token: 'new-token', image_reviewed: true});
  assert.equal(page.navigations.length, 1);
});

test('Historical references also review the image without a wiring card', async () => {
  const button = element({dataset: {url: '/submit/'}, hasAttribute: () => false});
  const review = {checked: false};
  const page = createPage({'#submit-reference': button, '[data-reference-image-review]': review});
  page.load('workflow.js');
  await button.handlers.click({currentTarget: button});
  assert.equal(page.requests.length, 0);
  review.checked = true;
  await button.handlers.click({currentTarget: button});
  assert.equal(page.requests[0].body.image_reviewed, true);
});

test('Submit Inspection sends the revision without a checkbox', async () => {
  const button = element({dataset: {url: '/submit/', revision: '3'}});
  const page = createPage({'#submit-inspection': button, '#save-inspection-edits': {hidden: true}});
  page.load('inspection_workflow.js');
  await button.handlers.click({currentTarget: button});
  assert.deepEqual(page.requests[0].body, {revision: 3});
  assert.equal(page.navigations[0], '/inspect/');
});

test('Inspect submits the selected image and validated crop', async () => {
  const form = element({action: '/inspect/generate/'});
  const fields = {
    '#inspect-form': form, '#inspection-project': {value: 'project'}, '#panel-id': {value: 'panel'},
    '#reference-id': {value: 'reference'}, '#associate-name': {value: 'operator'},
    '#submit-project': {}, '#submit-panel': {}, '#submit-reference': {}, '#submit-associate': {},
    '#image-input': {files: [{}]}, '#crop-value': {value: '{"x":0,"y":0,"width":100,"height":100}'},
    '#inspect-button': {},
  };
  const page = createPage(fields);
  page.load('inspection_workflow.js');
  let prevented = false;
  await form.handlers.submit({preventDefault() { prevented = true; }});
  assert.equal(prevented, true);
  assert.equal(page.requests[0].body.form, form);
  assert.equal(fields['#submit-reference'].value, 'reference');
  assert.equal(page.navigations[0], '/inspect/?project=project');
});
