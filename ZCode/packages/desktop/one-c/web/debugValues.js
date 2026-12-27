window.createDebugValues = ({ bodies, request, panel, debugContext, current, empty, table, cell, remove }) => {
  const watches = [];
  const valueRows = { watch: [], locals: [] };
  let locals = [];
  const results = new Map();
  let selected, collection, entry, dialogEditor, conditionEditor, generation = 0;
  const stopped = () => !!debugContext().stop;
  const inspector = createDebugInspector({ request, debugContext, empty, table, cell });

  function invalidate() {
    ++generation;
    inspector.closeAll();
    entry?.trigger("debug", "hideSuggestWidget");
    dialogEditor?.trigger("debug", "hideSuggestWidget");
    conditionEditor?.trigger("debug", "hideSuggestWidget");
  }

  function reset() {
    invalidate();
    locals = [];
    results.clear();
    selected = collection = undefined;
    renderValues();
    void inspect(generation);
  }

  async function inspect(token, expressions = [...watches], withLocals = true) {
    const data = { op: "evaluate", ...debugContext() };
    if (!data.stop) return;
    if (withLocals) expressions.unshift(undefined);
    for (const expression of expressions) {
      if (generation !== token) return;
      if (expression !== undefined && !watches.includes(expression)) continue;
      const loading = expression === undefined ? undefined : { name: expression, value: tr("Вычисление…") };
      if (loading) {
        results.set(expression, loading);
        renderTable("watch");
      }
      let values;
      try {
        ({ values } = await request({ ...data, expression }));
      } catch (e) {
        values = [{ name: expression || tr("Переменные"), type: "Ошибка", value: e.message }];
      }
      if (generation !== token) return;
      if (expression === undefined) {
        locals = values.map((row) => ({ ...row, expression: row.name, path: [] }));
        renderTable("locals");
      } else if (results.get(expression) === loading) {
        const value = { ...values[0], expression };
        results.set(expression, value);
        // 用户可能先选中尚未计算的监视表达式，结果返回时补全同一选择。
        if (selected?.tab === "watch" && selected.value.name === expression && !selected.value.path?.length) {
          selected.value = value;
          showCollection(value);
        }
        renderTable("watch");
      }
    }
  }

  function addWatch(expression) {
    if (!expression || watches.includes(expression)) return;
    watches.push(expression);
    renderValues();
    void inspect(generation, [expression], false);
  }

  function renderValues() {
    renderTable("watch");
    renderTable("locals");
    renderCollection();
  }

  function flattened(values) {
    const flat = [];
    const pending = values.map((value) => ({ value, depth: 0 })).reverse();
    while (pending.length) {
      const row = pending.pop();
      flat.push(row);
      if (row.value.open) {
        const children = row.value.children || [
          { name: "", value: row.value.error || tr("Загрузка…"), type: row.value.error ? "Ошибка" : "" },
        ];
        for (let i = children.length - 1; i >= 0; i--)
          pending.push({ value: children[i], depth: row.depth + 1 });
        if (!children.length)
          pending.push({ value: { name: "", value: tr("Нет свойств") }, depth: row.depth + 1 });
      }
    }
    return flat;
  }

  function renderTable(tab) {
    const watch = tab === "watch";
    const roots = watch
      ? watches.map(
          (name) => results.get(name) || { name, value: stopped() ? tr("Вычисление…") : "—", type: "" },
        )
      : locals;
    const values = (valueRows[tab] = flattened(roots));
    bodies[tab].innerHTML = !values.length
      ? empty(
          watch
            ? tr("Добавьте выражение или выберите «Добавить в табло» в меню редактора")
            : stopped()
              ? tr("Нет локальных переменных")
              : tr("Локальные переменные появятся при остановке"),
        )
      : table(
          [watch ? tr("Выражение") : tr("Переменная"), tr("Значение"), tr("Тип"), ""],
          values
            .map(
              ({ value: v, depth }, i) => {
                const expand = watch && v.expandable
                  ? `<button data-expand aria-expanded="${!!v.open}" aria-label="${v.open ? tr("Свернуть") : tr("Раскрыть")} ${esc(v.name)}">${v.open ? "▾" : "▸"}</button>`
                  : "";
                const root = !depth && watch;
                const controls = v.name
                  ? `<button data-value-menu aria-label="${esc(tr("Действия"))}" title="${esc(tr("Действия"))}">⋯</button>`
                  : "";
                return `<tr data-value-row="${i}" ${v.name ? 'tabindex="0"' : ""}
                  class="${v === selected?.value ? "dbgSelected " : ""}${v.type === "Ошибка" ? "warning" : ""}">
                  <td class="dbgName" data-dbg-name title="${esc(v.name)}" style="--dbg-depth:${depth}">
                    ${expand}<span>${esc(v.name)}</span></td>${cell(v.value)}${cell(v.type === "Ошибка" ? tr("Ошибка") : v.type)}
                  <td class="dbgRowActions">${controls}${root ? remove(watches.indexOf(v.name)) : ""}
                    ${!watch && v.expression && v.type !== "Ошибка" ? `<button data-watch>${esc(tr("В табло"))}</button>` : ""}</td></tr>`;
              },
            )
            .join(""),
        );
  }

  function rowAt(e) {
    const row = e.target.closest("[data-value-row]");
    return row ? valueRows[e.currentTarget.dataset.debug]?.[row.dataset.valueRow] : undefined;
  }

  async function expandValue(value, control) {
    value.open = !value.open;
    const token = generation;
    const focus = () => bodies.watch.querySelector(
      `[data-value-row="${valueRows.watch.findIndex((row) => row.value === value)}"] [data-expand]`,
    )?.focus({ preventScroll: true });
    const restoreFocus = control.ownerDocument.activeElement === control;
    if (!value.open || value.children || value.loading) {
      renderTable("watch");
      if (restoreFocus) focus();
      return;
    }
    value.error = "";
    value.loading = true;
    renderTable("watch");
    if (restoreFocus) focus();
    try {
      const { values } = await request({
        op: "evaluate", ...debugContext(), expression: value.expression, path: value.path, view: "context",
      });
      value.children = values.map((child) => ({ ...child, expression: value.expression }));
    } catch (error) {
      value.error = error.message;
    } finally {
      value.loading = false;
      if (token === generation && value.open && valueRows.watch.some((row) => row.value === value)) {
        const currentControl = bodies.watch.ownerDocument.activeElement;
        const focused = bodies.watch.contains(currentControl) &&
          currentControl.closest("[data-value-row]")?.dataset.valueRow ===
            String(valueRows.watch.findIndex((row) => row.value === value));
        renderTable("watch");
        if (focused) focus();
      }
    }
  }

  function renderCollection() {
    const body = bodies.collections;
    const view = collection;
    if (!view) {
      body.innerHTML = empty(tr("Выберите коллекцию в табло"));
      return;
    }
    const { value, count } = view;
    body.innerHTML =
      `<div class="dbgInfo"><strong title="${esc(value.name)}">${esc(value.name)}</strong>
        ${esc(value.type === "Ошибка" ? tr("Ошибка") : value.type)}${count === undefined ? "" : tr(" · Элементов {count}", { count: `${count}` })}
        <button type="button" data-open-collection>${icon("maximize-2")}${esc(tr("Открыть"))}</button></div>` +
      inspector.grid(view);
  }

  function loadCollection(view) {
    const token = generation;
    return inspector.load(view, renderCollection, () => token === generation && collection === view);
  }

  function selectValue(value, row) {
    const tab = row.closest("[data-debug]").dataset.debug;
    selected = { tab, value };
    for (const tab of ["watch", "locals"])
      bodies[tab].querySelector(".dbgSelected")?.classList.remove("dbgSelected");
    row.classList.add("dbgSelected");
    if (tab === "watch") showCollection(value);
  }

  function showCollection(value) {
    if (stopped() && value.collection) {
      if (!panelDock.isActive($("dbgCollections"))) panel("collections");
      if (collection?.value === value) return;
      collection = { value, rows: [] };
      bodies.collections.scrollTop = 0;
      void loadCollection(collection);
    } else {
      collection = undefined;
      renderCollection();
    }
  }

  function resetWatch(expression) {
    if (selected?.tab === "watch" && (selected.value.expression || selected.value.name) === expression)
      selected = undefined;
    if (collection?.value.expression === expression) {
      collection = undefined;
      renderCollection();
    }
    results.delete(expression);
  }

  function watchContext(point) {
    const token = generation;
    const data = debugContext();
    const frame = current();
    const location = point || (data.stop ? frame : active?.mode === "bsl" ? active : undefined);
    const live = data.stop && (!point || (!point.lost && point.path === frame?.path));
    const line = location?.line ?? editor?.getPosition()?.lineNumber;
    return {
      path: location?.path, line, requireSource: !!point,
      locals: live ? locals : [],
      valid: () => token === generation && (!point || (!point.lost && line === point.line)),
      async properties([expression, ...path]) {
        if (!live || token !== generation || !expression) return;
        // Never send a call or the draft expression to 1C for completion.
        const result = await request({ op: "evaluate", ...data, expression, path, view: "context" });
        if (token === generation) return result;
      },
    };
  }

  function editWatch(name) {
    return editExpression(tr("Изменить выражение"), name, (expression) => {
      if (name === expression) return;
      if (!expression) throw Error(tr("Укажите выражение BSL"));
      if (watches.includes(expression)) throw Error(tr("Выражение уже есть в табло"));
      const index = watches.indexOf(name);
      if (index < 0) return;
      watches[index] = expression;
      resetWatch(name);
      renderTable("watch");
      void inspect(generation, [expression], false);
    });
  }

  function expressionEditor(container, { value = "", point, inline = false }) {
    const input = monaco.editor.create(container, {
      value, language: "bsl", ariaLabel: point ? tr("Условие срабатывания") : tr("Выражение BSL"), automaticLayout: true,
      minimap: { enabled: false }, stickyScroll: { enabled: false }, folding: false,
      lineNumbers: "off", lineDecorationsWidth: 0, glyphMargin: false, overviewRulerLanes: 0,
      renderLineHighlight: "none", scrollBeyondLastLine: false,
      wordBasedSuggestions: "off", fixedOverflowWidgets: true,
      unicodeHighlight: { ambiguousCharacters: false, nonBasicASCII: false },
      tabFocusMode: true, links: false,
      ...(inline ? {
        placeholder: point ? tr("Без условия") : tr("Выражение BSL"), lineHeight: 18, wordWrap: "off",
        contextmenu: !point,
        scrollbar: { horizontal: "hidden", vertical: "hidden", alwaysConsumeMouseWheel: false },
      } : { wordWrap: "on", padding: { top: 6, bottom: 6 } }),
    });
    bslContext.attachExpression(input.getModel(), () => watchContext(point));
    if (inline) input.onDidChangeModelContent(() => {
      const model = input.getModel();
      if (model.getLineCount() > 1) {
        input.setValue(model.getLinesContent().join(" "));
        input.setPosition(model.getFullModelRange().getEndPosition());
      }
    });
    return input;
  }

  function editCondition(field, point, finish) {
    const host = document.createElement("div");
    host.className = "dbgCondition";
    field.after(host);
    field.hidden = true;
    const value = field.value;
    const input = expressionEditor(host, { value, point, inline: true });
    conditionEditor = input;
    let cancelled = false;
    const actions = ["Enter", "Escape"].map(key => input.addAction({
      id: "debug.condition." + key,
      label: key === "Enter" ? tr("Применить условие") : tr("Отменить правку"),
      keybindings: [monaco.KeyCode[key]],
      keybindingContext: "editorTextFocus && !suggestWidgetVisible",
      run: () => {
        cancelled = key === "Escape";
        document.activeElement.blur();
      },
    }));
    // Leave Tab to the browser even when Monaco offers a completion.
    host.addEventListener("keydown", (e) => {
      if (e.key === "Tab") e.stopPropagation();
    }, true);
    host.addEventListener("focusout", (e) => {
      if (host.contains(e.relatedTarget)) return;
      const draft = input.getValue();
      conditionEditor = undefined;
      for (const action of actions) action.dispose();
      input.dispose();
      host.remove();
      field.hidden = false;
      finish(cancelled || draft === value ? undefined : draft.trim());
    });
    input.setPosition(input.getModel().getFullModelRange().getEndPosition());
    input.focus();
  }

  async function editExpression(title, value, apply, point) {
    await window.editorReady;
    projects.modal(title, `<div class="dbgEdit">
      <div>${esc(tr("Выражение BSL"))} <span class="dbgHint">${esc(tr("Ctrl+Пробел — подсказки"))}</span></div>
      <div id="dbgEditExpression"></div></div>`, tr("Применить"), () => apply(input.getValue().trim()));
    const input = expressionEditor($("dbgEditExpression"), { value, point });
    dialogEditor = input;
    $("wsDialog").addEventListener("close", () => {
      if (dialogEditor === input) dialogEditor = undefined;
      input.dispose();
    }, { once: true });
    input.setSelection(input.getModel().getFullModelRange());
    input.focus();
  }

  function bindEntry() {
    entry = expressionEditor($("dbgExpression"), { inline: true });
    // Monaco 共享快捷键服务，必须限定在输入行，避免拦截模块或条件编辑器的回车。
    entry.createContextKey("debugWatchEntry", true);
    entry.addCommand(monaco.KeyCode.Enter, () => $("dbgWatch").requestSubmit(),
      "debugWatchEntry && editorTextFocus && !suggestWidgetVisible");
  }

  function displayValue(value) {
    inspector.open(value);
  }

  function modifyValue(value, token) {
    if (generation !== token) throw Error(tr("Остановка уже неактуальна"));
    const data = { op: "modify", ...debugContext(), expression: value.expression, path: value.path };
    projects.modal(tr("Установить новое значение"), `<label class="dbgEdit">${esc(tr("Выражение BSL для {value}", { value: String((value.name) ?? "") }))}
      <textarea id="dbgNewValue" rows="4" required></textarea></label>`, tr("Установить"), async () => {
      if (generation !== token || !data.stop) throw Error(tr("Остановка уже неактуальна"));
      const newExpression = $("dbgNewValue").value.trim();
      if (!newExpression) throw Error(tr("Укажите выражение BSL"));
      await request({ ...data, newExpression });
      if (generation === token) void recalculate();
    });
    $("dbgNewValue").focus();
  }

  async function recalculate(value) {
    if (value?.path?.length) {
      const token = generation;
      const query = { op: "evaluate", ...debugContext(), expression: value.expression, path: value.path };
      let row;
      try {
        ({ values: [row] } = await request(query));
      } catch (error) {
        row = { type: "Ошибка", value: error.message, expandable: false, collection: "" };
      }
      if (token !== generation || !valueRows.watch.some((entry) => entry.value === value)) return;
      Object.assign(value, row, { open: false, children: undefined });
      renderTable("watch");
      if (collection?.value === value) {
        collection = value.collection ? { value, rows: [] } : undefined;
        if (collection) void loadCollection(collection);
        else renderCollection();
      }
      return;
    }
    if (value) {
      const expression = value.expression || value.name;
      resetWatch(expression);
      return inspect(generation, [expression], false);
    }
    selected = collection = undefined;
    results.clear();
    renderValues();
    return inspect(++generation);
  }

  function printValues(tab) {
    const title = tab === "watch" ? tr("Табло") : tr("Локальные переменные");
    const rows = valueRows[tab].filter(({ value }) => value.name);
    const content = table([tab === "watch" ? tr("Выражение") : tr("Переменная"), tr("Значение"), tr("Тип")],
      rows.map(({ value, depth }) => `<tr><td style="padding-inline-start:${8 + depth * 12}px">${esc(value.name)}</td>
        ${cell(value.value)}${cell(value.type === "Ошибка" ? tr("Ошибка") : value.type)}</tr>`).join(""));
    projects.modal(tr("Список для печати"), `<div id="dbgPrint"><strong>${title}</strong>${content}</div>`,
      tr("Печать"), () => {
        window.print();
        return false;
      });
  }

  function valueMenu(e, row, tab) {
    const v = row.value;
    const token = generation;
    const watch = tab === "watch";
    const root = watch && !row.depth;
    projects.menuAt(e, [
      ...(root ? [[tr("Изменить выражение…"), "pencil", () => editWatch(v.name)], null] : []),
      [tr("Показать значение в отдельном окне"), "maximize-2", () => displayValue(v), !v.type, "F2"],
      [tr("Установить новое значение в виде выражения…"), "pencil", () => modifyValue(v, token),
        !stopped() || !v.expression || !v.type || v.type === "Ошибка" || v.writable === false],
      [tr("Вывести список…"), "printer", () => printValues(tab)],
      ...(watch ? [null,
        [tr("Пересчитать"), "refresh-cw", () => recalculate(v), !stopped()],
        [tr("Пересчитать все"), "refresh-cw", () => recalculate(), !stopped(), "Ctrl+Shift+R"],
      ] : []),
    ]);
  }

  function click(e) {
    const tab = e.currentTarget.dataset.debug;
    const button = e.target.closest("button");
    const row = rowAt(e);
    if (row?.value.name) {
      if (!button) return selectValue(row.value, e.target.closest("tr"));
      if (button.hasAttribute("data-expand")) return expandValue(row.value, button);
      if (button.hasAttribute("data-value-menu")) {
        const rect = button.getBoundingClientRect();
        return valueMenu({ preventDefault: () => e.preventDefault(), clientX: rect.left, clientY: rect.bottom }, row, tab);
      }
    }
    if (!button) return;
    const d = button.dataset;
    if ("openCollection" in d && collection) return inspector.open(collection.value, collection);
    if ("collectionMore" in d) return loadCollection(collection);
    if ("remove" in d) {
      resetWatch(watches.splice(+d.remove, 1)[0]);
      renderTable("watch");
    }
    if ("watch" in d) {
      panel("watch");
      addWatch(row.value.name);
    }
  }

  function init() {
    for (const tab of ["watch", "locals", "collections"]) bodies[tab].onclick = click;
    $("dbgWatch").onsubmit = (e) => {
      e.preventDefault();
      if (!entry) return;
      addWatch(entry.getValue().trim());
      entry.setValue("");
      entry.focus();
    };
    for (const tab of ["watch", "locals"]) {
      const body = bodies[tab];
      body.oncontextmenu = (e) => {
        const row = rowAt(e);
        if (row?.value.name) valueMenu(e, row, tab);
      };
      body.onkeydown = (e) => {
        const row = rowAt(e);
        if (e.key === "F2" && row?.value.type) {
          e.preventDefault();
          displayValue(row.value);
        } else if (tab === "watch" && e.ctrlKey && e.shiftKey && e.code === "KeyR" && stopped()) {
          e.preventDefault();
          void recalculate();
        } else if (e.key === "Enter" && row?.value.name && e.target.matches("tr")) {
          e.preventDefault();
          selectValue(row.value, e.target);
        }
      };
    }
    bodies.watch.ondblclick = (e) => {
      const row = rowAt(e);
      if (!row || e.target.closest("button")) return;
      if (!row.depth && e.target.closest("[data-dbg-name]"))
        editWatch(row.value.name).catch((error) => status(error.message, true));
      else if (row.value.type) displayValue(row.value);
    };
    renderValues();
  }

  return { addWatch, init, reset, invalidate, bindEntry, focusEntry: () => entry.focus(), editExpression, editCondition };
};
