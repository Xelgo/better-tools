function treeSelection(n = selected) {
  if (n && isInlineModule(n)) return n.parent;
  if (n?.owner && gitTree.changedOnly && !gitTree.marked(n))
    return pathOf(n).find(p => p.path === n.owner) || n;
  return n;
}

function tabTreeNode(t) {
  const nested = t.mode === "object" && t.ref && walkTree(t.n.children || [], c => c.ref === t.ref);
  return nested || (t.n.rootModule && !t.n.exists ? t.n.parent : t.n);
}

function locateActive() {
  // 分支尚未返回时，active 仍然是上一个对象。不能用它覆盖刚选中的行。
  if (openingBranch?.serial === treeRequest) return void showInTree(openingBranch.n);
  if (active) void showInTree(tabTreeNode(active));
}
$("locate").onclick = locateActive;

window.installTreeActions = function installTreeActions() {
  tree.oncontextmenu = async (e) => {
    const row = e.target.closest(".row");
    if (!row) {
      // 空白处没有行，打开工作区菜单并使仍在等待展开的节点菜单失效。
      ++treeRequest;
      return projects.addMenu(e);
    }
    e.preventDefault();
    const n = rows[+row.dataset.i].n;
    projects.focus(n);
    window.bslDiagnostics?.selectionChanged();
    if (n.project) return projects.menu(n,e);
    if (n.kind === "group" && !metadataTools.canCreate(n) && !metadataTools.additions(n).length &&
        !objectClipboard.actions(n).length) return;
    const request = ++treeRequest;
    if (!memberClipboard.picked(n)) memberClipboard.pick(e,n);
    selected = n;
    try {
      if (n.kind!=="Configuration" && (branch(n) || ["CommonModule", "CommonForm"].includes(n.kind)) && !n.children) await expand(n);
      if (request !== treeRequest) return;
      paint();
      showTreeMenu(n, e);
    } catch (err) {
      if (request !== treeRequest) return;
      // A broken descriptor must still be checkable.
      if (window.objectCheck?.available(n)) showTreeMenu(n, e);
      else status(err.message, true);
    }
  };
  document.addEventListener("pointerdown", (e) => {
    if (!e.target.closest("#context")) $("context").hidden = true;
  });
  let subsystemChoice = subsystemFilter.empty;
  function setSubsystems(choice, paths) {
    subsystemChoice = choice;
    subsystemPaths = paths;
    $("clearSub").hidden = !paths;
    $("clearSub").innerHTML = icon("filter") + esc(subsystemFilter.label(choice)) + icon("x");
    $("clearSub").title = tr("{value}\nОтключить отбор", { value: (subsystemFilter.title(choice)) + "" });
    $("total").textContent =
      tr("{value} объектов метаданных", { value: ((subsystemPaths?.size ?? configuration.count).toLocaleString(document.documentElement.lang)) + "" });
    paint();
  }
  window.clearSubsystems = () => setSubsystems({ ...subsystemChoice, names: [], none: false }, null);
  $("clearSub").onclick = window.clearSubsystems;
  const catalogs=new Map();
  const unread = new Set();
  window.getSubsystems = (path=configuration.path) => {
    if (!catalogs.has(path)) {
      const request = api("subsystems",path);
      catalogs.set(path, request);
      request.catch(() => { if (catalogs.get(path) === request) catalogs.delete(path); });
    }
    return catalogs.get(path);
  };
  window.refreshSubsystems = async (path, force = false) => {
    // 同一对象可能被多个父子子系统引用，保存后按名称重新解析整个项目的选择。
    // A file read while it was being written leaves no list, the next change has to try again.
    if (!catalogs.delete(path) && !unread.delete(path) && !force && !subsystemEditor.showing(path)) return;
    const request = window.getSubsystems(path);
    try {
      const list = await request;
      if (catalogs.get(path) !== request) return;
      if (configuration?.path === path && subsystemPaths) {
        const choice = subsystemFilter.existing(list, subsystemChoice);
        const lost = subsystemChoice.names.filter(name => !choice.names.includes(name));
        setSubsystems(choice, subsystemFilter.paths(list, choice, projects.forPath(path)));
        if (lost.length) status(tr("Отбор изменён. В проекте больше нет подсистем: {value}", { value: (lost.join(", ")) + "" }));
      }
      window.dispatchEvent(new CustomEvent("subsystemsChanged", {detail: {path, list}}));
    } catch (err) {
      unread.add(path);
      status(err.message, true);
    }
  };
  $("subsystems").onclick = () => void subsystemFilter.pick(subsystemChoice, setSubsystems);
  tree.onclick = (e) => {
    if (e.target.id === "showAll") {
      $("changedOnly").click();
      $("changedOnly").focus();
      return;
    }
    const row = e.target.closest(".row");
    if (row && e.target.closest(".removeProject")) return projects.detach(rows[+row.dataset.i].n);
    if (!row) return;
    const n = memberClipboard.pick(e, rows[+row.dataset.i].n);
    if (objectClipboard.container(n) && (e.ctrlKey || e.metaKey || e.shiftKey)) {
      ++treeRequest;
      selected = n;
      projects.focus(n);
      paint();
      tree.focus({preventScroll:true});
    } else choose(n, !!e.target.closest(".arrow"), !!e.target.closest(".source"));
  };
  tree.onkeydown = (e) => {
    if (!rows.length || e.target.closest("button")) return;
    const current = treeSelection();
    const index = rows.findIndex(r => r.n === current);
    if (index >= 0 && memberClipboard.key(e, current)) return;
    const focusIndex = Math.max(0, index);
    const n = rows[focusIndex].n;
    if (e.altKey || e.ctrlKey || e.metaKey || e.isComposing || e.defaultPrevented) return;
    if (n.kind === "Configuration" && (e.key === "ContextMenu" || e.shiftKey && e.key === "F10")) {
      e.preventDefault();
      projects.focus(n);
      const rect = (tree.querySelector('[data-i="' + focusIndex + '"]') || tree).getBoundingClientRect();
      showTreeMenu(n, {clientX: rect.left, clientY: rect.bottom});
      return;
    }
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      choose(n);
      return;
    }
    if (!e.key.startsWith("Arrow")) return;
    e.preventDefault();
    const expandable = !rows[focusIndex].leaf && branch(n);
    if (e.key === "ArrowRight" && expandable && !rows[focusIndex].open) return choose(n, true);
    if (e.key === "ArrowLeft" && expandable && rows[focusIndex].open) return choose(n, true);
    const idx =
      e.key === "ArrowLeft"
        ? rows.findIndex((r) => r.n === n.parent)
        : focusIndex + (e.key === "ArrowUp" ? -1 : 1);
    if (rows[idx]) {
      ++treeRequest;
      selected = rows[idx].n;
      projects.focus(selected);
      paint();
      reveal();
    }
  };

  filter.oninput = treeSearch.hints.input;
  filter.onkeydown = (e) => {
    if (e.isComposing || treeSearch.hints.keydown(e)) return;
    if (e.key === "Escape") clearSearch();
    if (e.key === "Enter") treeSearch.update(true);
  };
  function clearSearch() {
    filter.value = "";
    treeSearch.update();
  }
  $("clear").onclick = clearSearch;
  $("collapse").onclick = () => {
    const changed = gitTree.filtering();
    function fold(n) {
      if (changed && branch(n)) gitTree.folded.add(n);
      if (!changed) n.open = false;
      n.children?.forEach(fold);
    }
    projects.nodes.forEach(fold);
    clearSearch();
  };
};

