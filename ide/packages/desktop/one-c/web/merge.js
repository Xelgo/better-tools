window.createReadOnlyDiff = (host, { revealFirst = true } = {}) => {
  const view = monaco.editor.createDiffEditor(host, {
    automaticLayout: true,
    readOnly: true,
    renderSideBySide: true,
    renderSideBySideInlineBreakpoint: 620,
    ignoreTrimWhitespace: false,
    minimap: { enabled: false },
    scrollBeyondLastLine: false,
    originalEditable: false,
    enableSplitViewResizing: true,
    contextmenu: false,
  });
  // The view remembers the size of its hidden host until the next frame. A difference counted before it
  // would be shown inline and scrolled for a view without height.
  view.onDidChangeModel(() => view.layout());
  if (revealFirst) view.onDidUpdateDiff(() => {
    const change = view.getLineChanges()?.[0];
    if (change)
      view.getModifiedEditor().revealLineInCenter(Math.max(1, change.modifiedStartLineNumber));
  });
  return view;
};

// The refreshed project has new nodes, and XML positions can change during a merge.
function rememberNavigator(ids) {
  const roots = projects.nodes.filter(n => ids.includes(n.workspaceId));
  const picked = treeSelection();
  const lineage = new Set(pathOf(picked));
  const key = n => n.kind + "#" + (n.path || n.type || n.label);
  return async () => {
    const request = treeRequest;
    let target;
    async function restore(old, node) {
      if (!node || node.error || request !== treeRequest) return;
      if (old === picked) target = node;
      if (!old.open && !lineage.has(old)) return;
      if (old.children && !node.children && branch(node)) {
        try {
          await bslContext.expandMetadata(node);
        } catch (e) {
          status(e.message, true);
          return;
        }
      }
      if (request !== treeRequest) return;
      if (old.open) node.open = true;
      if (old.cfg === picked && picked) target = node.cfg;
      const children = new Map((node.children || []).map(child => [key(child), child]));
      for (const child of old.children || []) {
        if (child.open || lineage.has(child)) await restore(child, children.get(key(child)));
      }
    }
    for (const root of roots) await restore(root, projects.nodes.find(n => n.workspaceId === root.workspaceId));
    if (request !== treeRequest) return;
    if (target && ids.includes(selected?.workspaceId)) selected = target;
    paint();
    reveal();
  };
}

