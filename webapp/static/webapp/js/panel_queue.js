(() => {
  'use strict';
  const root = document.querySelector('#inspection-output');
  if (!root) return;
  const $ = (selector, scope = document) => scope.querySelector(selector);
  const $$ = (selector, scope = document) => [...scope.querySelectorAll(selector)];
  const queue = $('#panel-queue'), pages = $('#panel-queue-pages'), summary = $('#panel-queue-summary');
  const filter = $('#panel-status-filter'), search = $('#panel-search');
  const notice = $('[data-queue-status]'), returnEdits = $('[data-return-edits]');
  const csrf = $('meta[name="csrf-token"]').content;
  const edits = new Map(), parked = new Map(), loading = new WeakSet();
  let page = Number(queue.dataset.page) || 1, busy = false, rerun = false, forceNext = false, generation = 0, timer;
  const scope = () => ({status: filter.value, q: search.value.trim(), page});
  const setNotice = (text, error = false) => {
    notice.textContent = text; notice.hidden = !text; notice.classList.toggle('error', error);
  };
  const updateEditNotice = () => {
    const dirty = [...edits.values()].filter(edit => edit.dirty);
    returnEdits.hidden = !dirty.some(edit => !queue.contains(edit.device));
    returnEdits.textContent = 'Return to unsaved edits';
  };
  const urlFor = (key, id) => root.dataset[key].replace('00000000-0000-0000-0000-000000000000', encodeURIComponent(id));
  const post = async (url, body) => {
    const response = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrf},
      body: JSON.stringify(body)});
    const data = await response.json();
    if (!response.ok || !data.ok) throw new Error(data.error || 'Request failed.');
    return data;
  };
  const parse = html => {
    const template = document.createElement('template'); template.innerHTML = html.trim(); return template.content;
  };
  const updateHTML = (current, next) => {
    if (!current || !next || current.innerHTML === next.innerHTML) return;
    const active = document.activeElement;
    const controls = 'button, a, input, select, summary';
    const index = current.contains(active) ? $$(controls, current).indexOf(active) : -1;
    current.innerHTML = next.innerHTML;
    if (index >= 0) $$(controls, current)[index]?.focus({preventScroll: true});
  };
  const hydrateThumbs = panel => {
    if (!$('[data-panel-details]', panel)?.open) return;
    $$('[data-thumb]', panel).forEach(img => {
      if (img.dataset.loaded) return;
      img.dataset.loaded = 'true';
      img.addEventListener('load', () => { img.hidden = false; }, {once: true});
      img.src = img.dataset.thumb;
    });
  };
  const loadDetail = async details => {
    const content = $('[data-device-content]', details), device = details.closest('[data-device]');
    if (!content || !details.open || details.dataset.loaded || loading.has(details)) return;
    loading.add(details); content.textContent = 'Loading observations…';
    const revision = device.dataset.revision;
    try {
      const response = await fetch(details.dataset.url, {cache: 'no-store'});
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.error || 'Unable to load observations.');
      if (device.dataset.revision !== revision || String(data.revision) !== revision) {
        content.textContent = 'Observations changed. Refresh the queue to load the latest version.';
        schedule(0); return;
      }
      content.innerHTML = data.html; details.dataset.loaded = 'true';
    } catch (error) {
      content.replaceChildren();
      const text = document.createElement('span'); text.textContent = error.message + ' ';
      const retry = document.createElement('button'); retry.type = 'button'; retry.className = 'button secondary small';
      retry.dataset.loadDetail = 'true'; retry.textContent = 'Retry loading'; content.append(text, retry);
    } finally { loading.delete(details); }
  };
  const hasEdit = node => [...edits.values()].some(edit => node.contains(edit.device));
  const reorder = (parent, nodes) => {
    if (parent.contains(document.activeElement)) return;
    let cursor = parent.firstElementChild;
    for (const node of nodes) {
      if (node !== cursor) parent.insertBefore(node, cursor);
      cursor = node.nextElementSibling;
    }
  };
  const syncDevices = (current, next) => {
    const list = $('[data-device-list]', current), incoming = $('[data-device-list]', next);
    const existing = new Map($$(':scope > [data-device]', list).map(el => [el.dataset.device, el]));
    const ordered = [];
    for (const fresh of $$(':scope > [data-device]', incoming)) {
      const old = existing.get(fresh.dataset.device);
      if (!old) { list.append(fresh); ordered.push(fresh); continue; }
      existing.delete(fresh.dataset.device); ordered.push(old);
      const revisionChanged = old.dataset.revision !== fresh.dataset.revision;
      if (old.dataset.headVersion !== fresh.dataset.headVersion) {
        updateHTML($('[data-device-head]', old), $('[data-device-head]', fresh));
        updateHTML($('[data-device-note]', old), $('[data-device-note]', fresh));
        old.dataset.headVersion = fresh.dataset.headVersion;
      }
      if (!hasEdit(old)) old.dataset.revision = fresh.dataset.revision;
      let detail = $('[data-device-details]', old);
      const freshDetail = $('[data-device-details]', fresh);
      if (hasEdit(old)) {
        if (revisionChanged || !freshDetail) {
          const status = $('.panel-edit-status', old);
          if (status) status.textContent = 'This device changed on the server. Save will check for conflicts.';
        }
      } else if (!freshDetail) {
        detail?.remove();
      } else if (!detail) {
        old.append(freshDetail);
      } else if (revisionChanged) {
        delete detail.dataset.loaded; $('[data-device-content]', detail).replaceChildren();
        if (detail.open) loadDetail(detail);
      }
    }
    for (const old of existing.values()) if (!hasEdit(old)) old.remove();
    reorder(list, ordered);
  };
  const syncQueue = html => {
    const fragment = parse(html);
    const incoming = $$('[data-panel]', fragment);
    const existing = new Map($$(':scope > [data-panel]', queue).map(el => [el.dataset.panel, el]));
    const ordered = [];
    $('.empty-state', queue)?.remove();
    for (const fresh of incoming) {
      const key = fresh.dataset.panel;
      const old = existing.get(key) || parked.get(key);
      existing.delete(key); parked.delete(key);
      if (!old) { queue.append(fresh); ordered.push(fresh); continue; }
      if (!queue.contains(old)) queue.append(old);
      updateHTML($('[data-panel-head]', old), $('[data-panel-head]', fresh));
      syncDevices(old, fresh); hydrateThumbs(old); ordered.push(old);
    }
    for (const [key, old] of existing) {
      if (hasEdit(old)) { parked.set(key, old); old.remove(); }
      else old.remove();
    }
    if (!incoming.length && !queue.querySelector('.empty-state')) {
      const empty = $('.empty-state', fragment); if (empty) queue.append(empty);
    }
    if (!queue.querySelector('.empty-state')) reorder(queue, ordered);
    updateEditNotice();
  };
  const schedule = delay => {
    clearTimeout(timer);
    if (!document.hidden) timer = setTimeout(() => refresh(), delay);
  };
  const refresh = async (force = false) => {
    if (busy) { rerun = true; forceNext ||= force; return; }
    busy = true;
    const current = generation, params = new URLSearchParams(scope());
    if (!force && queue.dataset.signature) params.set('signature', queue.dataset.signature);
    try {
      const response = await fetch(root.dataset.queueUrl + '?' + params, {cache: 'no-store'});
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error('Queue refresh failed.');
      if (current !== generation) return;
      if (data.html !== undefined) {
        syncQueue(data.html); summary.innerHTML = data.summary; pages.innerHTML = data.pages;
        queue.dataset.signature = data.signature;
        page = data.page; queue.dataset.page = String(page);
      }
      setNotice('');
    } catch (_) { if (current === generation) setNotice('Queue updates are unavailable. Retrying automatically.', true); }
    finally {
      busy = false;
      if (rerun) { const next = forceNext; rerun = false; forceNext = false; refresh(next); }
      else schedule(15000);
    }
  };
  const changed = () => { generation++; page = 1; queue.dataset.signature = ''; refresh(true); };
  filter.addEventListener('change', changed);
  let debounce;
  search.addEventListener('input', () => { clearTimeout(debounce); debounce = setTimeout(changed, 300); });
  pages.addEventListener('click', event => {
    const button = event.target.closest('[data-page]');
    if (!button) return;
    page = Number(button.dataset.page); generation++; queue.dataset.signature = ''; refresh(true);
  });
  returnEdits.addEventListener('click', () => {
    const edit = [...edits.values()].find(item => !queue.contains(item.device));
    if (!edit) return;
    filter.value = edit.scope.status; search.value = edit.scope.q; page = edit.scope.page;
    generation++; queue.dataset.signature = ''; refresh(true);
  });
  queue.addEventListener('toggle', event => {
    const detail = event.target;
    if (detail.matches('[data-panel-details]') && detail.open) hydrateThumbs(detail.closest('[data-panel]'));
    if (detail.matches('[data-device-details]') && detail.open) loadDetail(detail);
  }, true);
  queue.addEventListener('input', event => {
    const device = event.target.closest('[data-device]'), edit = device && edits.get(device.dataset.device);
    if (!edit) return;
    edit.dirty = [...edit.initial].some(([input, value]) => input.value !== value);
    updateEditNotice();
  });
  queue.addEventListener('click', async event => {
    const button = event.target.closest('button');
    if (!button) return;
    const device = button.closest('[data-device]'), panel = button.closest('[data-panel]');
    const id = device?.dataset.device;
    if (button.hasAttribute('data-load-detail')) { loadDetail(button.closest('[data-device-details]')); return; }
    if (button.matches('.panel-edit') && device) {
      const initial = new Map();
      $$('.panel-edit-label', device).forEach(input => {
        initial.set(input, input.value); input.hidden = false; input.previousElementSibling.hidden = true;
      });
      edits.set(id, {device, initial, revision: Number(device.dataset.revision), scope: scope(), dirty: false});
      button.hidden = true; $('.panel-save', device).hidden = false; $('.panel-cancel', device).hidden = false;
      $('.panel-edit-label', device)?.focus();
    } else if (button.matches('.panel-cancel') && device) {
      const edit = edits.get(id);
      if (!edit) return;
      for (const [input, value] of edit.initial) { input.value = value; input.hidden = true; input.previousElementSibling.hidden = false; }
      $('.panel-edit', device).hidden = false; button.hidden = true; $('.panel-save', device).hidden = true;
      edits.delete(id); updateEditNotice(); $('.panel-edit', device)?.focus();
      queue.dataset.signature = ''; refresh(true);
    } else if (button.matches('.panel-save') && device) {
      const edit = edits.get(id);
      if (!edit) return;
      const changes = {};
      for (const [input, value] of edit.initial) if (input.value !== value) changes[input.dataset.obs] = input.value;
      button.disabled = true;
      for (const input of edit.initial.keys()) input.disabled = true;
      try {
        const saved = await post(urlFor('correctTemplate', id), {revision: edit.revision, edits: changes});
        edits.delete(id); updateEditNotice();
        device.dataset.revision = String(saved.revision);
        const detail = $('[data-device-details]', device);
        delete detail.dataset.loaded; $('[data-device-content]', detail).replaceChildren();
        queue.dataset.signature = ''; await refresh(true);
        if (detail.open) loadDetail(detail);
        setNotice('Device corrections saved.');
      } catch (error) { $('.panel-edit-status', device).textContent = error.message; }
      finally {
        button.disabled = false;
        for (const input of edit.initial.keys()) input.disabled = false;
      }
    } else if (button.matches('.panel-retry') && device) {
      button.disabled = true;
      try { await post(urlFor('retryTemplate', id), {}); queue.dataset.signature = ''; await refresh(true); }
      catch (error) { setNotice(error.message, true); button.disabled = false; }
    } else if (button.matches('.panel-submit') && panel) {
      if (hasEdit(panel)) { setNotice('Save or cancel device edits before submitting this panel.', true); return; }
      button.disabled = true; button.textContent = 'Submitting…';
      try { await post(urlFor('submitTemplate', panel.dataset.panel), {}); queue.dataset.signature = ''; await refresh(true); }
      catch (error) { setNotice(error.message, true); button.disabled = false; button.textContent = 'Submit for Comparison'; }
    }
  });
  window.addEventListener('beforeunload', event => {
    if ([...edits.values()].some(edit => edit.dirty)) { event.preventDefault(); event.returnValue = ''; }
  });
  document.addEventListener('visibilitychange', () => {
    clearTimeout(timer); if (!document.hidden) refresh();
  });
  schedule(15000);
})();
