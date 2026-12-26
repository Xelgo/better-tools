// Navigator and object cards share the same member nodes and the same draft.
window.memberClipboard = (() => {
  const mime = "web application/x-bettertools-members";
  const kinds = ["Attribute", "Dimension", "Resource", "EnumValue", "TabularSection"];
  const member = n => n?.owner && kinds.includes(n.kind);
  const ownerOf = n => pathOf(n).find(p => p.top);
  const multi = new Set();
  const picked = n => multi.has(selected) && multi.has(n);

  function pick(e, n) {
    const previous = selected;
    if (!member(n) || !member(previous) || n.owner !== previous.owner ||
        !(e.ctrlKey || e.metaKey || e.shiftKey)) {
      multi.clear();
      return n;
    }
    if (!multi.has(previous)) {
      multi.clear();
      multi.add(previous);
    }
    if (e.shiftKey && previous.parent === n.parent) {
      const list = treeOperations.siblings(n);
      const a = list.indexOf(previous), b = list.indexOf(n);
      for (const item of list.slice(Math.min(a,b), Math.max(a,b)+1)) multi.add(item);
    } else if (multi.has(n) && multi.size > 1) {
      multi.delete(n);
      return [...multi].at(-1);
    } else multi.add(n);
    return n;
  }

  let writing;
  async function copy(n, owner) {
    writing = write(n,owner);
    try { await writing; }
    finally { writing = null; }
  }

  async function write(n, owner) {
    const list = [];
    walkTree(owner.children || [], item => {
      if (picked(n) ? multi.has(item) : item === n) list.push(item);
    });
    if (list.length !== (picked(n) ? multi.size : 1)) throw Error("Выберите элементы заново.");
    const path = owner.path;
    const t = tabs.find(tab => tab.mode === "object" && tab.path === path);
    const doc = t?.doc || await api("document", path);
    const refs = list.map(item => {
      const node = doc.nodes.find(c => c.id === item.ref);
      if (node?.kind !== item.kind || node.name !== item.label || t?.saving || t?.previewing)
        throw Error("Состав объекта изменился. Повторите копирование.");
      return item.ref;
    });
    const {text, items} = await metadataTools.post("preview", {
      path, revision:t?.revision || doc.revision, structure:t?.structure, changes:t?.changes, copyMembers:refs,
    });
    await navigator.clipboard.write([new ClipboardItem({
      "text/plain": new Blob([text], {type:"text/plain"}),
      [mime]: new Blob([JSON.stringify(items)], {type:mime.slice(4)}),
    })]);
    status("Скопировано элементов — " + items.length);
  }

  async function read() {
    if (writing) await writing;
    const data = (await navigator.clipboard.read()).find(item => item.types.includes(mime));
    if (!data) throw Error("Скопируйте реквизит, табличную часть или значение в IDE.");
    const blob = await data.getType(mime);
    if (blob.size > 32 * 1024 * 1024) throw Error("В буфере больше 32 МБ.");
    const items = JSON.parse(await blob.text());
    if (!Array.isArray(items) || !items.length ||
        items.some(item => !kinds.includes(item?.kind) || typeof item.paste !== "string"))
      throw Error("Скопируйте элементы заново.");
    return items;
  }

  async function paste(n, owner, tab) {
    const request = treeRequest;
    const items = await read();
    if (request !== treeRequest || (tab && active !== tab)) return;
    const t = tab || await treeOperations.card(n, owner);
    if (!t.support || t.saving || t.previewing) throw Error("Сейчас объект нельзя изменить.");
    const attributes = items.every(item => item.kind === "Attribute");
    const table = attributes && pathOf(n).find(p => p.kind === "TabularSection");
    const group = n.kind === "group" ? n.type : n.kind;
    const additions = items.map(({kind, paste}) => {
      if (table && t.byId.get(table.ref)?.name !== table.label)
        throw Error("Выберите табличную часть заново.");
      const target = attributes && ["Dimension","Resource"].includes(group) ? group : kind;
      return {kind:target, parent:table ? table.ref : t.doc.nodes[0].id, paste, token:crypto.randomUUID()};
    });
    try {
      t.previewing = metadataTools.paste(t, additions);
      await t.previewing;
      const cleared = additions.flatMap(item => t.doc.cleared?.[item.token] || []);
      if (cleared.length) status("Очищено: " + cleared.join(", "));
      multi.clear();
      if (tab) focusRow(t);
      else tree.focus({preventScroll:true});
    } finally { t.previewing = null; }
  }

  function actions(n, tab) {
    const owner = ownerOf(n);
    if (!owner || !metadataTools.members(owner.kind).some(k => kinds.includes(k)) ||
        ["Cube","Recalculation","Sequence"].includes(owner.kind) ||
        !(member(n) || n === owner || n.kind === "group" && kinds.includes(n.type))) return [];
    const locked = !owner.support || pathOf(n.parent).some(p => p.kind === "TabularSection" && !p.support);
    const items = [];
    const mod = /Mac/.test(navigator.platform) ? "Cmd+" : "Ctrl+";
    if (member(n)) items.push(["Копировать","copy",() => copy(n,owner),false,mod+"C"]);
    items.push(["Вставить","clipboard-paste",() => paste(n,owner,tab),locked,mod+"V"]);
    return items;
  }

  function key(e, n, tab) {
    if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.isComposing || e.defaultPrevented ||
        !["KeyC","KeyV"].includes(e.code)) return false;
    const action = actions(n,tab).find(a => a[0] === (e.code === "KeyC" ? "Копировать" : "Вставить"));
    if (!action) return false;
    e.preventDefault();
    if (!e.repeat && !action[3]) action[2]().catch(err => status(err.message,true));
    return true;
  }

  function focusRow(t, host = $("outline")) {
    host.querySelector('[data-ref="'+CSS.escape(t.ref)+'"]')?.focus({preventScroll:true});
  }
  return {pick, picked, actions, key, focusRow};
})();
