// The review owns the file snapshot. Only the selection and the proposed name live in this dialog.
window.renameObjectAttribute = async (tab, node) => {
  const dialog = $("renameAttribute"), project = projects.forPath(tab.path);
  if (dialog.open || !project) return;
  const owner = tab.doc.nodes[0], parent = tab.byId.get(node.parent);
  const table = parent.kind === "TabularSection" ? parent.name : "";
  const fqn = [owner.kind, owner.name, ...(table ? ["TabularSection", table] : []), "Attribute", node.name].join(".");
  const body = { path: tab.path, fqn, wizard: true };
  const input = $("renameNew"), apply = $("renameApply"), list = $("renameList"), preview = $("renamePreview");
  const message = $("renameStatus"), error = $("renameError");
  const controller = new AbortController(), { signal } = controller;
  const review = args => metadataTools.post("attribute-rename-review", { ...body, ...args }, null, signal);
  const skip = $("renameSkip");
  const changes = [], attention = [], selected = new Set(), touched = new Set(), suggested = new Set();
  const size = 80;
  let rows = [], moduleCount = 0, page = 0, ready = false, saving = false, showPreview = false;
  let anchor;

  function close() {
    if (saving) return;
    controller.abort();
    dialog.close();
    list.replaceChildren();
  }

  function update() {
    const name = input.value.trim();
    apply.disabled = saving || !ready || !name || name === node.name;
    $("renameCount").textContent = tr("Замен в модулях — {count} из {total}", {
      count: selected.size, total: moduleCount,
    });
    for (const output of list.querySelectorAll("ins")) output.textContent = name;
  }

  function render() {
    list.replaceChildren();
    const start = size * page;
    for (const row of rows.slice(start, start + size)) {
      const { index } = row, module = row.kind === "BSL";
      const label = document.createElement("label"), box = document.createElement("input");
      const content = document.createElement("span"), caption = document.createElement("small");
      const code = document.createElement("code");
      box.type = "checkbox";
      box.disabled = saving || !row.editable;
      box.checked = row.required || selected.has(index);
      const kind = row.required ? tr("Обновится вместе с именем") :
        !module ? tr("Проверьте вручную") : !row.editable ? tr("Только чтение") :
        suggested.has(index) ? tr("Тип подтверждён") : tr("Совпадение по имени");
      caption.textContent = [kind, row.path, row.line + ":" + row.column].join(" · ");
      if (module) {
        const mark = document.createElement("mark"), after = document.createElement("ins");
        mark.textContent = row.before;
        code.append(row.left, mark);
        if (showPreview) code.append(" → ", after);
        code.append(row.right);
      } else if (row.required) {
        const parts = row.before.split(".");
        const prefix = row.part ? parts.slice(0, row.part) : [owner.name, table].filter(Boolean);
        const suffix = parts.slice(row.part + 1);
        code.append([...prefix, parts[row.part], ...suffix].join("."), " → ",
          prefix.join(".") + ".", document.createElement("ins"), suffix.length ? "." + suffix.join(".") : "");
      } else code.textContent = row.text;
      box.onclick = event => {
        const first = event.shiftKey && anchor !== undefined ? anchor : index;
        for (let i = Math.min(first, index); i <= Math.max(first, index); i++) {
          if (!attention[i].editable) continue;
          touched.add(i);
          if (box.checked) selected.add(i);
          else selected.delete(i);
        }
        anchor = index;
        if (first !== index) render();
        else update();
      };
      content.append(caption, code);
      label.append(box, content);
      list.append(label);
    }
    $("renamePaging").hidden = rows.length <= size;
    $("renamePrev").disabled = page === 0;
    $("renameNext").disabled = start + size >= rows.length;
    $("renamePage").textContent = (page + 1) + " / " + Math.ceil(rows.length / size);
    update();
  }

  function checkClean(paths) {
    if (!tabs.includes(tab) || projects.forPath(tab.path) !== project || body.revision && tab.revision !== body.revision)
      throw Error(tr("Исходники изменились. Откройте мастер заново."));
    if (tabs.some(t => paths.has(t.path) && (t.dirty || t.saving || t.previewing)))
      throw Error(tr("Сохраните изменения в затронутых файлах и откройте мастер заново."));
  }

  $("renameClose").onclick = $("renameCancel").onclick = close;
  dialog.oncancel = e => { e.preventDefault(); close(); };
  $("renamePrev").onclick = () => { page--; render(); list.scrollTop = 0; };
  $("renameNext").onclick = () => { page++; render(); list.scrollTop = 0; };
  $("renameOwner").textContent = [project.project.label, owner.name, table].filter(Boolean).join(" · ");
  $("renameOld").value = input.value = node.name;
  input.disabled = false;
  skip.hidden = true;
  input.oninput = () => { if (ready) error.textContent = ""; update(); };
  preview.textContent = [tr("Предпросмотр замен"), ideSettings.hint("replaceModules")].filter(Boolean).join(" · ");
  preview.setAttribute("aria-pressed", "false");
  preview.onclick = () => {
    showPreview = !showPreview;
    preview.setAttribute("aria-pressed", String(showPreview));
    render();
  };
  dialog.onkeydown = e => {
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
        await window.refreshBorrowedMetadata(project, changed);
        if (active === tab && tab.byId.get(node.id)?.name === newName) selectItem(tab, node.id);
        bslContext.resetProject(tab.path, true);
        window.bslDiagnostics?.recheckProject(project.workspaceId);
        status(tr("Реквизит переименован. Замен в модулях — {count}", { count: selected.size }));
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
    do {
      const result = await review({ offset, limit: 1000 });
      if (signal.aborted) return;
      body.reviewToken = result.reviewToken;
      body.revision = result.revision;
      changes.push(...result.changes);
      attention.push(...result.attention);
      offset = result.nextOffset;
    } while (offset !== null);
    checkClean(new Set(changes.map(row => project.project.prefix + row.path)));
    attention.forEach((row, index) => { row.index = index; });
    const modules = attention.filter(r => r.kind === "BSL");
    moduleCount = modules.length;
    rows = [...modules, ...changes.map(r => ({ ...r, required: true })),
      ...attention.filter(r => r.kind !== "BSL")];
    render();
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
        render();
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
