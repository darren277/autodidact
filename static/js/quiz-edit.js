// Quiz editor and "Create Quiz": confirm destructive buttons, and show progress while the
// model writes questions (the request can take a while).
(function () {
  document.addEventListener("submit", function (e) {
    const form = e.target;
    const button = e.submitter;
    const confirmText = (button && button.dataset.confirm) || form.dataset.confirm;
    if (confirmText && !window.confirm(confirmText)) {
      e.preventDefault();
      return;
    }
    const busy = button && button.dataset.busy;
    if (busy) {
      // Disable after the submit is under way, or the browser drops the button's value.
      setTimeout(function () {
        form.querySelectorAll("button, input, select").forEach(function (el) { el.disabled = true; });
        button.textContent = busy;
      }, 0);
    }
  });
})();
