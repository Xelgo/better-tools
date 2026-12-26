function ordered(t, list, key) {
  if (!Object.keys(t.orders).length) return list;
  const swapped = new Map(list.map((n) => [t.orders[n[key]] || n[key], n]));
  return list.map((n) => swapped.get(n[key]) || n);
}
function moveAdjacent(step) {
  const t = active,
    node = t.byId.get(t.ref);
  if (!node?.orderGroup || t.saving || node.support === 0) return;
  const siblings = ordered(
    t,
    t.doc.nodes.filter((n) => n.orderGroup === node.orderGroup),
    "id",
  );
  const visible = siblings.filter(n => !t.removed.includes(n.id));
  const other = visible[visible.indexOf(node) + step];
  if (!other || other.support === 0) return;
  const next = { ...t.orders };
  next[other.id] = t.orders[node.id] || node.id;
  next[node.id] = t.orders[other.id] || other.id;
  for (const k of [node.id, other.id]) if (next[k] === k) delete next[k];
  setOrder(t, next);
}
function setOrder(t, next) {
  t.history.push({ orders: next, previous: t.orders, ref: t.ref });
  t.redo = [];
  t.orders = next;
  if (t.mode === "object") paint();
  mark(t);
  paintDocument(t, true);
}

window.treeOperations = (() => {
  const draft = path => tabs.find(t => t.mode === "object" && t.path === path);
  const busy = t => t?.dirty || t?.saving || t?.previewing;
  const peersOf = n => n.parent.children.filter(c => c.kind === n.kind);
  function siblings(n) {
    const t = n.owner && draft(n.owner);
    return t ? ordered(t, peersOf(n), "ref") : peersOf(n);
  }
  async function card(n, owner) {
    const loading = show(owner, "object", false, n.ref);
    const request = treeRequest;
    const t = await loading;
    if (treeRequest !== request || !t?.ready || active !== t || t.n !== owner ||
        t.saving || t.previewing || (n.ref && t.byId.get(n.ref)?.name !== n.label))
      throw Error(tr("Выбор или состав объекта изменился. Повторите команду."));
    return t;
  }
  async function reorder(n, owner, peers, step, direction) {
    const list = peers.slice();
    if (step) {
      const i = peers.indexOf(n);
      if (!peers[i + step]) return;
      [list[i], list[i + step]] = [list[i + step], list[i]];
    } else list.sort((a,b) => direction * a.label.localeCompare(b.label, "ru", {numeric:true}));
    if (list.every((node,i) => node === peers[i])) return;
    if (n.top) {
      const project = projects.forPath(n.path);
      const path = project.cfg.path;
      const {revision} = await api("metadata", path);
      if (busy(draft(path))) throw Error(tr("Сначала сохраните свойства конфигурации."));
      await metadataTools.post("save", {path, revision, changes:{}, structure:{
        treeOrder:{kind:n.kind, before:peers.map(c=>c.label), after:list.map(c=>c.label)}
      }});
      await window.refreshBorrowedMetadata(project, [path]);
    } else {
      const t = await card(n, owner);
      const original = peersOf(n);
      if (original.length !== list.length || siblings(n).some((c,i) => c !== peers[i]))
        throw Error(tr("Порядок изменился. Повторите команду."));
      if (step) moveAdjacent(step);
      else {
        const next = {...t.orders};
        list.forEach((node, i) => {
          if (node.ref === original[i].ref) delete next[node.ref];
          else next[node.ref] = original[i].ref;
        });
        setOrder(t, next);
      }
    }
    reveal();
  }
  function sort(n, owner, peers) {
    projects.modal(tr("Сортировать · {label}", { label: projects.metadataLabel(n.parent) }),
      `<label>${esc(tr("По имени"))}<select id="treeDirection"><option value="1">${esc(tr("По возрастанию"))}</option>` +
      `<option value="-1">${esc(tr("По убыванию"))}</option></select></label>`, tr("Сортировать"),
      () => reorder(n, owner, peers, 0, Number($("treeDirection").value)));
  }
  async function copy(n, owner) {
    const t = n.top ? null : await card(n, owner);
    const project = projects.forPath(owner.path);
    const path = project.cfg.path;
    const original = t?.doc;
    const [cfg, source] = n.top ? await Promise.all([api("metadata", path), api("document", n.path)]) : [];
    const used = new Set(peersOf(n).map(c=>normalized(c.label)));
    const prefix = n.label.slice(0, 70);
    let i = 1;
    while (used.has(normalized(prefix + i))) i++;
    projects.modal(tr("Скопировать · {label}", { label: (n.label) + "" }),
      `<label>${esc(tr("Имя копии"))}<input id="treeCopyName" required maxlength="80" value="` + esc(prefix + i) + '"></label>' +
      (n.top ? `<p>${esc(tr("Копия будет записана в выгрузку вместе с вложенными файлами."))}</p>` :
        `<p>${esc(tr("Копия останется в черновике до сохранения объекта."))}</p>`), tr("Скопировать"), async () => {
        const name = $("treeCopyName").value.trim();
        if (n.top) {
          if (configuration !== project.cfg || tabs.some(tab => busy(tab) &&
              (tab.path === path || tab.path === n.path || tab.path.startsWith(n.path.slice(0,-4) + "/"))))
            throw Error(tr("Сначала сохраните правки объекта и конфигурации."));
          const result = await metadataTools.post("create", {path, revision:cfg.revision, kind:n.kind, name,
            copyFrom:n.label, sourceRevision:source.revision});
          await metadataTools.created(result);
        } else {
          if (active !== t || original !== t.doc || t.saving || t.previewing) throw Error(tr("Вкладка изменилась."));
          const node = t.byId.get(n.ref);
          const inside = id => id.startsWith(node.id + ".");
          if (Object.keys(t.changes).some(inside) || Object.keys(t.orders).some(inside) ||
              t.removed.some(inside) || Object.keys(t.structure?.types || {}).some(id => id === node.id || inside(id)))
            throw Error(tr("Сначала сохраните изменения копируемого элемента."));
          try {
            t.previewing = metadataTools.duplicate(t, {name, kind:n.kind, parent:node.parent,
              copyFrom:n.label, token:crypto.randomUUID()});
            await t.previewing;
          } finally { t.previewing = null; }
        }
      });
    $("treeCopyName").select();
  }
  async function edit(n, owner) {
    const t = await card(n, owner);
    const node = t.byId.get(t.ref);
    if (n.kind === "Attribute" && metadataTools.editableType(t, node)) metadataTools.changeType(t, node);
    else if (n.ref) selectItem(t, n.ref);
  }
  async function standard(n, owner) {
    const t = await card(n, owner);
    const parent = n.ref || t.doc.nodes[0].id;
    const target = t.doc.nodes.find(c => c.kind === "StandardAttribute" && c.parent === parent);
    t.objectPage = "Данные";
    t.standardHidden = false;
    selectItem(t, target?.id || parent);
    if (!target) status(tr("В выгрузке нет описаний стандартных реквизитов."));
  }
  async function links(n, owner) {
    const request = treeRequest;
    const list = await api("tree-links/" + (n.ref || "0.0"), owner.path);
    if (request !== treeRequest) return;
    const buttons = list.map((item,i) => '<button type="button" class="treeLink" data-link="' + i + '">' +
      icon(item) + '<span>' + esc(metadataTools.title(item.kind) + "." + item.label) +
      '<small>' + esc(item.files.join(" · ")) + '</small></span></button>');
    projects.modal(tr("Поиск ссылок в объекте · {label}", { label: (n.label) + "" }), `<p>${esc(tr("Явные ссылки в сохранённых файлах XML и BSL"))}</p>` +
      (buttons.join("") || `<p>${esc(tr("Ссылок на другие объекты не найдено."))}</p>`), "");
    for (const button of $("wsFields").querySelectorAll("[data-link]"))
      button.onclick = () => {
        $("wsDialog").close();
        window.openReference(list[button.dataset.link].path).catch(err => status(err.message,true));
      };
  }
  async function more(n, owner) {
    const request = treeRequest;
    const doc = draft(owner.path)?.doc || await api("document",owner.path);
    if (request !== treeRequest) return;
    const node = n.ref ? doc.nodes.find(c => c.id === n.ref) : doc.nodes[0];
    const name = pathOf(n).filter(c => c.top || c.ref).map(c => c.kind + "." + c.label).join(".");
    const rows = [[tr("Полное имя"),name], ["UUID",node?.props.find(p => p.key === "UUID")?.value || n.supportId],
      [tr("Источник"),projects.displayPath(owner.path)], [tr("Поддержка"),supportEditor.label(n.support)]];
    projects.modal(tr("Дополнительно · {label}", { label: (n.label) + "" }), rows.filter(([,value])=>value).map(([label,value]) =>
      '<label class="wsField">' + esc(label) + '<input readonly value="' + esc(value) + '"></label>').join(""),
      tr("Исходный XML"), () => show(owner, "xml"));
  }
  return {card, siblings, reorder, sort, copy, standard, edit, more, links};
})();
