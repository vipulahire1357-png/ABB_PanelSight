(() => {
  'use strict';
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const notice = $('#notice');
  const csrf = () => $('input[name="csrfmiddlewaretoken"]')?.value || '';
  const showNotice = (message, error = false) => {
    if (!notice) return;
    notice.textContent = message;
    notice.classList.toggle('error', error);
    notice.hidden = false;
    notice.scrollIntoView({behavior: 'smooth', block: 'nearest'});
  };
  const navigateWithNotice = (message, url) => { sessionStorage.setItem('panelsight-notice', message); location.assign(url); };
  const flash = sessionStorage.getItem('panelsight-notice');
  if (flash) { sessionStorage.removeItem('panelsight-notice'); showNotice(flash); }
  const postJSON = async (url, body) => {
    const response = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrf()}, body: JSON.stringify(body)});
    const data = await response.json();
    if (!response.ok || data.ok === false) throw new Error(data.error || (data.errors || []).join(' ') || 'Request failed.');
    return data;
  };

  const projectForm = $('#project-form');
  projectForm?.addEventListener('submit', async event => {
    event.preventDefault();
    const button = $('button[type="submit"]', projectForm); button.disabled = true;
    try {
      const response = await fetch(projectForm.action, {method: 'POST', headers: {'X-CSRFToken': csrf()}, body: new FormData(projectForm)});
      const data = await response.json();
      if (!response.ok || data.ok === false) throw new Error(data.error || 'Could not create project.');
      const url = new URL(location.href); url.searchParams.set('project', data.id); navigateWithNotice('Project created and selected.', url);
    } catch (err) { showNotice(err.message, true); button.disabled = false; }
  });

  const projectSelect = $('#project-select');
  projectSelect?.addEventListener('change', () => {
    const url = new URL(location.href); url.searchParams.set('project', projectSelect.value); location.assign(url);
  });
  $('#archive-project')?.addEventListener('click', async () => {
    if (!projectSelect?.value || !confirm('Archive this project? It will leave active project lists. Existing Golden References and images will be preserved for history.')) return;
    const button = $('#archive-project'); button.disabled = true;
    try {
      await postJSON(`/projects/${projectSelect.value}/archive/`, {});
      const url = new URL(location.href); url.searchParams.delete('project'); navigateWithNotice('Project archived. Existing references and stored images were preserved.', url);
    } catch (err) { showNotice(err.message, true); button.disabled = false; }
  });

  const input = $('#image-input'), area = $('#crop-area'), canvas = $('#crop-canvas'), cropValue = $('#crop-value');
  const fileName = $('#file-name'), cropSize = $('#crop-size'), confirmed = $('#crop-confirmed'), cropPreview = $('#crop-preview');
  let image = new Image(), selectedFile = null, imageObjectUrl = null, startPoint = null, currentRect = null, cropIsConfirmed = false, drag = null, selectionEdited = false;
  const handles = r => [
    ['nw', r.x, r.y], ['n', r.x + r.w / 2, r.y], ['ne', r.x + r.w, r.y],
    ['e', r.x + r.w, r.y + r.h / 2], ['se', r.x + r.w, r.y + r.h],
    ['s', r.x + r.w / 2, r.y + r.h], ['sw', r.x, r.y + r.h], ['w', r.x, r.y + r.h / 2]
  ];
  const clearCropConfirmation = () => { cropIsConfirmed = false; confirmed.hidden = true; cropValue.value = ''; if ($('#crop-preview-wrap')) $('#crop-preview-wrap').hidden = true; };
  const paint = () => {
    if (!canvas || !image.complete || !image.naturalWidth) return;
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
    if (currentRect) {
      const {x, y, w, h} = currentRect;
      const sx = canvas.width / image.naturalWidth, sy = canvas.height / image.naturalHeight;
      const cx = x * sx, cy = y * sy, cw = w * sx, ch = h * sy;
      ctx.save();
      ctx.fillStyle = 'rgba(0,0,0,.30)'; ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.clearRect(cx, cy, cw, ch); ctx.drawImage(image, x, y, w, h, cx, cy, cw, ch);
      const rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height) { ctx.restore(); return; }
      // Draw the controls in displayed CSS pixels, independent of the canvas buffer.
      ctx.scale(canvas.width / rect.width, canvas.height / rect.height);
      const left = x * rect.width / image.naturalWidth, top = y * rect.height / image.naturalHeight;
      const width = w * rect.width / image.naturalWidth, height = h * rect.height / image.naturalHeight;
      ctx.strokeStyle = '#e60000'; ctx.lineWidth = 1; ctx.setLineDash([]); ctx.lineJoin = 'miter'; ctx.lineCap = 'butt';
      ctx.strokeRect(left, top, width, height);
      const centerX = left + width / 2, centerY = top + height / 2;
      ctx.beginPath(); ctx.moveTo(centerX - 4, centerY); ctx.lineTo(centerX + 4, centerY);
      ctx.moveTo(centerX, centerY - 4); ctx.lineTo(centerX, centerY + 4); ctx.stroke();
      ctx.fillStyle = '#e60000';
      for (const [, hx, hy] of handles(currentRect)) {
        ctx.beginPath();
        ctx.arc(hx * rect.width / image.naturalWidth, hy * rect.height / image.naturalHeight, 1, 0, Math.PI * 2); ctx.fill();
      }
      ctx.restore();
    }
  };
  const setImage = file => {
    if (!file) return;
    if (imageObjectUrl) URL.revokeObjectURL(imageObjectUrl);
    selectedFile = file; clearCropConfirmation(); currentRect = null; selectionEdited = false;
    image = new Image();
    image.onload = () => {
      const scale = Math.min(1, 2600 / Math.max(image.naturalWidth, image.naturalHeight));
      canvas.width = Math.max(1, Math.round(image.naturalWidth * scale)); canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
      currentRect = {x: 0, y: 0, w: image.naturalWidth, h: image.naturalHeight};
      area.hidden = false; fileName.textContent = `${file.name} · ${image.naturalWidth} × ${image.naturalHeight}px`;
      cropSize.textContent = `Full image · ${image.naturalWidth} × ${image.naturalHeight}px`; paint();
      area.scrollIntoView({behavior: 'smooth', block: 'nearest'});
    };
    image.onerror = () => { clearImage(); showNotice('The selected image could not be previewed.', true); };
    imageObjectUrl = URL.createObjectURL(file); image.src = imageObjectUrl;
  };
  const clearImage = () => {
    selectedFile = null; currentRect = null; drag = null; selectionEdited = false; clearCropConfirmation(); area.hidden = true;
    if (imageObjectUrl) URL.revokeObjectURL(imageObjectUrl); imageObjectUrl = null;
    if (input) input.value = ''; if (fileName) fileName.textContent = 'JPG, PNG or WEBP · validated against engine limits';
  };
  if (canvas) {
    window.PanelSightCrop = {clear: clearImage};
    window.addEventListener('resize', paint);
    if ('ResizeObserver' in window) new ResizeObserver(paint).observe(canvas);
  }
  input?.addEventListener('change', () => setImage(input.files?.[0]));
  $('#replace-image')?.addEventListener('click', () => { if (input) input.value = ''; input?.click(); });
  $('#clear-image')?.addEventListener('click', clearImage);
  $('#reset-crop')?.addEventListener('click', () => { if (!selectedFile) return; selectionEdited = false; currentRect = {x: 0, y: 0, w: image.naturalWidth, h: image.naturalHeight}; clearCropConfirmation(); cropSize.textContent = `Full image · ${image.naturalWidth} × ${image.naturalHeight}px`; paint(); });
  const canvasPosition = event => {
    const rect = canvas.getBoundingClientRect();
    return {x: Math.max(0, Math.min(image.naturalWidth, (event.clientX - rect.left) * image.naturalWidth / rect.width)),
            y: Math.max(0, Math.min(image.naturalHeight, (event.clientY - rect.top) * image.naturalHeight / rect.height))};
  };
  const hitHandle = p => {
    if (!currentRect) return null;
    const bounds = canvas.getBoundingClientRect(), sx = bounds.width / image.naturalWidth, sy = bounds.height / image.naturalHeight;
    return handles(currentRect).find(([, x, y]) => Math.hypot((p.x - x) * sx, (p.y - y) * sy) <= 12)?.[0] || null;
  };
  const inside = p => currentRect && p.x >= currentRect.x && p.x <= currentRect.x + currentRect.w &&
    p.y >= currentRect.y && p.y <= currentRect.y + currentRect.h;
  const clamp = (v, min, max) => Math.min(max, Math.max(min, v));
  canvas?.addEventListener('pointerdown', event => {
    if (!selectedFile || !currentRect) return;
    event.preventDefault(); canvas.setPointerCapture(event.pointerId);
    startPoint = canvasPosition(event);
    const handle = hitHandle(startPoint);
    const mode = handle || (selectionEdited && inside(startPoint) ? 'move' : 'new');
    drag = {mode, original: {...currentRect}};
    if (mode === 'new') currentRect = {x: startPoint.x, y: startPoint.y, w: 0, h: 0};
    clearCropConfirmation(); paint();
  });
  canvas?.addEventListener('pointermove', event => {
    if (!selectedFile) return;
    const p = canvasPosition(event);
    if (!drag || !startPoint) {
      const h = hitHandle(p);
      canvas.style.cursor = h ? `${h}-resize` : selectionEdited && inside(p) ? 'move' : 'crosshair';
      return;
    }
    const r = drag.original, mode = drag.mode, iw = image.naturalWidth, ih = image.naturalHeight;
    if (mode === 'new') currentRect = {x: Math.min(p.x, startPoint.x), y: Math.min(p.y, startPoint.y), w: Math.abs(p.x - startPoint.x), h: Math.abs(p.y - startPoint.y)};
    else if (mode === 'move') currentRect = {...r, x: clamp(r.x + p.x - startPoint.x, 0, iw - r.w), y: clamp(r.y + p.y - startPoint.y, 0, ih - r.h)};
    else {
      let left = r.x, right = r.x + r.w, top = r.y, bottom = r.y + r.h;
      if (mode.includes('w')) left = clamp(p.x, 0, right - 32);
      if (mode.includes('e')) right = clamp(p.x, left + 32, iw);
      if (mode.includes('n')) top = clamp(p.y, 0, bottom - 32);
      if (mode.includes('s')) bottom = clamp(p.y, top + 32, ih);
      currentRect = {x: left, y: top, w: right - left, h: bottom - top};
    }
    cropSize.textContent = `${Math.round(currentRect.w)} × ${Math.round(currentRect.h)}px`; paint();
  });
  const finishDrag = () => {
    if (drag && currentRect && (currentRect.w < 32 || currentRect.h < 32)) currentRect = drag.original;
    else if (drag) selectionEdited = true;
    drag = null; startPoint = null; paint();
  };
  canvas?.addEventListener('pointerup', finishDrag); canvas?.addEventListener('pointercancel', finishDrag);
  $('#confirm-crop')?.addEventListener('click', () => {
    if (!selectedFile || !currentRect || currentRect.w < 32 || currentRect.h < 32) return showNotice('Select a crop at least 32 × 32 pixels.', true);
    const x = Math.round(currentRect.x), y = Math.round(currentRect.y);
    const width = Math.min(image.naturalWidth - x, Math.round(currentRect.x + currentRect.w) - x);
    const height = Math.min(image.naturalHeight - y, Math.round(currentRect.y + currentRect.h) - y);
    cropValue.value = JSON.stringify({x, y, width, height}); cropIsConfirmed = true; confirmed.hidden = false;
    const previewCanvas = document.createElement('canvas');
    const previewScale = Math.min(1, 1000 / Math.max(width, height));
    previewCanvas.width = Math.max(1, Math.round(width * previewScale)); previewCanvas.height = Math.max(1, Math.round(height * previewScale));
    previewCanvas.getContext('2d').drawImage(image, x, y, width, height, 0, 0, previewCanvas.width, previewCanvas.height);
    cropPreview.src = previewCanvas.toDataURL('image/png'); $('#crop-preview-wrap').hidden = false;
    cropSize.textContent = `Confirmed crop · ${width} × ${height}px`;
  });

  const cameraDialog = $('#camera-dialog'), video = $('#camera-video'), captureCanvas = $('#capture-canvas'), cameraError = $('#camera-error'), cameraSelect = $('#camera-select');
  let stream = null, capturedBlob = null, cameraDevices = [];
  const releaseCamera = () => { if (stream) stream.getTracks().forEach(track => track.stop()); stream = null; if (video) video.srcObject = null; };
  const cameraMessage = message => { cameraError.textContent = message; cameraError.style.display = message ? 'block' : 'none'; };
  const openStream = async deviceId => {
    releaseCamera(); cameraMessage('');
    if (!navigator.mediaDevices?.getUserMedia) throw new Error('Camera capture needs a supported browser and a secure context (localhost or HTTPS).');
    const constraints = {video: deviceId ? {deviceId: {exact: deviceId}} : {facingMode: {ideal: 'environment'}}, audio: false};
    stream = await navigator.mediaDevices.getUserMedia(constraints); video.srcObject = stream;
    await video.play();
    cameraDevices = await navigator.mediaDevices.enumerateDevices();
    const cameras = cameraDevices.filter(device => device.kind === 'videoinput');
    cameraSelect.replaceChildren(...cameras.map((camera, index) => { const option = document.createElement('option'); option.value = camera.deviceId; option.textContent = camera.label || `Camera ${index + 1}`; return option; }));
    if (deviceId) cameraSelect.value = deviceId;
    else if (video.srcObject?.getVideoTracks?.()[0]?.getSettings?.().deviceId) cameraSelect.value = video.srcObject.getVideoTracks()[0].getSettings().deviceId;
  };
  $('#open-camera')?.addEventListener('click', async () => {
    if (!navigator.mediaDevices?.getUserMedia) return showNotice('Camera requires a supported browser on localhost or HTTPS.', true);
    cameraDialog.showModal(); $('#capture-photo').hidden = false; $('#use-photo').hidden = true; $('#retake-photo').hidden = true; captureCanvas.hidden = true; video.hidden = false;
    try { await openStream(); } catch (err) { releaseCamera(); cameraMessage(err.name === 'NotAllowedError' ? 'Camera permission denied. Allow camera access and try again.' : `Camera unavailable: ${err.message}`); }
  });
  cameraSelect?.addEventListener('change', async () => { try { await openStream(cameraSelect.value); } catch (err) { releaseCamera(); cameraMessage(`Could not switch camera: ${err.message}`); } });
  $('#capture-photo')?.addEventListener('click', () => {
    if (!video.videoWidth) { releaseCamera(); return cameraMessage('Camera preview is not ready. Reopen the camera and try again.'); }
    captureCanvas.width = video.videoWidth; captureCanvas.height = video.videoHeight;
    captureCanvas.getContext('2d').drawImage(video, 0, 0); capturedBlob = null;
    captureCanvas.toBlob(blob => { capturedBlob = blob; }, 'image/jpeg', .94);
    video.hidden = true; captureCanvas.hidden = false; $('#capture-photo').hidden = true; $('#retake-photo').hidden = false; $('#use-photo').hidden = false;
  });
  $('#retake-photo')?.addEventListener('click', async () => { captureCanvas.hidden = true; video.hidden = false; $('#capture-photo').hidden = false; $('#retake-photo').hidden = true; $('#use-photo').hidden = true; try { if (!stream) await openStream(cameraSelect.value); } catch (err) { releaseCamera(); cameraMessage(`Camera unavailable: ${err.message}`); } });
  $('#use-photo')?.addEventListener('click', async () => {
    if (!capturedBlob) return cameraMessage('Preparing captured image. Try again in a moment.');
    const file = new File([capturedBlob], `camera-${Date.now()}.jpg`, {type: 'image/jpeg'});
    const transfer = new DataTransfer(); transfer.items.add(file); input.files = transfer.files;
    releaseCamera(); cameraDialog.close(); setImage(file);
  });
  $('#close-camera')?.addEventListener('click', () => { releaseCamera(); cameraDialog.close(); });
  cameraDialog?.addEventListener('close', releaseCamera);
  cameraDialog?.addEventListener('cancel', releaseCamera);
  window.addEventListener('pagehide', releaseCamera);

  const generateForm = $('#generate-form');
  const referenceFilter = $('#reference-project-filter'), referenceList = $('#submitted-references');
  const createProject = $('select[name="project_id"]', generateForm || document);
  let filterRequest = 0;
  const refreshReferences = async () => {
    if (!referenceFilter?.value || !referenceList) return;
    const seq = ++filterRequest, selected = referenceFilter.value;
    try {
      const response = await fetch(`/projects/${encodeURIComponent(selected)}/setup-references/`);
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.error || 'Could not load references.');
      if (seq !== filterRequest || referenceFilter.value !== selected) return;
      const list = document.createElement('div'); list.className = 'reference-list';
      for (const ref of data.references) {
        const row = document.createElement('article'); row.className = 'reference-row';
        const image = document.createElement('img'); image.src = ref.thumbnail; image.alt = '';
        const main = document.createElement('div'); main.className = 'reference-main';
        const name = document.createElement('b'); name.textContent = ref.name;
        const info = document.createElement('small'); info.textContent = `${ref.project} · submitted by ${ref.admin} · ${ref.submitted_at} UTC`;
        main.append(name, info);
        const link = document.createElement('a'); link.className = 'button small secondary'; link.href = ref.detail;
        link.target = '_blank'; link.rel = 'noopener'; link.textContent = 'View metadata';
        row.append(image, main, link); list.append(row);
      }
      if (!data.references.length) {
        list.className = 'empty-state'; list.textContent = 'No Golden References yet for this project.';
      }
      referenceList.replaceChildren(list);
      const count = $('.submitted-panel .count-pill');
      if (count) count.textContent = `${data.references.length} RECORD${data.references.length === 1 ? '' : 'S'}`;
    } catch (err) { if (seq === filterRequest) showNotice(err.message, true); }
  };
  const syncReferenceFilter = () => {
    if (referenceFilter && createProject) { referenceFilter.value = createProject.value; refreshReferences(); }
  };
  referenceFilter?.addEventListener('change', refreshReferences);
  createProject?.addEventListener('change', syncReferenceFilter);
  generateForm?.addEventListener('submit', syncReferenceFilter);
  $('.generate-button', generateForm || document)?.addEventListener('click', syncReferenceFilter);
  const generationKey = $('input[name="generation_key"]', generateForm || document);
  if (generationKey) {
    const storedKey = sessionStorage.getItem('panelsight-generation-key');
    if (storedKey) generationKey.value = storedKey;
    else sessionStorage.setItem('panelsight-generation-key', generationKey.value);
  }
  generateForm?.addEventListener('submit', async event => {
    event.preventDefault();
    if (!selectedFile || !input.files?.length) return showNotice('Choose an image or capture a photo first.', true);
    if (!cropIsConfirmed || !cropValue.value) return showNotice('Confirm the manual crop before generating.', true);
    const button = $('.generate-button', generateForm); button.disabled = true; button.textContent = 'Processing with ABBY…';
    try {
      const response = await fetch(generateForm.action, {method: 'POST', headers: {'X-CSRFToken': csrf()}, body: new FormData(generateForm)});
      const data = await response.json();
      if (!response.ok || data.ok === false) throw new Error(data.error || (data.errors || []).join(' ') || 'Generation failed.');
      sessionStorage.removeItem('panelsight-generation-key');
      const url = new URL(location.href); url.searchParams.set('project', $('select[name="project_id"]', generateForm).value);
      navigateWithNotice(data.warning || 'Perception finished. Review all observations before submission.', url);
    } catch (err) { showNotice(err.message, true); button.disabled = false; button.innerHTML = 'Generate Golden Reference <span>→</span>'; }
  });

  const readCorrections = () => {
    const edits = {};
    $$('.edit-label').forEach(field => { edits[field.dataset.obs] ||= {}; edits[field.dataset.obs][field.dataset.field] = field.value; });
    $$('.edit-status').forEach(field => { edits[field.dataset.obs] ||= {}; edits[field.dataset.obs].status = field.value; });
    const rowDispositions = {};
    $$('.row-disposition').forEach(field => { if (field.value) rowDispositions[field.dataset.row] = field.value; });
    if ($('#unassigned-confirm')?.checked) rowDispositions.unassigned_confirmed = true;
    return {edits, rowDispositions};
  };
  const correctionButton = $('#save-corrections');
  const rowReview = $('#row-review');
  if (rowReview) {
    $$('.row-disposition').forEach(field => {
      const serverState = rowReview.dataset[field.dataset.row];
      if (serverState) field.value = serverState;
    });
    if ($('#unassigned-confirm') && rowReview.dataset.unassigned === 'True') $('#unassigned-confirm').checked = true;
  }
  const initialCorrections = JSON.stringify(readCorrections());
  const saveCorrections = async (redirectAfter = true) => {
    if (!correctionButton) return;
    const data = await postJSON(correctionButton.dataset.url, {revision: Number(correctionButton.dataset.revision), ...readCorrections()});
    correctionButton.dataset.revision = data.revision;
    if (redirectAfter) { const url = new URL(location.href); url.searchParams.set('project', projectSelect?.value || ''); location.assign(url); }
  };
  correctionButton?.addEventListener('click', async () => {
    correctionButton.disabled = true;
    try { await saveCorrections(); } catch (err) { showNotice(err.message, true); correctionButton.disabled = false; }
  });
  $('#cancel-edits')?.addEventListener('click', () => location.reload());
  document.addEventListener('click', event => {
    const add = event.target.closest('[data-add-terminal]');
    const remove = event.target.closest('[data-remove-terminal]');
    const review = (add || remove)?.closest('.terminal-review');
    if (!review) return;
    if (add) $('[data-terminal-list]', review).append($('#terminal-input-template').content.cloneNode(true));
    if (remove) remove.closest('[data-terminal]').remove();
    $('[data-terminal-confirm]', review).checked = false;
  });
  document.addEventListener('input', event => {
    if (event.target.closest('[data-terminal-row]')) {
      const review = event.target.closest('.terminal-review');
      $('[data-terminal-confirm]', review).checked = false;
    }
  });
  $('#submit-reference')?.addEventListener('click', async event => {
    const button = event.currentTarget;
    const wiringReview = $('[data-wiring-approval]');
    if (wiringReview ? !$('[data-wiring-confirm]', wiringReview)?.checked : !$('#review-confirm')?.checked) {
      return showNotice('Confirm that you reviewed the configuration before submitting.', true);
    }
    button.disabled = true;
    try {
      if (window.PanelSightWiringApproval && $('[data-wiring-approval]')) {
        if (JSON.stringify(readCorrections()) !== initialCorrections) {
          await saveCorrections(false);
          const url = new URL(location.href); url.searchParams.set('project', projectSelect?.value || '');
          navigateWithNotice('Corrections saved. Review and approve the updated wiring configuration.', url);
          return;
        }
      } else {
        await saveCorrections(false);
      }
      const correctButton = $('#save-corrections');
      const rowReview = {};
      $$('.row-disposition').forEach(field => { if (field.value) rowReview[field.dataset.row] = true; });
      const payload = {confirmed: true, review_rows: rowReview};
      const wiring = window.PanelSightWiringApproval?.collect();
      if (wiring) payload.wiring_approval = wiring;
      if ($$('[data-v2-device-review]').length) {
        payload.reviewed_devices = $$('[data-v2-device-review]:checked').map(field => field.value);
        payload.reviewed_unassigned = $('#v2-unassigned-review')?.checked === true;
      }
      if ($('#unassigned-confirm')?.checked) payload.review_rows.unassigned_confirmed = true;
      payload.terminal_reviews = $$('.terminal-review').filter(row => row.querySelector('[data-terminal-confirm]')?.checked).map(row => {
        const field = row.querySelector('[data-terminal-row]');
        const terminals = $$('[data-terminal]', field).map(terminal => {
          const values = ['start', 'end', 'capacity', 'count'].map(key => {
            const input = $('[data-' + key + ']', terminal);
            if (!input.value || !input.checkValidity()) throw new Error('Enter every position, capacity and expected count before confirming.');
            return Number(input.value);
          });
          return {start: values[0], end: values[1], capacity: values[2], expected_ferrule_count: values[3]};
        });
        return {reference_device_obs_id: field.dataset.device, row: field.dataset.row, terminals, confirmed: true};
      });
      const data = await postJSON(button.dataset.url, payload);
      const admin = $('input[name="admin_name"]')?.value || '';
      sessionStorage.setItem('panelsight-admin', admin);
      const url = new URL(location.href); url.searchParams.set('project', projectSelect?.value || ''); url.searchParams.set('submitted', data.reference_id); navigateWithNotice('Golden Reference submitted and stored.', url);
    } catch (err) { showNotice(err.message, true); button.disabled = false; }
  });
  const adminInput = $('input[name="admin_name"]');
  if (adminInput && !adminInput.value) adminInput.value = sessionStorage.getItem('panelsight-admin') || '';
})();
