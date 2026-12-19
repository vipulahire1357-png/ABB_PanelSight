(() => {
  'use strict';
  const $ = (s, root = document) => root.querySelector(s);
  const $$ = (s, root = document) => [...root.querySelectorAll(s)];
  const workspace = $('#inspection-output'), queue = $('#panel-queue');
  if (!workspace) return;
  const project = $('#inspection-project'), panel = $('#panel-id'), inspector = $('#inspector-name');
  const reference = $('#reference-id'), form = $('#panel-prepare-form'), notice = $('#notice');
  const csrf = $('meta[name="csrf-token"]').content;
  const urlFor = (key, id) => workspace.dataset[key].replace('00000000-0000-0000-0000-000000000000', encodeURIComponent(id));
  const message = (text, error = false) => {
    notice.textContent = text; notice.classList.toggle('error', error); notice.hidden = false;
    notice.scrollIntoView({behavior: 'smooth', block: 'nearest'});
  };
  const json = async (url, body) => {
    const response = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrf}, body: JSON.stringify(body)});
    const data = await response.json();
    if (!response.ok || !data.ok) throw new Error(data.error || 'Request failed.');
    return data;
  };
  const uuid = () => {
    if (crypto.randomUUID) return crypto.randomUUID();
    const b = crypto.getRandomValues(new Uint8Array(16)); b[6] = (b[6] & 15) | 64; b[8] = (b[8] & 63) | 128;
    const h = [...b].map(n => n.toString(16).padStart(2, '0')).join('');
    return [h.slice(0, 8), h.slice(8, 12), h.slice(12, 16), h.slice(16, 20), h.slice(20)].join('-');
  };
  let prepareKey = null, referenceRequest = 0, editing = null, initialValues = new Map(), refreshing = false;
  const resetKey = () => { prepareKey = null; };
  for (const field of [project, panel, inspector, reference, $('#image-input'), $('#confirm-crop')]) {
    field?.addEventListener('change', resetKey);
  }
  $('#confirm-crop')?.addEventListener('click', resetKey);
  project?.addEventListener('change', async () => {
    const seq = ++referenceRequest, selected = project.value;
    reference.replaceChildren(new Option('Select a registered device', ''));
    $('#reference-message').hidden = false;
    if (!selected) return;
    try {
      const response = await fetch(urlFor('referencesTemplate', selected));
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.error || 'Could not load devices.');
      if (seq !== referenceRequest || project.value !== selected) return;
      for (const ref of data.references) reference.add(new Option(ref.device_name, ref.reference_id));
      $('#reference-message').hidden = !!data.references.length;
    } catch (err) { if (seq === referenceRequest) message(err.message, true); }
  });
  const validContext = () => {
    for (const [field, label] of [[project, 'Project'], [panel, 'Panel ID'], [inspector, 'Inspector Name'], [reference, 'Device Name']]) {
      if (!field.value.trim()) { field.focus(); message(`${label} is required.`, true); return false; }
    }
    return true;
  };
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (!validContext()) return;
    if (!$('#image-input').files?.length || !$('#crop-value').value) return message('Choose an image and confirm its crop.', true);
    const button = $('#prepare-device'); button.disabled = true;
    prepareKey ||= uuid();
    const data = new FormData(form);
    for (const [key, value] of Object.entries({project_id: project.value, panel_id: panel.value,
      inspector_name: inspector.value, reference_id: reference.value, request_key: prepareKey})) data.set(key, value);
    try {
      const response = await fetch(form.action, {method: 'POST', headers: {'X-CSRFToken': csrf}, body: data});
      const result = await response.json();
      if (!response.ok || !result.ok) throw new Error(result.error || 'Could not save the image.');
      location.assign(`/inspect/?project=${encodeURIComponent(project.value)}`);
    } catch (err) { message(err.message, true); button.disabled = false; }
  });
  const cancelReplace = () => {
    $('#replace-id').value = ''; reference.disabled = false; $('#cancel-replace').hidden = true;
    $('#prepare-device').textContent = 'Submit'; window.PanelSightCrop?.clear(); resetKey();
  };
  $$('.replace-pending').forEach(button => button.addEventListener('click', () => {
    cancelReplace(); $('#replace-id').value = button.dataset.id; reference.value = button.dataset.reference; reference.disabled = true;
    $('#cancel-replace').hidden = false; $('#prepare-device').textContent = 'Replace pending image';
    reference.scrollIntoView({behavior: 'smooth', block: 'center'});
    message('Choose a new image and confirm its crop to replace this pending image.');
  }));
  $('#cancel-replace').addEventListener('click', cancelReplace);
  $$('.remove-pending').forEach(button => button.addEventListener('click', async () => {
    if (!confirm('Remove this pending device image?')) return;
    button.disabled = true;
    try { await json(button.dataset.url, {}); location.reload(); }
    catch (err) { message(err.message, true); button.disabled = false; }
  }));
  $('#start-panel').addEventListener('click', async event => {
    const button = event.currentTarget, ids = button.dataset.ids.split(',').filter(Boolean);
    if (!ids.length) return;
    const storageKey = 'panelsight-start-' + ids.slice().sort().join(',');
    const key = sessionStorage.getItem(storageKey) || uuid(); sessionStorage.setItem(storageKey, key);
    button.disabled = true;
    try {
      await json(urlFor('startTemplate', project.value), {panel_id: panel.value, inspector_name: inspector.value, request_key: key, draft_ids: ids});
      sessionStorage.removeItem(storageKey);
      location.assign(`/inspect/?project=${encodeURIComponent(project.value)}`);
    } catch (err) { message(err.message, true); button.disabled = false; }
  });

  const refresh = async () => {
    if (refreshing || editing) return;
    refreshing = true;
    try {
      const response = await fetch(workspace.dataset.queueUrl);
      const data = await response.json();
      if (!response.ok || !data.ok || data.signature === queue.dataset.signature || editing) return;
      const open = new Set($$('details[open][data-open-key]', queue).map(el => el.dataset.openKey));
      queue.innerHTML = data.html; queue.dataset.signature = data.signature;
      $$('details[data-open-key]', queue).forEach(el => { el.open = open.has(el.dataset.openKey); });
    } catch (_) { /* A later poll can recover the queue. */ }
    finally { refreshing = false; }
  };
  queue.addEventListener('click', async event => {
    const button = event.target.closest('button');
    if (!button) return;
    const device = button.closest('[data-device]'), record = button.closest('[data-panel]');
    if (button.matches('.panel-edit') && device) {
      if (editing) return message('Save or cancel the current device edits first.', true);
      editing = device; initialValues = new Map();
      $$('.panel-edit-label', device).forEach(input => {
        initialValues.set(input, input.value); input.hidden = false; input.previousElementSibling.hidden = true;
      });
      button.hidden = true; $('.panel-save', device).hidden = false; $('.panel-cancel', device).hidden = false;
    } else if (button.matches('.panel-cancel') && device) {
      for (const [input, value] of initialValues) { input.value = value; input.hidden = true; input.previousElementSibling.hidden = false; }
      $('.panel-edit', device).hidden = false; button.hidden = true; $('.panel-save', device).hidden = true;
      editing = null; refresh();
    } else if (button.matches('.panel-save') && device) {
      const edits = {};
      for (const [input, value] of initialValues) if (input.value !== value) edits[input.dataset.obs] = input.value;
      button.disabled = true;
      try {
        await json(urlFor('correctTemplate', device.dataset.device), {revision: Number(device.dataset.revision), edits});
        editing = null; await refresh(); message('Device corrections saved.');
      } catch (err) { message(err.message, true); button.disabled = false; }
    } else if (button.matches('.panel-retry') && device) {
      button.disabled = true;
      try { await json(urlFor('retryTemplate', device.dataset.device), {}); await refresh(); }
      catch (err) { message(err.message, true); button.disabled = false; }
    } else if (button.matches('.panel-submit') && record) {
      if (editing) return message('Save or cancel device edits before submitting the panel.', true);
      button.disabled = true; button.textContent = 'Submitting…';
      try { await json(urlFor('submitTemplate', record.dataset.panel), {}); await refresh(); message('Panel submitted for comparison.'); }
      catch (err) { message(err.message, true); button.disabled = false; button.textContent = 'Submit for Comparison'; }
    }
  });
  setInterval(refresh, 5000);
})();
