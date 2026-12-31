window.formClipboard = (() => {
  const mime = "web application/x-bettertools-form-items";

  async function snapshot(t) {
    const copyItems = [...(t.multi || [t.ref])].map(id => t.byId.get(id).name);
    // The keys may come while the form is being saved or checked: a lost copy would paste the previous one.
    await Promise.allSettled([t.saving, t.previewing]);
    if (t.saving || t.previewing) throw Error(tr("Форма ещё сохраняется. Повторите копирование."));
    const {text, paste, kinds} = await metadataTools.post("preview", {
      path:t.path, revision:t.revision, structure:t.structure, changes:t.changes, orders:t.orders,
      removed:t.removed, copyItems, ownerDraft:formElementsDraft.ownerDraft(t),
    });
    return {text, data:{paste, kinds}, count:kinds.length};
  }

  async function paste(t) {
    const {doc, ref} = t;
    const {paste, kinds} = await ideClipboard.read(mime, tr("Скопируйте элементы формы в IDE."));
    if (!Array.isArray(kinds) || !kinds.length || typeof paste !== "string")
      throw Error(tr("Скопируйте элементы формы заново."));
    if (active !== t || doc !== t.doc || ref !== t.ref) return;
    const target = t.byId.get(ref);
    const allowed = t.doc.formElementKinds;
    const inside = !target.orderGroup || !kinds.includes(target.kind) && kinds.every(k => allowed[target.kind]?.includes(k));
    const position = formElementsDraft.placement(t, target, true, inside, new Set(Object.keys(allowed)));
    await formElementsDraft.paste(t, {paste, ...position});
  }

  function run(t, host, copying) {
    $("context").hidden = true;
    host.focus({preventScroll:true});
    const work = copying ? ideClipboard.copy(mime, snapshot(t)) : paste(t);
    work.catch(err => status(err.message, true));
  }

  function actions(t, host, action) {
    const node = t.byId.get(t.ref);
    if (!node || !t.doc.formElementKinds || (host === $("outline") && t.leftPane === "interface")) return;
    if (node.orderGroup)
      action(tr("Копировать"), "copy", false, () => run(t, host, true), ideSettings.commandKey("Ctrl+C"));
    const locked = !t.support || !!t.previewing || (!node.orderGroup && !node.support);
    if (node.orderGroup || t.doc.formElementKinds[node.kind])
      action(tr("Вставить"), "clipboard-paste", locked, () => run(t, host, false), ideSettings.commandKey("Ctrl+V"));
  }

  function previewTextDocument(host) {
    const frame = document.activeElement;
    const doc = frame.matches("#preview iframe") ? frame.contentDocument : document;
    const selection = doc.getSelection();
    if (!selection?.toString().trim()) return;
    if (doc !== document || (host.contains(selection.anchorNode) && host.contains(selection.focusNode))) return doc;
  }

  for (const host of [$("outline"), $("preview")]) {
    host.addEventListener("keydown", e => {
      if (active?.mode !== "form" || !active.ready || (active.saving && e.code !== "KeyC") || e.defaultPrevented ||
          !(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || e.isComposing ||
          !["KeyC", "KeyV"].includes(e.code) || document.querySelector("dialog[open]") ||
          e.target.closest("input,textarea,select,[contenteditable],.monaco-editor")) return;
      if (host === $("preview") && e.code === "KeyC") {
        const doc = previewTextDocument(host);
        if (doc) {
          // WebKitGTK can miss the shortcut in a non-Latin layout.
          if (doc.execCommand("copy")) e.preventDefault();
          return;
        }
      }
      actions(active, host, (label, glyph, disabled, execute, shortcut) => {
        if (!shortcut.endsWith(e.code.slice(-1))) return;
        e.preventDefault();
        if (!e.repeat && !disabled) execute();
      });
    });
  }
  return {actions};
})();
