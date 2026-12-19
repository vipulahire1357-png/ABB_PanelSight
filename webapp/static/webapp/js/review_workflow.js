(() => {
  'use strict';
  const filters = document.querySelector('[data-review-filters]');
  if (filters) {
    const project = filters.querySelector('[name="project"]');
    const panel = filters.querySelector('[name="panel"]');
    const reference = filters.querySelector('[name="reference"]');
    const note = filters.querySelector('[data-options-note]');
    let controller;
    const reset = (select, label) => select.replaceChildren(new Option(label, ''));
    const load = async includePanels => {
      controller?.abort();
      const current = new AbortController();
      controller = current;
      if (includePanels) reset(panel, 'Select panel');
      reset(reference, 'All device names');
      panel.disabled = includePanels;
      reference.disabled = true;
      note.textContent = '';
      if (!project.value) { panel.disabled = false; return; }
      note.textContent = 'Loading…';
      try {
        const url = new URL(filters.dataset.optionsUrl.replace('00000000-0000-0000-0000-000000000000', project.value), location.origin);
        if (!includePanels && panel.value) url.searchParams.set('panel', panel.value);
        const response = await fetch(url, {signal: current.signal, cache: 'no-store'});
        if (!response.ok) throw new Error('Options unavailable');
        const data = await response.json();
        if (current !== controller) return;
        if (includePanels) for (const name of data.panels) panel.add(new Option(name, name));
        for (const ref of data.references) reference.add(new Option(ref.name, ref.id));
        note.textContent = includePanels && !data.panels.length ? 'No inspected panels available.' : '';
      } catch (error) {
        if (current === controller && error.name !== 'AbortError') note.textContent = 'Unable to load options. Select the parent again to retry.';
      } finally {
        if (current === controller) { panel.disabled = false; reference.disabled = false; }
      }
    };
    project.addEventListener('change', () => load(true));
    panel.addEventListener('change', () => load(false));
  }

  const dialog = document.querySelector('[data-viewer-dialog]');
  if (!dialog) return;
  const states = new WeakMap();
  let clipNumber = 0;
  let mode = 'all';
  let selected = new Set();
  const words = value => new Set((value || '').split(/\s+/).filter(Boolean));
  const intersects = (a, b) => [...a].some(x => b.has(x));
  const clamp = (n, low, high) => Math.max(low, Math.min(high, n));
  const allSvgs = () => [...document.querySelectorAll('[data-evidence-svg]')];
  const state = svg => {
    if (!states.has(svg)) {
      const id = `review-clip-${++clipNumber}`;
      svg.querySelector('[data-clip-path]').id = id;
      svg.querySelector('[data-canvas]').setAttribute('clip-path', `url(#${id})`);
      states.set(svg, {w: Number(svg.dataset.width), h: Number(svg.dataset.height), zoom: 1, x: 0, y: 0});
    }
    return states.get(svg);
  };
  const renderView = svg => {
    const s = state(svg), w = s.w / s.zoom, h = s.h / s.zoom;
    s.x = clamp(s.x, 0, s.w - w);
    s.y = clamp(s.y, 0, s.h - h);
    svg.setAttribute('viewBox', `${s.x} ${s.y} ${w} ${h}`);
    const clip = svg.querySelector('[data-clip-rect]');
    for (const [key, value] of Object.entries({x: s.x, y: s.y, width: w, height: h})) clip.setAttribute(key, value);
    const label = svg.closest('[data-viewer]').querySelector('[data-zoom-label]');
    label.textContent = `${Math.round(s.zoom * 100)}%`;
    svg.classList.toggle('zoomed', s.zoom > 1);
  };
  const reset = svg => {
    Object.assign(state(svg), {zoom: 1, x: 0, y: 0});
    renderView(svg);
  };
  const zoom = (svg, factor) => {
    const s = state(svg), cx = s.x + s.w / s.zoom / 2, cy = s.y + s.h / s.zoom / 2;
    s.zoom = clamp(s.zoom * factor, 1, 8);
    s.x = cx - s.w / s.zoom / 2;
    s.y = cy - s.h / s.zoom / 2;
    renderView(svg);
  };
  const applyHighlights = () => {
    document.querySelectorAll('[data-image-mode]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.imageMode === mode)));
    document.querySelectorAll('.review-box').forEach(box => {
      const categories = words(box.dataset.categories);
      const visible = mode === 'all' || (mode !== 'original' && categories.has(mode));
      box.style.display = visible ? '' : 'none';
      if (box.dataset.mixed) {
        box.classList.toggle('box-review', mode === 'review');
        box.classList.toggle('box-defect', mode !== 'review');
        box.querySelector('.mixed-marker').style.display = mode === 'all' ? '' : 'none';
      }
      box.classList.toggle('selected-box', visible && intersects(words(box.dataset.issueIds), selected));
    });
    document.querySelectorAll('tr[data-issue-ids], .review-issue[data-issue-ids]').forEach(row => {
      row.classList.toggle('selected-row', intersects(words(row.dataset.issueIds), selected));
    });
  };
  const focusLocations = () => {
    let found = false;
    allSvgs().forEach(svg => {
      const rects = [...svg.querySelectorAll('.review-box')]
        .filter(box => intersects(words(box.dataset.issueIds), selected))
        .map(box => box.querySelector('rect'));
      if (!rects.length) return;
      found = true;
      const s = state(svg);
      const x0 = Math.min(...rects.map(r => Number(r.getAttribute('x'))));
      const y0 = Math.min(...rects.map(r => Number(r.getAttribute('y'))));
      const x1 = Math.max(...rects.map(r => Number(r.getAttribute('x')) + Number(r.getAttribute('width'))));
      const y1 = Math.max(...rects.map(r => Number(r.getAttribute('y')) + Number(r.getAttribute('height'))));
      s.zoom = clamp(Math.min(s.w / Math.max(1, (x1 - x0) * 3), s.h / Math.max(1, (y1 - y0) * 3)), 1, 4);
      s.x = (x0 + x1) / 2 - s.w / s.zoom / 2;
      s.y = (y0 + y1) / 2 - s.h / s.zoom / 2;
      renderView(svg);
    });
    return found;
  };
  const select = (ids, explanation) => {
    selected = words(ids);
    mode = 'all';
    applyHighlights();
    const located = focusLocations();
    const notice = document.querySelector('[data-selection-notice]');
    if (notice) {
      notice.textContent = (explanation || 'Selected finding.') + (located ? '' : ' No reliable location is available.');
      notice.hidden = false;
    }
  };
  document.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (button?.dataset.imageMode) {
      mode = button.dataset.imageMode;
      selected = new Set();
      applyHighlights();
      document.querySelector('[data-selection-notice]').hidden = true;
      allSvgs().forEach(reset);
    } else if (button?.hasAttribute('data-select-issue')) {
      select(button.dataset.selectIssue, button.dataset.explanation);
      document.querySelector('.evidence-grid')?.scrollIntoView({behavior: 'smooth', block: 'nearest'});
    } else if (button?.hasAttribute('data-zoom')) {
      zoom(button.closest('[data-viewer]').querySelector('[data-evidence-svg]'), button.dataset.zoom === 'in' ? 1.5 : 1 / 1.5);
    } else if (button?.hasAttribute('data-reset-view')) {
      reset(button.closest('[data-viewer]').querySelector('[data-evidence-svg]'));
    } else if (button?.hasAttribute('data-enlarge')) {
      const clone = button.closest('[data-viewer]').cloneNode(true);
      dialog.querySelector('[data-dialog-content]').replaceChildren(clone);
      dialog.showModal();
      reset(clone.querySelector('[data-evidence-svg]'));
      applyHighlights();
    } else if (button?.hasAttribute('data-close-viewer')) {
      dialog.close();
    } else {
      const box = event.target.closest('.review-box');
      if (box) select(box.dataset.issueIds, box.querySelector('title')?.textContent);
    }
  });
  let drag = null;
  document.addEventListener('pointerdown', event => {
    const svg = event.target.closest('[data-evidence-svg]');
    if (!svg || state(svg).zoom <= 1 || event.button !== 0) return;
    const s = state(svg), matrix = svg.getScreenCTM();
    if (!matrix) return;
    drag = {svg, id: event.pointerId, x: event.clientX, y: event.clientY, sx: s.x, sy: s.y, scale: matrix.a,
      box: event.target.closest('.review-box'), moved: false};
    svg.setPointerCapture(event.pointerId);
  });
  document.addEventListener('pointermove', event => {
    if (!drag || drag.id !== event.pointerId) return;
    const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
    if (drag.moved) {
      const s = state(drag.svg);
      s.x = drag.sx - dx / drag.scale;
      s.y = drag.sy - dy / drag.scale;
      renderView(drag.svg);
    }
  });
  for (const type of ['pointerup', 'pointercancel']) {
    document.addEventListener(type, event => {
      if (drag?.id !== event.pointerId) return;
      if (type === 'pointerup' && !drag.moved && drag.box) {
        select(drag.box.dataset.issueIds, drag.box.querySelector('title')?.textContent);
      }
      drag = null;
    });
  }
  document.addEventListener('keydown', event => {
    const svg = event.target.closest('[data-evidence-svg]');
    if (!svg || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
    const s = state(svg);
    if (s.zoom <= 1) return;
    event.preventDefault();
    const step = 0.1;
    if (event.key === 'ArrowLeft') s.x -= s.w / s.zoom * step;
    if (event.key === 'ArrowRight') s.x += s.w / s.zoom * step;
    if (event.key === 'ArrowUp') s.y -= s.h / s.zoom * step;
    if (event.key === 'ArrowDown') s.y += s.h / s.zoom * step;
    renderView(svg);
  });
  dialog.addEventListener('close', () => dialog.querySelector('[data-dialog-content]').replaceChildren());
  allSvgs().forEach(renderView);
})();
