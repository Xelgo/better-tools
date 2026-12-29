// The review owns the file snapshot. Only the selection and the proposed name live in this dialog.
window.renameMetadataItem = async (tab, node) => {
  const dialog = $("renameAttribute"), project = projects.forPath(tab.path);
  if (dialog.open || !project) return;
  const owner = tab.doc.nodes[0], parent = tab.byId.get(node.parent);
  const objectRename = node === owner;
  const table = parent?.kind === "TabularSection" ? parent.name : "";
  const parts = [owner.kind, owner.name];
  if (table) parts.push("TabularSection", table);
  if (!objectRename) parts.push("Attribute", node.name);
  const body = { path: tab.path, fqn: parts.join("."), wizard: true, objectRename };
  $("renameHeading").textContent = objectRename ? tr("Переименование объекта") : tr("Переименование реквизита");
  const owned = path => objectRename && (path === tab.path || path?.startsWith(tab.path.slice(0, -4) + "/"));
  const input = $("renameNew"), apply = $("renameApply"), list = $("renameList"), preview = $("renamePreview");
  const message = $("renameStatus"), error = $("renameError");
  const controller = new AbortController(), { signal } = controller;
  const review = args => metadataTools.post("attribute-rename-review", { ...body, ...args }, null, signal);
  const skip = $("renameSkip"), restrictions = $("renameRestrictions");
  restrictions.hidden = true;
  const changes = [], attention = [], selected = new Set(), touched = new Set(), suggested = new Set();
  const size = 80;
  let rows = [], moduleCount = 0, page = 0, ready = false, saving = false, showPreview = false;
  const all = $("renameAll"), none = $("renameNone");
  // Highlighting controls navigation. Only checked matches go into the write request.
  let highlighted = new Set(), rangeBase, anchor = 0, checkAnchor, current;
  const comparison = createRenameComparison(review, signal, project, selected, input);

  function highlight(focus) {
    for (const item of list.children) {
      const active = item.row === current, button = item.lastElementChild;
      button.tabIndex = active ? 0 : -1;
      button.setAttribute("aria-pressed", String(highlighted.has(item.row)));
      if (active) item.setAttribute("aria-current", "true");
      else item.removeAttribute("aria-current");
      if (active && focus) {
        button.focus({ preventScroll: true });
        item.scrollIntoView({ block: "nearest" });
      }
    }
  }

  function choose(row, event, focus = true) {
    if (!row) return;
    const index = rows.indexOf(row), ctrl = event?.ctrlKey || event?.metaKey;
    if (event?.shiftKey) {
      rangeBase ??= new Set(highlighted);
      highlighted = new Set(ctrl ? rangeBase : []);
      for (let i = Math.min(anchor, index); i <= Math.max(anchor, index); i++) highlighted.add(rows[i]);
    } else {
      rangeBase = null;
      anchor = index;
      if (!ctrl) highlighted = new Set([row]);
      else if (event.type === "click" || event.key === " ") {
        if (highlighted.has(row)) highlighted.delete(row);
        else highlighted.add(row);
      }
    }
    current = row;
    if (page !== Math.floor(index / size)) {
      page = Math.floor(index / size);
      render(focus);
    } else highlight(focus);
    $("renameUp").disabled = index === 0;
    $("renameDown").disabled = index === rows.length - 1;
    void comparison.show(row, rows);
  }

  function mark(group, checked) {
    if (saving) return;
    for (const { index, editable } of group) {
      if (!editable) continue;
      touched.add(index);
      if (checked) selected.add(index);
      else selected.delete(index);
    }
    for (const item of list.children) {
      if (item.row.editable) item.firstElementChild.checked = selected.has(item.row.index);
    }
    update();
    comparison.update(true);
  }
  all.onclick = () => mark(rows, true);
  none.onclick = () => mark(rows, false);
  list.onkeydown = event => {
    if (saving || event.altKey || event.isComposing || !["ArrowUp", "ArrowDown", " "].includes(event.key)) return;
    event.preventDefault();
    event.stopPropagation();
    if (event.key !== " ") {
      choose(rows[rows.indexOf(current) + (event.key === "ArrowUp" ? -1 : 1)], event);
    } else if (!event.repeat) {
      if (event.ctrlKey || event.metaKey) choose(current, event);
      else {
        const group = [...highlighted].filter(row => row.editable);
        if (group.length) mark(group, group.some(row => !selected.has(row.index)));
      }
    }
  };
  $("renameUp").onclick = () => choose(rows[rows.indexOf(current) - 1]);
  $("renameDown").onclick = () => choose(rows[rows.indexOf(current) + 1]);

  function close() {
    if (saving) return;
    controller.abort();
    dialog.close();
    list.replaceChildren();
  }

  function update() {
    const name = input.value.trim();
    if (objectRename) {
      const path = tab.path.slice(project.project.prefix.length);
      const dest = path.slice(0, path.lastIndexOf("/") + 1) + name + ".xml";
      $("renameOwner").textContent = project.project.label + " · " + path + (name && path !== dest ? " → " + dest : "");
    }
    all.disabled = none.disabled = saving || !moduleCount;
    apply.disabled = saving || !ready || !name || name === node.name;
    $("renameCount").textContent = tr("Замен в модулях — {count} из {total}", {
      count: selected.size, total: moduleCount,
    });
    for (const output of list.querySelectorAll("ins")) output.textContent = name;
  }

  function render(focused = list.contains(document.activeElement)) {
    list.replaceChildren();
    const start = size * page;
    for (const row of rows.slice(start, start + size)) {
      const { index } = row, module = row.kind === "BSL";
      const label = document.createElement("div"), box = document.createElement("input");
      label.row = row;
      const content = document.createElement("button"), caption = document.createElement("small");
      content.onclick = event => choose(row, event);
      const code = document.createElement("code");
      box.type = "checkbox";
      box.tabIndex = -1;
      box.disabled = saving || !row.editable;
      box.checked = row.required || selected.has(index);
      const kind = row.required ? tr("Обновится вместе с именем") :
        !module ? tr("Проверьте вручную") : !row.editable ? tr("Только чтение") :
        row.confirmed ? tr("Ссылка на объект") : suggested.has(index) ? tr("Тип подтверждён") : tr("Совпадение по имени");
      caption.textContent = [kind, row.path, row.line + ":" + row.column].join(" · ");
      if (row.restriction) caption.textContent += " · " + row.reason;
      box.setAttribute("aria-label", caption.textContent);
      if (module) {
        const mark = document.createElement("mark"), after = document.createElement("ins");
        mark.textContent = row.before;
        code.append(row.left, mark);
        if (showPreview) code.append(" → ", after);
        code.append(row.right);
      } else if (objectRename && row.required) {
        const mark = document.createElement("mark");
        mark.textContent = row.before;
        code.append(row.left, mark, " → ", document.createElement("ins"), row.right);
      } else if (row.required) {
        const parts = row.before.split(".");
        const prefix = row.part ? parts.slice(0, row.part) : [owner.name, table].filter(Boolean);
        const suffix = parts.slice(row.part + 1);
        code.append([...prefix, parts[row.part], ...suffix].join("."), " → ",
          prefix.join(".") + ".", document.createElement("ins"), suffix.length ? "." + suffix.join(".") : "");
      } else code.textContent = row.text;
      box.onclick = event => {
        const first = event.shiftKey && checkAnchor !== undefined ? checkAnchor : index;
        checkAnchor = index;
        mark(attention.slice(Math.min(first, index), Math.max(first, index) + 1), box.checked);
        choose(row);
      };
      content.append(caption, code);
      label.append(box, content);
      list.append(label);
    }
    highlight(focused);
    $("renamePaging").hidden = rows.length <= size;
    $("renamePrev").disabled = page === 0;
    $("renameNext").disabled = start + size >= rows.length;
    $("renamePage").textContent = (page + 1) + " / " + Math.ceil(rows.length / size);
    update();
  }

  function checkClean(paths) {
    if (!tabs.includes(tab) || projects.forPath(tab.path) !== project || body.revision && tab.revision !== body.revision)
      throw Error(tr("Исходники изменились. Откройте мастер заново."));
    if (tabs.some(t => (owned(t.path) || paths.has(t.path)) && (t.dirty || t.saving || t.previewing)))
      throw Error(tr("Сохраните изменения в затронутых файлах и откройте мастер заново."));
  }

  $("renameClose").onclick = $("renameCancel").onclick = close;
  dialog.oncancel = e => { e.preventDefault(); close(); };
  $("renamePrev").onclick = () => choose(rows[(page - 1) * size]);
  $("renameNext").onclick = () => choose(rows[(page + 1) * size]);
  $("renameOwner").textContent = [project.project.label, owner.name, table].filter(Boolean).join(" · ");
  $("renameOld").value = input.value = node.name;
  input.disabled = false;
  skip.hidden = true;
  input.oninput = () => {
    if (ready) error.textContent = "";
    update();
    comparison.update();
  };
  preview.textContent = [tr("Замены в списке"), ideSettings.hint("replaceModules")].filter(Boolean).join(" · ");
  preview.setAttribute("aria-pressed", "false");
  preview.onclick = () => {
    showPreview = !showPreview;
    preview.setAttribute("aria-pressed", String(showPreview));
    render();
  };
  dialog.onkeydown = e => {
    if (e.target === input && current && e.key === "ArrowDown" && !e.isComposing &&
        !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      highlight(true);
      return;
    }
    if (!ideSettings.matches(e, "replaceModules")) return;
    e.preventDefault();
    if (!e.repeat) preview.click();
  };
  error.textContent = "";
  message.textContent = tr("Проверяю формы, модули, права и другие файлы конфигурации…");
  render();
  dialog.showModal();
  input.select();

  apply.onclick = async () => {
    if (apply.disabled) return;
    const newName = input.value.trim();
    const paths = new Set([...changes, ...Array.from(selected, i => attention[i])].map(r => project.project.prefix + r.path));
    const previous = message.textContent;
    try {
      checkClean(paths);
      input.disabled = saving = true;
      error.textContent = "";
      message.textContent = tr("Проверяю исходники и сохраняю изменения…");
      render();
      const result = await metadataTools.post("attribute-rename", {
        ...body, newName, confirmed: true, selected: [...selected],
      });
      saving = false;
      close();
      const changed = Object.keys(result.files).map(path => project.project.prefix + path);
      try {
        const destination = result.destination && project.project.prefix + result.destination;
        if (destination) {
          const oldTabs = tabs.filter(t => owned(t.path) && !t.dirty && !t.saving).map(ownerTab);
          closeOwners(oldTabs);
        }
        await window.refreshBorrowedMetadata(project, changed, destination);
        if (destination) await showInTree(project.byPath.get(destination), true);
        else if (active === tab && tab.byId.get(node.id)?.name === newName) selectItem(tab, node.id);
        bslContext.resetProject(destination || tab.path, true);
        window.bslDiagnostics?.recheckProject(project.workspaceId);
        const count = selected.size;
        status(objectRename ? tr("Объект переименован. Замен в модулях — {count}", { count }) :
          tr("Реквизит переименован. Замен в модулях — {count}", { count }));
      } catch (err) {
        status(tr("Имя сохранено. Обновите навигатор. {error}", { error: err.message }), true);
      }
    } catch (err) {
      input.disabled = saving = false;
      message.textContent = previous;
      error.textContent = err.message;
      render();
    }
  };

  try {
    checkClean(new Set([tab.path]));
    const engine = bslContext.ensureStarted(tab.path);
    let offset = 0;
    for (;;) {
      const result = await review({ offset, limit: 1000 });
      if (signal.aborted) return;
      body.reviewToken = result.reviewToken;
      body.revision = result.revision;
      changes.push(...result.changes);
      attention.push(...result.attention);
      if (result.nextOffset === null) break;
      offset = result.nextOffset;
    }
    checkClean(new Set(changes.map(row => project.project.prefix + row.path)));
    attention.forEach((row, index) => {
      row.index = index;
      if (row.confirmed && row.editable) selected.add(index);
    });
    if (attention.some(row => row.restriction)) {
      restrictions.textContent = tr("Мастер не меняет ограничения доступа. Проверьте их и исправьте ссылки вручную. Иначе при чтении данных может возникнуть ошибка.");
      restrictions.hidden = false;
    }
    const modules = attention.filter(r => r.kind === "BSL");
    moduleCount = modules.filter(row => row.editable).length;
    rows = [...modules, ...changes.map(r => ({ ...r, required: true })),
      ...attention.filter(r => r.kind !== "BSL")];
    render();
    if (rows.length) choose(rows[0], null, false);
    const hint = tr("Проверьте совпадения. Изменятся только отмеченные места в модулях и обязательные ссылки XML.");
    message.textContent = hint;
    if (attention.some(r => r.receiver)) {
      message.textContent = tr("BSL Analyzer проверяет типы. Совпадения можно отмечать вручную.");
      skip.hidden = false;
      skip.onclick = () => {
        ready = skip.hidden = true;
        message.textContent = hint;
        update();
      };
      let available = await engine === "ready";
      for (let start = 0; available && start < attention.length; start += size) {
        if (signal.aborted || ready) return;
        if (!attention.slice(start, start + size).some(r => r.receiver)) continue;
        const result = await review({ analyze: true, offset: start, limit: size });
        if (signal.aborted || ready) return;
        available = !result.unavailable;
        for (const index of result.checked) {
          suggested.add(index);
          if (!touched.has(index)) selected.add(index);
        }
        if (result.checked.length) {
          render();
          if (result.checked.some(i => attention[i].path === current?.path)) comparison.update(true);
        }
      }
      if (signal.aborted || ready) return;
      skip.hidden = true;
      message.textContent = available ? hint : tr("Проверка типов недоступна. Выберите замены вручную.");
    }
    ready = true;
    update();
  } catch (err) {
    if (!signal.aborted && !ready) {
      skip.hidden = true;
      message.textContent = tr("Поиск не выполнен.");
      error.textContent = err.message;
    }
  }
};