window.createMerge = ({ post, modal, field, select, note, val, progress, refreshProjects, openCommand }) => {
  const dialog = $("mergeDialog"),
    list = $("mergeRows"),
    search = $("mergeSearch"),
    filter = $("mergeFilter");
  const message = (value) => {
    $("mergeMessage").textContent = value;
  };
  function dirty() {
    const ids = current.updateProjects;
    // Applying a folder or Git comparison reloads the whole page.
    const pendingTabs = ids ? unsavedTabs(ids).length > 0 : tabs.some((t) => t.saving || t.dirty);
    return pendingTabs || supportEditor.dirty();
  }
  let current,
    diff,
    request = 0,
    pending = false,
    page = 0,
    shown; // The row of the open view.
  const moduleDrafts = new Map();
  const selected = new Set(),
    collapsed = new Set();
  const size = 180;
  const labels = { add: tr("Добавить"), remove: tr("Удалить"), edit: tr("Заменить") };

  function choose(node, supplier = false) {
    const id = node.project.id;
    const options = [
      ["folder", tr("Папка с исходниками")],
      ...(node.project.gitRoot ? [["git", tr("Коммит Git")]] : []),
    ];
    const hasCF = supplier && node.data.delivery.storeMode === "File";
    if (hasCF) options.unshift(["cf", tr("Файл поставщика из проекта")]);
    modal(
      supplier ? tr("Сравнить с типовой конфигурацией") : tr("Сравнить и объединить"),
      note(node.label + " · " + node.project.path) +
        select(tr("Источник"), "CompareSource", options, options[0][0]) +
        '<div id="compareFolder">' +
        field(tr("Каталог XML"), "CompareFolder", "", "folder", tr("Папка с Configuration.xml")) +
        "</div>" +
        '<div id="compareGit" hidden>' +
        select(tr("Коммит"), "CommitList", [["", tr("Чтение истории…")]], "") +
        field(tr("Хеш коммита"), "Commit", "", "", tr("Можно ввести свой хеш")) +
        "</div>" +
        `<p id="compareCF" hidden>${esc(tr("Файл CF будет выгружен во временной базе. Это может занять несколько минут."))}</p>` +
        (supplier
          ? note(
              tr("Выберите оригинал поставщика. При наличии поддержки сверим название, поставщика и версию."),
            )
          : ""),
      tr("Сравнить"),
      async () => {
        const source = val("CompareSource");
        const info = document.createElement("p");
        info.setAttribute("role", "status");
        info.textContent = source === "folder" ? tr("Проверка каталогов…") : tr("Подготовка источника…");
        $("wsFields").append(info);
        let waiting = false;
        const timer = setInterval(async () => {
          if (waiting) return;
          waiting = true;
          try {
            const { done, total } = await api("compare-progress");
            if (total === 0) info.textContent = tr("Чтение списков файлов…");
            else if (total)
              info.textContent =
                tr(
                  "Сравнение метаданных · {value} из {value2} файлов · {value3} %",
                  {
                    value: (done.toLocaleString(document.documentElement.lang)) + "",
                    value2: (total.toLocaleString(document.documentElement.lang)) + "", value3: (Math.floor((100 * done) / total)) + ""
                  }
                );
          } catch {
            // Progress is optional. The compare request reports any errors.
          } finally {
            waiting = false;
          }
        }, 400);
        let result;
        try {
          result = await post({
            op: "compare",
            id,
            supplier,
            source,
            path: val("CompareFolder"),
            commit: val("Commit"),
          });
        } finally {
          clearInterval(timer);
          info.remove();
        }
        show(result);
      },
    );
    const source = $("wsCompareSource"),
      commits = $("wsCommitList");
    commits.onchange = () => {
      $("wsCommit").value = commits.value;
    };
    source.onchange = async () => {
      $("compareGit").hidden = source.value !== "git";
      $("compareFolder").hidden = source.value !== "folder";
      $("compareCF").hidden = source.value !== "cf";
      $("wsError").textContent = "";
      if (source.value !== "git" || commits.dataset.loaded) return;
      try {
        const data = await post({ op: "commits", id });
        if (!commits.isConnected) return;
        commits.replaceChildren(
          ...data.commits.map(
            ([hash, date, subject]) =>
              new Option(hash.slice(0, 8) + " · " + date + " · " + subject, hash),
          ),
        );
        commits.dataset.loaded = "1";
        if (!$("wsCommit").value) commits.onchange();
      } catch (e) {
        if (source.isConnected && source.value === "git") $("wsError").textContent = e.message;
      }
    };
    source.onchange();
  }

  function hidePreview() {
    ++request;
    shown = null;
    // Monaco 0.52 的全局悬浮提示工厂引用比较编辑器的服务。销毁它会使主编辑器的菜单和补全失效。
    // 窗口内复用同一个比较编辑器，每次只解绑并释放本次预览的文本模型。
    const pair = diff?.getModel();
    if (pair) {
      diff.setModel(null);
      pair.original.dispose();
      pair.modified.dispose();
    }
    $("mergePreview").hidden = true;
  }

  async function preview(row, el) {
    hidePreview();
    list.querySelector(".picked")?.classList.remove("picked");
    el.classList.add("picked");
    shown = row;
    if (row.outgoing) {
      message(
        tr("{file} · Файл изменён в проекте. Для просмотра версии базы запустите полное сравнение.",
          { file: (row.file) + "" }),
      );
      return;
    }
    const seq = request;
    message(tr("Чтение различий…"));
    try {
      const [pair] = await Promise.all([
        post({ op: "difference", token: current.token, index: row.id }),
        window.editorReady,
      ]);
      if (seq !== request) return;
      $("mergePreview").hidden = false;
      $("mergeFile").textContent = row.file + "   ·   " + row.path.at(-1);
      const lang = row.file.endsWith(".bsl")
        ? "bsl"
        : row.file.endsWith(".xml")
          ? "xml"
          : "plaintext";
      diff ??= window.createReadOnlyDiff($("mergeDiff"));
      diff.setModel({
        original: monaco.editor.createModel(pair.left, lang),
        modified: monaco.editor.createModel(pair.right, lang),
      });
      el.scrollIntoView({ block: "nearest" });
      message(
        row.locked
          ? row.reason || tr("Только просмотр. Проверьте правила поддержки и тип файла.")
          : row.exact
            ? tr("Можно принять файл из базы целиком. Ручное объединение недоступно.")
            : "",
      );
    } catch (e) {
      if (seq === request) message(e.message);
    }
  }

  // The list gets back the keys that were in the view.
  function closePreview() {
    const within = $("mergePreview").contains(document.activeElement);
    hidePreview();
    if (within) (list.querySelector(".picked button") || search).focus();
  }

  function selectChanges(ids, checked) {
    const pending = new Set();
    function mark(id) {
      if (checked) selected.add(id);
      else selected.delete(id);
    }
    for (const id of ids) {
      const group = current.rows[id].group;
      if (group == null) mark(id);
      else pending.add(group);
    }
    // A Set visits newly added groups once, even across pages or a cycle of dependencies.
    for (const key of pending) {
      const group = current.groups[key];
      group.members.forEach(mark);
      for (const next of checked ? group.requires : group.dependents) pending.add(next);
    }
  }

  async function configureModule(row) {
    if (!current.moduleMerge)
      return message(tr("Перезапустите окно проекта, чтобы включить объединение модулей."));
    hidePreview();
    const seq = request;
    message(tr("Чтение модуля…"));
    try {
      const [pair] = await Promise.all([
        post({ op: "difference", token: current.token, index: row.id }),
        window.editorReady,
      ]);
      if (seq !== request || pending || !dialog.open) return;
      message("");
      const draft = moduleDrafts.get(row.id);
      window.openModuleMerge({
        pair,
        row,
        source: current.title,
        mode: selected.has(row.id) ? draft?.mode || "right" : "skip",
        draft,
        accept(result) {
          selectChanges([row.id], result.mode !== "skip");
          if (result.text === undefined) moduleDrafts.delete(row.id);
          else moduleDrafts.set(row.id, result);
          paint(false);
        },
      });
    } catch (e) {
      if (seq === request) message(e.message);
    }
  }

  const identity = item => item.name + " · UUID " + item.uuid;
  const pairLabel = match => identity(match.target) + " ← " + identity(match.source);

  async function matchObjects(row) {
    if (pending) return;
    const review = current, clear = selected.size || moduleDrafts.size;
    const choices = row && review.sources.get(row.candidate.type).filter(r => r.candidate.uuid !== row.candidate.uuid);
    const description = row
      ? tr("В проекте останется {object}. Сравнение покажет только выбранную пару.", { object: identity(row.candidate) })
      : tr("Отменить соответствие между объектами?") + "\n" + pairLabel(review.matched);
    const answer = await ask(description + (clear ? "\n" + tr("Текущие отметки и черновики объединения будут сброшены.") : ""), {
      title: row ? tr("Задание соответствия") : tr("Отмена соответствия"),
      yes: row ? tr("Задать соответствие") : tr("Отменить соответствие"),
      choice: row && { label: tr("Объект источника"), options: choices.map(r => identity(r.candidate)) },
      danger: !!clear,
    });
    if (!answer || pending || current !== review || !dialog.open) return;
    pending = true;
    dialog.inert = true;
    hidePreview();
    try {
      const operation = row ? { op: "matchObjects", target: row.id, source: choices[answer].id } : { op: "unmatchObjects" };
      const value = await post({ ...operation, token: review.token });
      if (current === review && dialog.open) show(value);
    } catch (e) {
      message(e.message);
    } finally {
      pending = false;
      dialog.inert = false;
      search.focus();
    }
  }

  function paint(reset = true) {
    if (reset) {
      page = 0;
      list.scrollTop = 0;
    }
    const q = search.value.toLowerCase().trim(),
      mode = filter.value;
    const rows = current.rows.filter(
      (r) =>
        (!q || r.key.includes(q)) &&
        (!mode ||
          mode === r.kind ||
          (mode === "selected" && selected.has(r.id)) ||
          (mode === "outgoing" && r.fromProject) ||
          (mode === "locked" && r.locked && !r.outgoing)),
    );
    const root = { children: new Map(), items: [] };
    for (const row of rows) {
      let parent = root;
      for (const part of row.path.slice(0, -1)) {
        if (!parent.children.has(part))
          parent.children.set(part, {
            label: part,
            children: new Map(),
            items: [],
            key: (parent.key || "") + "/" + part,
            ids: [],
          });
        parent = parent.children.get(part);
        if (!row.locked) parent.ids.push(row.id);
      }
      parent.items.push(row);
      if (row.candidate && row.kind === "remove") {
        const sources = current.sources.get(row.candidate.type);
        if (sources?.some(r => r.candidate.uuid !== row.candidate.uuid)) parent.match = row;
      }
    }
    const visible = [];
    function visit(node, depth) {
      for (const group of node.children.values()) {
        visible.push({ group, depth });
        if (!collapsed.has(group.key)) visit(group, depth + 1);
      }
      for (const row of node.items) visible.push({ row, depth });
    }
    visit(root, 0);
    const pages = Math.max(1, Math.ceil(visible.length / size));
    page = Math.min(page, pages - 1);
    $("mergeCount").textContent =
      tr("{value} из {value2}", { value: (rows.length.toLocaleString(document.documentElement.lang)) + "", value2: (current.rows.length.toLocaleString(document.documentElement.lang)) + "" });
    $("mergeSelected").textContent = tr("Выбрано · {size}", { size: (selected.size) + "" });
    $("mergePage").textContent = page + 1 + " / " + pages;
    $("mergePrev").disabled = !page;
    $("mergeNext").disabled = page === pages - 1;
    $("mergeApply").disabled = selected.size === 0;
    $("mergeResume").textContent = selected.size
      ? tr("Применить и обновить базу…")
      : tr("Обновить из проекта…");
    const fragment = document.createDocumentFragment();
    for (const { group, row, depth } of visible.slice(page * size, page * size + size)) {
      const el = document.createElement("div");
      el.className = "mergeRow " + (row ? "leaf " + row.kind : "branch");
      if (row && row === shown) el.classList.add("picked");
      const name = group?.label ?? row.path.at(-1);
      const ids = group?.ids ?? (row.locked ? [] : [row.id]);
      const count = ids.reduce((n, id) => n + Number(selected.has(id)), 0);
      const glyph = group
        ? collapsed.has(group.key)
          ? "chevron-right"
          : "chevron-down"
        : row.outgoing
          ? "arrow-right"
          : row.locked
            ? "lock"
            : row.file.endsWith(".bsl")
              ? { kind: "bsl" }
              : "file-diff";
      const action =
        row?.fromProject && !count
          ? tr("В базу")
          : row?.locked
            ? tr("Только чтение")
            : count
              ? row?.exact && row.kind !== "remove"
                ? tr("Взять из базы")
                : moduleDrafts.get(row?.id)?.label || labels[row?.kind]
              : tr("Оставить");
      el.innerHTML =
        '<div class="mergeLabel"><input type="checkbox"><button type="button">' +
        icon(glyph) +
        "<span>" +
        esc(name) +
        "</span></button></div><span>" +
        esc(row?.left) +
        "</span><span>" +
        esc(row?.right) +
        "</span><span>" +
        esc(row ? action : "") +
        "</span>";
      el.firstElementChild.style.paddingLeft = depth * 15 + "px";
      const box = el.querySelector("input");
      box.disabled = !ids.length;
      box.checked = count > 0 && count === ids.length;
      el.classList.toggle("accepted", box.checked);
      box.indeterminate = count > 0 && count < ids.length;
      box.setAttribute("aria-label", tr("Принять · {name}", { name: (name) + "" }));
      if (row?.reason) box.title = row.reason;
      else if (row?.group != null)
        box.title = current.groups[row.group].rule
          ? tr("Правило поддержки и изменения объекта переносятся вместе")
          : tr("Файлы и записи в составе выбираются вместе. При переименовании отмечаются оба имени.");
      box.onchange = () => {
        selectChanges(ids, box.checked);
        paint(false);
      };
      const button = el.querySelector("button");
      if (group?.match) {
        const map = document.createElement("button");
        map.textContent = tr("Задать соответствие");
        map.title = identity(group.match.candidate);
        map.onclick = () => matchObjects(group.match);
        el.children[3].append(map);
      }
      button.title = group ? name : row.path.join(" › ") + "\n" + row.file;
      button.onclick = () => {
        if (row) return preview(row, el);
        if (!collapsed.delete(group.key)) collapsed.add(group.key);
        paint(false);
      };
      if (row) {
        el.children[1].title = row.left;
        el.children[2].title = row.right;
        if (row.modes) {
          row.modes.forEach((mode, i) => {
            const cell = el.children[i + 1];
            const badge = document.createElement("small");
            badge.className = "mergeMode";
            badge.textContent = mode;
            cell.title += " · " + mode;
            cell.append(badge);
          });
        }
        if (row.reason) el.children[3].title = row.reason;
        if (row.locked && row.reason) {
          const reason = document.createElement("small");
          reason.style.gridColumn = "1 / -1";
          reason.style.paddingLeft = (depth * 15 + 18) + "px";
          reason.style.overflowWrap = "anywhere";
          reason.textContent = row.reason;
          el.append(reason);
        }
        if (!row.outgoing && !(current.matched && row.locked) && /\.bsl$/i.test(row.file)) {
          const gear = document.createElement("button");
          gear.className = "moduleGear";
          gear.title = tr("Настроить объединение модуля · {value}", { value: (row.path.join(" › ")) + "" });
          gear.setAttribute("aria-label", gear.title);
          gear.innerHTML = icon("settings");
          gear.onclick = () => configureModule(row);
          const cell = el.children[3];
          cell.className = "moduleAction";
          cell.prepend(gear);
        }
        if (row.origin) {
          const badge = document.createElement("small");
          badge.textContent = tr(row.origin);
          badge.title = tr("Изменён файл относительно последней синхронизации");
          badge.className = row.origin === tr.mark("Обе стороны") ? "mergeConflict" : "";
          el.firstElementChild.append(badge);
        }
      }
      fragment.append(el);
    }
    if (!visible.length)
      fragment.append(current.rows.length ? tr("Нет совпадений") : tr("Различий в исходниках нет"));
    list.replaceChildren(fragment);
    $("mergeCollapse").onclick = () => {
      for (const group of root.children.values())
        for (const child of group.children.values()) collapsed.add(child.key);
      paint();
    };
  }

  function show(value) {
    // 局部导出没有这些文件的数据库文本，不能把提示行加入合并选择或请求差异。
    const outgoing = (value.outgoing || []).map((row) => ({
      ...row,
      outgoing: true,
      locked: true,
      origin: tr.mark("Проект"),
      left: { edit: tr("Изменён"), add: tr("Удалён"), remove: tr("Добавлен") }[row.kind],
      right: row.kind === "remove" ? tr("Нет файла") : tr("Без изменений"),
    }));
    current = { ...value, rows: [...value.rows, ...outgoing] };
    const groups = current.groups || [];
    for (const group of groups) {
      group.dependents = [];
      group.rule = group.members.some((i) => current.rows[i].rule);
    }
    groups.forEach((group, key) => {
      for (const parent of group.requires) groups[parent].dependents.push(key);
    });
    const localFiles = new Set();
    current.sources = new Map();
    for (const row of current.rows) {
      if (row.candidate && row.kind === "add") {
        const type = row.candidate.type;
        if (!current.sources.has(type)) current.sources.set(type, []);
        current.sources.get(type).push(row);
      }
      // 平台有时会附带未变更的模块。保留可用的差异预览，按来源统一标记发送方向。
      row.fromProject = value.database && row.origin === "Проект";
      if (row.fromProject) localFiles.add(JSON.stringify([row.path[0], row.file]));
      row.key = (
        row.path.join(" ") +
        " " +
        row.file +
        " " +
        row.left +
        " " +
        row.right +
        " " +
        tr(row.origin) +
        " " +
        (row.modes || []).join(" ")
      ).toLowerCase();
    }
    filter.querySelector('[value="outgoing"]').hidden = !localFiles.size;
    selected.clear();
    moduleDrafts.clear();
    collapsed.clear();
    search.value = filter.value = "";
    $("mergeSource").textContent = $("mergeSource").title = value.title;
    $("mergeOther").hidden = !value.other;
    $("mergeOther").firstElementChild.textContent = value.other?.text || "";
    $("mergeExport").hidden = $("mergeImport").hidden = !value.other?.name;
    $("mergeWarning").hidden = !value.database;
    $("mergeWarning").textContent = [
      ...value.alerts,
      ...(localFiles.size ? [tr("Изменено только в проекте · файлов {size}", { size: `${localFiles.size}` })] : []),
      tr("Загрузка остановлена. Отметьте изменения, которые хотите перенести из базы в проект. При обновлении базы остальные различия будут заменены версией проекта."),
    ].join(" · ");
    if (value.matched) {
      const notice = $("mergeWarning"), undo = document.createElement("button");
      notice.hidden = false;
      undo.textContent = tr("Отменить соответствие");
      undo.onclick = () => matchObjects();
      notice.replaceChildren(pairLabel(value.matched), document.createElement("br"),
        tr("Переносятся только отмеченные модули. Имена, UUID и XML проекта сохраняются."), " ", undo);
    }
    $("mergeResume").hidden = !value.database;
    message(
      value.rows.length
        ? tr("Нажмите на строку для просмотра. Шестерёнка открывает объединение модуля. Флажок включает изменение в результат.")
        : "",
    );
    paint();
    if (!dialog.open) dialog.showModal();
    search.focus();
  }

  function limitedList(lines) {
    const rest = lines.length - 10;
    const shown = lines.slice(0, 10);
    if (rest > 0) shown.push(tr("И ещё {count}", { count: rest }));
    return shown.join("\n");
  }

  async function finish(action) {
    if (pending) return;
    const resume = action === "resume",
      cancel = action === "cancel";
    if (!cancel) {
      if (dirty())
        return message(
          tr("Сохраните или закройте изменённые документы и правила поддержки перед объединением."),
        );
      const deleted = current.rows.filter((r) => selected.has(r.id) && r.kind === "remove").length;
      const rules = current.rows.filter((r) => selected.has(r.id) && r.rule).length;
      const renamed = current.rows.filter((r) => r.renamed && selected.has(r.id)).map((r) => r.file);
      const whole = current.rows
        .filter((r) => selected.has(r.id) && r.group != null && (r.composition || (r.exact && r.kind === "edit")))
        .map((r) => r.path.join(" → "));
      const summary =
        tr(
          "Применить изменения к проекту? Выбрано {size}, файлов к удалению {deleted}.{value}",
          {
            size: (selected.size) + "", deleted: (deleted) + "", value: (rules ? tr("\nПравил поддержки к изменению · {rules}", { rules: (rules) + "" }) : "") + ""
          }
        ) +
        (renamed.length
          ? "\n" + tr('До переноса выберите объект в навигаторе и вызовите "Найти использования" (Shift+F12). Изменения типов реквизитов и кода отметьте отдельно.') +
            "\n" + tr("Прежние описания") + "\n" + limitedList(renamed)
          : "") +
        (whole.length
          ? "\n" + tr("IDE заменит эти строки целиком.") + "\n" + limitedList(whole)
          : "");
      const review = current;
      const accepted = await ask(
        (current.matched ? pairLabel(current.matched) + "\n" : "") +
        (selected.size ? summary + "\n" : "") +
          (resume
            ? tr("Обновить «{title}» из проекта? {value}",
              { title: (current.title) + "", value: (current.other
                ? tr("Конфигурация {name} в базе будет заменена, данные её объектов могут быть потеряны.", { name: (current.other.name) + "" })
                : tr("Неотмеченные изменения базы будут потеряны.")) + "" })
            : tr("База останется без изменений.")),
        {
          title: resume ? tr("Обновление базы") : tr("Объединение с проектом"),
          yes: resume ? tr("Обновить", {}, "update") : tr("Применить"),
          danger: resume || deleted > 0,
        },
      );
      // Polling went on while the question was open.
      if (!accepted || pending || !dialog.open || current !== review || dirty()) return;
    }
    pending = true;
    dialog.inert = true;
    message(cancel ? "" : current.fromProcess ? tr("Передача в очередь…") : tr("Проверка изменений…"));
    try {
      const data = await post({
        op: cancel ? "cancelMerge" : "merge",
        token: current.token,
        confirm: true,
        selected: [...selected],
        moduleResults: cancel
          ? []
          : [...moduleDrafts]
              .filter(([index]) => selected.has(index))
              .map(([index, { text }]) => ({ index, text })),
        resume,
        application: current.application,
      });
      hidePreview();
      moduleDrafts.clear();
      dialog.close();
      const fromProcess = current.fromProcess;
      current = null;
      list.replaceChildren();
      // Electron 会拦截页面重载，合并写入文件后也必须立即接收后续任务的状态。
      if (fromProcess) progress(data.progress || { state: "idle", message: "" }, !cancel);
      else if (data.count) {
        const result = tr("Объединено файлов · {count}", { count: data.count });
        if (data.warnings?.length)
          await ask(limitedList(data.warnings), { title: result, yes: tr("Закрыть"), no: "" });
        reopen(result);
      }
    } catch (e) {
      if (dialog.open) message(e.message);
      else status(e.message, true);
    } finally {
      pending = false;
      dialog.inert = false;
    }
  }

  // Marks and merged texts live only in this window.
  async function leave() {
    if (pending) return;
    if (selected.size || moduleDrafts.size) {
      const review = current;
      const accepted = await ask(tr("Закрыть сравнение? Отметки не сохранятся."), {
        title: tr("Закрытие сравнения"),
        yes: tr("Закрыть"),
        no: tr("Остаться"),
        danger: true,
      });
      if (!accepted || current !== review) return;
    }
    await finish("cancel");
  }

  search.oninput = filter.onchange = () => {
    collapsed.clear();
    paint();
  };
  $("mergeExpand").onclick = () => {
    collapsed.clear();
    paint();
  };
  $("mergePrev").onclick = () => {
    page--;
    list.scrollTop = 0;
    paint(false);
  };
  $("mergeNext").onclick = () => {
    page++;
    list.scrollTop = 0;
    paint(false);
  };
  $("mergeHide").onclick = closePreview;
  $("mergeApply").onclick = () => finish("apply");
  $("mergeResume").onclick = () => finish("resume");
  $("mergeCancel").onclick = () => void leave();
  // An open comparison holds the base, so it is closed first.
  for (const [id, command] of [["mergeExport", "exportXml"], ["mergeImport", "importProject"]])
    $(id).onclick = async () => {
      const { application } = current.other;
      await leave();
      if (!dialog.open) openCommand(application, command);
    };
  dialog.oncancel = (e) => {
    e.preventDefault();
    void leave();
  };
  document.addEventListener("keydown", (e) => {
    // Monaco cancels every Escape, and a key that it has used does not come here at all.
    if (e.key !== "Escape" || !dialog.open) return;
    // A window above this one takes the key itself.
    const over = e.target.closest?.("dialog") ?? document.querySelector("dialog:modal:not(#mergeDialog)");
    if (over && over !== dialog) return;
    // The first Escape in a filled search only clears it.
    if (e.target === search && search.value) return;
    // Chromium closes a window without asking at the second Escape that reaches it.
    e.preventDefault();
    if (e.repeat) return;
    if ($("mergePreview").hidden) void leave();
    else closePreview();
  });
  async function openReview(token) {
    if (!dialog.open) show({ ...(await post({ op: "review", token })), fromProcess: true });
  }
  const refreshing = new Set();
  const refreshed = new Set();
  async function refreshMerged(process) {
    if (!process?.mergedProjects || refreshed.has(process.started)) return;
    refreshed.add(process.started);
    // 后台合并期间用户可继续编辑，不能在刷新项目时关闭新产生的草稿。
    const ids = process.mergedProjects.filter(
      (id) => !tabs.some((t) => t.n.workspaceId === id && (t.dirty || t.saving)),
    );
    if (!ids.length || supportEditor.dirty()) return;
    const restoreNavigator = rememberNavigator(ids);
    const views = captureViews(tabs.filter((t) => ids.includes(t.n.workspaceId)));
    for (const id of ids) refreshing.add(id);
    try {
      await refreshProjects(ids);
    } finally {
      for (const id of ids) refreshing.delete(id);
    }
    if (views.length) await supportEditor.restore({ views });
    await restoreNavigator();
  }
  function captureViews(documents) {
    return documents.map((t) => ({
      path: t.n.path,
      mode: t.mode,
      module: t.n.deferred?.module,
      pinned: t.pinned,
      active: t === active,
      ref: t.ref,
    }));
  }
  function reopen(notice) {
    try {
      sessionStorage.setItem(
        "oneC.support.tabs",
        JSON.stringify({
          views: captureViews(tabs),
          message: notice,
        }),
      );
    } catch {
      /* Pinned documents still reopen. */
    }
    // Electron блокирует переходы со страницы. Перезагрузку запрашиваем так же, как при смене языка.
    if (window.oneCReload) window.oneCReload();
    else location.reload();
  }
  return { choose, openReview, reopen, refreshMerged, refreshing: (id) => refreshing.has(id) };
};
