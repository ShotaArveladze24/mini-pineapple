// Share this week's photos to WhatsApp (or any app) through the phone's share menu.
// The photos are loaded first, so that the tap on "Share" calls navigator.share() straight away
// (browsers allow the share menu only right after a tap).
(function () {
  const form = document.getElementById('week-share');
  if (!form) return;
  const T = form.dataset;
  const btn = document.getElementById('share-btn');
  const label = btn.querySelector('span');
  const msg = document.getElementById('share-msg');
  const text = document.getElementById('share-text');
  const zip = document.getElementById('zip-btn');
  const count = document.getElementById('pick-count');
  const boxes = Array.from(form.querySelectorAll('input[name=photo]'));
  const files = new Map(); // photo id -> File
  let failed = false;

  const chosen = () => boxes.filter(b => b.checked);
  const canShareFiles = () => {
    if (!navigator.share || !navigator.canShare || typeof File === 'undefined') return false;
    try { return navigator.canShare({ files: [new File(['x'], 'x.jpg', { type: 'image/jpeg' })] }); } catch (e) { return false; }
  };

  function update() {
    const sel = chosen();
    count.textContent = sel.length + ' / ' + boxes.length;
    zip.href = '/photos/week/download?ids=' + sel.map(b => b.value).join(',');
    zip.classList.toggle('disabled', !sel.length);
    const ready = sel.every(b => files.has(b.value));
    btn.disabled = !sel.length || (!ready && canShareFiles() && !failed);
    label.textContent = ready || !canShareFiles() ? T.tReady : T.tPreparing;
  }

  async function load(box) {
    if (files.has(box.value)) return;
    const r = await fetch(box.dataset.src, { credentials: 'same-origin' });
    if (!r.ok) throw new Error(r.status);
    const blob = await r.blob();
    const ext = (blob.type.split('/')[1] || 'jpg').replace('jpeg', 'jpg');
    files.set(box.value, new File([blob], box.dataset.name + '.' + ext, { type: blob.type || 'image/jpeg' }));
  }

  async function prepare() {
    update();
    if (!canShareFiles()) return;
    try {
      for (const b of chosen()) { await load(b); update(); }
    } catch (e) {
      failed = true;
      msg.textContent = T.tFailed;
    }
    update();
  }

  async function copyText(quiet) {
    try {
      await navigator.clipboard.writeText(text.value);
      if (!quiet) msg.textContent = T.tCopied;
      return true;
    } catch (e) {
      text.select();
      try { document.execCommand('copy'); if (!quiet) msg.textContent = T.tCopied; return true; } catch (e2) { return false; }
    }
  }

  btn.addEventListener('click', async () => {
    const sel = chosen();
    if (!sel.length) { msg.textContent = T.tNone; return; }
    if (!canShareFiles()) { msg.textContent = T.tUnsupported; return; }
    const list = sel.map(b => files.get(b.value)).filter(Boolean);
    if (list.length < sel.length) { prepare(); return; }
    try {
      // Android: WhatsApp uses the text as the caption. iPhone: the text may be dropped, so it is also copied.
      await navigator.share({ files: list, text: text.value });
      msg.textContent = '✅';
      copyText(true);
    } catch (e) {
      if (e.name === 'AbortError') return; // closed the share menu
      if (e.name === 'NotAllowedError') { msg.textContent = T.tRetry; return; }
      try { await navigator.share({ files: list }); copyText(false); }
      catch (e2) { if (e2.name !== 'AbortError') msg.textContent = T.tUnsupported; }
    }
  });

  document.getElementById('copy-btn').addEventListener('click', () => copyText(false));
  zip.addEventListener('click', ev => { if (!chosen().length) { ev.preventDefault(); msg.textContent = T.tNone; } });
  boxes.forEach(b => b.addEventListener('change', prepare));
  prepare();
})();
