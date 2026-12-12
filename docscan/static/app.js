// DocScan page: collect photos, send them to the Pi, list the PDFs.
'use strict';

const EN = {
  tab_scan: 'Scan', tab_library: 'Library', take_photo: 'Take a photo', choose_images: 'Choose images',
  pages_hint: 'Each photo becomes a page. Add more photos for a multi-page document.',
  look: 'Look', mode_color: 'Colour', mode_gray: 'Grey', mode_bw: 'Black & white',
  quality: 'Quality and size', q_small: 'Small', q_medium: 'Medium', q_high: 'High',
  crop: 'Crop and straighten the sheet automatically', no_opencv: 'Automatic cropping is not available on this server.',
  details: 'Details (optional)', title: 'Title', title_ph: 'e.g. Electricity bill December', tags: 'Tags',
  tags_ph: 'e.g. home, bills', notes: 'Notes', position: 'Position', use_position: '📍 Use my position',
  place_ph: 'Place (e.g. Office, Milan)', place: 'Place',
  exif_hint: 'If you leave it empty, the position saved in the photo is used (if any).', file_name: 'File name',
  make_pdf: 'Create the PDF', search_ph: 'Search by title, tag, notes, place…',
  zip_selected: '⬇ Download selected (ZIP)', zip_all: '⬇ Download all (ZIP)', edit: 'Edit', cancel: 'Cancel',
  save: 'Save', open: 'Open', download: 'Download', delete: 'Delete', all: 'All',
  confirm_delete: 'Delete this document? It cannot be undone.', uploading: 'Sending the photos…',
  working: 'Making the PDF…', done: 'PDF saved: ', cropped: 'sheet found in %n of %t pages',
  pages: 'pages', page: 'page', empty: 'No documents yet.', none_found: 'Nothing found.', docs: 'documents',
  locating: 'Finding your position…', no_position: 'Position not available', map: 'map',
  error: 'Something went wrong', err_bad_image: 'Photo %n is not an image this server can read.',
  err_file_too_large: 'A photo is too large (max 30 MB).', err_too_many_files: 'Too many photos (max 30).',
  rotate: 'Rotate', left: 'Move left', right: 'Move right', remove: 'Remove', scanned: 'Created', photo: 'photo',
};
const IT = {
  locating: 'Cerco la posizione…', no_position: 'Posizione non disponibile', map: 'mappa', open: 'Apri',
  download: 'Scarica', delete: 'Elimina', all: 'Tutti', confirm_delete: 'Eliminare questo documento? Non si può annullare.',
  uploading: 'Invio le foto…', working: 'Creo il PDF…', done: 'PDF salvato: ', cropped: 'foglio trovato in %n pagine su %t',
  pages: 'pagine', page: 'pagina', empty: 'Ancora nessun documento.', none_found: 'Nessun risultato.', docs: 'documenti',
  error: 'Qualcosa è andato storto', err_bad_image: 'La foto %n non è un\'immagine leggibile.',
  err_file_too_large: 'Una foto è troppo grande (max 30 MB).', err_too_many_files: 'Troppe foto (max 30).',
  edit: 'Modifica', rotate: 'Ruota', left: 'Sposta a sinistra', right: 'Sposta a destra', remove: 'Rimuovi', scanned: 'Creato', photo: 'foto',
};
const italian = (navigator.language || 'it').toLowerCase().startsWith('it');
const t = (key) => (italian && IT[key]) || EN[key] || key;
const $ = (sel, root = document) => root.querySelector(sel);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function translatePage() {
  document.documentElement.lang = italian ? 'it' : 'en';
  if (italian) return; // the HTML is written in Italian
  document.querySelectorAll('[data-t]').forEach((el) => { if (EN[el.dataset.t]) el.textContent = EN[el.dataset.t]; });
  document.querySelectorAll('[data-tp]').forEach((el) => { if (EN[el.dataset.tp]) el.placeholder = EN[el.dataset.tp]; });
}

// ------------------------------------------------------------------ tabs
document.querySelectorAll('.tabs button').forEach((b) => b.addEventListener('click', () => showTab(b.dataset.tab)));
function showTab(name) {
  document.querySelectorAll('.tabs button').forEach((b) => b.classList.toggle('active', b.dataset.tab === name));
  document.querySelectorAll('.tab').forEach((s) => { s.hidden = s.id !== name; });
  if (name === 'library') loadLibrary();
  history.replaceState(null, '', name === 'library' ? '#library' : '#');
}

