/* Behaviour shared by every page. Every form also works as a normal page load if this file fails to run. */
(function () {
  "use strict";
  const $ = (selector, root) => (root || document).querySelector(selector);
  const $$ = (selector, root) => Array.from((root || document).querySelectorAll(selector));

  document.addEventListener("click", (event) => {
    const close = event.target.closest("[data-dismiss-notice]");
    if (close) close.closest(".notice").remove();
    if (event.target.closest("[data-print]")) window.print();
    const copy = event.target.closest("[data-copy]");
    if (copy) {
      const input = $("input", copy.parentElement);
      input.select();
      (navigator.clipboard ? navigator.clipboard.writeText(input.value) : Promise.reject())
        .catch(() => document.execCommand("copy")).then(() => { copy.textContent = "Copied"; });
    }
  });

  // Tidy search addresses, and stop double clicks
  $$("form[data-tidy]").forEach((form) => form.addEventListener("submit", () => {
    $$("input, select", form).forEach((el) => { if (!el.value) el.disabled = true; });
  }));
  $$("form[data-once]").forEach((form) => form.addEventListener("submit", (event) => {
    if (event.defaultPrevented) return;
    if (form.dataset.sent) { event.preventDefault(); return; }
    form.dataset.sent = "1";
    setTimeout(() => $$("button", form).forEach((b) => { if (!b.type || b.type === "submit") b.disabled = true; }));
  }));
  window.addEventListener("pageshow", (event) => {
    if (!event.persisted) return;
    $$("form[data-once]").forEach((form) => { delete form.dataset.sent; $$("button", form).forEach((b) => { b.disabled = false; }); });
    $$("form[data-tidy] :disabled").forEach((el) => { el.disabled = false; });
  });

  // Ask before anything that is hard to undo
  const modal = $("#confirm-modal");
  if (modal && window.bootstrap) {
    let pending = null;
    document.addEventListener("submit", (event) => {
      const button = event.submitter, form = event.target;
      const text = (button && button.dataset.confirm) || form.dataset.confirm;
      if (!text || form.dataset.confirmed) return;
      event.preventDefault();
      pending = { form, button };
      $("#confirm-text").textContent = text;
      bootstrap.Modal.getOrCreateInstance(modal).show();
    }, true);
    $("#confirm-yes").addEventListener("click", () => {
      if (!pending) return;
      pending.form.dataset.confirmed = "1";
      pending.form.requestSubmit(pending.button || undefined);
    });
  }
})();