// The same item owns its action, shortcut and enabled state for both input paths.
function treeMenu(n) {
  const items = [];
  const owner = n.owner ? pathOf(n).find(p => p.path === n.owner) : n;
  const file = ["Document", "Catalog"].includes(n.kind);
  const table = n.kind === "TabularSection";
  const member = table || n.kind === "Attribute";
  const classic = file || member;
  const additions = metadataTools.additions(n);
  const command = (label, glyph, run, id, disabled = false) => ({label, glyph, run, id, disabled});
  const action = (...args) => items.push(command(...args));
  const line = () => { if (items.at(-1)) items.push(null); };
  const sub = (label, name, children) => items.push({label, name, children});
  const open = c => choose(c);
  const props = () => n.owner ? choose(n) : show(n, "object");
  if (file) {
    for (const c of n.children || []) {
      if (c.kind === "bsl" || c.kind === "predefined") {
        const id = c.kind === "predefined" ? "treePredefined" :
          c.path.endsWith("/ObjectModule.bsl") ? "treeObjectModule" : "treeManagerModule";
        action(tr("Открыть {value}", { value: tr(c.label).toLowerCase() }), c, () => open(c), id);
      }
    }
    line();
    const forms = n.children?.find(c => c.type === "Form")?.children || [];
    for (const [key, label] of [["Object",tr("Открыть основную форму объекта")], ["Folder",tr("Открыть основную форму группы")], ["List",tr("Открыть основную форму списка")],
      ["Choice",tr("Открыть основную форму для выбора")], ["FolderChoice",tr("Открыть основную форму для выбора группы")]]) {
      if (n.kind !== "Catalog" && key.startsWith("Folder")) continue;
      const form = forms.find(f => f.defaults?.includes("Default" + key + "Form"));
      action(label, null, () => open(form), "tree" + key + "Form",
        !form?.children?.some(c => c.kind === "xml"));
    }
    if (forms.length) sub(tr("Открыть"), "open", forms.map(f => command(f.label, f, () => open(f))));
    line();
  }
  if (isForm(n)) action(tr("Открыть форму"), n, () => choose(n));
  if (classic || n.kind === "group" && additions.length && (n.parent?.path || n.parent?.owner)) {
    if (additions.length) {
      const primary = table ? additions.find(a => !a.disabled) : additions.at(-1);
      const commands = {Attribute:"treeAttribute", ColumnAttribute:"treeColumn", TabularSection:"treeSection",
        Form:"treeForm", Template:"treeTemplate", Command:"treeCommand"};
      const choices = additions.map(a => {
        const item = command(a.label, {kind:a.kind}, a.run, commands[a.kind], a.disabled);
        if (a === primary) item.primary = true;
        return item;
      });
      if (choices.length === 1) items.push({...choices[0], label:tr("Добавить"), glyph:"circle-plus"});
      else {
        choices.splice(-1, 0, null);
        sub(tr("Добавить"), "add", choices);
      }
    }
  } else if (metadataTools.canCreate(n)) {
    metadataTools.actions(n, (label, glyph, run) => action(label, glyph, run, null));
  }
  if (classic) action(tr("Изменить"), "pencil", () => treeOperations.edit(n, owner), "treeEdit");
  const original = projects.originalAction(n);
  if (original) action(...original);
  const borrow = projects.borrowTargets(n).length;
  if (borrow)
    action(tr("Добавить в расширение"), "file-plus", () => projects.borrow(n), "treeBorrow", !borrow);
  const code = (n.kind === "CommonModule" || isForm(n)) && n.children?.find(c => c.kind === "bsl" && isInlineModule(c));
  const layout = isForm(n) && n.children?.find(c => c.kind === "xml" && isInlineModule(c));
  if (code && projects.borrowTargets(code).length)
    action(tr("Добавить модуль в расширение"), "file-plus", () => projects.borrow(code));
  for (const [label,glyph,run,disabled,shortcut] of memberClipboard.actions(n))
    items.push({...command(label, glyph, run, null, disabled), shortcut});
  const container = objectClipboard.container(n);
  if (container || member) action(tr("Создать копию…"), "copy-plus",
    () => container ? objectClipboard.duplicate(n) : treeOperations.copy(n, owner), "treeCopy",
    !(container || (table ? owner : n.parent.parent)).support || n.extensionOrigin === "borrowed");
  const remove = attributeRemoval.formAction(n);
  const canRemove = attributeRemoval.object(n) || attributeRemoval.available(n) || remove ||
    (table && n.support && !walkTree(n.children || [], c => c.support === 0));
  if (classic || canRemove) {
    action(classic ? tr("Удалить") : remove?.[0] || tr("Удалить объект…"), "trash-2",
      () => attributeRemoval.fromTree(n), "treeDelete", !canRemove);
    if (!classic && !remove) items.at(-1).noHint = true;
  }
  if (classic) {
    line();
    const peers = treeOperations.siblings(n);
    const movable = c => n.support && c?.support && (!file || configuration.support);
    for (const [step, label, glyph, id] of [[-1,tr("Переместить вверх"),"arrow-up","treeUp"],
      [1,tr("Переместить вниз"),"arrow-down","treeDown"]])
      action(label, glyph, () => treeOperations.reorder(n, owner, peers, step), id,
        !movable(peers[peers.indexOf(n) + step]));
    action(tr("Сортировать…"), "arrow-down-a-z", () => treeOperations.sort(n, owner, peers), "treeSort",
      peers.length < 2 || !peers.every(movable));
    line();
    if (file || table)
      action(tr("Стандартные реквизиты"), "list", () => treeOperations.standard(n, owner), "treeStandard");
    if (file) {
      for (const [label, glyph, kind] of [[tr("Характеристики"),"list-tree","Characteristics"],
        [tr("Дополнительные индексы"),"network","Indexes"], [tr("Справочная информация"),"book-open","Help"]])
        action(label, glyph, () => treeProperties.open(n, kind), "tree" + kind);
    }
    line();
    action(tr("Поиск ссылок на объект"), "search", () => attributeRemoval.references(n), "treeReferences");
    action(tr("Поиск ссылок в объекте"), "file-search", () => treeOperations.links(n, owner), "treeLinks");
    line();
    action(tr("Дополнительно"), "files", () => treeOperations.more(n, owner), "treeMore");
    action(tr("Свойства"), "list", props, "treeProperties");
  } else if (n.kind !== "group") {
    if (!documentKinds.includes(n.kind))
      action(tr("Свойства"), "list", props);
    else action(tr("Открыть"), n, () => choose(n));
    if (n.kind === "Role") action(tr("Права роли"), n, () => choose(n));
    const data = n.children?.find(c => ["predefined","exchange","xdto"].includes(c.kind));
    if (data) action(data.label, data, () => choose(data));
    const schema = n.children?.find(c => c.kind === "dcs");
    if (schema) action(tr("Открыть СКД"), schema, () => choose(schema));
    const sheet = n.children?.find(c => c.kind === "sheet" || templateModes.includes(c.kind));
    if (sheet) action(tr("Открыть макет"),sheet,()=>choose(sheet));
    for (const c of n.children || [])
      if (c.kind === "bsl" || c === layout) action(c.label, c, () => choose(c));
  }
  if (usageSearch.target(n)) action(tr("Найти использования"), "search", () => usageSearch.start(n), "findUsages");
  const extra = [];
  if (window.objectCheck?.available(n))
    extra.push(command(objectCheck.title, "list-checks", () => objectCheck.run(n)));
  if (n.path?.endsWith(".xml") && (n.kind !== "xml" || n.parent?.kind === "ScheduledJob") && n.exists !== false)
    extra.push(command(tr("Исходный XML"), {kind:"xml"}, () => show(n, "xml")));
  const source = n.owner || n.path, project = source && projects.forPath(source)?.project;
  if (project?.gitRoot)
    extra.push(command(tr("Показать историю"), "history", () =>
      gitTools.showHistory(project.id, source.slice(project.prefix.length), !n.owner)));
  if (n.path && !n.owner && projects.forPath(n.path)?.project?.gitRoot)
    extra.push(command(tr("Сравнить или заменить из Git…"), "git-compare", () => gitTools.select(n.workspaceId, n.path)));
  if (code && projects.forPath(code.path)?.project?.gitRoot)
    extra.push(command(tr("Сравнить или заменить модуль из Git…"), "git-compare", () => gitTools.select(n.workspaceId, code.path)));
  if (layout && projects.forPath(layout.path)?.project?.gitRoot)
    extra.push(command(tr("Сравнить или заменить описание формы из Git…"), "git-compare", () => gitTools.select(n.workspaceId, layout.path)));
  if (n.kind === "Configuration" && projects.isConfiguration(n))
    extra.push(command(tr("Настроить поддержку…"), "shield-check", () => supportEditor.open()));
  else if (n.supportId) extra.push(command(tr("Правила поддержки"), "shield-check", () => supportEditor.open(n.supportId)));
  if (classic && extra.length) line();
  items.push(...extra);
  return items;
}

