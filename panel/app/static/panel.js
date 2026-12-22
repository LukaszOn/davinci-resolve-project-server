'use strict';

const language = document.getElementById('panel-language');
language?.addEventListener('change', () => language.form.requestSubmit());
if (document.querySelector('.copy-run[data-refresh]')) {
  window.setTimeout(() => {
    if (!document.querySelector('form[aria-busy="true"]')) window.location.reload();
  }, 5000);
}

for (const trigger of document.querySelectorAll('[data-open-dialog]')) {
  trigger.addEventListener('click', () => document.getElementById(trigger.dataset.openDialog).showModal());
}

for (const trigger of document.querySelectorAll('[data-close-dialog]')) {
  trigger.addEventListener('click', () => trigger.closest('dialog').close());
}

for (const form of document.querySelectorAll('dialog form')) {
  const generate = form.elements.generate_password;
  const passwords = form.querySelectorAll('input[type=password]');
  function setPasswordMode() {
    for (const input of passwords) {
      input.disabled = generate.checked;
      input.required = !generate.checked;
    }
  }
  if (generate) {
    generate.addEventListener('change', setPasswordMode);
    setPasswordMode();
  }
  form.closest('dialog').addEventListener('close', () => {
    form.reset();
    if (generate) setPasswordMode();
  });
}

for (const form of document.querySelectorAll('form[data-confirm]')) {
  form.addEventListener('submit', (event) => {
    if (!window.confirm(form.dataset.confirm)) event.preventDefault();
  });
}

// Keep the submitter in the payload. Disabling it here would lose its action.
document.addEventListener('submit', event => {
  const form = event.target;
  if (event.defaultPrevented || form.method !== 'post') return;
  if (form.getAttribute('aria-busy') === 'true') event.preventDefault();
  else form.setAttribute('aria-busy', 'true');
});
window.addEventListener('pageshow', () => {
  document.querySelectorAll('form[aria-busy]').forEach(form => form.removeAttribute('aria-busy'));
});

for (const trigger of document.querySelectorAll('[data-copy]')) {
  trigger.addEventListener('click', async () => {
    const field = document.getElementById(trigger.dataset.copy);
    const feedback = document.querySelector('.copy-feedback');
    try {
      await navigator.clipboard.writeText(field.value);
      feedback.textContent = trigger.dataset.copied;
    } catch (error) {
      field.focus();
      field.select();
      feedback.textContent = trigger.dataset.copyFallback;
    }
  });
}
