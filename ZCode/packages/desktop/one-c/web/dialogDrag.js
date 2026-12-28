// A dialog can start with its title bar or with a form containing that bar.
// Select only the first row, since toolbars inside the dialog use the same classes.
document.addEventListener("beforetoggle", event => {
  const dialog = event.target;
  if (!(dialog instanceof HTMLDialogElement) || event.newState !== "open") return;
  const first = dialog.firstElementChild;
  const bar = first instanceof HTMLFormElement ? first.firstElementChild : first;
  if (!bar?.matches("header, strong, b, .wsBar, .bar, .metadataHead, .eventHeading, .mergeBar, .formatBar, .qbar, .syntaxBar")) return;

  const lifetime = new AbortController();
  const options = { signal: lifetime.signal };
  let drag, x = 0, y = 0;
  function fit() {
    const { width, height } = dialog.getBoundingClientRect();
    const dx = Math.max(0, (innerWidth - width) / 2);
    const dy = Math.max(0, (innerHeight - height) / 2);
    x = Math.max(-dx, Math.min(dx, x));
    y = Math.max(-dy, Math.min(dy, y));
    // Opposite offsets keep the native auto margins and available size intact.
    dialog.style.inset = `${y}px ${-x}px ${-y}px ${x}px`;
  }

  const observer = new ResizeObserver(fit);
  bar.classList.add("dialogHandle");
  bar.addEventListener("pointerdown", e => {
    if (e.button !== 0 || !e.isPrimary || e.target.closest("button, input, select, textarea, label, a, [contenteditable]")) return;
    e.preventDefault(); // Keep focus in the current field.
    bar.setPointerCapture(e.pointerId);
    drag = { id: e.pointerId, left: e.clientX - x, top: e.clientY - y };
    observer.observe(dialog);
    window.addEventListener("resize", fit, options);
  }, options);
  bar.addEventListener("pointermove", e => {
    if (drag?.id !== e.pointerId) return;
    x = e.clientX - drag.left;
    y = e.clientY - drag.top;
    fit();
  }, options);
  bar.addEventListener("lostpointercapture", e => {
    if (drag?.id === e.pointerId) drag = null;
  }, options);
  dialog.addEventListener("beforetoggle", e => {
    if (e.newState !== "closed") return;
    lifetime.abort();
    observer.disconnect();
    dialog.style.removeProperty("inset");
    bar.classList.remove("dialogHandle");
  }, options);
}, true);