// ------------------------------------------------------------------ pages to scan
const pages = []; // {file, url, rotate}
function addFiles(list) {
  for (const file of list) {
    if (pages.length >= 30) break;
    pages.push({ file, url: URL.createObjectURL(file), rotate: 0 });
  }
  renderPages();
}
$('#camera').addEventListener('change', (e) => { addFiles(e.target.files); e.target.value = ''; });
$('#gallery').addEventListener('change', (e) => { addFiles(e.target.files); e.target.value = ''; });

function renderPages() {
  const box = $('#pages');
  box.innerHTML = pages.map((p, i) => `
    <div class="page">
      <span class="n">${i + 1}</span>
      <div class="img"><img src="${p.url}" alt="" style="transform:rotate(${p.rotate}deg)"></div>
      <div class="tools">
        <button type="button" data-act="left" data-i="${i}" title="${esc(t('left'))}" ${i === 0 ? 'disabled' : ''}>◀</button>
        <button type="button" data-act="rotate" data-i="${i}" title="${esc(t('rotate'))}">↻</button>
        <button type="button" data-act="remove" data-i="${i}" title="${esc(t('remove'))}">✕</button>
        <button type="button" data-act="right" data-i="${i}" title="${esc(t('right'))}" ${i === pages.length - 1 ? 'disabled' : ''}>▶</button>
      </div>
    </div>`).join('');
  $('#make').disabled = pages.length === 0;
  updateFilename();
}
$('#pages').addEventListener('click', (e) => {
  const b = e.target.closest('button[data-act]');
  if (!b) return;
  const i = Number(b.dataset.i);
  if (b.dataset.act === 'rotate') pages[i].rotate = (pages[i].rotate + 90) % 360;
  if (b.dataset.act === 'remove') { URL.revokeObjectURL(pages[i].url); pages.splice(i, 1); }
  if (b.dataset.act === 'left' && i > 0) [pages[i - 1], pages[i]] = [pages[i], pages[i - 1]];
  if (b.dataset.act === 'right' && i < pages.length - 1) [pages[i + 1], pages[i]] = [pages[i], pages[i + 1]];
  renderPages();
});

// ------------------------------------------------------------------ details
const form = $('#form');
function slug(s) {
  return s.normalize('NFKD').replace(/[̀-ͯ]/g, '').replace(/[^A-Za-z0-9]+/g, '-').replace(/^-+|-+$/g, '').toLowerCase().slice(0, 60).replace(/-+$/, '');
}
function stamp(d = new Date()) {
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}_${p(d.getHours())}-${p(d.getMinutes())}-${p(d.getSeconds())}`;
}
function updateFilename() {
  const s = slug(form.title.value);
  $('#fname').textContent = `${stamp()}${s ? '_' + s : ''}.pdf`;
}
form.title.addEventListener('input', updateFilename);
setInterval(updateFilename, 1000);

let position = null;
$('#locate').addEventListener('click', () => {
  if (!navigator.geolocation) { $('#coords').textContent = t('no_position'); return; }
  $('#coords').textContent = t('locating');
  navigator.geolocation.getCurrentPosition((pos) => {
    position = { lat: pos.coords.latitude.toFixed(6), lon: pos.coords.longitude.toFixed(6) };
    showPosition();
  }, () => { $('#coords').textContent = t('no_position'); }, { enableHighAccuracy: true, timeout: 15000 });
});
$('#clearpos').addEventListener('click', () => { position = null; showPosition(); });
function mapLink(lat, lon) {
  return `<a href="https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=17/${lat}/${lon}" target="_blank" rel="noopener">${esc(t('map'))}</a>`;
}
function showPosition() {
  $('#coords').innerHTML = position ? `${position.lat}, ${position.lon} · ${mapLink(position.lat, position.lon)}` : '';
  $('#clearpos').hidden = !position;
}

let knownTags = [];
async function loadTags() {
  try {
    knownTags = await (await fetch('/api/tags')).json();
  } catch { knownTags = []; }
  $('#taglist').innerHTML = knownTags.map((x) => `<option value="${esc(x.tag)}">`).join('');
  $('#tagchips').innerHTML = knownTags.slice(0, 15).map((x) => `<button type="button" class="chip" data-tag="${esc(x.tag)}">#${esc(x.tag)}</button>`).join('');
}
$('#tagchips').addEventListener('click', (e) => {
  const c = e.target.closest('.chip');
  if (!c) return;
  const tags = form.tags.value.split(',').map((s) => s.trim()).filter(Boolean);
  if (!tags.includes(c.dataset.tag)) tags.push(c.dataset.tag);
  form.tags.value = tags.join(', ');
});

