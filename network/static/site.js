document.addEventListener("submit", event => {
  const form = event.target;
  if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) {
    event.preventDefault();
    return;
  }
  if (event.submitter) event.submitter.textContent = "Please wait…";
});
window.addEventListener("pageshow", event => {
  if (event.persisted) location.reload();
});
