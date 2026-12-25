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
  crop_btn: 'Crop by hand', crop_title: 'Crop the page', crop_hint: 'Drag the four dots onto the corners of the sheet.',
  crop_detect: '🔍 Find the sheet', crop_full: '⬜ Whole photo', crop_auto: '↺ Automatic', apply: 'Apply',
  detecting: 'Looking for the sheet…', not_found: 'Sheet not found: place the dots by hand.',
  share: 'Share', share_title: 'Share the PDF', share_ready: 'The PDF is ready to send.', share_now: '📤 Share now',
  share_desktop: 'This browser cannot pass files to other apps: download the PDF and attach it in WhatsApp (or any other app).',
  open_whatsapp: 'Open WhatsApp Web', preparing: 'Preparing…', pages_btn: 'Pages', pages_title: 'Edit pages',
  add_pages: '➕ Add pages', save_changes: 'Save changes', saved: 'Saved.', lighter: 'Make it lighter',
  lighter_hint: 'Re-compresses every page: useful before sending it by WhatsApp or e-mail.', keep_look: 'Same look',
  lighter_done: 'From %a to %b.', lighter_same: 'It is already that light: nothing changed.',
  unsaved: 'Your page changes are not saved. Close anyway?', rotate_left: 'Rotate left', rotate_right: 'Rotate right',
  merge: '🔗 Merge into one PDF', merge_prompt: 'Title of the merged PDF (the originals stay):', merged: 'Merged PDF created.',
  err_bad_pages: 'Those pages could not be saved.', err_merge_needs_two: 'Choose at least two documents.', close: 'Close',
  details_btn: 'Details', adding: 'Adding the pages…', busy: 'Working…', err_bad_options: 'Invalid options.',
  need_page: 'A document needs at least one page.',
  err_network: 'The upload did not reach the Pi (connection interrupted). Check the connection and try again.',
  err_session: 'Your hub login has expired: reload the page and log in again.',
  err_server: 'The Pi could not make the PDF. The problem has been noted: try again, or with fewer photos.',
  err_unreadable: 'Photo %n could not be read from the phone: choose it again.',
  err_bad_request: 'The Pi did not understand the request: reload the page and try again.',
  err_pdf_too_large: 'A PDF is too large (max 60 MB).', err_bad_pdf: 'File %n is not a PDF that can be read.',
  err_encrypted: 'PDF %n is locked with a password: open it, save it without a password and try again.',
  import_pdfs: 'Merge PDFs', import_title: '📑 Merge and compress PDFs',
  import_hint: 'The PDFs are joined in the order of this list into one document, kept here in the Library.',
  import_more: '➕ Add PDFs', compression: 'Compression', c_keep: 'None', keep_colors: 'Original colours',
  import_go: 'Merge and compress', import_one: 'Compress', importing: 'Sending the PDFs…', import_working: 'Merging and compressing…',
  import_done: 'Saved: %f (%a → %b).', import_empty: 'Choose at least one PDF.',
  err_no_files_received: 'The photos did not arrive with the request (the phone left them out). Choose them again and retry.',
  err_file_empty: 'File %n arrived empty: choose it again.', details_label: 'Details', no_answer: 'no answer',
  updating: 'A newer version of DocScan is available: reloading…',
};
const IT = {
  locating: 'Cerco la posizione…', no_position: 'Posizione non disponibile', map: 'mappa', open: 'Apri',
  download: 'Scarica', delete: 'Elimina', all: 'Tutti', confirm_delete: 'Eliminare questo documento? Non si può annullare.',
  uploading: 'Invio le foto…', working: 'Creo il PDF…', done: 'PDF salvato: ', cropped: 'foglio trovato in %n pagine su %t',
  pages: 'pagine', page: 'pagina', empty: 'Ancora nessun documento.', none_found: 'Nessun risultato.', docs: 'documenti',
  error: 'Qualcosa è andato storto', err_bad_image: 'La foto %n non è un\'immagine leggibile.',
  err_file_too_large: 'Una foto è troppo grande (max 30 MB).', err_too_many_files: 'Troppe foto (max 30).',
  edit: 'Modifica', rotate: 'Ruota', left: 'Sposta a sinistra', right: 'Sposta a destra', remove: 'Rimuovi', scanned: 'Creato', photo: 'foto',
  crop_btn: 'Ritaglia a mano', crop_title: 'Ritaglia la pagina', crop_hint: 'Trascina i quattro punti sugli angoli del foglio.',
  crop_detect: '🔍 Trova il foglio', crop_full: '⬜ Tutta la foto', crop_auto: '↺ Automatico', apply: 'Applica',
  detecting: 'Cerco il foglio…', not_found: 'Foglio non trovato: sposta i punti a mano.',
  share: 'Condividi', share_title: 'Condividi il PDF', share_ready: 'Il PDF è pronto da inviare.', share_now: '📤 Condividi ora',
  share_desktop: 'Questo browser non può passare file ad altre app: scarica il PDF e allegalo in WhatsApp (o in un\'altra app).',
  open_whatsapp: 'Apri WhatsApp Web', preparing: 'Preparo…', pages_btn: 'Pagine', pages_title: 'Modifica le pagine',
  add_pages: '➕ Aggiungi pagine', save_changes: 'Salva le modifiche', saved: 'Salvato.', lighter: 'Rendi più leggero',
  lighter_hint: 'Ricomprime tutte le pagine: utile prima di inviarlo su WhatsApp o per e-mail.', keep_look: 'Aspetto uguale',
  lighter_done: 'Da %a a %b.', lighter_same: 'È già così leggero: nessuna modifica.',
  unsaved: 'Le modifiche alle pagine non sono salvate. Chiudere lo stesso?', rotate_left: 'Ruota a sinistra', rotate_right: 'Ruota a destra',
  merge: '🔗 Unisci in un PDF', merge_prompt: 'Titolo del PDF unito (gli originali restano):', merged: 'PDF unito creato.',
  err_bad_pages: 'Non è stato possibile salvare le pagine.', err_merge_needs_two: 'Scegli almeno due documenti.', close: 'Chiudi',
  err_network: 'L\'invio non è arrivato al Pi (connessione interrotta). Controlla la connessione e riprova.',
  err_session: 'L\'accesso all\'hub è scaduto: ricarica la pagina ed entra di nuovo.',
  err_server: 'Il Pi non è riuscito a creare il PDF. Il problema è stato registrato: riprova, o con meno foto.',
  err_unreadable: 'Non riesco a leggere la foto %n dal telefono: sceglila di nuovo.',
  err_bad_request: 'Il Pi non ha capito la richiesta: ricarica la pagina e riprova.',
  err_pdf_too_large: 'Un PDF è troppo grande (max 60 MB).', err_bad_pdf: 'Il file %n non è un PDF leggibile.',
  err_encrypted: 'Il PDF %n è protetto da password: aprilo, salvalo senza password e riprova.',
  import_pdfs: 'Unisci PDF', import_title: '📑 Unisci e comprimi PDF',
  import_hint: 'I PDF vengono uniti nell\'ordine di questa lista in un solo documento, salvato qui nell\'Archivio.',
  import_more: '➕ Aggiungi PDF', compression: 'Compressione', c_keep: 'Nessuna', keep_colors: 'Colori originali',
  import_go: 'Unisci e comprimi', import_one: 'Comprimi', importing: 'Invio i PDF…', import_working: 'Unisco e comprimo…',
  import_done: 'Salvato: %f (%a → %b).', import_empty: 'Scegli almeno un PDF.',
  err_no_files_received: 'Le foto non sono arrivate con la richiesta (il telefono le ha omesse). Sceglile di nuovo e riprova.',
  err_file_empty: 'Il file %n è arrivato vuoto: sceglilo di nuovo.', details_label: 'Dettagli', no_answer: 'nessuna risposta',
  updating: 'È disponibile una versione più recente di DocScan: ricarico…',
  details_btn: 'Dettagli', adding: 'Aggiungo le pagine…', busy: 'Un momento…', err_bad_options: 'Opzioni non valide.',
  need_page: 'Un documento deve avere almeno una pagina.',
};
const ES = {
  tab_scan: 'Escanear', tab_library: 'Archivo', take_photo: 'Hacer una foto', choose_images: 'Elegir imágenes',
  pages_hint: 'Cada foto es una página. Añade más fotos para un documento de varias páginas.',
  look: 'Aspecto', mode_color: 'Color', mode_gray: 'Grises', mode_bw: 'Blanco y negro',
  quality: 'Calidad y tamaño', q_small: 'Pequeña', q_medium: 'Media', q_high: 'Alta',
  crop: 'Recortar y enderezar la hoja automáticamente', no_opencv: 'El recorte automático no está disponible en este servidor.',
  details: 'Detalles (opcionales)', title: 'Título', title_ph: 'p. ej. Factura de la luz de diciembre', tags: 'Etiquetas',
  tags_ph: 'p. ej. casa, facturas', notes: 'Notas', position: 'Ubicación', use_position: '📍 Usar mi ubicación',
  place_ph: 'Lugar (p. ej. Oficina, Milán)', place: 'Lugar',
  exif_hint: 'Si lo dejas vacío, se usa la ubicación guardada en la foto (si la hay).', file_name: 'Nombre del archivo',
  make_pdf: 'Crear el PDF', search_ph: 'Buscar por título, etiqueta, notas, lugar…',
  zip_selected: '⬇ Descargar los seleccionados (ZIP)', zip_all: '⬇ Descargar todos (ZIP)', edit: 'Editar', cancel: 'Cancelar',
  save: 'Guardar', open: 'Abrir', download: 'Descargar', delete: 'Eliminar', all: 'Todos',
  confirm_delete: '¿Eliminar este documento? No se puede deshacer.', uploading: 'Enviando las fotos…',
  working: 'Creando el PDF…', done: 'PDF guardado: ', cropped: 'hoja encontrada en %n de %t páginas',
  pages: 'páginas', page: 'página', empty: 'Todavía no hay documentos.', none_found: 'Sin resultados.', docs: 'documentos',
  locating: 'Buscando tu ubicación…', no_position: 'Ubicación no disponible', map: 'mapa',
  error: 'Algo ha salido mal', err_bad_image: 'La foto %n no es una imagen legible.',
  err_file_too_large: 'Una foto es demasiado grande (máx. 30 MB).', err_too_many_files: 'Demasiadas fotos (máx. 30).',
  rotate: 'Girar', left: 'Mover a la izquierda', right: 'Mover a la derecha', remove: 'Quitar', scanned: 'Creado', photo: 'foto',
  crop_btn: 'Recortar a mano', crop_title: 'Recortar la página', crop_hint: 'Arrastra los cuatro puntos a las esquinas de la hoja.',
  crop_detect: '🔍 Encontrar la hoja', crop_full: '⬜ Toda la foto', crop_auto: '↺ Automático', apply: 'Aplicar',
  detecting: 'Buscando la hoja…', not_found: 'Hoja no encontrada: coloca los puntos a mano.',
  share: 'Compartir', share_title: 'Compartir el PDF', share_ready: 'El PDF está listo para enviar.', share_now: '📤 Compartir ahora',
  share_desktop: 'Este navegador no puede pasar archivos a otras aplicaciones: descarga el PDF y adjúntalo en WhatsApp (o en otra aplicación).',
  open_whatsapp: 'Abrir WhatsApp Web', preparing: 'Preparando…', pages_btn: 'Páginas', pages_title: 'Editar las páginas',
  add_pages: '➕ Añadir páginas', save_changes: 'Guardar los cambios', saved: 'Guardado.', lighter: 'Hacerlo más ligero',
  lighter_hint: 'Vuelve a comprimir todas las páginas: útil antes de enviarlo por WhatsApp o correo.', keep_look: 'Mismo aspecto',
  lighter_done: 'De %a a %b.', lighter_same: 'Ya es así de ligero: nada ha cambiado.',
  unsaved: 'Los cambios en las páginas no están guardados. ¿Cerrar de todos modos?', rotate_left: 'Girar a la izquierda', rotate_right: 'Girar a la derecha',
  merge: '🔗 Unir en un PDF', merge_prompt: 'Título del PDF unido (los originales se quedan):', merged: 'PDF unido creado.',
  err_bad_pages: 'No se pudieron guardar las páginas.', err_merge_needs_two: 'Elige al menos dos documentos.', close: 'Cerrar',
  details_btn: 'Detalles', adding: 'Añadiendo las páginas…', busy: 'Un momento…', err_bad_options: 'Opciones no válidas.',
  need_page: 'Un documento debe tener al menos una página.',
  err_network: 'El envío no llegó al Pi (conexión interrumpida). Comprueba la conexión e inténtalo de nuevo.',
  err_session: 'Tu acceso al hub ha caducado: recarga la página y entra de nuevo.',
  err_server: 'El Pi no pudo crear el PDF. El problema ha quedado registrado: inténtalo de nuevo, o con menos fotos.',
  err_unreadable: 'No se pudo leer la foto %n del teléfono: elígela de nuevo.',
  err_bad_request: 'El Pi no entendió la solicitud: recarga la página e inténtalo de nuevo.',
  err_pdf_too_large: 'Un PDF es demasiado grande (máx. 60 MB).', err_bad_pdf: 'El archivo %n no es un PDF legible.',
  err_encrypted: 'El PDF %n está protegido con contraseña: ábrelo, guárdalo sin contraseña e inténtalo de nuevo.',
  import_pdfs: 'Unir PDF', import_title: '📑 Unir y comprimir PDF',
  import_hint: 'Los PDF se unen en el orden de esta lista en un solo documento, guardado aquí en el Archivo.',
  import_more: '➕ Añadir PDF', compression: 'Compresión', c_keep: 'Ninguna', keep_colors: 'Colores originales',
  import_go: 'Unir y comprimir', import_one: 'Comprimir', importing: 'Enviando los PDF…', import_working: 'Uniendo y comprimiendo…',
  import_done: 'Guardado: %f (%a → %b).', import_empty: 'Elige al menos un PDF.',
  err_no_files_received: 'Las fotos no llegaron con la solicitud (el teléfono las omitió). Elígelas de nuevo y reinténtalo.',
  err_file_empty: 'El archivo %n llegó vacío: elígelo de nuevo.', details_label: 'Detalles', no_answer: 'sin respuesta',
  updating: 'Hay una versión más reciente de DocScan: recargando…',
};
// the person's language chosen in the hub (it writes data-hub-lang), else the browser's
const LANG = ((l) => (l.startsWith('it') ? 'it' : l.startsWith('es') ? 'es' : 'en'))((document.documentElement.dataset.hubLang || navigator.language || 'it').toLowerCase());
const TEXTS = { it: IT, en: EN, es: ES }[LANG];
const t = (key) => TEXTS[key] || EN[key] || key;
const $ = (sel, root = document) => root.querySelector(sel);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function translatePage() {
  document.documentElement.lang = LANG;
  if (LANG === 'it') return; // the HTML is written in Italian
  document.querySelectorAll('[data-t]').forEach((el) => { if (TEXTS[el.dataset.t]) el.textContent = TEXTS[el.dataset.t]; });
  document.querySelectorAll('[data-tp]').forEach((el) => { if (TEXTS[el.dataset.tp]) el.placeholder = TEXTS[el.dataset.tp]; });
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
// Phones may hand over a photo that is only read later from the gallery or the cloud, and that can no longer be
// read when it is sent (the upload then fails without reaching the Pi). So each photo is copied into memory now.
async function memoryCopy(file, fallbackName) {
  const data = await file.arrayBuffer();
  if (!data.byteLength) throw new Error(`empty file (the phone gave 0 of ${file.size} bytes)`);
  return new File([data], file.name || fallbackName, { type: file.type || 'application/octet-stream', lastModified: file.lastModified });
}
async function addFiles(list) {
  const chosen = Array.from(list || []);
  const status = $('#status');
  for (const [i, original] of chosen.entries()) {
    if (pages.length >= 30) break;
    try {
      const file = await memoryCopy(original, 'photo.jpg');
      pages.push({ file, url: URL.createObjectURL(file), rotate: 0, corners: null }); // corners: null = automatic
    } catch (err) {
      status.className = 'status err';
      status.textContent = t('err_unreadable').replace('%n', pages.length + 1);
      report('read photo', { n: i + 1, name: original.name, size: original.size, type: original.type, err: String(err) });
    }
    renderPages();
  }
}
// The picker is cleared only once the files are copied: on iPhones, clearing it first can throw the photos away
// (the upload then arrives without them).
for (const id of ['#camera', '#gallery']) {
  $(id).addEventListener('change', async (e) => { const input = e.target; await addFiles(input.files); input.value = ''; });
}

// What went wrong on the phone is written into the Pi's error log, so it can be looked at later
function report(where, info) {
  try {
    fetch('/api/log', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ where, ...info, ua: navigator.userAgent }) }).catch(() => {});
  } catch { /* never mind */ }
}

