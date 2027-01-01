window.createQuerySources = (ctx, ui, views) => {
  const { changePage, message, preview, removeField, joinCandidates } = ctx;
  const { types, ident, expr, output, subquery, joinTypes, split } = window.queryModel;
  const { el, empty, button, input, moveButtons, drag, drop, actions, edit } = ui;
  let selectedSource,
    selectedTable,
    selection = [],
    picker,
    catalogPicker,
    catalogSelection = [],
    chosen,
    alphabet = false;
  const { operands, paintJoins, fieldNames } = views;
  function reset() {
    selectedSource = null;
    selection = [];
    $("queryFieldSearch").value = "";
    selectedTable = ctx.draft?.tables[0];
    chosen = ctx.draft?.fields[0];
  }
  function tableKind(t) {
    if (!t.node) return "Temporary";
    if (t.params != null) return "VirtualTable";
    return t.name.split(".").length > 2 ? "TabularSection" : t.node.kind;
  }
  const { fetchTable, order } = window.queryMetadata;
  function options(list, host, current, choose) {
    for (const item of list) {
      const row = el("div", "qref");
      const b = button(item.name, () => {
        catalogPicker.clear();
        $("queryCatalog").querySelector(".qsource.chosen")?.classList.remove("chosen");
        b.classList.add("chosen");
        choose(item);
      }, { kind: tableKind(item) }, item.tip);
      b.className = "qsource";
      b.classList.toggle("chosen", item === current);
      drag(b, "source", item);
      b.ondblclick = () => addTable(item);
      b.onkeydown = e => {
        if (e.key === "Enter") {
          e.preventDefault();
          addTable(item);
        }
      };
      if (!item.node && !item.fields?.length) {
        row.append(el("span", "qspacer"), b);
        host.append(row);
        continue;
      }
      const sub = el("div", "qnested");
      sub.hidden = true;
      const toggle = button("›", async () => {
        sub.hidden = !sub.hidden;
        toggle.textContent = sub.hidden ? "›" : "⌄";
        toggle.setAttribute("aria-expanded", !sub.hidden);
        catalogPicker.search();
        if (sub.hidden || sub.childElementCount) return;
        try {
          toggle.disabled = true;
          const copy = { ...item };
          if (!copy.fields) await fetchTable(copy);
          if (!sub.isConnected) return;
          const children = copy.fields.filter(f => f.sub || f.virtual).map(f => f.sub || {
            ...item, name: item.name + "." + f.name, params: "", parameters: f.parameters, conditions: f.conditions, fields: f.fields,
          });
          options(children, sub, null, choose);
          const columns = copy.fields.filter(f => !f.sub && !f.virtual);
          catalogPicker.render(sub, copy, columns);
          if (!copy.fields.length) sub.append(empty(tr("Нет доступных полей")));
        } catch {
          message(tr("Описание таблицы недоступно"));
        } finally {
          toggle.disabled = false;
        }
      }, "", tr("Раскрыть {name}", { name: item.name }));
      toggle.setAttribute("aria-expanded", "false");
      row.append(toggle, b);
      host.append(row, sub);
    }
  }
  function paintCatalog() {
    const host = $("queryCatalog");
    catalogPicker.reset();
    const term = normalized($("querySearch").value);
    const list = term
      ? ctx.catalog.filter((x) => normalized(x.name).includes(term))
      : ctx.catalog.slice();
    if (alphabet) list.sort((a, b) => a.name.localeCompare(b.name, "ru"));
    selectedSource = term ? list[0] : null;
    $("queryAddSource").disabled = !selectedSource;
    function fill(h, items) {
      options(items, h, selectedSource, item => {
        selectedSource = item;
        $("queryAddSource").disabled = false;
      });
    }

    if (term) {
      fill(host, list.slice(0, 300));
      if (list.length > 300) host.append(empty(tr("Показано 300 таблиц. Уточните поиск.")));
      if (!list.length) host.append(empty(tr("Таблицы не найдены")));
    } else
      for (const kind of [...order, "Temporary"]) {
        const label = kind === "Temporary" ? tr("Временные таблицы") : types[kind];
        const items = list.filter((x) => (x.node?.kind || "Temporary") === kind);
        if (!items.length) continue;
        const details = el("details"),
          summary = el("summary", "", document.documentElement.lang === "en" && kind !== "Temporary" ? metadataTools.title(kind) : label);
        summary.insertAdjacentHTML("afterbegin", icon("chevron-right") + nodeIcon(kind));
        details.append(summary);
        details.ontoggle = () => {
          if (details.open && details.childElementCount === 1) fill(details, items);
        };
        host.append(details);
      }
  }
  function linkTables(a, b) {
    if (a === b) return;
    const [left, right] =
      ctx.draft.tables.indexOf(a) < ctx.draft.tables.indexOf(b) ? [a, b] : [b, a];
    right.join ||= joinTypes[0];
    const options = joinCandidates(left, right);
    if (options.length === 1 && !right.on) right.on = options[0];
    changePage("joins");
    const row = $("queryJoins").children[ctx.draft.tables.indexOf(right)];
    const first = row.querySelector(".joinPair select");
    if (first && !right.on)
      first.value =
        Array.from(first.options).find((o) => o.value.startsWith(left.alias + "."))?.value || "";
    row.querySelector("input").focus();
    preview();
  }
  function addTable(item) {
    if (!item || ctx.manual) return;
    const name = item.name.split(".").at(-1);
    let alias = name;
    for (let j = 2; ctx.draft.tables.some((t) => normalized(t.alias) === normalized(alias)); j++)
      alias = name + j;
    const t = { ...item, alias, on: "", join: joinTypes[0] };
    // A tabular section added from its owner has a single unambiguous key.
    if (item.node && tableKind(item) === "TabularSection" && selectedTable?.node === item.node &&
        selectedTable.name.split(".").length === 2)
      t.on = joinCandidates(selectedTable, t)[0] || "";
    if (!item.node) t.join = "";
    $("queryFieldSearch").value = "";
    ctx.draft.tables.push(t);
    selectedTable = t;
    paintTables();
    preview();
    if (!t.fields) {
      const owner = ctx.draft;
      fetchTable(t)
        .then(() => {
          if (owner === ctx.draft && ctx.dialog.open && ctx.draft.tables.includes(t)) {
            paintTables();
            if (ctx.page === "where") operands();
            if (ctx.page === "joins") paintJoins();
          }
        })
        .catch(() => {
          if (owner === ctx.draft && ctx.dialog.open && ctx.draft.tables.includes(t)) {
            t.failed = true;
            paintTables();
            message(tr("Описание таблицы недоступно"));
          }
        });
    }
    return t;
  }
  async function removeTable() {
    const t = selectedTable;
    if (!t) return;
    const prefix = t.alias + ".";
    const draft = ctx.draft;
    if (draft.fields.some((f) => f.expr.includes(prefix))) {
      const accepted = await ask(tr("Удалить таблицу и связанные поля выборки?"),
        { title: tr("Конструктор запроса"), yes: tr("Удалить", {}, "remove"), danger: true });
      if (!accepted || ctx.draft !== draft || !ctx.dialog.open || !draft.tables.includes(t)) return;
    }
    const used = draft.fields.filter((f) => f.expr.includes(prefix));
    ctx.draft.locks = ctx.draft.locks.filter((name) => name !== t.name);
    ctx.draft.tables = ctx.draft.tables.filter((x) => x !== t);
    for (const f of used) removeField(ctx.draft, f);
    if (ctx.draft.tables[0]) ctx.draft.tables[0].on = "";
    selectedTable = ctx.draft.tables[0];
    paintTables();
    paintFields();
    preview();
    if (
      [ctx.draft.where, ctx.draft.having, ...ctx.draft.tables.map((tab) => tab.on)].some((v) =>
        v.includes(prefix),
      )
    )
      message(tr("Проверьте условия после удаления таблицы"));
  }
  const collapsed = new WeakSet();
  function selectTable(t) {
    selectedTable = t;
    for (const b of $("queryTables").querySelectorAll(".qtable")) b.classList.toggle("chosen", b.table === t);
    for (const id of ["queryDeleteSource", "queryRename"]) $(id).disabled = !t;
    $("queryParams").disabled = t?.params == null;
    $("queryAddAll").disabled = !t?.fields?.length;
    $("queryAddField").disabled = !selection.length;
    $("queryFieldActions").firstChild.disabled = !selection.length;
    $("queryFieldActions").children[1].disabled = $("queryAddAll").disabled;
  }
  function paintTables() {
    const host = $("queryTables");
    picker.reset();
    if (!ctx.draft.tables.length) host.append(empty(tr("Добавьте таблицу двойным щелчком слева")));
    for (const t of ctx.draft.tables) {
      const b = button(t.alias, () => {
        picker.clear();
        selectTable(t);
        if (fields.hidden) toggle.click();
      }, { kind: tableKind(t) });
      b.table = t;
      b.className = "qtable";
      if (t.alias !== t.name.split(".").at(-1))
        b.append(el("small", "", t.name.startsWith("(") ? tr("Вложенный запрос") : t.name));
      b.title = t.name + " КАК " + t.alias + tr("\nПеретащите на другую таблицу, чтобы задать связь");
      drag(b, "table", t);
      drop(b, "table", other => linkTables(other, t));
      const row = el("div", "qref qroot"), fields = el("div", "qmembers");
      fields.hidden = collapsed.has(t);
      const toggle = button(fields.hidden ? "›" : "⌄", () => {
        fields.hidden = !fields.hidden;
        if (fields.hidden) collapsed.add(t);
        else collapsed.delete(t);
        toggle.textContent = fields.hidden ? "›" : "⌄";
        toggle.setAttribute("aria-expanded", !fields.hidden);
        picker.search();
      }, "", tr("Раскрыть {name}", { name: t.alias }));
      toggle.setAttribute("aria-expanded", !fields.hidden);
      row.append(toggle, b);
      host.append(row, fields);
      if (!t.fields) fields.append(empty(t.failed ? tr("Описание таблицы недоступно") : tr("Загрузка полей…")));
      else picker.render(fields, t, t.fields);
    }
    picker.search();
    selectTable(selectedTable);
    const first = picker.visible().find(b => picker.rows.get(b).table === selectedTable);
    if (first) picker.select(first, {});
  }
  function addSelection(values) {
    if (!values.length) return;
    if (values.length > 1 && values.some(({ item }) => item.sub || item.virtual))
      return message(tr("Выберите вложенную или виртуальную таблицу отдельно"));
    for (const { table, item } of values) {
      // Dragging a column straight from the catalog should reuse an existing
      // source, including its alias. Prefer the selected occurrence in a self join.
      const matches = t => t && normalized(t.name) === normalized(table.name);
      const owner = table.alias ? table : matches(selectedTable) ? selectedTable :
        ctx.draft.tables.find(matches) || addTable(table);
      addField(owner, item);
    }
    if (values[0].item.sub || values[0].item.virtual) return;
    paintFields();
    preview();
  }
  function projection(table, item, current) {
    const path = normalized(table.alias + "." + item.name);
    current ||= ctx.draft.fields.find(f => normalized(queryProjection.read(f)?.path) === path);
    queryProjection.open(ctx, ui, table, item, current, expression => {
      if (current) current.expr = expression;
      else addField(table, item, expression);
      paintFields();
      preview();
    }, addTable);
  }
  function projectionSource(f, parsed = queryProjection.read(f)) {
    if (!parsed) return;
    const table = ctx.draft.tables.find(t => normalized(parsed.path).startsWith(normalized(t.alias) + "."));
    const item = table?.fields?.find(x => x.sub && normalized(table.alias + "." + x.name) === normalized(parsed.path));
    if (item) return () => projection(table, item, f);
  }
  function addField(table, item, expression) {
    if (!table || !item) return;
    if (item.virtual) {
      editParameters(item, "", value => {
        if (setAlias(table, table.alias + item.name)) return tr("Проверьте псевдоним");
        table.name += "." + item.name;
        Object.assign(table, { fields: item.fields, params: value, parameters: item.parameters, conditions: item.conditions });
      });
      return;
    }
    if (item.sub && !expression) return projection(table, item);
    const value = expression || table.alias + "." + item.name;
    if (ctx.draft.fields.some((f) => f.expr.toLowerCase() === value.toLowerCase())) return;
    const last = item.name.split(".").at(-1);
    let alias = last;
    for (let i = 1; ctx.draft.fields.some((f) => normalized(output(f)) === normalized(alias)); i++)
      alias = table.alias + last + (i > 1 ? i : "");
    ctx.draft.fields.push({
      expr: value,
      alias,
      group: ctx.draft.fields.some((f) => f.fn),
      fn: "",
    });
    chosen = ctx.draft.fields.at(-1);
  }
  function paintFields() {
    const host = $("querySelected");
    host.replaceChildren();
    $("queryEditField").disabled = $("queryRemoveField").disabled = !ctx.draft.fields.length;
    if (!ctx.draft.fields.length)
      host.append(
        empty(tr("Дважды щёлкните по полю таблицы. Без списка полей запрос выбирает все поля.")),
      );
    for (const f of ctx.draft.fields) {
      const row = el("div", "qline");
      let details, open;
      function showColumns() {
        const parsed = queryProjection.read(f);
        const edit = projectionSource(f, parsed);
        if (!edit) {
          open?.remove();
          details?.remove();
          return;
        }
        open ??= button("", () => projectionSource(f)?.(), { kind: "TabularSection" }, tr("Поля вложенной таблицы"));
        details ??= el("div", "qcolumns");
        if (!open.parentElement) row.prepend(open);
        if (!details.parentElement) row.after(details);
        details.replaceChildren();
        for (const column of parsed.fields) {
          const label = column.expr + (column.alias ? " КАК " + column.alias : "");
          details.append(button(label, edit, { kind: "Attribute" }, label));
        }
      }
      row.onfocusin = row.onclick = () => {
        chosen = f;
        host.querySelector(".chosen")?.classList.remove("chosen");
        row.classList.add("chosen");
      };
      row.classList.toggle("chosen", chosen === f);
      row.append(
        ui.hints.bind(input(f.expr, tr("Выражение"), v => {
          f.expr = v;
          showColumns();
        }, "expr")),
        el("small", "", "КАК"),
        input(f.alias, tr("Псевдоним"), (v) => (f.alias = v), "alias"),
        moveButtons(ctx.draft.fields, f, () => removeField(ctx.draft, f), paintFields),
      );
      row.querySelector(".expr").title = f.expr;
      row.querySelector(".alias").title = f.alias;
      host.append(row);
      showColumns();
    }
  }
  function setAlias(t, alias) {
    if (
      !ident.test(alias) ||
      ctx.draft.tables.some((x) => x !== t && x.alias.toLowerCase() === alias.toLowerCase())
    )
      return tr("Проверьте псевдоним");
    const rename = (s) =>
      s.replace(/"(?:""|[^"])*"|[\p{L}_][\p{L}\d_]*(?=\.)/gu, (x) =>
        x.toLowerCase() === t.alias.toLowerCase() ? alias : x,
      );
    for (const f of ctx.draft.fields) f.expr = rename(f.expr);
    for (const tab of ctx.draft.tables) tab.on = rename(tab.on);
    for (const key of ["where", "having", "totals"]) ctx.draft[key] = rename(ctx.draft[key]);
    for (const key of Object.keys(ctx.draft.builder))
      ctx.draft.builder[key] = ctx.draft.builder[key].map(rename);
    $("queryWhere").value = ctx.draft.where;
    $("queryHaving").value = ctx.draft.having;
    t.alias = alias;
  }
  function editParameters(table, text, save) {
    const args = split(text, [","]);
    if (!table.parameters || !args || args.length > table.parameters.length) {
      edit(tr("Параметры виртуальной таблицы"), { Параметры: text }, save, fieldNames());
      return;
    }
    const dialog = $("querySub"), warning = el("span", "qwarning");
    const apply = () => {
      const values = inputs.map(n => n.value.trim());
      if (values.some(value => split(value, [","])?.length !== 1)) {
        warning.textContent = tr("Проверьте параметры виртуальной таблицы");
        return;
      }
      while (values.length && !values.at(-1)) values.pop();
      const error = save(values.join(", "));
      if (error) {
        warning.textContent = error;
        return;
      }
      dialog.close();
      changePage(ctx.page);
      preview();
    };
    dialog.replaceChildren(ui.bar(el("strong", "", tr("Параметры виртуальной таблицы") + " · " + table.name)));
    const inputs = table.parameters.map(({ name, description }, i) => {
      const row = el("label", "qparam"), area = el("textarea");
      area.value = args[i]?.[1] || "";
      area.rows = name.startsWith("Условие") ? 3 : 1;
      area.title = description;
      area.setAttribute("aria-label", name);
      row.append(el("span", "", name), ui.hints.bind(area, "condition", {
        tables: [{ alias: table.name, fields: table.conditions || table.fields }], unqualified: true,
      }));
      dialog.append(row);
      return area;
    });
    dialog.append(ui.bar(warning, el("div", "fill"), button(tr("ОК"), apply), button(tr("Отмена"), () => dialog.close())));
    dialog.onkeydown = e => {
      e.stopPropagation();
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        apply();
      }
    };
    dialog.showModal();
    inputs[0].focus();
  }
  function editTable(mode) {
    const t = selectedTable;
    if (mode === "external" || (mode === "rename" && t?.external)) {
      const active = mode === "rename" ? t : null;
      edit(
        tr("Внешний источник"),
        {
          Источник: active?.name || "&Таблица",
          Псевдоним: active?.alias || "Таблица",
          [tr.mark("Поля через запятую")]: active?.fields.map((f) => f.name).join(", ") || "",
        },
        (v, a, s) => {
          const fields = s ? s.split(/\s*,\s*/).map((name) => ({ name })) : [];
          if (!ident.test(v.replace(/^&/, "")) || fields.some((f) => !ident.test(f.name)))
            return tr("Проверьте имена источника и полей");
          const item = active || { external: true, alias: a, on: "", join: "" };
          const problem = setAlias(item, a);
          if (problem) return problem;
          Object.assign(item, { name: v, fields });
          if (!active) ctx.draft.tables.push(item);
          selectedTable = item;
        },
      );
      return;
    }
    if (mode === "params") {
      if (t) editParameters(t, t.params || "", value => { t.params = value; });
      return;
    }
    if (mode === "rename" && !t) return;
    const nested = mode === "nested" || (mode === "rename" && t.name.startsWith("("));
    const name = mode === "rename" ? t.name : nested ? "(ВЫБРАТЬ\n    1 КАК Значение)" : "&Таблица";
    edit(
      nested ? tr("Вложенный запрос") : tr("Таблица"),
      {
        [nested ? "Текст запроса" : "Источник"]: nested ? name.slice(1, -1) : name,
        Псевдоним: mode === "rename" ? t.alias : nested ? "ВложенныйЗапрос" : "Таблица",
      },
      (v, alias) => {
        if (!v || !ident.test(alias)) return tr("Заполните источник и псевдоним");
        const parsed = nested && subquery(v, ctx.catalog);
        if (nested && !parsed) return tr("Нужен один вложенный запрос выборки");
        if (nested) v = "(" + v + (/\/\/[^\n]*$/.test(v) ? "\n)" : ")");
        if (mode === "rename") {
          const problem = setAlias(t, alias);
          if (problem) return problem;
          if (v === t.name) return;
        } else if (ctx.draft.tables.some((x) => normalized(x.alias) === normalized(alias)))
          return tr("Псевдоним уже используется");
        const item = {
          name: v,
          alias,
          fields: parsed ? parsed.fields.map(f => ({ name: output(f) })) : [],
          on: "",
          join: "",
        };
        if (mode === "rename") {
          Object.assign(t, { name: v, fields: item.fields, node: null, params: undefined });
        } else {
          ctx.draft.tables.push(item);
          selectedTable = item;
        }
      },
    );
    if (nested) {
      const sub = $("querySub"), area = sub.querySelector("textarea");
      sub.firstChild.append(button(tr("Конструктор запроса…"), () => {
        const sample = mode === "nested" && area.value === name.slice(1, -1);
        ctx.designNested(area, sample ? "" : area.value);
      }));
    }
  }
  function selectField() {
    const f = ctx.draft.fields.includes(chosen) ? chosen : ctx.draft.fields[0];
    const open = f && projectionSource(f);
    if (open) return open();
    if (f)
      edit(
        tr("Выражение поля"),
        { Выражение: f.expr, Псевдоним: f.alias },
        (v, a) => {
          if (!v || (a && !ident.test(a))) return tr("Проверьте выражение и псевдоним");
          f.expr = v;
          f.alias = a;
        },
        fieldNames(),
      );
  }
  function clearFields() {
    for (const f of ctx.draft.fields) removeField(ctx.draft, f);
    paintFields();
    preview();
  }
  function sourceActions() {
    const addAll = () => {
      const list = Array.from($("queryCatalog").querySelectorAll(".qsource")).filter(
        (b) => b.offsetParent !== null,
      );
      if (list.length > 30) return message(tr("Уточните поиск до 30 таблиц"));
      for (const b of list) b.ondblclick();
    };
    actions(
      $("querySourceActions"),
      () => addTable(selectedSource),
      addAll,
      removeTable,
      async () => {
        const draft = ctx.draft;
        if (!draft.tables.length) return;
        const accepted = await ask(tr("Убрать все таблицы и выбранные поля?"),
          { title: tr("Конструктор запроса"), yes: tr("Убрать всё"), danger: true });
        if (!accepted || ctx.draft !== draft || !ctx.dialog.open) return;
        ctx.draft.tables = [];
        ctx.draft.locks = [];
        selectedTable = null;
        ctx.draft.where = ctx.draft.having = $("queryWhere").value = $("queryHaving").value = "";
        clearFields();
        paintTables();
      },
    );
    actions(
      $("queryFieldActions"),
      () => addSelection(selection),
      () => $("queryAddAll").click(),
      () => {
        removeField(ctx.draft, ctx.draft.fields.includes(chosen) ? chosen : ctx.draft.fields[0]);
        paintFields();
        preview();
      },
      clearFields,
    );
  }
  function install() {
    catalogPicker = window.createQueryFieldPicker(ctx, ui, $("queryCatalog"), null, values => {
      catalogSelection = values;
      if (values.length) {
        $("queryCatalog").querySelector(".qsource.chosen")?.classList.remove("chosen");
        selectedSource = values.at(-1).table;
        $("queryAddSource").disabled = false;
      }
    }, addSelection, true);
    picker = window.createQueryFieldPicker(ctx, ui, $("queryTables"), $("queryFieldSearch"), values => {
      selection = values;
      selectTable(values.at(-1)?.table || selectedTable);
    }, addSelection, true);
    drop($("queryFields"), "source", addTable);
    drop($("querySelected"), "field", data => {
      const group = data.table.alias ? selection : catalogSelection;
      addSelection(group.includes(data) ? group : [data]);
    });
    sourceActions();
    $("queryAlphabet").onclick = (e) => {
      alphabet = !alphabet;
      e.currentTarget.classList.toggle("chosen", alphabet);
      paintCatalog();
    };
    $("queryRefresh").onclick = () => {
      $("querySearch").value = "";
      paintCatalog();
    };
    $("queryUnused").onclick = () => {
      const text = [
        ...ctx.draft.fields.map(expr),
        ctx.draft.where,
        ctx.draft.having,
        ctx.draft.totals,
        ...ctx.draft.tables.map((t) => t.on),
        ...Object.values(ctx.draft.builder).flat(),
      ]
        .join(" ")
        .toLowerCase();
      const used = (t) =>
        text.includes(t.alias.toLowerCase() + ".") || ctx.draft.locks.includes(t.name);
      if (!ctx.draft.fields.length) return message(tr("Без списка полей запрос выбирает все поля"));
      const keep = ctx.draft.tables.filter(used);
      if (keep.length === ctx.draft.tables.length) return message(tr("Все таблицы используются"));
      ctx.draft.tables = keep;
      selectedTable = keep[0];
      paintTables();
      preview();
    };
    $("queryEditField").onclick = selectField;
    $("queryRemoveField").onclick = () => $("queryFieldActions").children[2].click();
    for (const mode of ["External", "Nested", "Rename", "Params"])
      $("query" + mode).onclick = () => editTable(mode.toLowerCase());
    $("querySearch").oninput = paintCatalog;
    $("querySearch").onkeydown = (e) => {
      if (e.key === "Enter" && !e.ctrlKey) addTable(selectedSource);
    };
    $("queryAddSource").onclick = () => addTable(selectedSource);
    $("queryDeleteSource").onclick = removeTable;
    $("queryAddField").onclick = () => addSelection(selection);
    $("queryAddAll").onclick = () => {
      for (const f of selectedTable.fields)
        if (!f.sub && !f.virtual && normalized(f.name).includes(normalized($("queryFieldSearch").value))) addField(selectedTable, f);
      paintFields();
      preview();
    };
    $("queryExpression").onclick = () => {
      ctx.draft.fields.push({ expr: "", alias: "", group: false, fn: "" });
      paintFields();
      preview();
      $("querySelected").lastElementChild.querySelector("input").focus();
    };
  }

  return { reset, paintCatalog, paintTables, paintFields, fetchTable, install };
};
