// Quick-add box of the to-do list: the "+" menu shows extra fields, and shortcuts typed in the task name
// open them: @label  #project  !!1-4 priority  ! reminder  { deadline  ↓ description.
// Without JavaScript the form still works: the server reads @label #project p1 {date} from the name.
(() => {
  const form = document.querySelector('form[data-qa]');
  if (!form) return;
  const title = form.querySelector('.qa-title');
  const menu = form.querySelector('.qa-menu');
  const plus = form.querySelector('.qa-plus');
  const sug = form.querySelector('.qa-suggest');
  const labels = JSON.parse(form.dataset.labels || '[]');
  const projects = JSON.parse(form.dataset.projects || '[]');
  const field = name => form.querySelector(`.qa-field[data-field="${name}"]`);

  function openField(name, focus = true) {
    const f = field(name);
    if (!f) return;
    f.hidden = false;
    if (focus) {
      const input = f.querySelector('textarea, input:not([type=checkbox]), select');
      if (input) input.focus();
    }
  }

  function closeField(f) {
    f.hidden = true;
    f.querySelectorAll('input, select, textarea').forEach(i => {
      if (i.type === 'checkbox') i.checked = false;
      else if (i.tagName === 'SELECT') i.value = i.dataset.default || '';
      else i.value = '';
    });
  }

  // ---- the "+" menu
  const setMenu = on => {
    menu.hidden = !on;
    plus.setAttribute('aria-expanded', String(on));
    if (on) { hideSug(); menu.querySelector('button').focus(); }
  };
  plus.addEventListener('click', () => setMenu(menu.hidden));
  menu.addEventListener('click', e => {
    const b = e.target.closest('[data-open]');
    if (!b) return;
    setMenu(false);
    openField(b.dataset.open);
  });
  menu.addEventListener('keydown', e => {
    const items = [...menu.querySelectorAll('button')];
    const i = items.indexOf(document.activeElement);
    if (e.key === 'ArrowDown') { e.preventDefault(); items[(i + 1) % items.length].focus(); }
    if (e.key === 'ArrowUp') { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
  });
  form.addEventListener('click', e => {
    const x = e.target.closest('.qa-x');
    if (x) { closeField(x.closest('.qa-field')); title.focus(); }
  });
  document.addEventListener('click', e => {
    if (!form.contains(e.target)) { setMenu(false); hideSug(); }
  });
  form.addEventListener('keydown', e => {
    if (e.key === 'Escape' && (!menu.hidden || !sug.hidden)) {
      setMenu(false); hideSug(); title.focus();
    }
  });

  // ---- suggestions while typing
  let opts = [], idx = 0, tokenStart = 0;
  function hideSug() { sug.hidden = true; sug.replaceChildren(); opts = []; }
  function mark() { [...sug.children].forEach((b, i) => b.classList.toggle('on', i === idx)); }
  function showSug(list) {
    opts = list; idx = 0;
    if (!list.length) return hideSug();
    sug.replaceChildren(...list.map((o, i) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.setAttribute('role', 'option');
      b.textContent = o.text;
      b.addEventListener('mousedown', e => e.preventDefault());  // keep the focus in the name field
      b.addEventListener('click', () => pick(i));
      return b;
    }));
    mark();
    sug.hidden = false;
  }
  function removeToken() {
    const v = title.value, caret = title.selectionStart;
    const left = v.slice(0, tokenStart).replace(/\s+$/, ''), right = v.slice(caret).replace(/^\s+/, '');
    title.value = left + (left && right ? ' ' : left ? ' ' : '') + right;
    const pos = Math.min(title.value.length, left.length + (left ? 1 : 0));
    title.setSelectionRange(pos, pos);
  }
  function pick(i) {
    const o = opts[i];
    removeToken();
    hideSug();
    o.run();
    if (!o.keepFocus) title.focus();
  }
  function tickLabel(name) {
    openField('labels', false);
    const box = [...form.querySelectorAll('input[name=labels]')].find(b => b.value.toLowerCase() === name.toLowerCase());
    if (box) { box.checked = true; return; }
    const inp = form.querySelector('input[name=new_labels]');
    if (!inp.value.split(/\s+/).some(w => w.toLowerCase() === name.toLowerCase())) inp.value = (inp.value + ' ' + name).trim();
  }
  function choose(fieldName, selectName, value) {
    openField(fieldName, false);
    form.querySelector(`select[name=${selectName}]`).value = value;
  }
  const priorities = () => [...form.querySelectorAll('select[name=priority] option')].map(o => (
    { n: o.value, text: o.textContent.trim(), run: () => choose('priority', 'priority', o.value) }));

  title.addEventListener('input', () => {
    const before = title.value.slice(0, title.selectionStart);
    let m;
    if ((m = before.match(/(?:^|\s)\{$/))) {           // {  → deadline
      tokenStart = before.length - 1;
      removeToken(); hideSug(); openField('deadline');
      return;
    }
    if ((m = before.match(/(?:^|\s)@([\p{L}\p{N}_-]*)$/u))) {   // @label
      tokenStart = before.length - m[1].length - 1;
      const q = m[1].toLowerCase();
      const list = labels.filter(l => l.toLowerCase().startsWith(q)).slice(0, 8)
        .map(l => ({ text: '@' + l, run: () => tickLabel(l) }));
      if (q && !labels.some(l => l.toLowerCase() === q)) {
        list.push({ text: form.dataset.tCreate.replace('{name}', m[1]), run: () => tickLabel(m[1]) });
      }
      return showSug(list);
    }
    if ((m = before.match(/(?:^|\s)#([^#@{]*)$/))) {         // #project
      tokenStart = before.length - m[1].length - 1;
      const q = m[1].toLowerCase().trim();
      return showSug(projects.filter(p => p[1].toLowerCase().includes(q)).slice(0, 8)
        .map(p => ({ text: '# ' + p[1], run: () => choose('project', 'project_id', String(p[0])) })));
    }
    if ((m = before.match(/(?:^|\s)(!!?)([1-4]?)$/))) {     // !! priority, ! reminder
      tokenStart = before.length - m[1].length - m[2].length;
      let list = priorities();
      if (m[2]) list = list.filter(o => o.n === m[2]);
      if (m[1] === '!' && !m[2]) {
        list = [{ text: form.dataset.tReminder, keepFocus: true, run: () => openField('reminder') }, ...list];
      }
      return showSug(list);
    }
    hideSug();
  });

  title.addEventListener('keydown', e => {
    if (!sug.hidden && opts.length) {
      if (e.key === 'ArrowDown') { e.preventDefault(); idx = (idx + 1) % opts.length; mark(); return; }
      if (e.key === 'ArrowUp') { e.preventDefault(); idx = (idx - 1 + opts.length) % opts.length; mark(); return; }
      if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); pick(idx); return; }
    } else if (e.key === 'ArrowDown') {                      // ↓ → description
      e.preventDefault();
      openField('description');
    }
  });

  // a name, or a pasted list ("Extract tasks"), is needed to add
  form.addEventListener('submit', e => {
    const lines = form.querySelector('textarea[name=lines]');
    if (!title.value.trim() && !(lines && lines.value.trim())) { e.preventDefault(); title.focus(); }
  });
})();
