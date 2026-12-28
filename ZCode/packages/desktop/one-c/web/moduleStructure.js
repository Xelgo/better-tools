// Keep only the active module's committed methods. Editing and filtering reuse the same HEAD.
window.gitMethodFilter = (() => {
  const button = $("changedMethodsOnly");
  let baseline, stamps = {};

  button.onclick = () => {
    active.changedMethodsOnly = !active.changedMethodsOnly;
    paintPalette(active);
  };

  function methods(lines, outline) {
    return outline.routines.map(({ line, end }) => {
      let start = line - 1;
      while (start && /^\s*(?:&|\/\/)/.test(lines[start - 1])) start--;
      return { line, text: lines.slice(start, end).join("\n") };
    });
  }

  async function load(state) {
    const { project, path, request } = state;
    try {
      const { text } = await projects.post({ project, path, op: "moduleHead" }, "git", request.signal);
      if (baseline !== state) return;
      const lines = text.split("\n");
      const outline = bslOutline({
        getVersionId: () => 1, getLineCount: () => lines.length, getLineContent: n => lines[n - 1],
      });
      state.committed = new Map();
      for (const method of methods(lines, outline)) {
        state.committed.set(method.text, (state.committed.get(method.text) || 0) + 1);
      }
    } catch (error) {
      if (baseline !== state) return;
      state.message = error.message;
    }
    if (active?.changedMethodsOnly && active.model && !$("inspector").hidden) paintPalette(active);
  }

  function filter(tab) {
    const project = tab.mode === "bsl" && projects.forPath(tab.path)?.project;
    button.hidden = !project?.gitRoot;
    button.ariaPressed = String(!button.hidden && !!tab.changedMethodsOnly);
    if (button.ariaPressed !== "true") {
      baseline?.request.abort();
      baseline = undefined;
      return;
    }
    const { id, prefix, gitRoot: root } = project;
    const path = tab.path.slice(prefix.length);
    if (baseline?.project !== id || baseline.path !== path || baseline.root !== root || baseline.stamp !== stamps[root]) {
      baseline?.request.abort();
      baseline = { project: id, path, root, stamp: stamps[root], request: new AbortController() };
      void load(baseline);
    }
    if (!baseline.committed) return { message: baseline.message || tr("Проверяем изменения Git…") };
    const outline = bslOutline(tab.model);
    if (baseline.outline !== outline) {
      const remaining = new Map(baseline.committed);
      baseline.lines = new Set();
      for (const { line, text } of methods(tab.model.getLinesContent(), outline)) {
        const count = remaining.get(text);
        if (count) remaining.set(text, count - 1);
        else baseline.lines.add(line);
      }
      baseline.outline = outline;
    }
    return baseline;
  }

  function sync(next) {
    stamps = next;
    if (baseline && baseline.stamp !== stamps[baseline.root] && active?.changedMethodsOnly &&
        active.model && !$("inspector").hidden) paintPalette(active);
  }
  return { filter, sync };
})();

const symbolStyles = {
  [tr.mark("Область")]: "region",
  [tr.mark("Процедура")]: "procedure",
  [tr.mark("Функция")]: "function",
  [tr.mark("Переменная")]: "variable",
};

window.paintModuleStructure = function (t, arranged, query, changed) {
  const area = $("palette");
  const foldAll = $("foldMethods");
  if (changed?.message) {
    foldAll.hidden = true;
    area.textContent = changed.message;
    return;
  }
  const collapsed = query || changed ? new Set() : t.collapsed;
  const rows = [];
  function render(items, level, filtering) {
    return arranged(items).map((item) => {
      const region = item.kind === "Область";
      if (changed && !region && !changed.lines.has(item.line)) return "";
      const filterChildren = filtering && !normalized(item.name).includes(query);
      const content = item.children?.length && (!changed || region) ? render(item.children, level + 1, filterChildren) : "";
      if ((filterChildren || (changed && region)) && !content) return "";
      const index = rows.push(item) - 1;
      const type = symbolStyles[item.kind];
      const name = esc(item.name);
      const toggle = content
        ? '<button class="methodFold" data-fold="' + index + '">' + icon("chevron-right") + '</button>'
        : "";
      return `<div class="methodRow ${type}Row" style="--level:${level}">
        ${toggle}
        <button class="method ${type}" data-method="${index}" title="${esc(tr(item.kind))} ${name}"
          aria-label="${esc(tr("{kind} {name}, строка {line}", { kind: tr(item.kind), name: item.name, line: item.line }))}">
          ${nodeIcon("bsl-" + type)}<span>${name}</span><small>${item.line}</small>
        </button>
      </div>` + (content ? "<div>" + content + "</div>" : "");
    }).join("");
  }
  const empty = changed && !query ? tr("Нет изменённых методов") : tr("Нет совпадений");
  area.innerHTML = render(bslOutline(t.model).roots, 0, !!query) || `<p>${esc(empty)}</p>`;
  const toggles = [...area.querySelectorAll(".methodFold")];
  const topGroups = [...area.querySelectorAll(":scope > .methodRow > .methodFold")];
  const allClosed = () => topGroups.every((button) => collapsed.has(rows[button.dataset.fold].key));
  function syncToggle(button) {
    const item = rows[button.dataset.fold];
    const closed = collapsed.has(item.key);
    button.parentElement.nextElementSibling.hidden = closed;
    button.setAttribute("aria-expanded", String(!closed));
    button.title = closed ? tr("Развернуть {name}", { name: item.name }) : tr("Свернуть {name}", { name: item.name });
  }
  function syncToolbar() {
    const expand = allClosed();
    foldAll.hidden = !toggles.length;
    foldAll.title = expand ? tr("Развернуть все группы") : tr("Свернуть все группы");
    foldAll.innerHTML = icon(expand ? "unfold-vertical" : "fold-vertical");
  }
  toggles.forEach(syncToggle);
  syncToolbar();
  foldAll.onclick = () => {
    const close = !allClosed();
    collapsed.clear();
    for (const button of toggles) {
      if (close) collapsed.add(rows[button.dataset.fold].key);
      syncToggle(button);
    }
    syncToolbar();
  };
  area.onclick = (event) => {
    // 属性链接切换到已打开的模块时，原点击仍会冒泡到新面板。
    const button = event.target.closest("button[data-method], button[data-fold]");
    if (!button || !area.contains(button)) return;
    if (button.hasAttribute("data-fold")) {
      const key = rows[button.dataset.fold].key;
      if (!collapsed.delete(key)) collapsed.add(key);
      syncToggle(button);
      syncToolbar();
    } else {
      const item = rows[button.dataset.method];
      window.jumpLine(item.line, item.column);
    }
  };
};