function renderPages() {
  const box = $('#pages');
  box.innerHTML = pages.map((p, i) => `
    <div class="page">
      <span class="n">${i + 1}</span>
      <div class="img"><div class="pic" style="transform:rotate(${p.rotate}deg)"><img src="${p.url}" alt="">${p.corners ? outline(p.corners) : ''}</div></div>
      <div class="tools">
        <button type="button" data-act="left" data-i="${i}" title="${esc(t('left'))}" ${i === 0 ? 'disabled' : ''}>◀</button>
        <button type="button" data-act="crop" data-i="${i}" title="${esc(t('crop_btn'))}" class="${p.corners ? 'on' : ''}" ${hasCv ? '' : 'hidden'}>✂️</button>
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
  if (b.dataset.act === 'crop') { openCropper(i); return; }
  if (b.dataset.act === 'rotate') pages[i].rotate = (pages[i].rotate + 90) % 360;
  if (b.dataset.act === 'remove') { URL.revokeObjectURL(pages[i].url); pages.splice(i, 1); }
  if (b.dataset.act === 'left' && i > 0) [pages[i - 1], pages[i]] = [pages[i], pages[i - 1]];
  if (b.dataset.act === 'right' && i < pages.length - 1) [pages[i + 1], pages[i]] = [pages[i], pages[i + 1]];
  renderPages();
});

let hasCv = true;
function outline(c) {
  const pts = c.map(([x, y]) => `${x * 100},${y * 100}`).join(' ');
  return `<svg class="quad" viewBox="0 0 100 100" preserveAspectRatio="none"><polygon points="${pts}"/></svg>`;
}

// ------------------------------------------------------------------ cropping by hand
const cropper = $('#cropper');
let cropIndex = -1;
let cropCorners = null;
async function detectCorners(file) {
  const data = new FormData();
  data.append('file', file, file.name || 'photo.jpg');
  const r = await fetch('/api/detect', { method: 'POST', body: data });
  if (!r.ok) return null;
  return (await r.json()).corners;
}
const FULL = [[0.02, 0.02], [0.98, 0.02], [0.98, 0.98], [0.02, 0.98]];
function drawCrop() {
  const box = $('#cropbox');
  box.querySelector('.quad')?.remove();
  box.insertAdjacentHTML('beforeend', outline(cropCorners));
  box.querySelectorAll('.handle').forEach((h, k) => {
    h.style.left = `${cropCorners[k][0] * 100}%`;
    h.style.top = `${cropCorners[k][1] * 100}%`;
  });
}
async function findSheet() {
  $('#cropmsg').textContent = t('detecting');
  const found = await detectCorners(pages[cropIndex].file).catch(() => null);
  cropCorners = found || cropCorners || FULL.map((p) => [...p]);
  $('#cropmsg').textContent = found ? t('crop_hint') : t('not_found');
  drawCrop();
}
function openCropper(i) {
  cropIndex = i;
  const img = $('#cropimg');
  img.src = pages[i].url;
  cropCorners = pages[i].corners ? pages[i].corners.map((p) => [...p]) : null;
  cropper.showModal();
  if (cropCorners) { $('#cropmsg').textContent = t('crop_hint'); drawCrop(); } else findSheet();
}
(function setUpHandles() {
  const box = $('#cropbox');
  box.querySelectorAll('.handle').forEach((h, k) => {
    h.addEventListener('pointerdown', (e) => {
      e.preventDefault();
      h.setPointerCapture(e.pointerId);
      const move = (ev) => {
        const r = box.getBoundingClientRect();
        cropCorners[k] = [Math.min(1, Math.max(0, (ev.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (ev.clientY - r.top) / r.height))]
          .map((v) => Math.round(v * 10000) / 10000);
        drawCrop();
      };
      const up = () => { h.removeEventListener('pointermove', move); h.removeEventListener('pointerup', up); h.removeEventListener('pointercancel', up); };
      h.addEventListener('pointermove', move);
      h.addEventListener('pointerup', up);
      h.addEventListener('pointercancel', up);
    });
  });
})();
$('#cropdetect').addEventListener('click', findSheet);
$('#cropfull').addEventListener('click', () => { cropCorners = FULL.map((p) => [...p]); drawCrop(); });
$('#cropauto').addEventListener('click', () => { pages[cropIndex].corners = null; cropper.close(); renderPages(); });
$('#cropcancel').addEventListener('click', () => cropper.close());
$('#cropapply').addEventListener('click', () => {
  if (cropCorners) pages[cropIndex].corners = cropCorners;
  cropper.close();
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

function errorText(code, status) {
  if (!code) {
    if (status === 0) return t('err_network');
    if (status === 401) return t('err_session');
    return status ? `${t('error')} (HTTP ${status})` : t('error');
  }
  const [key, n] = String(code).split(':');
  const msg = EN['err_' + key] ? t('err_' + key) : '';
  return msg ? msg.replace('%n', n || '') : `${t('error')} (${code})`;
}
// The message, then what exactly happened (HTTP status and the Pi's explanation), for when it has to be reported
function showError(el, body, code) {
  el.className = 'status err';
  el.textContent = errorText(body.error, code);
  const extra = [code ? `HTTP ${code}` : t('no_answer'), body.error, body.detail].filter(Boolean).join(' · ');
  const small = document.createElement('small');
  small.className = 'errdetail';
  small.textContent = `${t('details_label')}: ${extra}`;
  el.append(document.createElement('br'), small);
}
// Sends a form with a progress bar; resolves to {status, body} (status 0 = it never reached the Pi)
function sendForm(url, data, bar, onSent) {
  return new Promise((resolve) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', url);
    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable && bar) bar.firstElementChild.style.width = `${Math.round((ev.loaded / ev.total) * 90)}%`;
      if (ev.loaded === ev.total && onSent) onSent();
    };
    xhr.onload = () => {
      let body = {};
      try { body = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
      resolve({ status: xhr.status, body, text: xhr.responseText });
    };
    xhr.onerror = () => resolve({ status: 0, body: {}, text: '' });
    xhr.send(data);
  });
}

form.addEventListener('submit', (e) => {
  e.preventDefault();
  if (!pages.length) return;
  const data = new FormData();
  pages.forEach((p) => data.append('files', p.file, p.file.name || 'photo.jpg'));
  data.append('rotations', JSON.stringify(pages.map((p) => p.rotate)));
  data.append('corners', JSON.stringify(pages.map((p) => p.corners)));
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
  const sizes = pages.map((p) => p.file.size);
  data.append('expected', JSON.stringify(sizes));
  const empty = sizes.findIndex((n) => !n);
  if (empty >= 0) {
    bar.hidden = true;
    status.className = 'status err';
    status.textContent = t('err_unreadable').replace('%n', empty + 1);
    $('#make').disabled = false;
    return;
  }
  sendForm('/api/documents', data, bar, () => { status.textContent = t('working'); }).then(({ status: code, body, text }) => {
    bar.hidden = true;
    bar.firstElementChild.style.width = '0';
    if (code !== 200 || !body.id) {
      status.className = 'status err';
      showError(status, body, code);
      $('#make').disabled = false;
      if (!body.error || code === 0) report('create pdf', { status: code, answer: text.slice(0, 300), sizes });
      return;
    }
    status.className = 'status ok';
    const crop = $('#crop').checked && !$('#crop').disabled ? ` · ${t('cropped').replace('%n', body.cropped).replace('%t', body.pages)}` : '';
    status.innerHTML = `${esc(t('done'))}<a href="/api/documents/${body.id}/pdf" target="_blank" rel="noopener"><code>${esc(body.filename)}</code></a> (${size(body.size)})${esc(crop)}
      · <a href="/api/documents/${body.id}/pdf?download=1">${esc(t('download'))}</a>
      · <button type="button" class="link share" id="sharenew">📤 ${esc(t('share'))}</button>`;
    $('#sharenew').addEventListener('click', (ev) => sharePdf(body, ev.currentTarget));
    pages.splice(0).forEach((p) => URL.revokeObjectURL(p.url));
    form.title.value = ''; form.notes.value = ''; form.tags.value = ''; form.place.value = '';
    position = null; showPosition();
    renderPages();
    loadTags();
  });
});

// ------------------------------------------------------------------ library
let docs = [];
let filterTag = '';
const selected = new Set();
function size(bytes) {
  return bytes > 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}
function when(iso) {
  return new Date(iso).toLocaleString({ it: 'it-IT', es: 'es-ES' }[LANG], { dateStyle: 'medium', timeStyle: 'short' });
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
  $('#merge').hidden = selected.size < 2;
  if (!docs.length) {
    box.innerHTML = `<p class="empty">${esc($('#q').value || filterTag ? t('none_found') : t('empty'))}</p>`;
    return;
  }
  box.innerHTML = docs.map((d) => {
    const pos = d.lat != null ? `📍 ${esc(d.place || `${d.lat}, ${d.lon}`)} (${mapLink(d.lat, d.lon)})` : (d.place ? `📍 ${esc(d.place)}` : '');
    return `<div class="doc">
      <input type="checkbox" class="sel" data-id="${d.id}" ${selected.has(d.id) ? 'checked' : ''}>
      <a href="/api/documents/${d.id}/pdf" target="_blank" rel="noopener"><img src="/api/documents/${d.id}/thumb?v=${d.size}" alt="" loading="lazy"></a>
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
          <button type="button" data-share="${d.id}" class="share">📤 ${esc(t('share'))}</button>
          <button type="button" data-pages="${d.id}">📄 ${esc(t('pages_btn'))}</button>
          <button type="button" data-edit="${d.id}">✎ ${esc(t('details_btn'))}</button>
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
  const share = e.target.closest('[data-share]');
  if (share) sharePdf(docs.find((d) => d.id === Number(share.dataset.share)), share);
  const pg = e.target.closest('[data-pages]');
  if (pg) openPages(docs.find((d) => d.id === Number(pg.dataset.pages)));
});
$('#docs').addEventListener('change', (e) => {
  if (!e.target.classList.contains('sel')) return;
  const id = Number(e.target.dataset.id);
  if (e.target.checked) selected.add(id); else selected.delete(id);
  $('#zipsel').hidden = selected.size === 0;
  $('#merge').hidden = selected.size < 2;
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

// ------------------------------------------------------------------ merge
$('#merge').addEventListener('click', async () => {
  // in the order shown in the list (newest first) reversed: oldest first reads naturally
  const ids = docs.filter((d) => selected.has(d.id)).map((d) => d.id).reverse();
  const first = docs.find((d) => d.id === ids[0]);
  const title = prompt(t('merge_prompt'), first?.title || '');
  if (title === null) return;
  const r = await fetch('/api/merge', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ids, title }) });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) { alert(errorText(body.error)); return; }
  selected.clear();
  loadLibrary();
});

