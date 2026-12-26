window.formClipboard = (() => {
  const mime = "web application/x-bettertools-form-items";
  const mod = /Mac/.test(navigator.platform) ? "Cmd+" : "Ctrl+";
  let writing;

  async function copy(t) {
    const copyItems = [...(t.multi || [t.ref])].map(id => t.byId.get(id).name);
    const {text, paste, kinds} = await metadataTools.post("preview", {
      path:t.path, revision:t.revision, structure:t.structure, changes:t.changes, orders:t.orders,
      removed:t.removed, copyItems, ownerDraft:formElementsDraft.ownerDraft(t),
    });
    const data = new Blob([JSON.stringify({paste, kinds})], {type:mime.slice(4)});
    if (data.size > 32 * 1024 * 1024) throw Error("Выделенные элементы занимают больше 32 МБ.");
    await navigator.clipboard.write([new ClipboardItem({
      "text/plain": new Blob([text], {type:"text/plain"}), [mime]:data,
    })]);
    status("Скопировано элементов — " + kinds.length);
  }

  async function paste(t) {
    const {doc, ref} = t;
    if (writing) await writing;
    const data = (await navigator.clipboard.read()).find(item => item.types.includes(mime));
    if (!data) throw Error("Скопируйте элементы формы в IDE.");
    const blob = await data.getType(mime);
    if (blob.size > 32 * 1024 * 1024) throw Error("В буфере больше 32 МБ.");
    const {paste, kinds} = JSON.parse(await blob.text());
    if (!Array.isArray(kinds) || !kinds.length || typeof paste !== "string")
      throw Error("Скопируйте элементы формы заново.");
    if (active !== t || doc !== t.doc || ref !== t.ref) return;
    const target = t.byId.get(ref);
    const allowed = t.doc.formElementKinds;
    const inside = !target.orderGroup || kinds.every(k => allowed[target.kind]?.includes(k));
    const position = formElementsDraft.placement(t, target, true, inside, new Set(Object.keys(allowed)));
    await formElementsDraft.paste(t, {paste, ...position});
  }

  function run(t, host, copying) {
    $("context").hidden = true;
    host.focus({preventScroll:true});
    const work = copying ? (writing = copy(t)) : paste(t);
    work.catch(err => status(err.message, true)).finally(() => {
      if (writing === work) writing = null;
    });
  }

  function actions(t, host, action) {
    const node = t.byId.get(t.ref);
    if (!node || !t.doc.formElementKinds || (host === $("outline") && t.leftPane === "interface")) return;
    if (node.orderGroup)
      action("Копировать", "copy", !!t.previewing, () => run(t, host, true), mod + "C");
    const locked = !t.support || !!t.previewing || (!node.orderGroup && !node.support);
    if (node.orderGroup || t.doc.formElementKinds[node.kind])
      action("Вставить", "clipboard-paste", locked, () => run(t, host, false), mod + "V");
  }

  for (const host of [$("outline"), $("preview")]) {
    host.addEventListener("keydown", e => {
      if (active?.mode !== "form" || !active.ready || active.saving || e.defaultPrevented ||
          !(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || e.isComposing ||
          !["KeyC", "KeyV"].includes(e.code) || document.querySelector("dialog[open]") ||
          e.target.closest("input,textarea,select,[contenteditable],.monaco-editor")) return;
      actions(active, host, (label, glyph, disabled, execute, shortcut) => {
        if (!shortcut.endsWith(e.code.slice(-1))) return;
        e.preventDefault();
        if (!e.repeat && !disabled) execute();
      });
    });
  }
  return {actions};
})();
