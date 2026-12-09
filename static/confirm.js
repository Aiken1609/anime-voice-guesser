// Konfirmasi dengan popup modal (bukan confirm() bawaan browser).
// Pakai: <form data-confirm="Pesan..." data-confirm-title="Judul" data-confirm-ok="Gabungkan"
//              data-confirm-danger> ... </form>
// Form baru dikirim setelah tombol konfirmasi di popup ditekan; Batal / Esc /
// klik di luar popup membatalkan. Di halaman berbahasa banyak, pakai kunci i18n:
// data-confirm-key, data-confirm-title-key, data-confirm-ok-key.
(function () {
  let dialog, title, message, okBtn, cancelBtn, pending = null;

  // Teks dari kunci i18n (kalau ada) atau dari atributnya langsung
  function text(form, name, fallback) {
    const key = form.dataset[name + 'Key'];
    if (key && typeof I18N !== 'undefined') return I18N.t(key);   // const global, bukan window.I18N
    return form.dataset[name] || fallback;
  }

  function build() {
    dialog = document.createElement('dialog');
    dialog.className = 'modes-dialog confirm-dialog';
    dialog.setAttribute('aria-labelledby', 'confirmTitle');
    dialog.setAttribute('aria-describedby', 'confirmMessage');
    dialog.innerHTML = `
      <form method="dialog">
        <h2 id="confirmTitle"></h2>
        <p class="confirm-message" id="confirmMessage"></p>
        <div class="score-dialog-actions">
          <button type="submit" value="cancel" class="btn" autofocus data-confirm-cancel></button>
          <button type="submit" value="ok" class="btn" data-confirm-ok></button>
        </div>
      </form>`;
    document.body.appendChild(dialog);
    title = dialog.querySelector('h2');
    message = dialog.querySelector('.confirm-message');
    okBtn = dialog.querySelector('[data-confirm-ok]');
    cancelBtn = dialog.querySelector('[data-confirm-cancel]');
    // Klik di latar (di luar kotak) = batal
    dialog.addEventListener('click', (e) => { if (e.target === dialog) dialog.close('cancel'); });
    dialog.addEventListener('close', () => {
      const job = pending;
      pending = null;
      if (job && dialog.returnValue === 'ok') {
        job.form.dataset.confirmed = '1';
        job.form.requestSubmit(job.submitter && job.submitter.form === job.form ? job.submitter : undefined);
      }
    });
  }

  document.addEventListener('submit', (e) => {
    const form = e.target;
    if (!(form instanceof HTMLFormElement) || !form.hasAttribute('data-confirm')) return;
    if (form.dataset.confirmed === '1') { delete form.dataset.confirmed; return; }   // sudah dikonfirmasi
    e.preventDefault();
    if (!dialog) build();
    title.textContent = text(form, 'confirmTitle', 'Yakin?');
    message.textContent = text(form, 'confirm', '');
    okBtn.textContent = text(form, 'confirmOk', 'Lanjutkan');
    cancelBtn.textContent = typeof I18N !== 'undefined' ? I18N.t('confirmCancel') : 'Batal';
    okBtn.classList.toggle('btn-danger', form.hasAttribute('data-confirm-danger'));
    okBtn.classList.toggle('btn-primary', !form.hasAttribute('data-confirm-danger'));
    pending = { form, submitter: e.submitter };
    dialog.returnValue = '';
    dialog.showModal();
  });
})();