// ------------------------------------------------------------------ share (WhatsApp and the other apps of the phone)
const shareBox = $('#sharebox');
let shareFile = null;
let shareDoc = null;
async function pdfFile(doc) {
  const blob = await (await fetch(`/api/documents/${doc.id}/pdf`)).blob();
  return new File([blob], doc.filename, { type: 'application/pdf' });
}
function canShareFiles() {
  try {
    return !!(navigator.canShare && navigator.canShare({ files: [new File([''], 'x.pdf', { type: 'application/pdf' })] }));
  } catch { return false; }
}
async function shareNow() {
  try {
    await navigator.share({ files: [shareFile], title: shareDoc.title || shareDoc.filename });
    shareBox.close();
    return true;
  } catch (err) {
    if (err.name === 'AbortError') { shareBox.close(); return true; } // the person closed the share menu
    return false;
  }
}
async function sharePdf(doc, button) {
  shareDoc = doc;
  $('#sharename').textContent = doc.filename;
  $('#sharedl').href = `/api/documents/${doc.id}/pdf?download=1`;
  if (!canShareFiles()) { // computers: download it, then attach it in WhatsApp
    $('#sharemsg').textContent = t('share_desktop');
    $('#sharenow').hidden = true;
    $('#sharewa').hidden = false;
    shareBox.showModal();
    return;
  }
  const label = button?.innerHTML;
  if (button) { button.disabled = true; button.textContent = t('preparing'); }
  try {
    shareFile = await pdfFile(doc);
  } catch {
    alert(t('error'));
    return;
  } finally {
    if (button) { button.disabled = false; button.innerHTML = label; }
  }
  // Some phones only open the share menu straight after a tap: if this one was too long ago, ask for one more tap
  if (await shareNow()) return;
  $('#sharemsg').textContent = t('share_ready');
  $('#sharenow').hidden = false;
  $('#sharewa').hidden = true;
  shareBox.showModal();
}
$('#sharenow').addEventListener('click', shareNow);
$('#shareclose').addEventListener('click', () => shareBox.close());

