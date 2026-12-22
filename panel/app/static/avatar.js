'use strict';

// The picker has no form name. Only a new, metadata-free thumbnail is sent.
const editor = document.querySelector('#photo-editor');
const frame = editor.querySelector('canvas');
const zoom = editor.querySelector('input');
const applyPhoto = editor.querySelector('[data-apply]');
const resetPhoto = editor.querySelector('[data-reset]');
const problem = editor.querySelector('[role=alert]');
const limit = 128 * 1024;
let active = null;
let drag = null;

// Bound memory before asking the browser to decode camera images.
function dimensions(data) {
  const u8 = i => data.getUint8(i);
  const tag = i => data.getUint32(i);
  if (tag(0) === 0x89504e47 && tag(4) === 0x0d0a1a0a && tag(12) === 0x49484452) {
    return [tag(16), tag(20)];
  }
  if (tag(0) === 0x52494646 && tag(8) === 0x57454250) {
    const le = i => data.getUint16(i, true);
    if (tag(12) === 0x56503858) return [1 + le(24) + u8(26) * 65536, 1 + le(27) + u8(29) * 65536];
    if (tag(12) === 0x56503820) return [le(26) & 16383, le(28) & 16383];
    if (tag(12) === 0x5650384c) return [1 + (le(21) & 16383), 1 + ((le(22) >> 6) | ((u8(24) & 15) << 10))];
  }
  if (data.getUint16(0) === 0xffd8) {
    let i = 2;
    while (i + 9 < data.byteLength && u8(i) === 0xff) {
      while (u8(i) === 0xff) i++;
      const marker = u8(i++);
      if (marker === 0xda || marker === 0xd9) break;
      if ([0xc0, 0xc1, 0xc2].includes(marker)) return [data.getUint16(i + 5), data.getUint16(i + 3)];
      const size = data.getUint16(i);
      if (size < 2) break;
      i += size;
    }
  }
  throw new Error('format');
}

function drawCrop() {
  const { image } = active;
  const side = Math.min(image.width, image.height) / Number(zoom.value);
  const clamp = (v, max) => Math.min(max - side / 2, Math.max(side / 2, v));
  active.x = clamp(active.x, image.width);
  active.y = clamp(active.y, image.height);
  const ctx = frame.getContext('2d');
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, frame.width, frame.height);
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(image, active.x - side / 2, active.y - side / 2, side, side, 0, 0, frame.width, frame.height);
}

function centerCrop() {
  zoom.value = '1';
  active.x = active.image.width / 2;
  active.y = active.image.height / 2;
  drawCrop();
}

function movePhoto(dx, dy) {
  const { image } = active;
  const units = Math.min(image.width, image.height) / (Number(zoom.value) * frame.getBoundingClientRect().width);
  active.x -= dx * units;
  active.y -= dy * units;
  drawCrop();
}

zoom.addEventListener('input', drawCrop);
resetPhoto.addEventListener('click', centerCrop);
frame.addEventListener('pointerdown', e => {
  if (!e.isPrimary || e.button !== 0 || !active) return;
  frame.setPointerCapture(e.pointerId);
  drag = e;
});
frame.addEventListener('pointermove', e => {
  if (!active || drag?.pointerId !== e.pointerId) return;
  movePhoto(e.clientX - drag.clientX, e.clientY - drag.clientY);
  drag = e;
});
frame.addEventListener('lostpointercapture', () => { drag = null; });
frame.addEventListener('keydown', e => {
  const step = e.shiftKey ? 24 : 5;
  const arrows = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
  if (Object.hasOwn(arrows, e.key)) {
    e.preventDefault();
    movePhoto(...arrows[e.key]);
  }
});

async function compress(snapshot) {
  for (const side of [snapshot.width, 256]) {
    const canvas = side === snapshot.width ? snapshot : snapshot.cloneNode();
    if (canvas !== snapshot) {
      canvas.width = canvas.height = side;
      canvas.getContext('2d').drawImage(snapshot, 0, 0, side, side);
    }
    for (const quality of [0.92, 0.84, 0.74, 0.60, 0.45]) {
      const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', quality));
      if (blob?.type === 'image/jpeg' && blob.size > 0 && blob.size <= limit) return blob;
    }
  }
  throw new Error('encode');
}

function discardCrop() {
  active?.image.close();
  active = drag = null;
  frame.getContext('2d').clearRect(0, 0, frame.width, frame.height);
}
editor.addEventListener('close', discardCrop);
applyPhoto.addEventListener('click', async () => {
  const current = active;
  applyPhoto.disabled = true;
  const snapshot = frame.cloneNode();
  snapshot.getContext('2d').drawImage(frame, 0, 0);
  try {
    const blob = await compress(snapshot);
    if (active !== current || !editor.open) return;
    current.save(blob, snapshot);
    editor.close();
  } catch {
    if (active === current) {
      problem.textContent = editor.dataset.failed;
      problem.hidden = false;
    }
  } finally {
    if (active === current) applyPhoto.disabled = false;
  }
});

for (const field of document.querySelectorAll('.photo-field')) {
  const form = field.closest('form');
  const dialog = field.closest('dialog');
  const input = field.querySelector('[type=file]');
  const choose = field.querySelector('[data-choose]');
  const remove = field.querySelector('[data-remove]');
  const clear = field.querySelector('[name=clear_photo]');
  const existing = field.querySelector('img');
  const preview = field.querySelector('canvas');
  const status = field.querySelector('[role=status]');
  const hint = status.textContent;
  const submit = form.querySelector('[type=submit]');
  let photo = null;
  let revision = 0;

  function update(blob, canvas, removed = false) {
    photo = blob;
    clear.value = removed && existing ? '1' : '0';
    if (existing) existing.hidden = !!blob || removed;
    remove.hidden = !blob && (!existing || removed);
    preview.hidden = !blob;
    const ctx = preview.getContext('2d');
    ctx.clearRect(0, 0, preview.width, preview.height);
    if (canvas) ctx.drawImage(canvas, 0, 0, preview.width, preview.height);
    status.textContent = blob ? Math.ceil(blob.size / 1024) + ' KB' : hint;
    status.classList.remove('invalid');
  }

  update(null);
  field.hidden = false;
  choose.addEventListener('click', () => input.click());
  remove.addEventListener('click', () => update(null, null, true));
  dialog.addEventListener('close', () => {
    revision++;
    submit.disabled = choose.disabled = remove.disabled = false;
    update(null);
  });
  form.addEventListener('formdata', e => {
    if (photo) e.formData.set('avatar', photo, 'avatar.jpg');
  });
  input.addEventListener('change', async () => {
    const file = input.files[0];
    input.value = '';
    if (!file) return;
    const request = ++revision;
    submit.disabled = choose.disabled = remove.disabled = true;
    try {
      if (file.size > 32 * 1024 * 1024) throw new Error('large');
      const [width, height] = dimensions(new DataView(await file.slice(0, 1024 * 1024).arrayBuffer()));
      if (!width || !height || width * height > 64000000 || Math.max(width, height) > 16384) throw new Error('large');
      const image = await createImageBitmap(file, { imageOrientation: 'from-image' });
      if (request !== revision || !dialog.open) { image.close(); return; }
      active = { image, save: update };
      problem.hidden = true;
      applyPhoto.disabled = false;
      centerCrop();
      editor.showModal();
      frame.focus();
    } catch (error) {
      if (request === revision) {
        status.textContent = error.message === 'large' ? editor.dataset.large : editor.dataset.invalid;
        status.classList.add('invalid');
      }
    } finally {
      if (request === revision) submit.disabled = choose.disabled = remove.disabled = false;
    }
  });
}
