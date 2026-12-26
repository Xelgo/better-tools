// The choice of subsystems for the navigator and the problem list: {names, children, parents, none}.
window.subsystemFilter = (() => {
  const empty = { names: [], children: true, parents: false, none: false };
  const noneLabel = tr("Не входящие в подсистемы");
  const active = (choice) => choice.none || choice.names.length > 0;
  const full = (name) => name.replaceAll(".", " › ");

  function ancestors(name) {
    const result = [];
    for (let end = name.lastIndexOf("."); end > 0; end = name.lastIndexOf(".", end - 1)) result.push(name.slice(0, end));
    return result;
  }

  // Only kinds that a subsystem can hold: a language or a numerator would otherwise always be "outside".
  function outside(list, project) {
    const kinds = new Set(project.schema.subsystemKinds.map((item) => item.kind));
    const inside = new Set(list.flatMap((item) => item.ownPaths));
    const result = [];
    function visit(n) {
      if (n.top) {
        if (kinds.has(n.kind) && !inside.has(n.path)) result.push(n.path);
      } else if (n.kind === "group") n.children?.forEach(visit);
    }
    project.children.forEach(visit);
    return result;
  }

  /** Paths of the chosen objects, or null when nothing is chosen and the tree stays full. */
  function paths(list, choice, project) {
    if (!active(choice)) return null;
    const byName = new Map(list.map((item) => [item.name, item]));
    const result = new Set(choice.none ? outside(list, project) : []);
    const add = (items) => items?.forEach((path) => result.add(path));
    for (const name of choice.names) {
      const item = byName.get(name);
      add(choice.children ? item?.paths : item?.ownPaths);
      if (choice.parents) for (const parent of ancestors(name)) add(byName.get(parent)?.ownPaths);
    }
    return result;
  }

  /** The same choice without the subsystems that are no longer in the project. */
  function existing(list, choice) {
    const names = new Set(list.map((item) => item.name));
    return { ...choice, names: choice.names.filter((name) => names.has(name)) };
  }

  function label({ names, none }) {
    if (!names.length) return noneLabel;
    return (names.length === 1 ? full(names[0]) : tr("Подсистемы · {length}", { length: (names.length) + "" })) + (none ? tr(" и не входящие") : "");
  }

  function title(choice) {
    const lines = choice.names.map(full);
    if (choice.names.length && choice.children) lines.push(tr("Включая объекты подчинённых подсистем"));
    if (choice.names.length && choice.parents) lines.push(tr("Включая объекты родительских подсистем"));
    if (choice.none) lines.push(noneLabel);
    return lines.join("\n");
  }

  const dialog = $("subDialog"),
    tree = $("subList"),
    search = $("subSearch");
  let request, project, list, apply;
  let roots = [], rows = [], byName = new Map();
  let chosen = new Set(), open = new Set(), folds = new Map();
  let query = "", current;

  const read = () => ({
    names: list.map((item) => item.name).filter((name) => chosen.has(name)),
    children: $("subChildren").checked,
    parents: $("subParents").checked,
    none: $("subNone").checked,
  });

  function build(items) {
    list = items;
    roots = [];
    byName = new Map(items.map((item) => [item.name, {
      item, name: item.name, label: item.name.slice(item.name.lastIndexOf(".") + 1), children: [],
    }]));
    for (const node of byName.values()) {
      node.parent = byName.get(ancestors(node.name)[0]);
      (node.parent?.children ?? roots).push(node);
    }
    chosen = new Set([...chosen].filter((name) => byName.has(name)));
    $("subNoneCount").textContent = outside(items, project).length;
    $("applySub").disabled = false;
    find();
  }

  function find() {
    const next = normalized(search.value);
    if (next !== query) folds = new Map();
    query = next;
    function match(node) {
      node.hit = !!query && normalized(node.label).includes(query);
      node.below = node.children.filter(match).length > 0;
      return node.hit || node.below;
    }
    roots.forEach(match);
    paint();
  }

  function paint() {
    rows = [];
    function append(node, depth, whole) {
      if (query && !whole && !node.hit && !node.below) return;
      const unfolded = query ? folds.get(node.name) ?? node.below : open.has(node.name);
      rows.push({ node, depth, unfolded });
      // A match without matches inside opens its whole branch, otherwise only the matches are listed.
      if (unfolded) for (const child of node.children) append(child, depth + 1, whole || (node.hit && !node.below));
    }
    for (const node of roots) append(node, 0, false);
    const nested = $("subChildren").checked;
    tree.innerHTML = rows.map(({ node, depth, unfolded }, i) =>
      '<div role="treeitem" id="subRow' + i + '" class="subRow" data-i="' + i + '" aria-level="' + (depth + 1) + '"' +
      (node.children.length ? ' aria-expanded="' + unfolded + '"' : "") +
      ' style="--depth:' + depth + '" title="' + esc(full(node.name)) + '"><span class="arrow">' +
      (node.children.length ? icon(unfolded ? "chevron-down" : "chevron-right") : "") +
      '</span><input type="checkbox" tabindex="-1" aria-hidden="true"><span>' +
      (node.hit ? highlightMatch(node.label, query) : esc(node.label)) +
      "</span><small>" + (nested ? node.item.paths : node.item.ownPaths).length + "</small></div>",
    ).join("") || "<p>" + (list.length ? tr("Подсистемы не найдены") : tr("Нет подсистем")) + "</p>";
    mark();
    move(Math.max(0, rows.findIndex((row) => row.node.name === current)), false);
  }

  // A parent shows the third state for marks below it, so that they are visible in a folded branch.
  function mark() {
    const partial = new Set([...chosen].flatMap(ancestors));
    for (const [i, { node }] of rows.entries()) {
      const row = tree.children[i], input = row.querySelector("input");
      input.checked = chosen.has(node.name);
      input.indeterminate = !input.checked && partial.has(node.name);
      row.setAttribute("aria-checked", input.indeterminate ? "mixed" : String(input.checked));
    }
  }

  function move(index, reveal = true) {
    tree.querySelector(".current")?.classList.remove("current");
    const row = rows[index] && tree.children[index];
    if (!row) return tree.removeAttribute("aria-activedescendant");
    current = rows[index].node.name;
    row.classList.add("current");
    tree.setAttribute("aria-activedescendant", row.id);
    if (reveal) row.scrollIntoView({ block: "nearest" });
  }

  function toggle(node) {
    if (!chosen.delete(node.name)) chosen.add(node.name);
    mark();
  }

  function fold({ node, unfolded }) {
    if (query) folds.set(node.name, !unfolded);
    else if (unfolded) open.delete(node.name);
    else open.add(node.name);
    paint();
  }

  tree.onclick = (e) => {
    const index = Number(e.target.closest(".subRow")?.dataset.i ?? -1);
    if (index < 0) return;
    // The check box is replaced when a row is folded, the keyboard stays with the tree.
    tree.focus({ preventScroll: true });
    move(index, false);
    if (e.target.closest(".arrow") && rows[index].node.children.length) fold(rows[index]);
    else toggle(rows[index].node);
  };
  tree.onkeydown = (e) => {
    const index = rows.findIndex((row) => row.node.name === current);
    if (index < 0 || e.ctrlKey || e.altKey || e.metaKey) return;
    const { node, unfolded } = rows[index];
    switch (e.key) {
      case "ArrowDown": move(Math.min(index + 1, rows.length - 1)); break;
      case "ArrowUp": move(Math.max(index - 1, 0)); break;
      case "Home": move(0); break;
      case "End": move(rows.length - 1); break;
      case "ArrowRight":
        if (node.children.length && !unfolded) fold(rows[index]);
        else if (unfolded) move(index + 1);
        break;
      case "ArrowLeft":
        if (unfolded) fold(rows[index]);
        else if (node.parent) move(rows.findIndex((row) => row.node === node.parent));
        break;
      case "Enter": case " ":
        if (!e.repeat) toggle(node);
        break;
      default: return;
    }
    e.preventDefault();
  };
  search.oninput = () => { if (list) find(); };
  search.onkeydown = (e) => {
    if (e.key !== "ArrowDown") return;
    e.preventDefault();
    tree.focus();
  };
  $("subChildren").onchange = () => { if (list) paint(); };
  $("closeSub").onclick = $("cancelSub").onclick = () => dialog.close();
  $("resetSub").onclick = () => {
    chosen.clear();
    $("subNone").checked = false;
    mark();
  };
  function finish(choice) {
    dialog.close();
    // The project could be removed, or the debugger could open a module of another one, while the dialog was open.
    if (projects.forPath(project.cfg.path) === project && configuration === project.cfg) apply(choice, paths(list, choice, project));
  }
  $("applySub").onclick = () => finish(read());
  $("offSub").onclick = () =>
    finish({ ...empty, children: $("subChildren").checked, parents: $("subParents").checked });
  window.addEventListener("subsystemsChanged", ({ detail }) => {
    if (!dialog.open || project.cfg.path !== detail.path) return;
    // An answer that was asked for earlier is out of date.
    request = null;
    build(detail.list);
  });

  async function pick(choice, done) {
    project = projects.forPath(configuration.path);
    const reading = request = window.getSubsystems(project.cfg.path);
    apply = done;
    list = current = undefined;
    rows = [];
    chosen = new Set(choice.names);
    open = new Set(choice.names.flatMap(ancestors));
    search.value = "";
    $("subChildren").checked = choice.children;
    $("subParents").checked = choice.parents;
    $("subNone").checked = choice.none;
    $("subNoneCount").textContent = "";
    $("offSub").disabled = !active(choice);
    $("applySub").disabled = true;
    tree.textContent = tr("Чтение подсистем…");
    dialog.showModal();
    try {
      const items = await reading;
      if (reading !== request) return;
      build(items);
      if (rows.length) {
        const first = rows.findIndex((row) => chosen.has(row.node.name));
        move(Math.max(0, first));
      }
    } catch (e) {
      if (reading === request) tree.textContent = e.message;
    }
  }

  return { empty, active, paths, existing, label, title, pick };
})();