// ------------------------------------------------------------------ page editor (saved documents)
const pagesBox = $('#pageeditor');
let pdoc = null;
let porder = []; // [{n, rotate}]
let pdirty = false;
let pversion = 0;
function setPStatus(text, cls = '') { const el = $('#pstatus'); el.className = `status ${cls}`; el.textContent = text; }
async function openPages(doc) {
  pdoc = doc;
  porder = Array.from({ length: doc.pages }, (_, n) => ({ n, rotate: 0 }));
  pdirty = false;
  pversion = Date.now();
  $('#ptitle').textContent = doc.title || doc.filename;
  $('#pquality').value = doc.quality === 'high' ? 'medium' : 'small';
  $('#pmode').value = 'keep';
  setPStatus('');
  renderPEditor();
  pagesBox.showModal();
}
function renderPEditor() {
  $('#pgrid').innerHTML = porder.map((p, i) => `
    <div class="page">
      <span class="n">${i + 1}</span>
      <div class="img"><img src="/api/documents/${pdoc.id}/pages/${p.n}/thumb?v=${pversion}" alt="" style="transform:rotate(${p.rotate}deg)"></div>
      <div class="tools">
        <button type="button" data-pa="left" data-i="${i}" title="${esc(t('left'))}" ${i === 0 ? 'disabled' : ''}>◀</button>
        <button type="button" data-pa="ccw" data-i="${i}" title="${esc(t('rotate_left'))}">↺</button>
        <button type="button" data-pa="cw" data-i="${i}" title="${esc(t('rotate_right'))}">↻</button>
        <button type="button" data-pa="remove" data-i="${i}" title="${esc(t('remove'))}">✕</button>
        <button type="button" data-pa="right" data-i="${i}" title="${esc(t('right'))}" ${i === porder.length - 1 ? 'disabled' : ''}>▶</button>
      </div>
    </div>`).join('');
  $('#psave').disabled = !pdirty;
}
$('#pgrid').addEventListener('click', (e) => {
  const b = e.target.closest('button[data-pa]');
  if (!b) return;
  const i = Number(b.dataset.i);
  const a = b.dataset.pa;
  if (a === 'cw') porder[i].rotate = (porder[i].rotate + 90) % 360;
  if (a === 'ccw') porder[i].rotate = (porder[i].rotate + 270) % 360;
  if (a === 'remove') {
    if (porder.length === 1) { alert(t('need_page')); return; }
    porder.splice(i, 1);
  }
  if (a === 'left' && i > 0) [porder[i - 1], porder[i]] = [porder[i], porder[i - 1]];
  if (a === 'right' && i < porder.length - 1) [porder[i + 1], porder[i]] = [porder[i], porder[i + 1]];
  pdirty = true;
  renderPEditor();
});
async function afterChange(r) {
  const body = await r.json().catch(() => ({}));
  if (!r.ok) { setPStatus(errorText(body.error), 'err'); return null; }
  pdoc = { ...pdoc, ...body };
  porder = Array.from({ length: body.pages }, (_, n) => ({ n, rotate: 0 }));
  pdirty = false;
  pversion = Date.now();
  renderPEditor();
  loadLibrary();
  return body;
}
async function savePages() {
  if (!pdirty) return true;
  setPStatus(t('busy'));
  const r = await fetch(`/api/documents/${pdoc.id}/pages`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ pages: porder }) });
  if (!(await afterChange(r))) return false;
  setPStatus(t('saved'), 'ok');
  return true;
}
$('#psave').addEventListener('click', savePages);
$('#padd').addEventListener('change', async (e) => {
  const input = e.target;
  const files = [];
  for (const [i, f] of Array.from(input.files).entries()) {
    try { files.push(await memoryCopy(f, 'photo.jpg')); } catch (err) {
      setPStatus(t('err_unreadable').replace('%n', i + 1), 'err');
      report('read photo (add pages)', { n: i + 1, name: f.name, size: f.size, type: f.type, err: String(err) });
      input.value = '';
      return;
    }
  }
  input.value = '';
  if (!files.length || !(await savePages())) return;
  setPStatus(t('adding'));
  const data = new FormData();
  files.forEach((f) => data.append('files', f, f.name || 'photo.jpg'));
  data.append('crop', hasCv ? 'true' : 'false');
  const r = await fetch(`/api/documents/${pdoc.id}/append`, { method: 'POST', body: data });
  if (await afterChange(r)) setPStatus(t('saved'), 'ok');
});
$('#plighter').addEventListener('click', async () => {
  if (!(await savePages())) return;
  setPStatus(t('busy'));
  const before = pdoc.size;
  const r = await fetch(`/api/documents/${pdoc.id}/compress`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ quality: $('#pquality').value, mode: $('#pmode').value }) });
  const body = await afterChange(r);
  if (body) setPStatus(body.unchanged ? t('lighter_same') : t('lighter_done').replace('%a', size(before)).replace('%b', size(body.size)), 'ok');
});
$('#pclose').addEventListener('click', () => {
  if (pdirty && !confirm(t('unsaved'))) return;
  pagesBox.close();
});
pagesBox.addEventListener('cancel', (e) => { if (pdirty && !confirm(t('unsaved'))) e.preventDefault(); });

