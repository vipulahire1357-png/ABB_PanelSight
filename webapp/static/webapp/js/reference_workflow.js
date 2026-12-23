(() => {
  'use strict';
  const $ = (s, root = document) => root.querySelector(s);
  const $$ = (s, root = document) => [...root.querySelectorAll(s)];
  const notice = $('#notice');
  const csrf = () => $('meta[name="csrf-token"]')?.content || '';
  const message = (text, error = false) => {
    if (!notice) return;
    notice.textContent = text; notice.hidden = false; notice.classList.toggle('error', error);
    notice.scrollIntoView({block: 'nearest', behavior: 'smooth'});
  };
  const request = async (url, options = {}) => {
    const response = await fetch(url, {...options, headers: {'X-Requested-With': 'XMLHttpRequest',
      'X-CSRFToken': csrf(), ...(options.headers || {})}});
    let data;
    try { data = await response.json(); } catch { throw new Error('The request could not be completed. Reload and try again.'); }
    if (!response.ok || data.ok === false) throw new Error(data.error || (data.errors || []).join(' ') || 'Request failed.');
    return data;
  };
  const post = (url, data = new FormData()) => request(url, {method: 'POST', body: data});
  const json = (url, data) => request(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)});
  const visit = (id, project) => {
    const url = new URL(location.href);
    url.searchParams.set('group', id);
    if (project) { url.searchParams.set('project', project); url.searchParams.set('filter_project', project); url.searchParams.delete('vertical'); }
    location.assign(url);
  };
  const form = $('#reference-group-form');
  if (!form) return;
  const suggestions = JSON.parse($('#reference-suggestions').textContent);
  const suggest = () => {
    const values = suggestions[$('[name="project_id"]', form).value] || {};
    for (const [id, list] of [['#panel-suggestions', values.panels], ['#vertical-suggestions', values.verticals]]) {
      $(id).replaceChildren(...(list || []).map(value => { const option = document.createElement('option'); option.value = value; return option; }));
    }
  };
  $('[name="project_id"]', form).addEventListener('change', suggest); suggest();
  const submit = async (event, work) => {
    event.preventDefault();
    const button = $('button[type="submit"]', event.currentTarget);
    if (button.disabled) return;
    button.disabled = true;
    try { await work(event.currentTarget); } catch (err) { message(err.message, true); }
    finally { button.disabled = false; }
  };
  form.addEventListener('submit', event => submit(event, async current => {
    const result = await post(current.action, new FormData(current));
    visit(result.group_id, $('[name="project_id"]', current).value);
  }));
  const deviceForm = $('#reference-device-form');
  const cancelReplace = () => {
    if (!deviceForm) return;
    $('[name="replace_id"]', deviceForm).value = '';
    const name = $('[name="device_name"]', deviceForm); name.readOnly = false; name.value = '';
    $('#cancel-replace').hidden = true;
    $('button[type="submit"]', deviceForm).textContent = 'Submit Device';
    window.PanelSightCrop?.clear();
  };
  $('#cancel-replace')?.addEventListener('click', cancelReplace);
  deviceForm?.addEventListener('submit', event => submit(event, async current => {
    const file = window.PanelSightCrop?.getFile?.() || $('#image-input')?.files?.[0];
    const crop = window.PanelSightCrop?.getCrop?.() || JSON.parse($('#crop-value')?.value || 'null');
    if (!file || !crop) throw new Error('Choose an image and confirm its crop first.');
    const data = new FormData(current); data.set('image', file); data.set('crop', JSON.stringify(crop));
    const result = await post(current.action, data);
    const groupId = new URL(location.href).searchParams.get('group');
    if (groupId && result.draft_id) visit(groupId);
    else location.reload();
  }));
  $('#reference-filters')?.addEventListener('change', event => {
    if (!event.target.matches('[data-auto-filter]')) return;
    const filter = event.currentTarget;
    if (event.target.name === 'filter_project') $('[name="vertical"]', filter).value = '';
    filter.submit();
  });
  const loadDevice = async details => {
    const target = $('[data-detail-content]', details);
    if (target.dataset.loaded === 'true') return;
    target.textContent = 'Loading reference evidence…';
    try { const data = await request(details.dataset.detailUrl); target.innerHTML = data.html; target.dataset.loaded = 'true'; }
    catch (err) { target.textContent = err.message; }
  };
  document.addEventListener('toggle', event => {
    if (event.target.matches?.('[data-device-details]') && event.target.open) loadDevice(event.target);
  }, true);
  const openGroup = async button => {
    const content = $('.reference-group-content', button.closest('.reference-group-row'));
    if (!content.hidden) { content.hidden = true; button.setAttribute('aria-expanded', 'false'); button.textContent = 'Open'; return; }
    content.hidden = false; button.setAttribute('aria-expanded', 'true'); button.textContent = 'Close';
    content.textContent = 'Loading devices…';
    try { const data = await request(button.dataset.openGroup); content.innerHTML = data.html;
      button.closest('.reference-group-row').dataset.signature = data.signature; }
    catch (err) { content.textContent = err.message; }
  };
  const pollRow = async row => {
    const url = row.dataset.statusUrl || row.dataset.pollUrl;
    if (!url) return;
    const data = await request(url);
    const label = $('[data-group-progress]', row);
    const labels = {preparing: 'Preparing', queued: 'Queued', processing: 'Processing', completed: 'Completed', attention: 'Needs attention', failed: 'Failed'};
    if (label) label.textContent = (labels[data.state] || data.state) + ' · ' + data.completed + ' of ' + data.total;
    const content = $('.reference-group-content', row);
    if (content && !content.hidden && $('[data-device-details][open]', content)) return;
    if (row.dataset.signature && row.dataset.signature !== data.signature && content && !content.hidden &&
        !$('[data-device-details][open]', content)) {
      const detail = await request($('[data-open-group]', row).dataset.openGroup);
      content.innerHTML = detail.html;
    }
    row.dataset.signature = data.signature;
    row.dataset.state = data.state;
  };
  const refreshReview = async element => {
    const details = element.closest('[data-device-details]');
    const url = details?.dataset.detailUrl;
    const row = element.closest('.reference-group-row');
    const workspace = element.closest('#reference-workspace');
    if (row) {
      const button = $('[data-open-group]', row), content = $('.reference-group-content', row);
      const data = await request(button.dataset.openGroup); content.innerHTML = data.html;
      await pollRow(row);
      const next = $$('[data-device-details]', content).find(d => d.dataset.detailUrl === url);
      if (next) { next.open = true; await loadDevice(next); }
    } else if (workspace) {
      const data = await request(workspace.dataset.statusUrl);
      workspace.innerHTML = data.html; workspace.dataset.signature = data.signature; workspace.dataset.state = data.state;
      const next = $$('[data-device-details]', workspace).find(d => d.dataset.detailUrl === url);
      if (next) { next.open = true; await loadDevice(next); }
    }
  };
  const withButton = async (button, work) => {
    if (button.disabled) return;
    button.disabled = true;
    try { await work(); } catch (err) { message(err.message, true); }
    finally { button.disabled = false; }
  };
  document.addEventListener('click', event => {
    const button = event.target.closest('button, [data-select-group]');
    if (!button) return;
    if (button.hasAttribute('data-open-group')) { openGroup(button); return; }
    if (button.hasAttribute('data-select-group')) { event.preventDefault(); visit(button.dataset.selectGroup); return; }
    if (button.hasAttribute('data-replace-id') && deviceForm) {
      cancelReplace(); $('[name="replace_id"]', deviceForm).value = button.dataset.replaceId;
      const name = $('[name="device_name"]', deviceForm); name.value = button.dataset.replaceName; name.readOnly = true;
      $('#cancel-replace').hidden = false; $('button[type="submit"]', deviceForm).textContent = 'Replace Device';
      deviceForm.scrollIntoView({block: 'start', behavior: 'smooth'}); return;
    }
    if (button.dataset.resumeGroup) {
      withButton(button, async () => { await post(button.dataset.resumeGroup); visit(button.dataset.groupId); }); return;
    }
    if (button.dataset.removeUrl) {
      withButton(button, async () => { const data = new FormData(); data.set('draft_id', button.dataset.draftId);
        await post(button.dataset.removeUrl, data); location.reload(); }); return;
    }
    if (button.dataset.generateUrl || button.dataset.retryUrl) {
      withButton(button, async () => { await post(button.dataset.generateUrl || button.dataset.retryUrl); location.reload(); }); return;
    }
    if (button.hasAttribute('data-save-reference') || button.hasAttribute('data-publish-reference')) {
      const review = button.closest('[data-device-review]'), status = $('[data-reference-message]', review);
      const edits = {};
      $$('[data-reference-edit]', review).forEach(input => {
        if (input.value !== input.dataset.original) {
          const id = input.closest('[data-observation]').dataset.observation;
          edits[id] = {text: input.value || null, status: input.value.trim() ? 'ok' : 'unreadable'};
        }
      });
      if (button.hasAttribute('data-publish-reference') && Object.keys(edits).length) {
        status.textContent = 'Save corrections before approving.'; return;
      }
      withButton(button, async () => {
        try {
          if (button.hasAttribute('data-save-reference')) {
            if (!Object.keys(edits).length) { status.textContent = 'No corrections to save.'; return; }
            await json(review.dataset.correctUrl, {revision: Number(review.dataset.revision), edits});
          } else {
            const payload = {revision: Number(review.dataset.revision)};
            const token = $('[data-wiring-token]', review);
            if (token) {
              if (!$('[data-review-confirm]', review)?.checked) { status.textContent = 'Confirm the image review first.'; return; }
              payload.wiring_approval = {token: token.value, image_reviewed: true};
            }
            await json(review.dataset.publishUrl, payload);
          }
          await refreshReview(review);
        } catch (err) { status.textContent = err.message; }
      });
    }
  });
  const poll = async () => {
    const workspace = $('#reference-workspace');
    if (workspace && ['queued', 'processing'].includes(workspace.dataset.state)) {
      try {
        const data = await request(workspace.dataset.statusUrl);
        if (data.signature !== workspace.dataset.signature && !($('[data-device-details][open]', workspace))) {
          workspace.innerHTML = data.html; workspace.dataset.signature = data.signature;
        }
        if (data.signature === workspace.dataset.signature) workspace.dataset.state = data.state;
      } catch { /* A later poll can reconnect. */ }
    }
    for (const row of $$('[data-poll-url]')) {
      if (['queued', 'processing'].includes(row.dataset.state)) {
        try { await pollRow(row); } catch { /* A later poll can reconnect. */ }
      }
    }
  };
  window.setInterval(poll, 4000);
})();
