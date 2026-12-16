(() => {
  'use strict';
  const form = document.querySelector('[data-history-select]');
  if (form) {
    const project = form.querySelector('[data-history-project]');
    const reference = form.querySelector('[data-history-reference]');
    const open = form.querySelector('[data-history-open]');
    const note = form.querySelector('[data-history-note]');
    let controller = null;
    const update = () => { open.disabled = !project.value || !reference.value; };
    update();
    reference.addEventListener('change', () => {
      update();
      const content = document.querySelector('[data-history-content]');
      if (content) content.hidden = true;
    });
    project.addEventListener('change', async () => {
      controller?.abort();
      const current = new AbortController();
      controller = current;
      reference.replaceChildren(new Option('Select device class', ''));
      reference.disabled = true;
      const content = document.querySelector('[data-history-content]');
      if (content) content.hidden = true;
      note.textContent = '';
      update();
      if (!project.value) return;
      note.textContent = 'Loading device classes…';
      try {
        const url = form.dataset.referenceUrl.replace('00000000-0000-0000-0000-000000000000', project.value);
        const response = await fetch(url, {signal: current.signal, cache: 'no-store'});
        if (!response.ok) throw new Error('Unable to load device classes.');
        const data = await response.json();
        if (current !== controller || current.signal.aborted) return;
        for (const item of data.references) reference.add(new Option(item.name, item.id));
        note.textContent = data.references.length ? '' : 'No Golden References have been submitted for this project.';
      } catch (error) {
        if (error.name !== 'AbortError' && current === controller) note.textContent = 'Unable to load device classes. Select the project again to retry.';
      } finally {
        if (current === controller) { reference.disabled = false; update(); }
      }
    });
  }

  const dialog = document.querySelector('[data-history-dialog]');
  const zoom = (viewer, scale) => {
    scale = Math.max(1, Math.min(6, scale));
    viewer.dataset.scale = String(scale);
    viewer.querySelector('[data-history-image]').style.width = `${scale * 100}%`;
    viewer.querySelector('[data-history-scale]').textContent = `${Math.round(scale * 100)}%`;
    if (scale === 1) viewer.querySelector('.history-image-scroll').scrollTo(0, 0);
  };
  document.addEventListener('click', async event => {
    const button = event.target.closest('button');
    if (!button) return;
    const viewer = button.closest('[data-history-viewer]');
    if (viewer && button.hasAttribute('data-history-zoom')) {
      zoom(viewer, Number(viewer.dataset.scale || 1) * (button.dataset.historyZoom === 'in' ? 1.5 : 1 / 1.5));
    } else if (viewer && button.hasAttribute('data-history-reset')) {
      zoom(viewer, 1);
    } else if (viewer && button.hasAttribute('data-history-enlarge') && dialog) {
      const clone = viewer.cloneNode(true);
      clone.querySelector('[data-history-enlarge]').remove();
      dialog.querySelector('[data-history-dialog-content]').replaceChildren(clone);
      zoom(clone, 1);
      dialog.showModal();
    } else if (button.hasAttribute('data-history-close')) {
      dialog?.close();
    } else if (button.hasAttribute('data-copy-json')) {
      const text = document.querySelector('#history-json')?.textContent || '';
      const status = document.querySelector('[data-copy-status]');
      try {
        await navigator.clipboard.writeText(text);
        status.textContent = 'Copied.';
      } catch (_) {
        const selection = window.getSelection(), range = document.createRange();
        range.selectNodeContents(document.querySelector('#history-json'));
        selection.removeAllRanges(); selection.addRange(range);
        status.textContent = 'JSON selected. Use your browser copy command.';
      }
    }
  });
  dialog?.addEventListener('close', () => dialog.querySelector('[data-history-dialog-content]').replaceChildren());
})();