async function invokeTreeItem(item) {
  if (!item || item.disabled) return;
  $("context").hidden = true;
  tree.focus({preventScroll:true});
  try { await item.run(); }
  catch (err) { status(err.message, true); }
}

window.runTreeCommand = async id => {
  const n = treeSelection();
  if (!n || n.project || !rows.some(row => row.n === n)) return;
  projects.focus(n);
  try {
    // F9 先等本次选择打开对象，否则递增 treeRequest 会取消打开。
    const opening = openingBranch;
    if (id === "treeCopy" && opening?.serial === treeRequest && opening.n === n) {
      await opening.ready;
      if (openingBranch !== opening || treeSelection() !== n) return;
    }
    const request = ++treeRequest;
    if (branch(n) && !n.children) await bslContext.expandMetadata(n);
    if (request !== treeRequest || treeSelection() !== n ||
        tree.ownerDocument.activeElement !== tree && !tree.ownerDocument.activeElement?.closest("#context .treeOptions")) return;
    const items = treeMenu(n).flatMap(item => item?.children || item).filter(Boolean);
    if (id === "treeAdd" && !items.some(i => i.primary)) {
      const choice = metadataTools.additions(n).at(-1);
      if (choice) return invokeTreeItem(choice);
    }
    const item = items.find(i => i.id === id || id === "treeAdd" && i.primary);
    if (item) return invokeTreeItem(item);
    if (id === "treeEdit" && n.kind !== "group") return await choose(n);
    if (id === "treeProperties" && n.kind !== "group" && !documentKinds.includes(n.kind))
      return await (n.owner ? choose(n) : show(n, "object"));
  } catch (err) { status(err.message, true); }
};

