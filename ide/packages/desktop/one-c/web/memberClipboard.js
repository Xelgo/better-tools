// Navigator and object cards share the same member nodes and the same draft.
window.memberClipboard = (() => {
  const mime = "web application/x-bettertools-members";
  const kinds = ["Attribute", "Dimension", "Resource", "EnumValue", "TabularSection"];
  const member = n => n?.owner && kinds.includes(n.kind);
  const ownerOf = n => pathOf(n).find(p => p.top);
  const multi = new Set();
  const picked = n => multi.has(selected) && multi.has(n);

  function pick(e, n) {
    const previous = treeSelection();
    const container = objectClipboard.container(n);
    const compatible = container ? container === objectClipboard.container(previous) :
      member(n) && member(previous) && n.owner === previous.owner;
    if (!compatible || !(e.ctrlKey || e.metaKey || e.shiftKey)) {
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

  // The ids of the document nodes are their positions in the XML: a save that adds or removes a
  // member shifts them. A member is therefore found again by its kind, name and owner chain. The
  // navigator keeps the members of the object and of a tabular section inside synthetic groups.
  function ownerKey(item, root) {
    const chain = [];
    for (let node = item?.parent; node && node !== root; node = node.parent)
      if (node.kind !== "group") chain.unshift(node.kind + "." + node.label);
    return chain.join("/");
  }
  function docOwnerKey(doc, node) {
    const chain = [];
    for (let owner = doc.nodes.find(n => n.id === node.parent); owner && owner.id !== doc.nodes[0].id;
         owner = doc.nodes.find(n => n.id === owner.parent))
      chain.unshift(owner.kind + "." + owner.name);
    return chain.join("/");
  }
  function findMember(doc, item) {
    const node = doc.nodes.find(n => n.id === item.ref);
    if (node && node.kind === item.kind && node.name === item.name && docOwnerKey(doc, node) === item.owner)
      return node;
    const found = doc.nodes.filter(n => n.kind === item.kind && n.name === item.name && docOwnerKey(doc, n) === item.owner);
    if (found.length !== 1) throw Error(tr("Состав объекта изменился. Повторите копирование."));
    return found[0];
  }

  async function snapshot(n, owner) {
    const all = picked(n);
    const list = [];
    walkTree(owner.children || [], item => {
      if (all ? multi.has(item) : item === n)
        list.push({ref:item.ref, kind:item.kind, name:item.label, owner:ownerKey(item, owner)});
    });
    if (list.length !== (all ? multi.size : 1)) throw Error(tr("Выберите элементы заново."));
    const path = owner.path;
    const t = tabs.find(tab => tab.mode === "object" && tab.path === path);
    // The keys may come while the object is being saved or checked: a copy made at once would keep
    // the previous clipboard. The members are remembered before the wait and looked up after it.
    await Promise.allSettled([t?.saving, t?.previewing]);
    if (t?.saving || t?.previewing) throw Error(tr("Объект ещё сохраняется. Повторите копирование."));
    if (t && !tabs.includes(t)) throw Error(tr("Состав объекта изменился. Повторите копирование."));
    const doc = t?.doc || await api("document", path);
    const refs = list.map(item => findMember(doc, item).id);
    const {text, items} = await metadataTools.post("preview", {
      path, revision:t?.revision || doc.revision, structure:t?.structure, changes:t?.changes, copyMembers:refs,
    });
    return {text, data:items, count:items.length};
  }

  async function read() {
    const items = await ideClipboard.read(mime, tr("Скопируйте реквизит, табличную часть или значение в IDE."));
    if (!Array.isArray(items) || !items.length ||
        items.some(item => !kinds.includes(item?.kind) || typeof item.paste !== "string"))
      throw Error(tr("Скопируйте элементы заново."));
    return items;
  }

  // The clipboard waits for a pending copy: a paste that starts during a save would be held
  // back and applied after it. Whether the card is busy is therefore found out before reading.
  function busy(owner, tab) {
    const card = tab || tabs.find(t => t.mode === "object" && t.path === owner.path);
    return !!(card?.saving || card?.previewing);
  }

  async function paste(n, owner, tab, refused = busy(owner, tab)) {
    const request = treeRequest;
    if (refused) throw Error(tr("Сейчас объект нельзя изменить."));
    const items = await read();
    if (request !== treeRequest || (tab && active !== tab)) return;
    const t = tab || await treeOperations.card(n, owner);
    if (!t.support || t.saving || t.previewing) throw Error(tr("Сейчас объект нельзя изменить."));
    const attributes = items.every(item => item.kind === "Attribute");
    const table = attributes && pathOf(n).find(p => p.kind === "TabularSection");
    const group = n.kind === "group" ? n.type : n.kind;
    const additions = items.map(({kind, paste}) => {
      if (table && t.byId.get(table.ref)?.name !== table.label)
        throw Error(tr("Выберите табличную часть заново."));
      const target = attributes && ["Dimension","Resource"].includes(group) ? group : kind;
      return {kind:target, parent:table ? table.ref : t.doc.nodes[0].id, paste, token:crypto.randomUUID()};
    });
    try {
      t.previewing = metadataTools.paste(t, additions);
      await t.previewing;
      const cleared = additions.flatMap(item => t.doc.cleared?.[item.token] || []);
      if (cleared.length) status(tr("Очищено: {value}", { value: (cleared.join(", ")) + "" }));
      multi.clear();
      if (tab) focusRow(t);
      else tree.focus({preventScroll:true});
    } finally { t.previewing = null; }
  }

  function actions(n, tab) {
    const owner = ownerOf(n);
    if (!tab) {
      const fallback = owner === n && owner && metadataTools.members(n.kind).some(k => kinds.includes(k));
      const objects = objectClipboard.actions(n, picked(n) ? multi : null, fallback ?
        {busy:() => busy(owner), paste:refused => paste(n,owner,null,refused)} : null);
      if (objects.length) return objects;
    }
    if (!owner || !metadataTools.members(owner.kind).some(k => kinds.includes(k)) ||
        ["Cube","Recalculation","Sequence"].includes(owner.kind) ||
        !(member(n) || n === owner || n.kind === "group" && kinds.includes(n.type))) return [];
    const locked = !owner.support || pathOf(n.parent).some(p => p.kind === "TabularSection" && !p.support);
    const items = [];
    if (member(n)) items.push([tr("Копировать"),"copy",() => ideClipboard.copy(mime, snapshot(n,owner)),false,ideSettings.commandKey("Ctrl+C")]);
    items.push([tr("Вставить"),"clipboard-paste",() => paste(n,owner,tab),locked,ideSettings.commandKey("Ctrl+V")]);
    return items;
  }

  function key(e, n, tab) {
    if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.isComposing || e.defaultPrevented ||
        !["KeyC","KeyV"].includes(e.code)) return false;
    const action = actions(n,tab).find(a => a[1] === (e.code === "KeyC" ? "copy" : "clipboard-paste"));
    if (!action) return false;
    e.preventDefault();
    if (!e.repeat && !action[3]) action[2]().catch(err => status(err.message,true));
    return true;
  }

  function focusRow(t, host = $("outline"), ref = t.ref) {
    host.querySelector('[data-ref="'+CSS.escape(ref)+'"]')?.focus({preventScroll:true});
  }

  // The rows of the members are rebuilt with the answer and the browser drops the focus: Ctrl+C
  // would do nothing until the member is clicked again. The row under the keyboard is remembered
  // just before the repaint and focused again after it, unless the user has moved the focus
  // elsewhere meanwhile.
  function memberFocus(t) {
    const row = t.mode === "object" ? document.activeElement?.closest?.("#outline [data-ref]") : null;
    const node = row && t.doc?.nodes.find(n => n.id === row.dataset.ref);
    return node ? {kind:node.kind, name:node.name, owner:docOwnerKey(t.doc, node)} : null;
  }
  function focusMember(t, state) {
    if (!state || active !== t || document.activeElement !== document.body) return;
    const doc = t.doc;
    const node = doc?.nodes.find(n => n.kind === state.kind && n.name === state.name && docOwnerKey(doc, n) === state.owner);
    if (node) focusRow(t, undefined, node.id);
  }
  return {pick, picked, actions, key, focusRow, memberFocus, focusMember};
})();
