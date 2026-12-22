window.createDebugValues = ({ bodies, request, panel, debugContext, empty, table, cell, remove }) => {
  const watches = [];
  const valueRows = { watch: [], locals: [] };
  let locals = [];
  const results = new Map();
  let selected, collection, generation = 0;
  const stopped = () => !!debugContext().stop;

  function reset() {
    ++generation;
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
      const loading = expression === undefined ? undefined : { name: expression, value: "Вычисление…" };
      if (loading) {
        results.set(expression, loading);
        renderTable("watch");
      }
      let values;
      try {
        ({ values } = await request({ ...data, expression }));
      } catch (e) {
        values = [{ name: expression || "Переменные", type: "Ошибка", value: e.message }];
      }
      if (generation !== token) return;
      if (expression === undefined) {
        locals = values.map((row) => ({ ...row, expression: row.name }));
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
          { name: "", value: row.value.error || "Загрузка…", type: row.value.error ? "Ошибка" : "" },
        ];
        for (let i = children.length - 1; i >= 0; i--)
          pending.push({ value: children[i], depth: row.depth + 1 });
        if (!children.length)
          pending.push({ value: { name: "", value: "Нет свойств" }, depth: row.depth + 1 });
      }
    }
    return flat;
  }

  function renderTable(tab) {
    const watch = tab === "watch";
    const roots = watch
      ? watches.map(
          (name) => results.get(name) || { name, value: stopped() ? "Вычисление…" : "—", type: "" },
        )
      : locals;
    const values = (valueRows[tab] = flattened(roots));
    bodies[tab].innerHTML = !values.length
      ? empty(
          watch
            ? "Добавьте выражение или выделите его в коде и нажмите Shift+F9"
            : stopped()
              ? "Нет локальных переменных"
              : "Локальные переменные появятся при остановке",
        )
      : table(
          [watch ? "Выражение" : "Переменная", "Значение", "Тип", ""],
          values
            .map(
              ({ value: v, depth }, i) => {
                const expand = watch && v.expandable
                  ? `<button data-expand aria-expanded="${!!v.open}" aria-label="${v.open ? "Свернуть" : "Раскрыть"} ${esc(v.name)}">${v.open ? "▾" : "▸"}</button>`
                  : "";
                const root = !depth && watch;
                const controls = v.name
                  ? `<button data-value-menu aria-label="Действия" title="Действия">⋯</button>`
                  : "";
                return `<tr data-value-row="${i}" ${v.name ? 'tabindex="0"' : ""}
                  class="${v === selected?.value ? "dbgSelected " : ""}${v.type === "Ошибка" ? "warning" : ""}">
                  <td class="dbgName" data-dbg-name title="${esc(v.name)}" style="--dbg-depth:${depth}">
                    ${expand}<span>${esc(v.name)}</span></td>${cell(v.value)}${cell(v.type)}
                  <td class="dbgRowActions">${controls}${root ? remove(watches.indexOf(v.name)) : ""}
                    ${!watch && v.expression && v.type !== "Ошибка" ? '<button data-watch>В табло</button>' : ""}</td></tr>`;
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
    const restoreFocus = document.activeElement === control;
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
        const focused = bodies.watch.contains(document.activeElement) &&
          document.activeElement.closest("[data-value-row]")?.dataset.valueRow ===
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
      body.innerHTML = empty("Выберите коллекцию в табло");
      return;
    }
    const { value, count, rows, loading, error } = view;
    const columns = [...new Set(rows.flatMap((row) => row.fields.map((f) => f.name)))];
    const withValue = !columns.length || rows.some((row) => !row.fields.length);
    const headers = ["Индекс", ...(withValue ? ["Значение элемента", "Тип элемента"] : []),
      ...columns.map((name) => esc(name))];
    body.innerHTML =
      `<div class="dbgInfo"><strong title="${esc(value.name)}">${esc(value.name)}</strong>
        ${esc(value.type)}${count === undefined ? "" : ` · Элементов ${count}`}</div>` +
      (rows.length ? table(headers, rows.map((row) => {
        const fields = new Map(row.fields.map((field) => [field.name, field.value]));
        return `<tr>${cell(row.name)}${withValue ? cell(row.value) + cell(row.type) : ""}
          ${columns.map((name) => cell(fields.get(name) ?? "—")).join("")}</tr>`;
      }).join("")) : !error && !loading ? empty("Коллекция пуста") : "") +
      (loading ? empty("Загрузка…") : "") +
      (error ? `<p class="dbgEmpty warning" role="status">${esc(error)}</p>` : "") +
      (!loading && (error || rows.length < count)
        ? `<button type="button" data-collection-more>${error ? "Повторить" : "Показать ещё"}</button>` : "");
  }

  async function loadCollection(view) {
    if (!view || view.loading) return;
    view.loading = true;
    view.error = "";
    renderCollection();
    const { value, rows } = view;
    const token = generation;
    try {
      const result = await request({
        op: "evaluate", ...debugContext(), expression: value.expression, path: value.path,
        view: value.collection, offset: rows.length,
      });
      if (token !== generation || collection !== view) return;
      view.count = result.count;
      rows.push(...result.values);
      if (!result.values.length && rows.length < view.count)
        view.error = "1С не вернула следующую часть коллекции";
    } catch (error) {
      view.error = error.message;
    } finally {
      view.loading = false;
      if (token === generation && collection === view) renderCollection();
    }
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

  function editWatch(name) {
    projects.modal("Изменить выражение", `<label class="dbgEdit">Выражение BSL
      <textarea id="dbgEditExpression" rows="3" required>${esc(name)}</textarea></label>`, "Применить", () => {
      const expression = $("dbgEditExpression").value.trim();
      if (name === expression) return;
      if (!expression) throw Error("Укажите выражение BSL");
      if (watches.includes(expression)) throw Error("Выражение уже есть в табло");
      const index = watches.indexOf(name);
      if (index < 0) return;
      watches[index] = expression;
      resetWatch(name);
      renderTable("watch");
      void inspect(generation, [expression], false);
    });
    $("dbgEditExpression").select();
  }

  function displayValue(value) {
    projects.modal("Значение", `<p>${esc(value.name)}${value.type ? " · " + esc(value.type) : ""}</p>
      <pre class="dbgFullValue">${esc(value.value)}</pre>`, "", () => {});
  }

  function modifyValue(value) {
    const token = generation;
    const data = { op: "modify", ...debugContext(), expression: value.expression, path: value.path };
    projects.modal("Установить новое значение", `<label class="dbgEdit">Выражение BSL для ${esc(value.name)}
      <textarea id="dbgNewValue" rows="4" required></textarea></label>`, "Установить", async () => {
      if (generation !== token || !data.stop) throw Error("Остановка уже неактуальна");
      const newExpression = $("dbgNewValue").value.trim();
      if (!newExpression) throw Error("Укажите выражение BSL");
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
    const title = tab === "watch" ? "Табло" : "Локальные переменные";
    const rows = valueRows[tab].filter(({ value }) => value.name);
    const content = table([tab === "watch" ? "Выражение" : "Переменная", "Значение", "Тип"],
      rows.map(({ value, depth }) => `<tr><td style="padding-inline-start:${8 + depth * 12}px">${esc(value.name)}</td>
        ${cell(value.value)}${cell(value.type)}</tr>`).join(""));
    projects.modal("Список для печати", `<div id="dbgPrint"><strong>${title}</strong>${content}</div>`,
      "Печать", () => {
        window.print();
        return false;
      });
  }

  function valueMenu(e, row, tab) {
    const v = row.value;
    const watch = tab === "watch";
    const root = watch && !row.depth;
    projects.menuAt(e, [
      ...(root ? [["Изменить выражение…", "pencil", () => editWatch(v.name)], null] : []),
      ["Показать значение в отдельном окне", "maximize-2", () => displayValue(v), !v.type, "F2"],
      ["Установить новое значение в виде выражения…", "pencil", () => modifyValue(v),
        !stopped() || !v.expression || !v.type || v.type === "Ошибка" || v.writable === false],
      ["Вывести список…", "printer", () => printValues(tab)],
      ...(watch ? [null,
        ["Пересчитать", "refresh-cw", () => recalculate(v), !stopped()],
        ["Пересчитать все", "refresh-cw", () => recalculate(), !stopped(), "Ctrl+Shift+R"],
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
      addWatch($("dbgExpression").value.trim());
      $("dbgExpression").value = "";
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
      if (!row.depth && e.target.closest("[data-dbg-name]")) editWatch(row.value.name);
      else if (row.value.type) displayValue(row.value);
    };
    renderValues();
  }

  return { addWatch, init, reset, invalidate: () => { ++generation; } };
};