function showTreeMenu(n, e) {
  const menu = $("context");
  const doc = tree.ownerDocument;
  if (menu.ownerDocument !== doc) doc.body.append(menu);
  const { innerWidth, innerHeight } = doc.defaultView;
  const main = document.createElement("div");
  main.className = "treeOptions";
  menu.replaceChildren(main);
  let trigger, popup;
  function hide() {
    trigger?.setAttribute("aria-expanded", "false");
    popup?.remove();
    trigger = popup = null;
  }
  function render(parent, items) {
    for (const item of items) {
      if (!item) {
        parent.append(document.createElement("hr"));
        continue;
      }
      const b = document.createElement("button");
      b.disabled = !!item.disabled;
      b.setAttribute("role", "menuitem");
      const hint = item.shortcut || !item.noHint && [item.primary && ideSettings.hint("treeAdd"), ideSettings.hint(item.id)].filter(Boolean).join(" / ");
      b.innerHTML = (item.glyph ? icon(item.glyph) : "<i></i>") + "<span>" + esc(item.label) + "</span>" +
        (hint ? '<small aria-hidden="true">' + esc(hint) + '</small>' : "");
      if (item.id) b.dataset.command = item.id;
      if (item.id === (n.top ? "treeEdit" : "treeProperties")) b.className = "defaultAction";
      parent.append(b);
      if (!item.children) {
        if (parent === main) b.onpointerenter = hide;
        b.onclick = () => invokeTreeItem(item);
        continue;
      }
      b.dataset.submenu = item.name;
      b.setAttribute("aria-haspopup", "menu");
      b.setAttribute("aria-expanded", "false");
      b.insertAdjacentHTML("beforeend", icon("chevron-right", "submenuArrow"));
      function showSubmenu() {
        if (trigger === b) return;
        hide();
        trigger = b;
        b.setAttribute("aria-expanded", "true");
        popup = document.createElement("div");
        popup.setAttribute("role", "menu");
        popup.className = "treeOptions";
        popup.onkeydown = keydown;
        render(popup, item.children);
        menu.append(popup);
        const rect = b.getBoundingClientRect();
        const x = rect.right + popup.offsetWidth < innerWidth - 4 ? rect.right : rect.left - popup.offsetWidth;
        popup.style.left = Math.max(4, x) + "px";
        popup.style.top = Math.max(4, Math.min(rect.top - 5, innerHeight - popup.offsetHeight - 4)) + "px";
      }
      b.onpointerenter = showSubmenu;
      b.onclick = () => { showSubmenu(); popup.querySelector("button:enabled")?.focus(); };
    }
  }
  render(main, treeMenu(n));
  if (!main.children.length) return;
  main.onscroll = hide;
  menu.hidden = false;
  menu.style.left = Math.max(4, Math.min(e.clientX, innerWidth - menu.offsetWidth - 6)) + "px";
  menu.style.top = Math.max(4, Math.min(e.clientY, innerHeight - menu.offsetHeight - 6)) + "px";
  main.querySelector("button:enabled")?.focus({preventScroll:true});
  main.onkeydown = keydown;
  function keydown(event) {
    const button = event.target.closest("button");
    const parent = button?.parentNode;
    if (!parent) return;
    const key = event.key;
    if (key === "Escape" || key === "ArrowLeft" && parent === popup) {
      if (parent === popup) {
        menu.hidden = false;
        trigger.focus();
        hide();
      } else {
        menu.hidden = true;
        tree.focus({preventScroll:true});
      }
    } else if (key === "ArrowRight" && button.dataset.submenu) {
      button.click();
    } else if (["ArrowUp","ArrowDown"].includes(key)) {
      if (parent === main) hide();
      const choices = [...parent.querySelectorAll("button:enabled")];
      choices[(choices.indexOf(button) + (key === "ArrowUp" ? -1 : 1) + choices.length) % choices.length].focus();
    } else return;
    event.preventDefault();
    event.stopPropagation();
  }
}