// Only the currently displayed file has Monaco models. All offsets are UTF-16 positions in the original model.
function createRenameComparison(review, signal, project, selected, input) {
  const host = $("renameDiff"), panel = $("renameCompare"), lint = $("renameLint");
  let view, pair, current, sequence = 0, timer, lastName;
  const sides = () => [view.getOriginalEditor(), view.getModifiedEditor()];

  function clear() {
    clearTimeout(timer);
    if (!pair) return;
    const previous = pair;
    pair = null;
    view.setModel(null);
    previous.original.dispose();
    previous.modified.dispose();
  }
  signal.addEventListener("abort", () => {
    clear();
    view?.dispose();
    panel.hidden = true;
    host.replaceChildren();
  });

  function lintState(state, text) {
    lint.dataset.state = state;
    lint.textContent = text;
  }

  async function diagnose(file, version) {
    const active = () => file === pair && file.modified.getVersionId() === version;
    if (await bslContext.ensureStarted(file.path) !== "ready" || !active()) {
      if (active()) lintState("missing", tr("Сервер BSL недоступен"));
      return;
    }
    async function check(model) {
      const result = await bslContext.rpc({
        action: "diagnostic", path: file.path, preview: true, text: model.getValue(),
      });
      if (!Array.isArray(result.items) || result.skipped) return;
      return result.items.map(bslDiagnostics.editorMarker);
    }
    file.before ||= check(file.original);
    const left = await file.before;
    if (!active()) return;
    const right = file.original.getValue() === file.modified.getValue() ? left : await check(file.modified);
    if (!active()) return;
    if (!left || !right) {
      lintState("missing", tr("Диагностика недоступна"));
      return;
    }
    monaco.editor.setModelMarkers(file.original, "rename", left);
    monaco.editor.setModelMarkers(file.modified, "rename", right);
    lintState("ready", tr("Замечания BSL по текущей конфигурации · {before} → {after}", { before: left.length, after: right.length }));
  }

  function reveal() {
    if (!pair || !current) return;
    const { original, modified, ranges } = pair;
    const range = ranges.get(current);
    if (range?.after === undefined) return;
    for (const [index, pane] of sides().entries()) {
      const [model, start, length] = index ? [modified, range.after, range.size] : [original, range.start, range.length];
      const selection = monaco.Range.fromPositions(model.getPositionAt(start), model.getPositionAt(start + length));
      pair.marks[index].set([{ range: selection, options: { inlineClassName: "renameFocus" } }]);
      pane.setSelection(selection);
      pane.revealRangeInCenter(selection, monaco.editor.ScrollType.Immediate);
    }
  }

  function update(force = false) {
    if (!pair) return;
    const { original, modified, ranges } = pair;
    const name = input.value.trim();
    if (!force && name === lastName) return;
    lastName = name;
    const source = original.getValue(), parts = [];
    let offset = 0, delta = 0;
    for (const [row, range] of ranges) {
      range.after = range.start + delta;
      range.size = range.length;
      if (!name || !(row.required || selected.has(row.index))) continue;
      let replacement = name;
      if (row.required) {
        const path = row.before.split(".");
        path[row.part] = name;
        replacement = path.join(".");
      }
      parts.push(source.slice(offset, range.start), replacement);
      offset = range.start + range.length;
      range.size = replacement.length;
      delta += range.size - range.length;
    }
    parts.push(source.slice(offset));
    const result = parts.join("");
    if (modified.getValue() !== result) {
      modified.setValue(result);
      monaco.editor.setModelMarkers(modified, "rename", []);
    }
    reveal();
    if (pair.bsl && pair.version !== modified.getVersionId()) {
      clearTimeout(timer);
      pair.version = modified.getVersionId();
      lintState("checking", tr("Проверка BSL…"));
      timer = setTimeout(diagnose, 300, pair, pair.version);
    }
  }

  async function show(row, rows) {
    const id = ++sequence;
    current = row;
    panel.hidden = false;
    $("renamePath").textContent = row.path + " · " + row.line + ":" + row.column;
    if (pair?.rel === row.path) return reveal();
    clear();
    lintState("loading", tr("Загрузка…"));
    try {
      const { text } = await review({ previewPath: row.path });
      if (signal.aborted || id !== sequence) return;
      if (!view) {
        view = window.createReadOnlyDiff(host, { revealFirst: false });
        const { fontFamily, fontSize, lineHeight } = editor.getRawOptions();
        view.updateOptions({
          fontFamily, fontSize, lineHeight, renderSideBySideInlineBreakpoint: 0,
          renderMarginRevertIcon: false, renderOverviewRuler: false, renderValidationDecorations: "on",
          lineNumbersMinChars: 3, glyphMargin: false, folding: false, lineDecorationsWidth: 12,
        });
        view.getOriginalEditor().onDidLayoutChange(({ width }) => {
          if (width) panel.style.setProperty("--split", width + "px");
        });
        view.onDidUpdateDiff(reveal);
      }
      const bsl = row.kind === "BSL", path = project.project.prefix + row.path;
      function model(side) {
        const uri = monaco.Uri.from({ scheme: "rename-preview", path: "/" + crypto.randomUUID() + "/" + side + "/" + path });
        const model = monaco.editor.createModel(text, bsl ? "bsl" : "xml", uri);
        if (bsl) bslContext.attachPreview(model, path);
        return model;
      }
      const original = model("original"), modified = model("modified"), ranges = new Map();
      pair = { original, modified, rel: row.path, path, bsl, ranges,
        marks: sides().map(pane => pane.createDecorationsCollection()) };
      const hits = rows.filter(r => r.path === row.path).sort((a, b) => a.line - b.line || a.column - b.column);
      for (const hit of hits) {
        const start = original.getOffsetAt({ lineNumber: hit.line, column: hit.column });
        ranges.set(hit, { start, length: hit.length ?? hit.before.length });
      }
      lintState("", "");
      view.setModel({ original, modified });
      update(true);
    } catch (err) {
      if (signal.aborted || id !== sequence) return;
      clear();
      lintState("error", err.message);
    }
  }
  return { show, update };
}