function errorText(code) {
  if (!code) return t('error');
  const [key, n] = String(code).split(':');
  const msg = t('err_' + key);
  return msg ? msg.replace('%n', n || '') : `${t('error')} (${code})`;
}

form.addEventListener('submit', (e) => {
  e.preventDefault();
  if (!pages.length) return;
  const data = new FormData();
  pages.forEach((p) => data.append('files', p.file, p.file.name || 'photo.jpg'));
  data.append('rotations', JSON.stringify(pages.map((p) => p.rotate)));
  for (const k of ['mode', 'quality']) data.append(k, form[k].value);
  data.append('crop', $('#crop').checked && !$('#crop').disabled ? 'true' : 'false');
  for (const k of ['title', 'tags', 'notes', 'place']) data.append(k, form[k].value);
  if (position) { data.append('lat', position.lat); data.append('lon', position.lon); }

  const status = $('#status');
  const bar = $('#progress');
  status.className = 'status';
  status.textContent = t('uploading');
  bar.hidden = false;
  $('#make').disabled = true;
  const xhr = new XMLHttpRequest();
  xhr.open('POST', '/api/documents');
  xhr.upload.onprogress = (ev) => {
    if (ev.lengthComputable) bar.firstElementChild.style.width = `${Math.round((ev.loaded / ev.total) * 90)}%`;
    if (ev.loaded === ev.total) status.textContent = t('working');
  };
  xhr.onload = () => {
    bar.hidden = true;
    bar.firstElementChild.style.width = '0';
    let body = {};
    try { body = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
    if (xhr.status !== 200) {
      status.className = 'status err';
      status.textContent = errorText(body.error);
      $('#make').disabled = false;
      return;
    }
    status.className = 'status ok';
    const crop = $('#crop').checked && !$('#crop').disabled ? ` · ${t('cropped').replace('%n', body.cropped).replace('%t', body.pages)}` : '';
    status.innerHTML = `${esc(t('done'))}<a href="/api/documents/${body.id}/pdf" target="_blank" rel="noopener"><code>${esc(body.filename)}</code></a> (${size(body.size)})${esc(crop)}
      · <a href="/api/documents/${body.id}/pdf?download=1">${esc(t('download'))}</a>`;
    pages.splice(0).forEach((p) => URL.revokeObjectURL(p.url));
    form.title.value = ''; form.notes.value = ''; form.tags.value = ''; form.place.value = '';
    position = null; showPosition();
    renderPages();
    loadTags();
  };
  xhr.onerror = () => {
    bar.hidden = true;
    status.className = 'status err';
    status.textContent = t('error');
    $('#make').disabled = false;
  };
  xhr.send(data);
});

// ------------------------------------------------------------------ library
let docs = [];
let filterTag = '';
const selected = new Set();
function size(bytes) {
  return bytes > 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}
function when(iso) {
  return new Date(iso).toLocaleString(italian ? 'it-IT' : undefined, { dateStyle: 'medium', timeStyle: 'short' });
}
let searchTimer = null;
$('#q').addEventListener('input', () => { clearTimeout(searchTimer); searchTimer = setTimeout(loadLibrary, 250); });

async function loadLibrary() {
  const params = new URLSearchParams({ q: $('#q').value, tag: filterTag });
  const [list] = await Promise.all([fetch('/api/documents?' + params).then((r) => r.json()), loadTags()]);
  docs = list;
  for (const id of [...selected]) if (!docs.some((d) => d.id === id)) selected.delete(id);
  $('#filters').innerHTML = [`<button type="button" class="chip ${filterTag ? '' : 'on'}" data-tag="">${esc(t('all'))}</button>`]
    .concat(knownTags.map((x) => `<button type="button" class="chip ${filterTag === x.tag ? 'on' : ''}" data-tag="${esc(x.tag)}">#${esc(x.tag)} <small>${x.count}</small></button>`)).join('');
  renderDocs();
}
$('#filters').addEventListener('click', (e) => {
  const c = e.target.closest('.chip');
  if (!c) return;
  filterTag = c.dataset.tag;
  loadLibrary();
});

function renderDocs() {
  const box = $('#docs');
  $('#count').textContent = `${docs.length} ${t('docs')}`;
  $('#zipall').hidden = docs.length === 0;
  $('#zipsel').hidden = selected.size === 0;
  if (!docs.length) {
    box.innerHTML = `<p class="empty">${esc($('#q').value || filterTag ? t('none_found') : t('empty'))}</p>`;
    return;
  }
  box.innerHTML = docs.map((d) => {
    const pos = d.lat != null ? `📍 ${esc(d.place || `${d.lat}, ${d.lon}`)} (${mapLink(d.lat, d.lon)})` : (d.place ? `📍 ${esc(d.place)}` : '');
    return `<div class="doc">
      <input type="checkbox" class="sel" data-id="${d.id}" ${selected.has(d.id) ? 'checked' : ''}>
      <a href="/api/documents/${d.id}/pdf" target="_blank" rel="noopener"><img src="/api/documents/${d.id}/thumb" alt="" loading="lazy"></a>
      <div class="body">
        <div class="t">${esc(d.title || d.filename)}</div>
        <div class="f">${esc(d.filename)}</div>
        <div class="m">${esc(when(d.created))} · ${d.pages} ${esc(d.pages === 1 ? t('page') : t('pages'))} · ${size(d.size)}</div>
        ${d.tags.length ? `<div class="chips">${d.tags.map((x) => `<span class="chip" data-tag="${esc(x)}">#${esc(x)}</span>`).join('')}</div>` : ''}
        ${pos ? `<div class="m">${pos}</div>` : ''}
        ${d.notes ? `<div class="m">${esc(d.notes)}</div>` : ''}
        <div class="btns">
          <a href="/api/documents/${d.id}/pdf" target="_blank" rel="noopener">👁 ${esc(t('open'))}</a>
          <a href="/api/documents/${d.id}/pdf?download=1">⬇ ${esc(t('download'))}</a>
          <button type="button" data-edit="${d.id}">✎ ${esc(t('edit'))}</button>
          <button type="button" data-del="${d.id}">🗑 ${esc(t('delete'))}</button>
        </div>
      </div></div>`;
  }).join('');
}
$('#docs').addEventListener('click', async (e) => {
  const tag = e.target.closest('.chip[data-tag]');
  if (tag) { filterTag = tag.dataset.tag; loadLibrary(); return; }
  const del = e.target.closest('[data-del]');
  if (del) {
    if (!confirm(t('confirm_delete'))) return;
    const r = await fetch(`/api/documents/${del.dataset.del}`, { method: 'DELETE' });
    if (r.ok) loadLibrary(); else alert(t('error'));
    return;
  }
  const edit = e.target.closest('[data-edit]');
  if (edit) openEdit(docs.find((d) => d.id === Number(edit.dataset.edit)));
});
$('#docs').addEventListener('change', (e) => {
  if (!e.target.classList.contains('sel')) return;
  const id = Number(e.target.dataset.id);
  if (e.target.checked) selected.add(id); else selected.delete(id);
  $('#zipsel').hidden = selected.size === 0;
});
$('#zipsel').addEventListener('click', () => { location.href = '/api/zip?ids=' + [...selected].join(','); });
$('#zipall').addEventListener('click', () => { location.href = '/api/zip?ids=' + docs.map((d) => d.id).join(','); });

const dialog = $('#edit');
let editing = null;
function openEdit(doc) {
  editing = doc;
  const f = $('#editform');
  f.title.value = doc.title; f.tags.value = doc.tags.join(', '); f.notes.value = doc.notes;
  f.place.value = doc.place; f.lat.value = doc.lat ?? ''; f.lon.value = doc.lon ?? '';
  dialog.showModal();
}
dialog.addEventListener('close', async () => {
  if (dialog.returnValue !== 'save' || !editing) return;
  const f = $('#editform');
  const body = { title: f.title.value, tags: f.tags.value, notes: f.notes.value, place: f.place.value,
    lat: f.lat.value || null, lon: f.lon.value || null };
  const r = await fetch(`/api/documents/${editing.id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!r.ok) alert(t('error'));
  loadLibrary();
});

// ------------------------------------------------------------------ start
translatePage();
fetch('/api/info').then((r) => r.json()).then((info) => {
  if (!info.opencv) { $('#crop').checked = false; $('#crop').disabled = true; $('#nocv').hidden = false; }
}).catch(() => {});
loadTags();
renderPages();
if (location.hash === '#library') showTab('library');