// ------------------------------------------------------------------ existing PDFs: merge and compress
const importer = $('#importer');
const imports = []; // File copies, in order
function renderImports() {
  $('#ilist').innerHTML = imports.map((f, i) => `
    <li><span class="iname">📄 ${esc(f.name)} <span class="hint">${size(f.size)}</span></span>
      <span class="tools">
        <button type="button" data-act="up" data-i="${i}" title="${esc(t('left'))}" ${i === 0 ? 'disabled' : ''}>▲</button>
        <button type="button" data-act="down" data-i="${i}" title="${esc(t('right'))}" ${i === imports.length - 1 ? 'disabled' : ''}>▼</button>
        <button type="button" data-act="remove" data-i="${i}" title="${esc(t('remove'))}">✕</button>
      </span></li>`).join('');
  $('#igo').disabled = imports.length === 0;
  $('#igo').textContent = imports.length === 1 ? t('import_one') : t('import_go');
}
async function addPdfs(list) {
  for (const [i, original] of Array.from(list).entries()) {
    if (imports.length >= 30) break;
    try {
      imports.push(await memoryCopy(original, `document-${i + 1}.pdf`));
    } catch (err) {
      setIStatus(t('err_unreadable').replace('%n', imports.length + 1), 'err');
      report('read pdf', { n: i + 1, name: original.name, size: original.size, err: String(err) });
    }
  }
  renderImports();
}
function setIStatus(text, kind = '') { const el = $('#istatus'); el.className = `status ${kind}`; el.textContent = text; }
for (const id of ['#pdfs', '#pdfs2', '#imore']) {
  $(id).addEventListener('change', async (e) => {
    const input = e.target;
    if (!importer.open) { setIStatus(''); importer.showModal(); }
    await addPdfs(input.files);
    input.value = '';
  });
}
$('#ilist').addEventListener('click', (e) => {
  const b = e.target.closest('button[data-act]');
  if (!b) return;
  const i = Number(b.dataset.i);
  if (b.dataset.act === 'remove') imports.splice(i, 1);
  if (b.dataset.act === 'up' && i > 0) [imports[i - 1], imports[i]] = [imports[i], imports[i - 1]];
  if (b.dataset.act === 'down' && i < imports.length - 1) [imports[i + 1], imports[i]] = [imports[i], imports[i + 1]];
  renderImports();
});
$('#iclose').addEventListener('click', () => importer.close());
importer.addEventListener('close', () => { imports.splice(0); renderImports(); });
$('#igo').addEventListener('click', async () => {
  if (!imports.length) { setIStatus(t('import_empty'), 'err'); return; }
  const data = new FormData();
  imports.forEach((f) => data.append('files', f, f.name));
  data.append('expected', JSON.stringify(imports.map((f) => f.size)));
  const iform = $('#iform');
  for (const k of ['quality', 'mode', 'title', 'tags']) data.append(k, iform[k].value);
  const bar = $('#iprogress');
  bar.hidden = false;
  $('#igo').disabled = true;
  setIStatus(t('importing'));
  const { status: code, body, text } = await sendForm('/api/import', data, bar, () => setIStatus(t('import_working')));
  bar.hidden = true;
  bar.firstElementChild.style.width = '0';
  $('#igo').disabled = false;
  if (code !== 200 || !body.id) {
    showError($('#istatus'), body, code);
    if (!body.error || code === 0) report('import pdf', { status: code, answer: text.slice(0, 300), sizes: imports.map((f) => f.size) });
    return;
  }
  imports.splice(0);
  renderImports();
  iform.title.value = ''; iform.tags.value = '';
  const el = $('#istatus');
  el.className = 'status ok';
  el.innerHTML = `${esc(t('import_done').replace('%f', body.filename).replace('%a', size(body.before)).replace('%b', size(body.size)))}
    · <a href="/api/documents/${body.id}/pdf" target="_blank" rel="noopener">${esc(t('open'))}</a>
    · <button type="button" class="link share" id="ishare">📤 ${esc(t('share'))}</button>`;
  $('#ishare').addEventListener('click', (ev) => sharePdf(body, ev.currentTarget));
  loadTags();
  if (!$('#library').hidden) loadLibrary();
});

// ------------------------------------------------------------------ start
translatePage();
const BUILD = new URL(document.currentScript?.src || location.href).searchParams.get('v') || '';
fetch('/api/info').then((r) => r.json()).then((info) => {
  // A page left open on the phone keeps the old script: load the new one (once per version, never in a loop)
  if (info.version && BUILD !== info.version && sessionStorage.getItem('docscan-reloaded') !== info.version) {
    sessionStorage.setItem('docscan-reloaded', info.version);
    $('#status').textContent = t('updating');
    location.reload();
    return;
  }
  if (!info.opencv) { hasCv = false; $('#crop').checked = false; $('#crop').disabled = true; $('#nocv').hidden = false; renderPages(); }
}).catch(() => {});
loadTags();
renderPages();
if (location.hash === '#library') showTab('library');
