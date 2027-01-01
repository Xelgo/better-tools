window.queryEditor = (() => {
  const { ident, read, encode, sources, split } = window.queryModel;
  const { capture, quote } = window.bslLiteral;

  function withProcessing(target, text) {
    const parameters = new Map();
    const uncommented = text.replace(/"(?:""|[^"])*"|\/\/[^\r\n]*|&([\p{L}_][\p{L}\d_]*)/gu, (token, name) => {
      if (name && !parameters.has(name.toLowerCase())) parameters.set(name.toLowerCase(), name);
      return token.startsWith("//") ? "" : token;
    });
    const statements = split(uncommented, [";"]);
    const last = statements?.findLast(([, statement]) => statement)?.[1];
    const clauses = last && split(last, ["ПОМЕСТИТЬ", "INTO", "ДОБАВИТЬ", "APPEND TO", "ИТОГИ", "TOTALS"]);
    if (!clauses || !/^(ВЫБРАТЬ|SELECT)\s/iu.test(last) ||
        clauses.some(([key]) => ["ПОМЕСТИТЬ", "INTO", "ДОБАВИТЬ", "APPEND TO"].includes(key))) {
      message(tr("Последний запрос пакета должен возвращать выборку."));
      return;
    }
    const { model, processingRange } = target;
    const indent = model.getLineContent(processingRange.startLineNumber);
    const { insertSpaces, tabSize } = model.getOptions();
    const nested = insertSpaces ? " ".repeat(tabSize) : "\t";
    const traversal = clauses.some(([key]) => key === "ИТОГИ" || key === "TOTALS")
      ? "ОбходРезультатаЗапроса.ПоГруппировкам" : "";
    const lines = [
      "Запрос = Новый Запрос;",
      "Запрос.Текст = " + quote({ indent }, text) + ";",
      ...Array.from(parameters.values(), name =>
        `Запрос.УстановитьПараметр("${name}", Неопределено); // Укажите значение параметра`),
      `Выборка = Запрос.Выполнить().Выбрать(${traversal});`,
      "Пока Выборка.Следующий() Цикл",
      nested + "// Обработайте текущую строку выборки",
      "КонецЦикла;",
    ];
    return indent + lines.join("\n" + indent);
  }

  function replacement(target, text) {
    if (target.mode === "selection") return text;
    const literal = quote(target, text);
    if (target.mode === "literal") return literal;
    if (target.mode === "assignment") return literal + (target.terminated ? "" : ";");
    return (
      "Запрос = Новый Запрос;\n" +
      target.indent +
      "Запрос.Текст = " +
      literal +
      ";" +
      (target.hasTail ? "\n" + target.indent : "")
    );
  }

  let draft, catalog, target, dialog, page, manual, original, loading, batch, stmt, inventory, metadata;
  function joinCandidates(a, b) {
    if (a.node && a.node === b.node && a.name !== b.name)
      return [a.alias + ".Ссылка = " + b.alias + ".Ссылка"];
    const references = (from, to) => {
      if (to.name.split(".").length !== 2 || !to.fields?.some((f) => f.name === "Ссылка"))
        return [];
      const type = to.name.replace(".", "Ссылка.");
      return (from.fields || [])
        .filter((f) => f.type === type)
        .map((f) => from.alias + "." + f.name + " = " + to.alias + ".Ссылка");
    };
    return [...references(a, b), ...references(b, a)];
  }
  function message(value) {
    $("queryMessage").textContent = value;
    $("queryMessage").title = value;
  }
  function validate(draft) {
    if (draft.mode && !ident.test(draft.temp)) return tr("Укажите имя временной таблицы");
    if (draft.mode === "УНИЧТОЖИТЬ") return "";
    if (
      draft.sets.length &&
      draft.fields.some((f) => !f.fn && !draft.sets.some((set) => set.includes(f)))
    )
      return tr("Включите каждое поле в группировку");
    if (!draft.tables.length && !draft.fields.length)
      return tr("Выберите таблицу или введите выражение");
    if (draft.fields.some((f) => f.fn || f.group) && draft.fields.some((f) => !f.fn && !f.group))
      return tr("Укажите группировку для остальных полей");
    if (draft.tables.slice(1).some((t) => t.join && !t.on.trim()))
      return tr("Укажите условие на вкладке «Связи»");
    if (draft.fields.some((f) => !f.expr.trim() || (f.alias && !ident.test(f.alias))))
      return tr("Проверьте выражения и псевдонимы");
    const names = draft.fields.map((f) => normalized(f.alias)).filter(Boolean);
    if (names.length !== new Set(names).size) return tr("Псевдонимы полей должны различаться");
    if (draft.top && !/^[1-9]\d{0,8}$/.test(draft.top))
      return tr("Проверьте ограничение количества строк");
    return "";
  }

  function removeField(q, f) {
    q.fields = q.fields.filter((x) => x !== f);
    q.sort = q.sort.filter((x) => x.field !== f);
    for (const index of q.indexes) index.fields = index.fields.filter((x) => x !== f);
    q.sets = q.sets.map((set) => set.filter((x) => x !== f));
  }
  const ctx = {
    activate,
    changePage,
    message,
    preview,
    removeField,
    joinCandidates,
    designNested,
    get draft() {
      return draft;
    },
    get catalog() {
      return catalog;
    },
    get dialog() {
      return dialog;
    },
    get page() {
      return page;
    },
    get manual() {
      return manual;
    },
    get batch() {
      return batch;
    },
    get stmt() {
      return stmt;
    },
    get inventory() {
      return inventory;
    },
    get text() {
      return $("queryText").value;
    },
  };
  const ui = window.createQueryControls(ctx);
  const { button, empty, bar, el } = ui;
  const views = window.createQueryPages(ctx, ui);
  const {
    paintJoins,
    wherePage,
    groups,
    paintExtra,
    paintUnion,
    paintOrder,
    paintTotals,
    paintIndex,
    paintReport,
    paintBatch,
    paintScheme,
    paintRail,
    paintCriteria,
  } = views;
  const tables = window.createQuerySources(ctx, ui, views);
  const { paintCatalog, paintTables, paintFields, fetchTable } = tables;
  ui.hints = window.createQueryHints(ctx, ui, fetchTable);
  function activate(statement, q, next) {
    stmt = statement;
    draft = q;
    catalog = sources(batch, stmt, inventory);
    tables.reset();
    $("querySearch").value = $("queryValue").value = "";
    for (const id of ["queryFields", "queryTables", "queryCatalog", "querySelected"])
      $(id).scrollTop = 0;
    $("queryWhere").value = draft.where;
    $("queryHaving").value = draft.having;
    paintCatalog();
    paintRail();
    changePage(next);
  }
  const pages = {
    sources: () => {
      paintTables();
      paintFields();
    },
    joins: paintJoins,
    where: wherePage,
    group: groups,
    extra: paintExtra,
    union: paintUnion,
    order: paintOrder,
    totals: paintTotals,
    index: paintIndex,
    builder: paintReport,
    batch: paintBatch,
  };
  function visiblePages() {
    return Array.from($("queryTabs").querySelectorAll("[data-page]")).filter((b) => !b.hidden);
  }
  function changePage(name) {
    const mode = stmt[0].mode;
    for (const b of $("queryTabs").querySelectorAll("[data-page]")) {
      const key = b.dataset.page;
      b.hidden =
        mode === "УНИЧТОЖИТЬ"
          ? !["extra", "batch"].includes(key)
          : key === "index"
            ? mode !== "ПОМЕСТИТЬ"
            : !!mode && ["order", "totals"].includes(key);
    }
    const tabs = visiblePages();
    page = tabs.find((b) => b.dataset.page === name)?.dataset.page || tabs[0].dataset.page;
    for (const tab of tabs) tab.setAttribute("aria-pressed", String(tab.dataset.page === page));
    $("queryBack").disabled = tabs[0].dataset.page === page;
    $("queryNext").disabled = tabs.at(-1).dataset.page === page;
    for (const n of dialog.querySelectorAll("[data-section]"))
      n.hidden = n.dataset.section !== page;
    pages[page]();
  }
  function step(dir) {
    const tabs = visiblePages(),
      next = tabs[tabs.findIndex((b) => b.dataset.page === page) + dir];
    if (next) {
      changePage(next.dataset.page);
      next.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  }
  function clearFindings() {
    $("queryFindings").hidden = $("queryRevert").hidden = true;
  }
  // Lines are not wrapped and the letters have one width, so the place is counted.
  function reveal(start, end = start) {
    const field = $("queryText"), style = getComputedStyle(field), pen = document.createElement("canvas").getContext("2d");
    field.focus();
    field.setSelectionRange(start, end);
    pen.font = style.font;
    const lines = field.value.slice(0, start).split("\n");
    const top = (lines.length - 1) * parseFloat(style.lineHeight), left = pen.measureText(lines.at(-1).replace(/\t/g, "    ")).width;
    if (top < field.scrollTop || top > field.scrollTop + field.clientHeight / 2) field.scrollTop = top - field.clientHeight / 3;
    if (left < field.scrollLeft || left > field.scrollLeft + field.clientWidth * 0.7) field.scrollLeft = left - field.clientWidth / 3;
  }
  // Change the text as if it was typed, so Ctrl+Z returns it.
  function type({ start, end, text }) {
    const field = $("queryText"), silent = (e) => e.stopPropagation();
    field.focus();
    field.setSelectionRange(start, end);
    // The suggestions open only for what the user types.
    field.addEventListener("input", silent);
    document.execCommand(text ? "insertText" : "delete", false, text);
    field.removeEventListener("input", silent);
    $("queryRevert").hidden = false;
  }
  function formatText() {
    const field = $("queryText"), text = field.value;
    if (!text.trim()) return message(tr("В тексте нет запроса."));
    let next;
    try {
      next = window.queryCheck.layout(text);
    } catch (err) {
      return message(tr("Текст не изменён. {message}", { message: (err.message) + "" }));
    }
    if (next === text) return message(tr("Отступы уже расставлены."));
    // The cursor stays at the same word.
    const passed = text.slice(0, field.selectionStart).replace(/\s/g, "").length;
    let caret = 0;
    for (let n = 0; n < passed; caret++) if (/\S/.test(next[caret])) n++;
    type({ start: 0, end: text.length, text: next });
    reveal(caret);
    message(tr('Изменены только пробелы и переносы строк. Для возврата к полям нажмите "Разобрать текст".'));
  }
  function finding(text, { at, length, message: reason, fix }) {
    const row = el("div", "qfinding");
    const line = text.slice(0, at).split("\n").length;
    row.append(button(tr("Строка {line}. {reason}", { line: (line) + "", reason: (reason) + "" }), () => reveal(at, at + length), "", tr("Показать место в тексте")));
    if (!fix) return row;
    const from = text.lastIndexOf("\n", fix.start - 1) + 1, next = window.queryCheck.edit(text, fix);
    const to = (value, end) => value.slice(from, (value + "\n").indexOf("\n", end)).trim();
    row.append(
      el("del", "", to(text, fix.end)),
      el("ins", "", to(next, fix.start + fix.text.length)),
      button(tr("Исправить"), () => {
        type(fix);
        verify();
      }),
    );
    return row;
  }
  // The pages are closed while the text is edited, the diagram stays available.
  function showScheme() {
    const area = $("querySchemeArea"), dialog = $("querySchemeDialog"), field = $("queryText");
    let list;
    try {
      list = window.queryBatch.read(field.value);
    } catch (err) {
      return message(tr("Схему не построить. {value}", { value: (err.message.replace(/[«»]/g, '"')) + "" }));
    }
    if (!list.length) return message(tr("В тексте нет запроса."));
    dialog.showModal();
    const at = list.findLastIndex((item) => item.start <= field.selectionStart);
    window.queryBatch.draw(area, list, ui, {
      current: Math.max(at, 0),
      open: (i) => {
        dialog.close();
        reveal(list[i].start, list[i].start + list[i].text.length);
      },
    });
    area.querySelector(".qblock.chosen > button")?.focus();
  }
  function verify() {
    findErrors().catch((err) => message(err.message));
  }
  async function findErrors() {
    const text = $("queryText").value, serial = loading;
    if (!text.trim()) return message(tr("В тексте нет запроса."));
    const { findings, partial } = await window.queryCheck.check(text, { inventory, ...metadata });
    if (serial !== loading || !dialog.open || $("queryText").value !== text) return;
    const shown = findings.slice(0, 100);
    $("queryFindings").replaceChildren(...shown.map((item) => finding(text, item)));
    $("queryFindings").hidden = !findings.length;
    let result = findings.length ? tr("Найдено ошибок: {length}.", { length: (findings.length) + "" }) : tr("Ошибок не найдено.");
    if (shown.length < findings.length) result += tr(" Показаны первые {length}.", { length: (shown.length) + "" });
    if (partial) result += tr(" Часть текста не проверена: в нём есть подстановки или запрос не удалось разобрать.");
    if (metadata.linked) result += tr(" Поля проверены по доступным таблицам проекта и расширений.");
    else if (!metadata.complete) result += tr(" Таблицы и поля не сверены: в проекте не вся конфигурация.");
    message(result);
  }
  function preview() {
    if (manual) return;
    clearFindings();
    let problem = "";
    for (const s of batch) {
      if (s.some((q) => q.fields.length !== s[0].fields.length))
        problem = tr("Проверьте количество полей в объединении");
      for (const q of s) problem ||= validate(q);
    }
    $("queryText").value = encode(batch);
    message(problem || batch.find((s) => s.notice)?.notice.replace(/[«»]/g, '"') || "");
    $("queryApply").disabled = !!problem;
    original = false;
    if (page === "batch") paintScheme();
  }
  function textMode(on) {
    manual = on;
    $("queryParse").hidden = $("queryScheme").hidden = !on;
    $("queryWorkspace").inert = $("queryTabs").inert = $("queryBranches").inert = on;
    dialog.classList.toggle("expanded", on);
    if (on) {
      message(tr("Для возврата к полям нажмите «Разобрать текст»."));
      $("queryApply").disabled = !$("queryText").value.trim();
    }
  }
  function load(text, opening) {
    const serial = ++loading;
    loadQuery(text, opening, serial).catch(err => {
      if (serial === loading && dialog.open) {
        textMode(true);
        message(tr("Исходный текст не изменён. {value}", { value: (err.message.replace(/[«»]/g, '"')) + "" }));
      }
    });
  }
  async function loadQuery(text, opening, serial) {
    const parsed = read(text, inventory);
    $("queryApply").disabled = true;
    $("queryWorkspace").inert = $("queryTabs").inert = $("queryBranches").inert = true;
    try {
      await Promise.all(
        parsed.flatMap((s) => s.flatMap((q) => q.tables.filter((t) => t.node).map(fetchTable))),
      );
    } catch {
      if (serial === loading) {
        textMode(true);
        message(tr("Таблица недоступна. Проверьте текст запроса."));
      }
      return;
    }
    if (serial !== loading || !dialog.open) return;
    batch = parsed;
    textMode(false);
    activate(batch[0], batch[0][0], "sources");
    preview();
    if (text) $("queryText").value = text;
    original = opening && !!text;
    if (opening) $("querySearch").focus();
  }
  function open() {
    const model = editor.getModel();
    if (
      !model ||
      model.getLanguageId() !== "bsl" ||
      active?.saving ||
      dialog.open
    )
      return;
    const selection = editor.getSelection();
    const readOnly = editor.getOption(monaco.editor.EditorOption.readOnly);
    target = { model, readOnly, version: model.getVersionId(), ...capture(model, selection) };
    const line = model.getLineContent(selection.endLineNumber);
    const tail = line.slice(selection.endColumn - 1);
    if (!readOnly && target.mode === "new" && !line.trim()) {
      const row = selection.endLineNumber;
      target.processingRange = new monaco.Range(row, 1, row, line.length + 1);
    }
    target.terminated = /^\s*;/.test(tail);
    target.hasTail = !!tail.trim();
    start();
  }
  function openSchema(source, accept) {
    if (!dialog || dialog.open || active?.mode !== "dcs" || active.saving || !active.support) return;
    target = { source, accept };
    start();
  }
  async function openList(source, accept, textOnly) {
    await window.editorReady;
    if (dialog.open || active?.mode !== "form" || active.saving || !active.support) return;
    target = { source, accept, list: true, textOnly };
    start();
  }
  const drafts = new WeakMap();
  async function openProject(project) {
    await window.editorReady;
    if (dialog.open || projects.forPath(project.cfg.path) !== project) return;
    target = { project, source: drafts.get(project) || "" };
    start(project.cfg, project.label);
  }
  function start(source = active.n, title = tabCaption(active)) {
    const extra = new Map(projects.contextProjects(source).map(n => [n.workspaceId, n.label]));
    inventory = window.queryMetadata.inventory(source);
    // A linked extension can validate known tables, but it cannot prove that
    // a table absent from its IDE context is absent from the infobase.
    const project = projects.forPath(source.path)?.project;
    metadata = {
      complete: !!inventory.length && !extra.size && (project?.kind === "configuration" || (project?.kind === "external" && !!project.owner)),
      linked: !!project?.owner && (project.kind === "extension" || extra.size > 0) &&
        projects.nodes.some(n => n.workspaceId === project.owner && !!n.cfg && !n.error && !n.offline),
      common: bslContext.group("CommonAttribute", source).map((node) => node.label),
    };
    clearFindings();
    $("queryHeading").textContent = target.project ? tr("Консоль запросов") : tr("Конструктор запроса");
    const origin = $("querySourceFile");
    origin.textContent = title + (extra.size ? tr(" · Контекст IDE · наличие таблиц в ИБ не проверено") : "");
    origin.title = [origin.textContent, ...extra.values()].join("\n");
    $("queryApply").textContent = target.project ? tr("Оставить черновик") : tr("ОК");
    $("queryApply").hidden = !!target.readOnly;
    $("queryCancel").textContent = target.readOnly ? tr("Закрыть") : tr("Отмена");
    $("queryProcessingOption").hidden = !target.processingRange;
    $("queryProcessing").checked = false;
    $("queryHint").textContent = target.readOnly
      ? tr("Исходный модуль доступен только для чтения.")
      : target.project
      ? tr("Только проектирование · черновик хранится до закрытия окна IDE")
      : target.list
      ? tr("Изменения попадут в настройки списка · Ctrl+Enter")
      : target.accept
      ? tr("Изменения попадут в черновик СКД · Ctrl+Enter")
      : tr("Изменения попадут в черновик модуля · Ctrl+Enter");
    $("queryText").value = target.source;
    $("queryApply").disabled = true;
    original = true;
    dialog.showModal();
    if (target.textOnly) {
      textMode(true);
      $("queryText").focus();
    } else load(target.source, true);
  }
  // Reuse the full wizard for a subquery. Keep the parent model itself,
  // including temporary sources, attached comments and the active branch.
  const parents = [];
  function designNested(area, value) {
    const sub = $("querySub");
    const labels = ["queryHeading", "queryApply", "queryHint", "querySourceFile"];
    const parent = {
      batch, stmt, draft, inventory, original, area, text: ctx.text,
      children: [...sub.childNodes], keydown: sub.onkeydown,
      labels: labels.map(id => [id, $(id).textContent]),
      processing: $("queryProcessingOption").hidden,
      disabled: $("queryApply").disabled, message: $("queryMessage").textContent,
    };
    parents.push(parent);
    sub.close();
    $("queryHeading").textContent = tr("Вложенный запрос");
    $("querySourceFile").textContent = sub.querySelector("textarea:last-of-type").value;
    $("queryApply").textContent = tr("ОК");
    $("queryHint").textContent = tr("Вернуться к внешнему запросу");
    $("queryProcessingOption").hidden = true;
    inventory = catalog;
    $("queryText").value = value;
    clearFindings();
    load(value, true);
  }
  function returnToParent(save) {
    const parent = parents.at(-1), value = ctx.text;
    if (save && !window.queryModel.subquery(value, inventory))
      return message(tr("Нужен один вложенный запрос выборки"));
    parents.pop();
    ++loading;
    ({ batch, inventory, original } = parent);
    textMode(false);
    clearFindings();
    activate(parent.stmt, parent.draft, "sources");
    $("queryText").value = parent.text;
    $("queryProcessingOption").hidden = parent.processing;
    $("queryApply").disabled = parent.disabled;
    message(parent.message);
    for (const [id, text] of parent.labels) $(id).textContent = text;
    const sub = $("querySub");
    sub.replaceChildren(...parent.children);
    sub.onkeydown = parent.keydown;
    if (save) parent.area.value = value;
    sub.showModal();
    parent.area.focus();
  }
  function apply() {
    if (!target || target.readOnly || $("queryApply").disabled) return;
    if (parents.length) return returnToParent(true);
    if (target.project) {
      drafts.set(target.project, $("queryText").value);
      dialog.close();
      return;
    }
    if (target.accept) {
      if (!original && !target.accept($("queryText").value)) {
        message(target.list ? tr("Форма изменилась. Скопируйте текст и откройте список заново.")
          : tr("Схема изменилась. Скопируйте текст и откройте конструктор заново."));
        return;
      }
      dialog.close();
      return;
    }
    const { model, range, version } = target;
    if (
      editor.getModel() !== model ||
      model.getVersionId() !== version ||
      active.saving ||
      editor.getOption(monaco.editor.EditorOption.readOnly)
    ) {
      message(tr("Модуль изменился. Скопируйте текст и откройте конструктор заново."));
      return;
    }
    if (!original) {
      const query = $("queryText").value;
      const processing = target.processingRange && $("queryProcessing").checked;
      const text = processing ? withProcessing(target, query) : replacement(target, query);
      if (text === undefined) return;
      editor.pushUndoStop();
      editor.executeEdits("queryBuilder", [
        { range: processing ? target.processingRange : range, text, forceMoveMarkers: true },
      ]);
      editor.pushUndoStop();
    }
    dialog.close();
  }
  function install(instance) {
    dialog = $("queryDialog");
    loading = 0;
    instance.addAction({
      id: "one-c.query",
      label: tr("Конструктор запроса…"),
      contextMenuGroupId: "1_modification",
      contextMenuOrder: 1,
      precondition: "editorLangId == bsl",
      keybindings: [monaco.KeyMod.CtrlCmd | monaco.KeyMod.Alt | monaco.KeyCode.KeyQ],
      run: open,
    });
    $("queryClose").onclick = $("queryCancel").onclick = () => parents.length ? returnToParent(false) : dialog.close();
    dialog.oncancel = e => {
      if (parents.length && e.target === dialog) {
        e.preventDefault();
        returnToParent(false);
      }
    };
    dialog.onclose = () => {
      // The event comes with the next frame, the dialog can be open again by then.
      if (dialog.open) return;
      loading++;
      parents.length = 0;
      const focusEditor = target?.model;
      target = draft = catalog = batch = stmt = inventory = null;
      tables.reset();
      views.reset();
      if (focusEditor) editor.focus();
    };
    dialog.onkeydown = (e) => {
      if (e.key === "F1") {
        e.preventDefault();
        $("queryHelp").click();
      }
      if (e.ctrlKey && e.code === "KeyF" && !manual && draft) {
        e.preventDefault();
        changePage("sources");
        $("querySearch").focus();
      }
      if (e.key === "Enter" && e.ctrlKey) {
        e.preventDefault();
        apply();
      }
      e.stopPropagation();
    };
    tables.install();
    ui.hints.install(dialog);
    $("queryLimit").onchange = (e) => {
      draft.top = e.target.checked ? "1" : "";
      paintExtra();
      preview();
    };
    $("queryNext").onclick = () => step(1);
    $("queryBack").onclick = () => step(-1);
    $("queryPreview").onclick = () => $("queryExpand").click();
    $("queryHelp").onclick = () => {
      const d = $("querySub");
      d.onkeydown = (e) => e.stopPropagation();
      d.replaceChildren(
        bar(el("strong", "", tr("Конструктор запроса"))),
        empty(
          tr("Дважды щёлкните по таблице, затем по полю. Перетащите таблицу на другую для настройки связи. Стрелки переносят один или все элементы."),
        ),
        empty(tr("Ctrl или ⌘ добавляет поле к выделению, Shift выделяет диапазон. Дважды щёлкните по табличной части, чтобы выбрать колонки или добавить её как отдельную таблицу.")),
        empty(
          tr("В «Дополнительно» задайте тип запроса. Для создания временной таблицы доступна вкладка «Индекс». Добавьте следующий запрос на вкладке «Пакет запросов» и переключайтесь справа."),
        ),
        empty(
          tr("В выражении или тексте запроса нажмите Ctrl+Пробел. После точки появятся поля. Стрелки выбирают вариант, Enter или Tab вставляет его, Esc закрывает список."),
        ),
        empty(
          tr('Кнопка "Форматировать" меняет только отступы и переносы строк. Кнопка "Проверить" находит ошибки. Нажмите на ошибку, чтобы увидеть её место. Исправление показано до того, как вы его примете.'),
        ),
        empty(
          tr('На вкладке "Пакет запросов" показана схема: какой запрос создаёт временную таблицу и где она нужна. Нажмите на блок, чтобы открыть запрос. Кнопка "Поля" показывает, откуда берётся каждое поле.'),
        ),
        empty(tr(
          "Кнопка «Запрос» разворачивает текст. После ручного изменения нажмите «Разобрать текст». {value}Esc отменяет изменения. Выполнение запроса недоступно.", { value: (target.readOnly ? "" : target.project ? tr("Ctrl+Enter оставляет черновик для этого проекта до закрытия окна IDE. ") :
            tr("Ctrl+Enter применяет изменения в черновике. ")) + "" }
        )),
        button(tr("Закрыть"), () => d.close()),
      );
      d.showModal();
    };
    $("queryTabs").onclick = (e) => {
      if (e.target.dataset.page) changePage(e.target.dataset.page);
    };
    for (const [id, k] of [
      ["queryWhere", "where"],
      ["queryHaving", "having"],
      ["queryTop", "top"],
      ["queryDistinct", "distinct"],
      ["queryAllowed", "allowed"],
    ])
      $(id).oninput = (e) => {
        draft[k] = e.target.type === "checkbox" ? e.target.checked : e.target.value;
        if (k === "where") paintCriteria();
        preview();
      };
    $("queryAddFilter").onclick = () => {
      const left = $("queryOperand").value,
        op = $("queryCompare").value;
      if (!left) return message(tr("Выберите таблицу"));
      const value = $("queryValue").value.trim() || "&" + left.split(".").pop();
      const right = op.startsWith("ЕСТЬ")
        ? ""
        : op === "В" || op === "В ИЕРАРХИИ"
          ? " (" + value + ")"
          : op === "МЕЖДУ" && !$("queryValue").value
            ? " " + value + "От И " + value + "До"
            : " " + value;
      draft.where += (draft.where.trim() ? "\n    И " : "") + left + " " + op + right;
      $("queryWhere").value = draft.where;
      paintCriteria();
      preview();
    };
    $("queryText").oninput = () => {
      loading++;
      original = false;
      clearFindings();
      textMode(true);
    };
    $("queryFormat").onclick = formatText;
    $("queryVerify").onclick = verify;
    $("queryScheme").onclick = showScheme;
    $("querySchemeClose").onclick = () => $("querySchemeDialog").close();
    $("querySchemeDialog").onkeydown = (e) => e.stopPropagation();
    $("queryRevert").onclick = () => {
      $("queryText").focus();
      document.execCommand("undo");
    };
    $("queryParse").onclick = () => load($("queryText").value, false);
    $("queryExpand").onclick = () => {
      if (manual) load($("queryText").value, false);
      else if (dialog.classList.toggle("expanded")) $("queryText").focus();
    };
    $("queryApply").onclick = apply;
  }
  return { install, openSchema, openList, openProject };
})();
