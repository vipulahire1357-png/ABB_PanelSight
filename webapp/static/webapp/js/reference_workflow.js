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
    if (!response.ok || data.ok === false) {
      const error = new Error(data.error || (data.errors || []).join(' ') || 'Request failed.');
      error.data = data; throw error;
    }
    return data;
  };
  const post = (url, data = new FormData()) => request(url, {method: 'POST', body: data});
  const json = (url, data) => request(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)});
  const visit = (id, project, open = false) => {
    const url = new URL(location.href);
    url.searchParams.set('group', id);
    if (open) url.searchParams.set('open_group', id); else url.searchParams.delete('open_group');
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
    const project = $('[name="project_id"]', current).value;
    try {
      const result = await post(current.action, new FormData(current));
      visit(result.group_id, project);
    } catch (err) {
      const action = err.data?.conflict_action;
      if (!action) throw err;
      message(err.message, true);
      const button = document.createElement('button');
      button.type = 'button'; button.className = 'button secondary small';
      button.textContent = action.type === 'resume' ? 'Resume existing group' : 'Open existing group';
      button.addEventListener('click', () => withButton(button, async () => {
        if (action.type === 'resume') await post(action.url);
        visit(action.group_id, project, action.type === 'open');
      }));
      notice.append(' ', button);
    }
  }));
  const deviceForm = $('#reference-device-form');
  const cancelReplace = () => {
    if (!deviceForm) return;
    $('[name="replace_id"]', deviceForm).value = '';
    const name = $('[name="device_name"]', deviceForm); name.readOnly = false; name.value = '';
    $('#cancel-replace').hidden = true;
    $('button[type="submit"]', deviceForm).textContent = 'Submit Device';
    window.PanelSightCrop?.clear();
    if ('replacementOnly' in deviceForm.dataset) deviceForm.hidden = true;
  };
  $('#cancel-replace')?.addEventListener('click', cancelReplace);
  deviceForm?.addEventListener('submit', event => submit(event, async current => {
    const file = window.PanelSightCrop?.getFile?.() || $('#image-input')?.files?.[0];
    const crop = window.PanelSightCrop?.getCrop?.() || JSON.parse($('#crop-value')?.value || 'null');
    if (!file || !crop) throw new Error('Choose an image and confirm its crop first.');
    const data = new FormData(current); data.set('image', file); data.set('crop', JSON.stringify(crop));
    const result = await post(current.action, data);
    const groupId = new URL(location.href).searchParams.get('group');
    if (groupId && result.draft_id) {
      cancelReplace(); $('[name="request_key"]', current).value = result.draft_id;
      await refreshAfter($('#reference-workspace').dataset.statusUrl);
    }
  }));
  $('#reference-filters')?.addEventListener('change', event => {
    if (!event.target.matches('[data-auto-filter]')) return;
    const filter = event.currentTarget;
    if (event.target.name === 'filter_project') $('[name="vertical"]', filter).value = '';
    filter.submit();
  });
  const loadDevice = async details => {
    const target = $('[data-detail-content]', details);
    if (target.dataset.loaded === 'true' || target.dataset.loading === 'true') return;
    target.dataset.loading = 'true';
    target.textContent = 'Loading reference evidence…';
    try { const data = await request(details.dataset.detailUrl); target.innerHTML = data.html; target.dataset.loaded = 'true'; }
    catch (err) { target.textContent = err.message; }
    finally { delete target.dataset.loading; }
  };
  document.addEventListener('toggle', event => {
    if (!event.target.matches?.('[data-device-details]')) return;
    if (event.target.open) loadDevice(event.target);
    else {
      const surface = event.target.closest('#reference-workspace, .reference-group-row');
      const url = surface?.dataset.statusUrl;
      if (url && latest.has(url)) applyStatus(url, latest.get(url));
    }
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
  const inFlight = new Map(), latest = new Map();
  const applyStatus = (url, data) => {
    const workspace = $('#reference-workspace');
    if (workspace?.dataset.statusUrl === url) {
      if (workspace.dataset.signature !== data.signature && !$('[data-device-details][open]', workspace)) {
        workspace.innerHTML = data.html; workspace.dataset.signature = data.signature;
      }
      workspace.dataset.state = data.state;
      if (data.state !== 'preparing' && deviceForm && !('replacementOnly' in deviceForm.dataset)) {
        deviceForm.dataset.replacementOnly = ''; deviceForm.hidden = true;
      }
    }
    const labels = {preparing: 'Preparing', queued: 'Queued', processing: 'Processing', completed: 'Completed', attention: 'Needs attention', failed: 'Failed'};
    for (const row of $$('[data-status-url]')) {
      if (row.dataset.statusUrl !== url) continue;
      const label = $('[data-group-progress]', row), content = $('.reference-group-content', row);
      if (label) label.textContent = (labels[data.state] || data.state) + ' · ' + data.completed + ' of ' + data.total;
      if (content && !content.hidden && row.dataset.signature !== data.signature &&
          !$('[data-device-details][open]', content)) {
        content.innerHTML = data.detail_html; row.dataset.signature = data.signature;
      }
      row.dataset.state = data.state;
    }
  };
  const refreshGroup = url => {
    if (!url) return Promise.resolve();
    if (!inFlight.has(url)) {
      const pending = request(url).then(data => {
        latest.set(url, data); applyStatus(url, data); return data;
      }).finally(() => inFlight.delete(url));
      inFlight.set(url, pending);
    }
    return inFlight.get(url);
  };
  const refreshAfter = async url => {
    if (inFlight.has(url)) await inFlight.get(url).catch(() => {});
    return refreshGroup(url);
  };
  const refreshReview = async element => {
    const details = element.closest('[data-device-details]');
    const surface = element.closest('#reference-workspace, .reference-group-row');
    if (surface) await refreshAfter(surface.dataset.statusUrl);
    if (details) {
      const target = $('[data-detail-content]', details);
      const data = await request(details.dataset.detailUrl);
      target.innerHTML = data.html; target.dataset.loaded = 'true';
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
    if (button.hasAttribute('data-replace-id')) {
      const groupId = button.dataset.replaceGroup;
      if (groupId && new URL(location.href).searchParams.get('group') !== groupId) {
        const url = new URL(location.href); url.searchParams.set('group', groupId);
        url.searchParams.set('replace_device', button.dataset.replaceId); url.searchParams.delete('open_group');
        location.assign(url); return;
      }
      if (!deviceForm) return;
      cancelReplace(); $('[name="replace_id"]', deviceForm).value = button.dataset.replaceId;
      deviceForm.hidden = false;
      if (window.crypto?.randomUUID) $('[name="request_key"]', deviceForm).value = crypto.randomUUID();
      const name = $('[name="device_name"]', deviceForm); name.value = button.dataset.replaceName; name.readOnly = true;
      $('#cancel-replace').hidden = false; $('button[type="submit"]', deviceForm).textContent = 'Replace Device';
      deviceForm.scrollIntoView({block: 'start', behavior: 'smooth'}); return;
    }
    if (button.dataset.resumeGroup) {
      withButton(button, async () => { await post(button.dataset.resumeGroup); visit(button.dataset.groupId); }); return;
    }
    if (button.dataset.removeUrl) {
      withButton(button, async () => { const data = new FormData(); data.set('draft_id', button.dataset.draftId);
        await post(button.dataset.removeUrl, data);
        await refreshAfter(button.closest('#reference-workspace')?.dataset.statusUrl); }); return;
    }
    if (button.dataset.generateUrl || button.dataset.retryUrl) {
      withButton(button, async () => {
        await post(button.dataset.generateUrl || button.dataset.retryUrl);
        const surface = button.closest('#reference-workspace, .reference-group-row');
        await refreshAfter(surface?.dataset.statusUrl);
      }); return;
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
    const surfaces = $$('#reference-workspace, .reference-group-row[data-status-url]');
    const urls = new Set(surfaces.filter(s => ['queued', 'processing'].includes(s.dataset.state))
      .map(s => s.dataset.statusUrl).filter(Boolean));
    await Promise.all([...urls].map(url => refreshGroup(url).catch(() => { /* Retry on the next poll. */ })));
    window.setTimeout(poll, 4000);
  };
  window.setTimeout(poll, 4000);
  const openId = new URL(location.href).searchParams.get('open_group');
  if (openId) {
    const row = $$('.reference-group-row').find(item => item.dataset.groupId === openId);
    const button = row && $('[data-open-group]', row);
    if (button) openGroup(button);
  }
  const replaceId = new URL(location.href).searchParams.get('replace_device');
  if (replaceId) {
    const button = $$('#reference-workspace [data-replace-id]').find(b => b.dataset.replaceId === replaceId);
    if (button) button.click();
    const url = new URL(location.href); url.searchParams.delete('replace_device'); history.replaceState(null, '', url);
  }
})();
