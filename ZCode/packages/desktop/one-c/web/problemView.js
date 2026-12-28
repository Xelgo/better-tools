window.moduleInfo = (() => {
  function objectPath(path, project) {
    const parts = path.slice(project.project.prefix.length).split("/");
    if (project.project.kind === "external" || parts[0] === "Ext" || parts.length === 1) return project.cfg.path;
    return project.project.prefix + parts[0] + "/" + parts[1].replace(/\.xml$/i, "") + ".xml";
  }
  function describe(path) {
    const project = projects.forPath(path);
    const { prefix } = project.project;
    const parts = path.slice(prefix.length).split("/");
    const object = objectPath(path, project);
    const cfg = object === project.cfg.path;
    const kind = cfg ? project.cfg.kind : project.schema.folders[parts[0]];
    const objectName = cfg
      ? tr(kindNames[kind]) + "." + project.cfg.label
      : (tr(project.schema.kinds[kind]) || parts[0]) + "." + parts[1].replace(/\.xml$/i, "");
    const stem = parts.at(-1).replace(/\.bsl$/i, "");
    const form = parts.at(-2) === "Form";
    const module = form ? tr("Модуль формы") : tr(project.schema.moduleLabels[stem]) || stem;
    const start = project.project.kind === "external" ? 1 : cfg ? 0 : 2;
    const nested = parts.slice(start, parts.indexOf("Ext", start));
    const moduleName =
      nested.length >= 2 ? module + " · " + nested.filter((_, i) => i % 2).join(".") : module;
    return { path, project, object, kind, objectName, moduleName };
  }
  return { objectPath, describe };
})();

