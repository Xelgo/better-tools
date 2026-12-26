window.createQuerySources = (ctx, ui, views) => {
  const { changePage, message, preview, removeField, joinCandidates } = ctx;
  const { types, ident, expr, output, decode, joinTypes } = window.queryModel;
  const { el, empty, button, input, moveButtons, drag, drop, actions, edit } = ui;
  let selectedSource,
    selectedTable,
    selectedField,
    chosen,
    alphabet = false;
  const { operands, paintJoins, fieldNames } = views;
  function reset() {
    selectedSource = selectedField = null;
    selectedTable = ctx.draft?.tables[0];
    chosen = ctx.draft?.fields[0];
  }
  function tableKind(t) {
    if (!t.node) return "Temporary";
    if (t.params != null) return "VirtualTable";
    return t.name.split(".").length > 2 ? "TabularSection" : t.node.kind;
  }
  function options(list, host, current, choose, add) {
    for (const item of list) {
      const b = button(
        item.name,
        () => {
          (add === addField ? $("queryFields") : host)
            .querySelector(".chosen")
            ?.classList.remove("chosen");
          b.classList.add("chosen");
          choose(item);
        },
        { kind: add === addField ? item.kind || "Attribute" : tableKind(item) },
        item.tip,
      );
      b.classList.toggle("chosen", item === current);
      drag(b, add === addTable ? "source" : "field", item);
      b.ondblclick = () => add(item);
      b.onkeydown = (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          add(item);
        }
      };
      const source =
        add === addField &&
        item.type &&
        ctx.inventory.find((s) => s.name === item.type.replace("Ссылка.", "."));
      if (!source) {
        host.append(b);
        continue;
      }
      const row = el("div", "qref"),
        sub = el("div", "qlist qnested");
      sub.hidden = true;
      const toggle = button(
        "›",
        async () => {
          sub.hidden = !sub.hidden;
          toggle.textContent = sub.hidden ? "›" : "⌄";
          if (sub.hidden || sub.childElementCount) return;
          const t = { ...source };
          try {
            toggle.disabled = true;
            await fetchTable(t);
            if (sub.isConnected)
              options(
                t.fields
                  .filter((f) => !f.sub && f.name !== "Ссылка")
                  .map((f) => ({ ...f, name: item.name + "." + f.name })),
                sub,
                null,
                choose,
                add,
              );
          } catch {
            message(tr("Не удалось загрузить поля ссылки"));
          } finally {
            toggle.disabled = false;
          }
        },
        "",
        tr("Раскрыть {name}", { name: (item.name) + "" }),
      );
      row.append(toggle, b);
      host.append(row, sub);
    }
  }
  function paintCatalog() {
    const host = $("queryCatalog");
    host.replaceChildren();
    const term = normalized($("querySearch").value);
    const list = term
      ? ctx.catalog.filter((x) => normalized(x.name).includes(term))
      : ctx.catalog.slice();
    selectedSource = term ? list[0] : null;
    $("queryAddSource").disabled = !selectedSource;
    function fill(h, items) {
      options(
        items,
        h,
        selectedSource,
        (item) => {
          host.querySelectorAll(".chosen").forEach((b) => {
            if (b.parentElement !== h) b.classList.remove("chosen");
          });
          selectedSource = item;
          $("queryAddSource").disabled = false;
        },
        addTable,
      );
    }
    if (alphabet) list.sort((a, b) => a.name.localeCompare(b.name, "ru"));
    if (term) {
      fill(host, list.slice(0, 300));
      if (list.length > 300) host.append(empty(tr("Показано 300 таблиц. Уточните поиск.")));
      if (!list.length) host.append(empty(tr("Таблицы не найдены")));
    } else
      for (const [kind, label] of Object.entries({ ...types, Temporary: tr("Временные таблицы") })) {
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
  async function fetchTable(t) {
    const linkField = {
      name: "Ссылка",
      kind: "StandardAttribute",
      type: t.name.split(".").slice(0, 2).join(".").replace(".", "Ссылка."),
    };
    const field = (n) => ({ name: n.label, kind: n.kind, tip: n.dataType || n.tip, type: n.dataType });
    const nodes = await bslContext.expandMetadata(t.node);
    const children = bslContext.children({ children: nodes });
    const nested = t.params != null ? null : t.name.split(".")[2];
    if (nested) {
      const section = children.find(
        (n) => n.kind === "TabularSection" && normalized(n.label) === normalized(nested),
      );
      if (!section) throw Error(tr("Неизвестная табличная часть"));
      t.fields = [linkField, { name: "НомерСтроки", kind: "StandardAttribute" }, ...bslContext.children(section).map(field)];
      return;
    }
    const fields = children.filter((n) => !["TabularSection", "EnumValue"].includes(n.kind));
    const names = new Set(fields.map((n) => n.label));
    const standard = bslContext.standard(t.node.kind).filter((a) => !names.has(a));
    if (t.node.kind === "Constant") standard.push("Значение");
    t.fields = standard.map((name) => ({ name, kind: "StandardAttribute" })).concat(fields.map(field));
    const virtual = {
      InformationRegister: ["СрезПоследних", "СрезПервых"],
      AccumulationRegister: ["Остатки", "Обороты", "ОстаткиИОбороты"],
      AccountingRegister: [
        "Остатки",
        "Обороты",
        "ОстаткиИОбороты",
        "ДвиженияССубконто",
        "ОборотыДтКт",
      ],
    }[t.node.kind];
    if (t.params != null) {
      const kind = t.name.split(".").at(-1);
      const suffixes = {
        Остатки: ["Остаток"],
        Обороты: ["Оборот", "Приход", "Расход"],
        ОстаткиИОбороты: ["НачальныйОстаток", "Приход", "Расход", "Оборот", "КонечныйОстаток"],
      }[kind];
      if (suffixes)
        for (const f of children.filter((n) => n.kind === "Resource"))
          for (const s of suffixes) t.fields.push({ ...field(f), name: f.label + s });
      return;
    }
    if (virtual)
      for (const name of virtual)
        t.fields.push({ name, kind: "VirtualTable", tip: tr("Виртуальная таблица"), virtual: true });
    for (const section of children.filter((n) => n.kind === "TabularSection")) {
      const name = t.name + "." + section.label;
      const sub = {
        name,
        node: t.node,
        fields: [linkField, { name: "НомерСтроки", kind: "StandardAttribute" }, ...bslContext.children(section).map(field)],
      };
      t.fields.push({ name: section.label, kind: section.kind, tip: tr("Добавить табличную часть"), sub });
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
    if (item.node && item.fields && selectedTable?.node === item.node)
      t.on = joinCandidates(selectedTable, t)[0] || "";
    if (!item.node) t.join = "";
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
          if (owner === ctx.draft) message(tr("Описание таблицы недоступно"));
        });
    }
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
  function paintTables() {
    const host = $("queryTables"),
      fields = $("queryFields");
    host.replaceChildren();
    for (const t of ctx.draft.tables) {
      const b = button(
        t.alias,
        () => {
          selectedTable = t;
          paintTables();
        },
        { kind: tableKind(t) },
      );
      b.append(el("small", "", t.name));
      b.title = t.name + " КАК " + t.alias + tr("\nПеретащите на другую таблицу, чтобы задать связь");
      drag(b, "table", t);
      drop(b, "table", (other) => linkTables(other, t));
      b.classList.toggle("chosen", selectedTable === t);
      host.append(b);
    }
    for (const id of ["queryDeleteSource", "queryRename"]) $(id).disabled = !selectedTable;
    $("queryParams").disabled = selectedTable?.params == null;
    fields.replaceChildren();
    selectedField = selectedTable?.fields?.[0];
    $("queryAddField").disabled = $("queryAddAll").disabled = !selectedField;
    if (!selectedTable) {
      host.append(empty(tr("Добавьте таблицу двойным щелчком слева")));
      return;
    }
    if (!selectedTable.fields) fields.append(empty(tr("Загрузка полей…")));
    else
      options(
        selectedTable.fields,
        fields,
        selectedField,
        (item) => (selectedField = item),
        addField,
      );
  }
  function addField(item, paint = true) {
    if (!selectedTable || !item) return;
    if (item.virtual) {
      const t = selectedTable;
      const name = t.name + "." + item.name;
      edit(
        tr("Параметры виртуальной таблицы"),
        { Параметры: "" },
        (v) => {
          const alias = t.alias + item.name;
          if (setAlias(t, alias)) return tr("Проверьте псевдоним");
          t.name = name;
          t.params = v;
          fetchTable(t)
            .then(() => {
              if (ctx.dialog.open && selectedTable === t) paintTables();
            })
            .catch(() => message(tr("Таблица недоступна")));
        },
        fieldNames(),
      );
      return;
    }
    if (item.sub) return addTable(item.sub);
    const value = selectedTable.alias + "." + item.name;
    if (ctx.draft.fields.some((f) => f.expr === value)) return;
    const last = item.name.split(".").at(-1);
    let alias = last;
    for (let i = 1; ctx.draft.fields.some((f) => f.alias === alias); i++)
      alias = selectedTable.alias + last + (i > 1 ? i : "");
    ctx.draft.fields.push({
      expr: value,
      alias,
      group: ctx.draft.fields.some((f) => f.fn),
      fn: "",
    });
    if (paint) {
      paintFields();
      preview();
    }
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
      row.onfocusin = row.onclick = () => {
        chosen = f;
        host.querySelector(".chosen")?.classList.remove("chosen");
        row.classList.add("chosen");
      };
      row.classList.toggle("chosen", chosen === f);
      row.append(
        ui.hints.bind(input(f.expr, tr("Выражение"), (v) => (f.expr = v), "expr")),
        el("small", "", "КАК"),
        input(f.alias, tr("Псевдоним"), (v) => (f.alias = v), "alias"),
        moveButtons(ctx.draft.fields, f, () => removeField(ctx.draft, f), paintFields),
      );
      row.querySelector(".expr").title = f.expr;
      row.querySelector(".alias").title = f.alias;
      host.append(row);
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
      if (t)
        edit(
          tr("Параметры виртуальной таблицы"),
          { Таблица: t.name, Параметры: t.params || "" },
          (name, v) => {
            if (!name) return tr("Укажите таблицу");
            t.name = name;
            t.params = v;
          },
          fieldNames(),
        );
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
        if (nested) v = "(" + v + ")";
        if (mode === "rename") {
          const problem = setAlias(t, alias);
          if (problem) return problem;
          if (v === t.name) return;
        } else if (ctx.draft.tables.some((x) => normalized(x.alias) === normalized(alias)))
          return tr("Псевдоним уже используется");
        const parsed = nested ? decode(v.slice(1, -1), ctx.catalog) : null;
        const item = {
          name: v,
          alias,
          fields: parsed?.[0][0].fields.map((f) => ({ name: output(f) })) || [],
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
  }
  function selectField() {
    const f = ctx.draft.fields.includes(chosen) ? chosen : ctx.draft.fields[0];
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
      const list = Array.from($("queryCatalog").querySelectorAll("button")).filter(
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
      () => addField(selectedField),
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
    drop($("queryTables"), "source", addTable);
    drop($("querySelected"), "field", addField);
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
    $("queryAddField").onclick = () => addField(selectedField);
    $("queryAddAll").onclick = () => {
      for (const f of selectedTable.fields) if (!f.sub && !f.virtual) addField(f, false);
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
