// Calendar forms: the Doctor choice is shown only when the category is Medical.
(function () {
  document.querySelectorAll('form').forEach(form => {
    const cat = form.querySelector('select[name=category]');
    const field = form.querySelector('[data-medical-only]');
    if (!cat || !field) return;
    const sync = () => {
      const medical = cat.value === 'medical';
      field.hidden = !medical;
      const sel = field.querySelector('select');
      if (sel) sel.disabled = !medical; // not sent when the category is not medical
    };
    cat.addEventListener('change', sync);
    sync();
  });
})();
