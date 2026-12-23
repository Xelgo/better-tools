function treeSelection() {
  return selected && isInlineModule(selected) ? selected.parent : selected;
}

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
    if (n.kind === "group" && !metadataTools.canCreate(n)) return;
    const request = ++treeRequest;
    selected = n;
    try {
      if (n.kind!=="Configuration" && (branch(n) || n.kind === "CommonModule") && !n.children) await expand(n);
      if (request !== treeRequest) return;
      paint();
      const menu = $("context");
      menu.replaceChildren();
      function action(label, glyph, fn, shortcut) {
        const b = document.createElement("button");
        b.innerHTML = icon(glyph) + esc(label);
        if (shortcut) b.insertAdjacentHTML("beforeend", '<small aria-hidden="true">' + esc(shortcut) + '</small>');
        b.onclick = () => {
          menu.hidden = true;
          fn();
        };
        menu.append(b);
      }
      if (isForm(n)) action("Открыть форму", n, () => choose(n));
      if (metadataTools.canCreate(n)) metadataTools.actions(n,action);
      const original = projects.originalAction(n);
      if (original) action(...original);
      if (projects.borrowTargets(n).length)
        action("Добавить в расширение", "file-plus", () => projects.borrow(n), "Alt+Shift+F2");
      // The tree has no row for the code of a common module, so its commands are here.
      const code = n.kind === "CommonModule" && n.children.find(c => c.kind === "bsl");
      if (code && projects.borrowTargets(code).length)
        action("Добавить модуль в расширение", "file-plus", () => projects.borrow(code));
      const removeForm = attributeRemoval.formAction(n);
      if (removeForm) {
        const [label, glyph, remove, , shortcut] = removeForm;
        action(label, glyph, () => {
          // The dialog restores focus to the element that was focused when it opened.
          tree.focus({preventScroll:true});
          remove();
        }, shortcut);
      }
      if (attributeRemoval.object(n)) action("Удалить объект…", "trash-2", () => attributeRemoval.fromTree(n));
      if (attributeRemoval.available(n)) action("Удалить реквизит…", "trash-2", () => attributeRemoval.fromTree(n));
      if (n.kind !== "group") {
        if (!documentKinds.includes(n.kind))
          action("Свойства", "list", () => (n.owner ? choose(n) : show(n, "object")));
        else action("Открыть", n, () => choose(n));
        if(n.kind==="Role") action("Права роли",n,()=>choose(n));
        const data = n.children?.find(c => ["predefined","exchange","xdto"].includes(c.kind));
        if (data) action(data.label, data, () => choose(data));
        const schema = n.children?.find(c => c.kind === "dcs");
        if (schema) action("Открыть СКД", schema, () => choose(schema));
        const sheet = n.children?.find(c=>c.kind==="sheet" || templateModes.includes(c.kind));
        if (sheet) action("Открыть макет",sheet,()=>choose(sheet));
        for (const c of n.children || [])
          if (c.kind === "bsl") action(c.label, c, () => choose(c));
        if (n.path?.endsWith(".xml") && (n.kind !== "xml" || n.parent?.kind === "ScheduledJob") && n.exists !== false)
          action("Исходный XML", { kind: "xml" }, () => show(n, "xml"));
        if (n.path && !n.owner && projects.forPath(n.path)?.project?.gitRoot)
          action("Сравнить или заменить из Git…", "git-compare", () => gitTools.select(n.workspaceId, n.path));
        if (code && projects.forPath(code.path)?.project?.gitRoot)
          action("Сравнить или заменить модуль из Git…", "git-compare", () => gitTools.select(n.workspaceId, code.path));
        if (n.supportId) action("Правила поддержки", "shield-check", () => supportEditor.open(n.supportId));
      }
      menu.hidden = false;
      menu.style.left = Math.max(0, Math.min(e.clientX, innerWidth - menu.offsetWidth - 8)) + "px";
      menu.style.top = Math.max(0, Math.min(e.clientY, innerHeight - menu.offsetHeight - 8)) + "px";
    } catch (err) {
      status(err.message, true);
    }
  };
  document.addEventListener("pointerdown", (e) => {
    if (!e.target.closest("#context")) $("context").hidden = true;
  });
  let pickerRequest,
    chosenSubsystems = [];
  function setSubsystems(list) {
    chosenSubsystems = list;
    subsystemPaths = list.length ? new Set(list.flatMap((x) => x.paths)) : null;
    $("clearSub").hidden = !list.length;
    $("clearSub").innerHTML =
      icon("filter") +
      esc(list.length === 1 ? list[0].name : "Подсистемы · " + list.length) +
      icon("x");
    $("total").textContent =
      (subsystemPaths?.size ?? configuration.count).toLocaleString("ru") + " объектов метаданных";
    paint();
  }
  window.clearSubsystems = () => setSubsystems([]);
  $("clearSub").onclick = window.clearSubsystems;
  const catalogs=new Map();
  window.getSubsystems = (path=configuration.path) => {
    if (!catalogs.has(path)) {
      const request = api("subsystems",path);
      catalogs.set(path, request);
      request.catch(() => { if (catalogs.get(path) === request) catalogs.delete(path); });
    }
    return catalogs.get(path);
  };
  window.refreshSubsystems = async (path) => {
    // 同一对象可能被多个父子子系统引用，保存后按名称重新解析整个项目的选择。
    if (!catalogs.delete(path)) return;
    const request = window.getSubsystems(path);
    try {
      const list = await request;
      if (catalogs.get(path) !== request) return;
      if (configuration?.path === path && chosenSubsystems.length)
        setSubsystems(list.filter(s => chosenSubsystems.some(old => old.name === s.name)));
      window.dispatchEvent(new CustomEvent("subsystemsChanged", {detail: {path, list}}));
    } catch (err) {
      status(err.message, true);
    }
  };
  $("subsystems").onclick = () => window.pickSubsystems(chosenSubsystems, setSubsystems);
  window.pickSubsystems = async (selection, apply) => {
    const request = pickerRequest = window.getSubsystems();
    let subsystemList;
    $("applySub").onclick = () => {
      apply([...document.querySelectorAll("#subList input:checked")].map(el => subsystemList[+el.value]));
      $("subDialog").close();
    };
    $("subSearch").value = "";
    $("subList").textContent = "Чтение подсистем…";
    $("applySub").disabled = true;
    $("subDialog").showModal();
    try {
      const result = await request;
      if (request !== pickerRequest) return;
      subsystemList = result;
      $("subList").innerHTML =
        subsystemList
          .map(
            (s, i) =>
              '<label><input type="checkbox" value="' +
              i +
              '" ' +
              (selection.some(old => old.name === s.name) ? "checked" : "") +
              "><span>" +
              esc(s.name.replaceAll(".", " › ")) +
              "</span><small>" +
              s.paths.length +
              "</small></label>",
          )
          .join("") || "Нет подсистем";
      $("applySub").disabled = false;
      $("subSearch").oninput();
    } catch (e) {
      if (request === pickerRequest) $("subList").textContent = e.message;
    }
  };
  $("subSearch").oninput = () => {
    for (const el of $("subList").children)
      el.hidden = !normalized(el.textContent).includes(normalized($("subSearch").value));
  };
  $("cancelSub").onclick = () => $("subDialog").close();
  $("resetSub").onclick = () =>
    document.querySelectorAll("#subList input").forEach((el) => (el.checked = false));
  tree.onclick = (e) => {
    const row = e.target.closest(".row");
    if (row && e.target.closest(".removeProject")) return projects.detach(rows[+row.dataset.i].n);
    if (row)
      choose(rows[+row.dataset.i].n, !!e.target.closest(".arrow"), !!e.target.closest(".source"));
  };
  tree.onkeydown = (e) => {
    if (!rows.length || e.target.closest("button")) return;
    const current = treeSelection();
    const focusIndex = Math.max(
      0,
      rows.findIndex((r) => r.n === current),
    );
    const n = rows[focusIndex].n;
    const own = selected === n || (current === n && n.kind === "CommonModule");
    if (own && projects.borrowShortcut(e, selected)) return;
    if (e.key === "Delete" && !e.repeat && own &&
        (attributeRemoval.available(n) || attributeRemoval.object(n) || attributeRemoval.formAction(n))) {
      e.preventDefault();
      e.stopPropagation();
      attributeRemoval.fromTree(n);
      return;
    }
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      choose(n);
      return;
    }
    if (!e.key.startsWith("Arrow")) return;
    e.preventDefault();
    if (e.key === "ArrowRight" && branch(n) && !rows[focusIndex].open) return choose(n, true);
    if (e.key === "ArrowLeft" && branch(n) && rows[focusIndex].open) return choose(n, true);
    const idx =
      e.key === "ArrowLeft"
        ? rows.findIndex((r) => r.n === n.parent)
        : focusIndex + (e.key === "ArrowUp" ? -1 : 1);
    if (rows[idx]) {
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
    function fold(n) {
      n.open = false;
      n.children?.forEach(fold);
    }
    projects.nodes.forEach(fold);
    clearSearch();
  };
};