// The view only projects accepted reports. Selection and filters never change Monaco markers.
window.createProblemView = function createProblemView(reports, navigate, changed) {
  const { levels, types } = problemRules;
  const list = $("problemList");
  const dialog = $("problemDialog");
  const form = $("problemSettings");
  const search = $("problemSearch");
  const rowHeight = 25;
  const compare = new Intl.Collator("ru", { numeric: true });
  const scopes = Object.fromEntries(
    [...form.elements.scope].map((input) => [input.value, input.parentNode.textContent]),
  );
  const defaults = () => ({
    scope: "project",
    all: false,
    config: true,
    quick: false,
    levels: new Set(Object.keys(levels)),
    types: new Set(Object.keys(types)),
    subsystems: subsystemFilter.empty,
    paths: null,
  });
  let filters = defaults(),
    draftSubsystems,
    draftPaths,
    grouped = true;
  let rows = [],
    roots = new Map(),
    total = 0;
  const open = new Map();
  window.addEventListener("subsystemsChanged", ({detail: {path, list}}) => {
    const project = projects.forPath(path);
    if (dialog.open && draftPaths && configuration?.path === path) {
      draftSubsystems = subsystemFilter.existing(list, draftSubsystems);
      draftPaths = subsystemFilter.paths(list, draftSubsystems, project);
      refreshForm();
    }
    if (filters.project !== path || !filters.paths) return;
    filters.subsystems = subsystemFilter.existing(list, filters.subsystems);
    filters.paths = subsystemFilter.paths(list, filters.subsystems, project);
    if (scope() === "subsystems") changed();
  });
  let expandAll;

  function options(id, group, choices) {
    $(id).innerHTML = Object.entries(choices)
      .map(
        ([key, labels]) =>
          '<label><input type="checkbox" name="' +
          group +
          '" value="' +
          key +
          '">' +
          icon(labels.at(-1), "rule-" + key) +
          labels[0] +
          "</label>",
      )
      .join("");
  }
  function refreshForm() {
    $("problemChoices").disabled = $("problemAll").checked;
    const subs = form.elements.scope.value === "subsystems" && !$("problemAll").checked;
    const button = $("problemSubsystems");
    button.disabled = !subs || !configuration;
    button.textContent = draftPaths ? subsystemFilter.label(draftSubsystems) : tr("Выбрать подсистемы");
    button.title = subsystemFilter.title(draftSubsystems);
    $("problemApply").disabled = subs && !draftPaths;
  }
  function fill(settings) {
    form.elements.scope.value = settings.scope;
    $("problemAll").checked = settings.all;
    $("problemConfigErrors").checked = settings.config;
    $("problemQuick").checked = settings.quick;
    for (const name of ["levels", "types"])
      for (const input of form.elements[name]) input.checked = settings[name].has(input.value);
    const same = configuration && settings.project === configuration.path;
    draftSubsystems = same ? settings.subsystems : subsystemFilter.empty;
    draftPaths = same ? settings.paths : null;
    refreshForm();
  }
  $("problemFilter").onclick = () => {
    if (!$("problemLevels").childElementCount) {
      options("problemLevels", "levels", levels);
      options("problemTypes", "types", types);
    }
    fill(filters);
    dialog.showModal();
  };
  $("problemDismiss").onclick = $("problemCancel").onclick = () => dialog.close();
  $("problemDefaults").onclick = () => fill(defaults());
  $("problemSubsystems").onclick = () =>
    void subsystemFilter.pick(draftSubsystems, (choice, paths) => {
      draftSubsystems = choice;
      draftPaths = paths;
      refreshForm();
    });
  form.onchange = refreshForm;
  form.onsubmit = (event) => {
    event.preventDefault();
    // Disabled controls retain their selections while "Показывать все" is on.
    const checked = (name) =>
      new Set([...form.elements[name]].filter((el) => el.checked).map((el) => el.value));
    filters = {
      scope: form.elements.scope.value,
      all: $("problemAll").checked,
      quick: $("problemQuick").checked,
      config: $("problemConfigErrors").checked,
      levels: checked("levels"),
      types: checked("types"),
      project: configuration?.path,
      subsystems: draftSubsystems,
      paths: draftPaths,
    };
    const extra =
      filters.quick ||
      (!filters.all &&
        (!filters.config ||
          filters.levels.size !== Object.keys(levels).length ||
          filters.types.size !== Object.keys(types).length));
    $("problemFilter").classList.toggle(
      "pressed",
      extra || filters.all || filters.scope !== "project",
    );
    $("problemScope").textContent =
      (filters.all ? tr("Показывать все") : scopes[filters.scope]) + (extra ? " •" : "");
    dialog.close();
    list.scrollTop = 0;
    changed();
  };

  function scope() {
    return filters.all ? "all" : filters.scope;
  }
  const { objectPath, describe } = moduleInfo;
  function inScope(report) {
    const mode = scope();
    if (mode === "all") return true;
    if (!configuration || report.project.cfg.path !== configuration.path) return false;
    if (mode === "project") return true;
    if (mode === "subsystems")
      return filters.project === configuration.path && !!filters.paths?.has(report.object);
    const path = selected?.path || selected?.owner;
    if (!path || projects.forPath(path) !== report.project) return false;
    if (mode === "object") return report.object === objectPath(path, report.project);
    if (report.metadata) return objectPath(path, report.project) === report.object;
    if (path.endsWith(".bsl")) return report.path === path;
    if (path === configuration.path) return report.object === path;
    return report.path.startsWith(path.replace(/\.xml$/i, "/"));
  }

  function branch(parent, key, name, kind, type) {
    const map = parent ? parent.children : roots;
    if (!map.has(key))
      map.set(key, {
        id: (parent?.id || "") + "|" + key,
        key,
        name,
        kind,
        type,
        children: new Map(),
        count: 0,
      });
    const node = map.get(key);
    node.count++;
    return node;
  }
  function glyph(row) {
    if (row.kind === "metadata") return icon("list-checks");
    if (row.kind === "level") return icon(levels[row.key][2], "rule-" + row.key);
    if (row.kind === "object") return nodeIcon({ kind: row.type || "Object" });
    if (row.kind === "project") return nodeIcon(row.type, "projectIcon");
    return nodeIcon("bsl");
  }
  function render(empty, additions) {
    // A disk scan usually appends modules. Rebuild after edits or a change of filters.
    if (!additions) {
      roots = new Map();
      total = 0;
    }
    const query = search.value.trim().toLowerCase();
    for (const report of additions || [...reports.values(), ...objectCheck.results.values()]) {
      if (!report.items.length) continue;
      if (!inScope(report)) continue;
      const { project, object, objectName, moduleName, path } = report;
      const match =
        !query ||
        [project.label, objectName, moduleName, path].some((s) => s.toLowerCase().includes(query));
      for (const row of report.items) {
        if (filters.quick && !row.quickFix) continue;
        if (
          !filters.all &&
          (!filters.levels.has(row.level) ||
            !filters.types.has(row.type) ||
            (!filters.config && row.severity === 1))
        )
          continue;
        if (!match && !row.search.includes(query)) continue;
        total++;
        let parent = branch(null, project.workspaceId, project.label, "project", project.type);
        if (grouped) parent = branch(parent, row.level, levels[row.level][1], "level");
        parent = branch(parent, object, objectName, "object", report.kind);
        const mod = branch(parent, path, moduleName, report.metadata ? "metadata" : "module");
        (mod.items ??= []).push(row);
        mod.path = path;
      }
    }
    $("problemTotal").textContent = total.toLocaleString(document.documentElement.lang);
    $("problemFold").disabled = !total;
    if (!total) {
      rows = [];
      const p = document.createElement("p");
      p.textContent =
        scope() === "subsystems" && (filters.project !== configuration?.path || !filters.paths)
          ? tr("Выберите подсистемы текущего проекта в настройках отбора")
          : empty;
      list.replaceChildren(p);
      return;
    }
    flatten();
  }
  const order = Object.keys(levels);
  function flatten() {
    rows = [];
    function visit(children, depth) {
      const sorted = [...children.values()].sort((a, b) =>
        a.kind === "level"
          ? order.indexOf(a.key) - order.indexOf(b.key)
          : compare.compare(a.name, b.name),
      );
      for (const node of sorted) {
        node.depth = depth;
        node.expanded =
          open.get(node.id) ??
          expandAll ??
          (node.kind === "project" ||
            node.kind === "level" ||
            total <= 100 ||
            !!search.value.trim());
        rows.push(node);
        if (!node.expanded) continue;
        if (!node.items) visit(node.children, depth + 1);
        else for (const item of node.items) rows.push({ item, path: node.path, depth: depth + 1 });
      }
    }
    visit(roots, 0);
    const collapsed = rows.every((row) => row.kind === "project" && !row.expanded);
    const fold = $("problemFold");
    fold.title = collapsed ? tr("Развернуть всё") : tr("Свернуть всё");
    fold.innerHTML = icon(collapsed ? "chevrons-up-down" : "list-collapse");
    paintRows();
  }

  function buttonFor(row, index) {
    const button = document.createElement("button");
    button.dataset.index = index;
    button.style.setProperty("--indent", row.depth);
    if (row.item) {
      const item = row.item;
      const pos = item.metadata ? item.moduleLine || item.line || "" : item.startLineNumber + ":" + item.startColumn;
      button.className = "problemEntry";
      button.title = [
        item.message,
        item.metadata ? [tr("Проверка объекта"), item.element].filter(Boolean).join(" · ") :
          levels[item.level][0] + " · " + types[item.type][0],
        (item.module || item.path || row.path) + " · " + pos,
        item.code,
      ].join("\n");
      button.innerHTML =
        "<span>" +
        icon(levels[item.level][2], "rule-" + item.level) +
        (item.quickFix ? icon("lightbulb", "fixIcon") : "") +
        "<span>" +
        esc(item.message) +
        "</span></span><span>" +
        pos +
        "</span><span>" +
        esc(item.code) +
        "</span>";
      button.onclick = () => navigate(row.path, item);
    } else {
      button.className = "problemBranch " + row.kind;
      button.title = row.path || row.name;
      button.setAttribute("aria-expanded", row.expanded);
      button.innerHTML =
        icon(row.expanded ? "chevron-down" : "chevron-right", "disclosure") +
        glyph(row) +
        "<span>" +
        esc(row.name) +
        "</span><small>(" +
        row.count +
        ")</small>";
      button.onclick = () => {
        open.set(row.id, !row.expanded);
        flatten();
        focus(index);
      };
    }
    return button;
  }
  function focus(index) {
    list.querySelector('[data-index="' + index + '"]')?.focus({ preventScroll: true });
  }
  let visibleRows, windowStart, windowEnd;
  function paintRows() {
    if (!rows.length || !list.clientHeight) return;
    const top = Math.min(list.scrollTop, Math.max(0, rows.length * rowHeight - list.clientHeight));
    const first = Math.max(0, Math.floor(top / rowHeight) - 12);
    const last = Math.min(rows.length, Math.ceil((top + list.clientHeight) / rowHeight) + 12);
    if (visibleRows === rows && first === windowStart && last === windowEnd) return;
    visibleRows = rows;
    windowStart = first;
    windowEnd = last;
    const spacer = (n) => {
      const div = document.createElement("div");
      div.style.height = n * rowHeight + "px";
      return div;
    };
    const focused = list.contains(document.activeElement)
      ? document.activeElement.dataset.index
      : null;
    const fragment = document.createDocumentFragment();
    fragment.append(spacer(first));
    for (let i = first; i < last; i++) fragment.append(buttonFor(rows[i], i));
    fragment.append(spacer(rows.length - last));
    list.replaceChildren(fragment);
    if (focused != null) focus(focused);
  }
  list.onkeydown = (e) => {
    if (!e.target.matches("button")) return;
    const index = Number(e.target.dataset.index);
    const row = rows[index];
    let next = index;
    if (e.key === "ArrowDown") next++;
    else if (e.key === "ArrowUp") next--;
    else if (e.key === "ArrowRight" && row.kind) {
      if (!row.expanded) return e.target.click();
      next++;
    } else if (e.key === "ArrowLeft") {
      if (row.expanded) return e.target.click();
      if (!row.depth) return;
      while (next > 0 && rows[next].depth >= row.depth) next--;
    } else return;
    e.preventDefault();
    if (next < 0 || next >= rows.length) return;
    if (next * rowHeight < list.scrollTop) list.scrollTop = next * rowHeight;
    if ((next + 1) * rowHeight > list.scrollTop + list.clientHeight)
      list.scrollTop = (next + 1) * rowHeight - list.clientHeight;
    paintRows();
    focus(next);
  };
  list.onscroll = paintRows;
  new ResizeObserver(() => {
    $("problems").style.setProperty(
      "--problem-scrollbar",
      list.offsetWidth - list.clientWidth + "px",
    );
    paintRows();
  }).observe(list);
  $("problemFold").onclick = () => {
    expandAll = rows.every((row) => row.kind === "project" && !row.expanded);
    open.clear();
    list.scrollTop = 0;
    flatten();
  };
  $("problemGroup").onclick = () => {
    grouped = !grouped;
    $("problemGroup").setAttribute("aria-pressed", grouped);
    list.scrollTop = 0;
    changed();
  };
  search.oninput = () => {
    list.scrollTop = 0;
    expandAll = undefined;
    open.clear();
    changed();
  };
  return { render, describe, scope };
};
