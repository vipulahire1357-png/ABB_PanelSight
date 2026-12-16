(() => {
  'use strict';
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const notice = $('#notice');
  const csrf = () => $('meta[name="csrf-token"]')?.content || '';
  const message = (text, error = false) => {
    if (!notice) return;
    notice.textContent = text;
    notice.classList.toggle('error', error);
    notice.hidden = false;
    notice.scrollIntoView({behavior: 'smooth', block: 'nearest'});
  };
  const post = async (url, body) => {
    const response = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrf()}, body: JSON.stringify(body)});
    const data = await response.json();
    if (!response.ok || !data.ok) throw new Error(data.error || 'Request failed.');
    return data;
  };

  const project = $('#inspection-project'), panel = $('#panel-id'), reference = $('#reference-id'), associate = $('#associate-name');
  const projectHidden = $('#submit-project'), panelHidden = $('#submit-panel'), referenceHidden = $('#submit-reference'), associateHidden = $('#submit-associate');
  const referenceMessage = $('#reference-message'), inspectForm = $('#inspect-form');
  const fillChoices = (items, selected = '') => {
    reference.replaceChildren(new Option('Select a registered device class', ''));
    for (const item of items) reference.add(new Option(item.device_class, item.reference_id));
    if (selected) reference.value = selected;
    reference.disabled = !items.length;
    const button = $('#inspect-button');
    if (button) button.disabled = !items.length;
    if (referenceMessage) {
      referenceMessage.hidden = items.length > 0;
      if (!items.length) referenceMessage.textContent = 'No Golden References have been submitted for this project. Create a Golden Reference in Inspection Setup before inspecting devices.';
    }
  };
  project?.addEventListener('change', async () => {
    reference.disabled = true;
    if (!project.value) { fillChoices([]); return; }
    try {
      const response = await fetch(`/projects/${encodeURIComponent(project.value)}/references/`, {headers: {'X-CSRFToken': csrf()}});
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.error || 'Could not load Golden References.');
      fillChoices(data.references);
    } catch (err) { fillChoices([]); message(err.message, true); }
  });

  inspectForm?.addEventListener('submit', async event => {
    event.preventDefault();
    for (const field of [project, panel, reference, associate]) {
      if (!field.value.trim()) { field.focus(); return message(`${field.labels?.[0]?.innerText?.replace('*', '').trim() || 'Required field'} is required.`, true); }
    }
    if (/[\u0000-\u001f\u007f]/.test(panel.value)) { panel.focus(); return message('Panel ID cannot contain control characters.', true); }
    const input = $('#image-input');
    if (!input.files?.length) return message('Choose an image or capture a photo first.', true);
    if (!$('#crop-value').value) return message('Confirm the manual crop before inspecting.', true);
    projectHidden.value = project.value; panelHidden.value = panel.value;
    referenceHidden.value = reference.value; associateHidden.value = associate.value;
    const button = $('#inspect-button');
    button.disabled = true; button.innerHTML = '<span class="spinner"></span> Inspecting with ABBY…';
    try {
      const response = await fetch(inspectForm.action, {method: 'POST', headers: {'X-CSRFToken': csrf()}, body: new FormData(inspectForm)});
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.error || 'Inspection failed.');
      sessionStorage.removeItem('panelsight-generation-key');
      location.assign(`/inspect/?project=${encodeURIComponent(project.value)}`);
    } catch (err) { message(err.message, true); button.disabled = false; button.innerHTML = 'Inspect <span>→</span>'; }
  });

  const editButton = $('#edit-inspection'), saveButton = $('#save-inspection-edits'), cancelButton = $('#cancel-inspection-edits');
  let startingValues = new Map();
  editButton?.addEventListener('click', () => {
    startingValues = new Map();
    $$('.inspect-edit-label').forEach(input => { startingValues.set(input, input.value); input.hidden = false; input.previousElementSibling.hidden = true; });
    editButton.hidden = true; saveButton.hidden = false; cancelButton.hidden = false;
  });
  cancelButton?.addEventListener('click', () => location.reload());
  saveButton?.addEventListener('click', async () => {
    const edits = {};
    $$('.inspect-edit-label').forEach(input => {
      if (input.value !== startingValues.get(input)) edits[input.dataset.obs] = input.value;
    });
    saveButton.disabled = true;
    try {
      await post(saveButton.dataset.url, {revision: Number(saveButton.dataset.revision), edits});
      location.reload();
    } catch (err) { message(err.message, true); saveButton.disabled = false; }
  });
  $('#reanalyse-inspection')?.addEventListener('click', async event => {
    const button = event.currentTarget;
    if (!confirm('Reanalyse the saved canonical crop? This replaces the current reviewed labels and records the prior run.')) return;
    button.disabled = true; button.textContent = 'Reanalysing…';
    try { await post(button.dataset.url, {revision: Number(button.dataset.revision)}); location.reload(); }
    catch (err) { message(err.message, true); button.disabled = false; button.textContent = 'Reanalyse this crop'; }
  });
  $('#discard-inspection')?.addEventListener('click', async event => {
    const button = event.currentTarget;
    if (!confirm('Discard this inspection draft and choose different details or an image?')) return;
    button.disabled = true;
    try {
      await post(button.dataset.url, {});
      sessionStorage.removeItem('panelsight-generation-key');
      const url = new URL(location.href); url.searchParams.set('project', project?.value || ''); location.assign(url);
    } catch (err) { message(err.message, true); button.disabled = false; }
  });
  $('#submit-inspection')?.addEventListener('click', async event => {
    const button = event.currentTarget;
    if (!$('#confirm-inspection').checked) return message('Confirm that these observations represent what is visible in the inspected image.', true);
    if (!saveButton.hidden) return message('Save or cancel your label edits before submitting.', true);
    if (!confirm('Submit this inspection and compare it with its Golden Reference?')) return;
    button.disabled = true; button.textContent = 'Saving and comparing…';
    try {
      const data = await post(button.dataset.url, {revision: Number(button.dataset.revision), confirmed: true});
      sessionStorage.removeItem('panelsight-generation-key');
      location.assign('/inspect/');
    } catch (err) { message(err.message, true); button.disabled = false; button.textContent = 'Submit Inspection'; }
  });
})();
