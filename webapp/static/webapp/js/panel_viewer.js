(() => {
  'use strict';
  const dialog = document.querySelector('#panel-viewer-dialog');
  if (!dialog) return;
  const states = new WeakMap();
  let drag = null, source = null;
  const clamp = (n, min, max) => Math.max(min, Math.min(max, n));
  const state = svg => {
    if (!states.has(svg)) {
      const viewer = svg.closest('[data-panel-viewer]');
      states.set(svg, {w: Number(viewer.dataset.width), h: Number(viewer.dataset.height), zoom: 1, x: 0, y: 0});
    }
    return states.get(svg);
  };
  const render = svg => {
    const s = state(svg), w = s.w / s.zoom, h = s.h / s.zoom;
    s.x = clamp(s.x, 0, s.w - w); s.y = clamp(s.y, 0, s.h - h);
    svg.setAttribute('viewBox', `${s.x} ${s.y} ${w} ${h}`);
    svg.classList.toggle('zoomed', s.zoom > 1);
    svg.closest('[data-panel-viewer]').querySelector('[data-panel-zoom-label]').textContent = Math.round(s.zoom * 100) + '%';
  };
  const zoom = (svg, factor) => {
    const s = state(svg), cx = s.x + s.w / s.zoom / 2, cy = s.y + s.h / s.zoom / 2;
    s.zoom = clamp(s.zoom * factor, 1, 8);
    s.x = cx - s.w / s.zoom / 2; s.y = cy - s.h / s.zoom / 2; render(svg);
  };
  const reviewFor = element => element.closest('[data-device-review]') || (dialog.contains(element) ? source : null);
  const select = (element, id, fromBox = false) => {
    const review = reviewFor(element);
    if (!review) return;
    review.querySelectorAll('[data-observation]').forEach(row => {
      const selected = row.dataset.observation === id;
      row.classList.toggle('selected-row', selected);
      row.querySelector('[data-select-observation]')?.setAttribute('aria-pressed', String(selected));
    });
    review.querySelectorAll('[data-box]').forEach(box => box.classList.toggle('selected-box', box.dataset.box === id));
    if (dialog.open) dialog.querySelectorAll('[data-box]').forEach(box => box.classList.toggle('selected-box', box.dataset.box === id));
    if (fromBox) {
      if (dialog.open) dialog.close();
      const row = [...review.querySelectorAll('[data-observation]')].find(item => item.dataset.observation === id);
      row?.querySelector('[data-select-observation]')?.focus({preventScroll: true});
      row?.scrollIntoView({block: 'nearest'});
    } else {
      const box = [...review.querySelectorAll('[data-box]')].find(item => item.dataset.box === id);
      if (!box) return;
      const svg = box.closest('svg'), s = state(svg);
      const x = Number(box.getAttribute('x')), y = Number(box.getAttribute('y'));
      const w = Number(box.getAttribute('width')), h = Number(box.getAttribute('height'));
      s.zoom = clamp(Math.min(s.w / Math.max(w * 3, 1), s.h / Math.max(h * 3, 1)), 1, 4);
      s.x = x + w / 2 - s.w / s.zoom / 2; s.y = y + h / 2 - s.h / s.zoom / 2; render(svg);
    }
  };
  document.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (button?.hasAttribute('data-close-panel-viewer')) { dialog.close(); return; }
    const viewer = button?.closest('[data-panel-viewer]');
    if (button?.hasAttribute('data-select-observation')) { select(button, button.dataset.selectObservation); return; }
    if (viewer) {
      const svg = viewer.querySelector('[data-panel-svg]');
      if (button.hasAttribute('data-panel-zoom')) zoom(svg, button.dataset.panelZoom === 'in' ? 1.5 : 1 / 1.5);
      else if (button.hasAttribute('data-panel-reset')) { Object.assign(state(svg), {zoom: 1, x: 0, y: 0}); render(svg); }
      else if (button.hasAttribute('data-panel-enlarge')) {
        source = viewer.closest('[data-device-review]');
        const clone = viewer.cloneNode(true);
        dialog.querySelector('[data-panel-dialog-content]').replaceChildren(clone);
        dialog.showModal(); render(clone.querySelector('[data-panel-svg]'));
      }
      return;
    }
    const box = event.target.closest('[data-box]');
    if (box && !drag) select(box, box.dataset.box, true);
  });
  document.addEventListener('pointerdown', event => {
    const svg = event.target.closest('[data-panel-svg]');
    if (!svg || state(svg).zoom <= 1 || event.button !== 0) return;
    const matrix = svg.getScreenCTM()?.inverse();
    if (!matrix) return;
    const s = state(svg);
    drag = {svg, id: event.pointerId, matrix, x: event.clientX, y: event.clientY, sx: s.x, sy: s.y,
      box: event.target.closest('[data-box]')?.dataset.box, moved: false};
    svg.setPointerCapture(event.pointerId);
  });
  document.addEventListener('pointermove', event => {
    if (!drag || drag.id !== event.pointerId) return;
    if (Math.hypot(event.clientX - drag.x, event.clientY - drag.y) > 3) drag.moved = true;
    if (!drag.moved) return;
    const a = new DOMPoint(drag.x, drag.y).matrixTransform(drag.matrix);
    const b = new DOMPoint(event.clientX, event.clientY).matrixTransform(drag.matrix);
    const s = state(drag.svg); s.x = drag.sx + a.x - b.x; s.y = drag.sy + a.y - b.y; render(drag.svg);
  });
  for (const type of ['pointerup', 'pointercancel']) document.addEventListener(type, event => {
    if (!drag || drag.id !== event.pointerId) return;
    const ended = drag; drag = null;
    if (type === 'pointerup' && !ended.moved && ended.box) select(ended.svg, ended.box, true);
  });
  document.addEventListener('keydown', event => {
    const box = event.target.closest('[data-box]');
    if (box && ['Enter', ' '].includes(event.key)) { event.preventDefault(); select(box, box.dataset.box, true); return; }
    const svg = event.target.closest('[data-panel-svg]');
    if (!svg || state(svg).zoom <= 1 || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
    event.preventDefault();
    const s = state(svg), dx = s.w / s.zoom * .1, dy = s.h / s.zoom * .1;
    if (event.key === 'ArrowLeft') s.x -= dx;
    if (event.key === 'ArrowRight') s.x += dx;
    if (event.key === 'ArrowUp') s.y -= dy;
    if (event.key === 'ArrowDown') s.y += dy;
    render(svg);
  });
  dialog.addEventListener('close', () => { dialog.querySelector('[data-panel-dialog-content]').replaceChildren(); source = null; });
})();
