window.createQueryPages = (ctx, ui) => {
  const { activate, changePage, message, preview, removeField, joinCandidates } = ctx;
  const { blank, ref, output, split, copy, joinTypes, aggregates } = window.queryModel;
  const { el, empty, button, input, select, moveButtons, bar, check, actions, transfer, edit } = ui;
  let idx,
    report = "ВЫБРАТЬ";
  function operands() {
    const host = $("queryOperand");
    host.replaceChildren();
    for (const t of ctx.draft.tables)
      for (const field of t.fields || []) {
        if (!field.sub && !field.virtual) host.add(new Option(t.alias + "." + field.name));
      }
  }
  function paintJoins() {
    const host = $("queryJoins");
    host.replaceChildren();
    if (ctx.draft.tables.length < 2)
      host.append(empty(tr("Для настройки связи добавьте вторую таблицу.")));
    ctx.draft.tables.forEach((t, i) => {
      const row = el("div", "qline");
      row.append(el("span", "", t.name + " КАК " + t.alias));
      if (i) {
        const conditions = el("div", "joinConditions");
        const scope = { kind: "join", tables: ctx.draft.tables.slice(0, i + 1) };
        const available = fieldNames(scope.tables);
        const repaint = () =>
          ui.predicates(
            conditions,
            t.on,
            available,
            (v) => {
              t.on = v;
              condition.value = v;
            },
            scope,
          );
        const condition = input(t.on, tr("Условие соединения"), (v) => {
          t.on = v;
          repaint();
        });
        condition.placeholder = ctx.draft.tables[0].alias + ".Ссылка = " + t.alias + ".Ссылка";
        ui.hints.bind(condition, "join", scope);
        const header = el("div", "qline");
        header.append(
          ...row.childNodes,
          select([tr.mark("Без связи"), ...joinTypes], t.join || "Без связи", tr("Тип связи"), (v) => {
            t.join = v === "Без связи" ? "" : v;
            paintJoins();
          }, tr),
          el("b", "", "ПО"),
          condition,
        );
        condition.disabled = !t.join;
        header.append(
          button(
            "",
            () => {
              t.join = "";
              t.on = "";
              paintJoins();
              preview();
            },
            "x",
            tr("Удалить связь"),
          ),
        );
        row.className = "joinRow";
        row.append(header);
        if (!t.join) return host.append(row);
        repaint();
        row.append(conditions);
        const previous = ctx.draft.tables.slice(0, i);
        const names = (table) =>
          (table.fields || [])
            .filter((f) => !f.sub && !f.virtual)
            .map((f) => table.alias + "." + f.name);
        const pair = el("div", "qline joinPair");
        const left = select(
          [tr("Левое поле"), ...previous.flatMap(names)],
          tr("Левое поле"),
          tr("Левое поле"),
          () => {},
        );
        const right = select([tr("Правое поле"), ...names(t)], tr("Правое поле"), tr("Правое поле"), () => {});
        const append = (term) => {
          if (!term || t.on === term) return;
          const wrap = (split(t.on, ["ИЛИ"])?.length || 0) > 1;
          t.on = t.on.trim() ? (wrap ? "(" + t.on + ")" : t.on) + " И " + term : term;
          repaint();
          condition.value = t.on;
          preview();
        };
        const op = select(["=", "<>", ">", "<", ">=", "<="], "=", tr("Сравнение"), () => {});
        pair.append(
          left,
          op,
          right,
          button(
            tr("Добавить"),
            () => {
              if (!left.selectedIndex || !right.selectedIndex)
                return message(tr("Выберите оба поля связи"));
              append(left.value + " " + op.value + " " + right.value);
            },
            "plus",
          ),
        );
        row.append(pair);
        const outer = (name, side) =>
          check(name, [side, 3].includes(joinTypes.indexOf(t.join)), (v) => {
            const flags = [1, 0, 2, 3],
              bit = side === 0 ? 1 : 2;
            const value = flags[joinTypes.indexOf(t.join)];
            t.join = joinTypes[flags.indexOf(v ? value | bit : value & ~bit)];
            paintJoins();
          });
        pair.append(
          outer(tr("Все слева"), 0),
          outer(tr("Все справа"), 2),
          button(
            "",
            () =>
              edit(
                tr("Условие связи"),
                { Выражение: t.on },
                (v) => {
                  t.on = v;
                },
                available,
                scope,
              ),
            "pencil",
            tr("Изменить условие"),
          ),
        );
        const candidates = previous.flatMap((a) => joinCandidates(a, t));
        if (candidates.length) {
          const suggestions = el("div", "qline joinSuggestions");
          suggestions.append(el("small", "", tr("По метаданным")));
          for (const term of candidates) suggestions.append(button(term, () => append(term)));
          row.append(suggestions);
        }
      }
      host.append(row);
    });
  }
  function paintGroups() {
    const root = $("queryGroups"),
      list = el("div", "qlist"),
      classified = el("div", "qgroupRight"),
      box = el("div", "dual");
    let current = ctx.draft.fields.find((f) => !f.fn && !f.group);
    function assign(fields, kind) {
      for (const f of fields) {
        f.fn = aggregates.includes(kind) ? kind : "";
        f.group = kind === "Группировать";
      }
      if (aggregates.includes(kind)) for (const f of ctx.draft.fields) if (!f.fn) f.group = true;
      ctx.draft.sets = ctx.draft.sets.map((set) => set.filter((x) => !x.fn && x.group));
      groups();
      preview();
    }
    function groupRow(f) {
      const row = el("div", "qline");
      row.append(
        el("span", "", f.expr),
        select(
          [tr.mark("Без группировки"), tr.mark("Группировать"), ...aggregates],
          f.fn || (f.group ? "Группировать" : "Без группировки"),
          tr("Группировка {expr}", { expr: (f.expr) + "" }),
          (v) => assign([f], v), tr,
        ),
      );
      row.title = f.expr;
      return row;
    }
    root.replaceChildren(box);
    list.append(bar(el("b", "", tr("Поля"))));
    if (!ctx.draft.fields.length) list.append(empty(tr("Сначала выберите поля.")));
    const available = ctx.draft.fields.filter((f) => !f.group && !f.fn);
    for (const f of available) {
      const row = groupRow(f);
      row.onclick = () => {
        current = f;
        list.querySelector(".chosen")?.classList.remove("chosen");
        row.classList.add("chosen");
      };
      row.ondblclick = () => assign([f], "Группировать");
      row.classList.toggle("chosen", current === f);
      list.append(row);
    }
    for (const kind of ["Группировать", "СУММА"]) {
      const chosen = ctx.draft.fields.filter((f) => (kind === "СУММА" ? !!f.fn : f.group));
      let active = chosen[0];
      const area = el("div", "dual"),
        buttons = el("div", "qtransfer"),
        rows = el("div", "qlist");
      rows.append(
        bar(el("b", "", kind === "СУММА" ? tr("Суммируемое поле · Функция") : tr("Поле группировки"))),
      );
      for (const f of chosen) {
        const row = groupRow(f);
        row.onclick = () => {
          active = f;
          rows.querySelector(".chosen")?.classList.remove("chosen");
          row.classList.add("chosen");
        };
        rows.append(row);
      }
      actions(
        buttons,
        current && (() => assign([current], kind)),
        available.length ? () => assign(available, kind) : null,
        active && (() => assign([active], "")),
        chosen.length ? () => assign(chosen, "") : null,
      );
      area.append(buttons, rows);
      classified.append(area);
    }
    box.append(list, classified);
  }
  function paintOrder() {
    const host = $("queryOrder");
    host.replaceChildren(
      bar(check(tr("Автоупорядочивание"), ctx.stmt[0].auto, (v) => (ctx.stmt[0].auto = v))),
    );
    if (!ctx.stmt[0].fields.length) host.append(empty(tr("Сначала выберите поля.")));
    for (const item of ctx.stmt[0].sort) {
      const row = el("div", "qline");
      row.append(
        el("span", "", ref(item.field)),
        select(
          [tr.mark("По возрастанию"), tr.mark("По убыванию")],
          item.desc ? "По убыванию" : "По возрастанию",
          tr("Направление"),
          (v) => (item.desc = v === "По убыванию"), tr,
        ),
        moveButtons(
          ctx.stmt[0].sort,
          item,
          () => ctx.stmt[0].sort.splice(ctx.stmt[0].sort.indexOf(item), 1),
          paintOrder,
        ),
      );
      host.append(row);
    }
    for (const field of ctx.stmt[0].fields.filter(
      (f) => !ctx.stmt[0].sort.some((s) => s.field === f),
    )) {
      const row = el("div", "qline");
      row.append(
        button(
          ref(field),
          () => {
            ctx.stmt[0].sort.push({ field, desc: false });
            paintOrder();
            preview();
          },
          "plus",
        ),
      );
      host.append(row);
    }
  }

  const title = (s, i) => s[0].temp || tr("Запрос {i}", { i: (i + 1) + "" });
  function fieldNames(tables = ctx.draft.tables) {
    return tables.flatMap((t) =>
      (t.fields || []).filter((f) => !f.sub && !f.virtual).map((f) => t.alias + "." + f.name),
    );
  }
  function paintExtra() {
    const root = $("queryModes"),
      q = ctx.stmt[0];
    root.replaceChildren(el("legend", "", tr("Тип запроса")));
    [
      tr("Выборка данных"),
      tr("Создание временной таблицы"),
      tr("Добавление во временную таблицу"),
      tr("Уничтожение временной таблицы"),
    ].forEach((name, i) => {
      const v = ["", "ПОМЕСТИТЬ", "ДОБАВИТЬ", "УНИЧТОЖИТЬ"][i],
        l = el("label"),
        b = el("input");
      b.type = "radio";
      b.name = "queryMode";
      b.value = v;
      b.checked = q.mode === v;
      b.disabled = i === 3 && ctx.stmt.length > 1;
      b.onchange = () => {
        q.mode = v;
        changePage("extra");
        preview();
      };
      l.append(b, name);
      root.append(l);
    });
    if (q.mode)
      root.append(
        input(q.temp, tr("Имя временной таблицы"), (v) => {
          q.temp = v;
          paintRail();
        }),
      );
    $("queryAllowed").checked = ctx.draft.allowed;
    $("queryDistinct").checked = ctx.draft.distinct;
    $("queryLimit").checked = !!ctx.draft.top;
    $("queryTop").value = ctx.draft.top;
    $("queryTop").disabled = !ctx.draft.top;
    const host = $("queryLocks");
    host.replaceChildren(
      bar(
        check(tr("Блокировать получаемые данные для последующего изменения"), ctx.draft.lock, (v) => {
          ctx.draft.lock = v;
          paintExtra();
        }),
      ),
    );
    if (ctx.draft.lock)
      transfer(
        host,
        [...new Set(ctx.draft.tables.map((t) => t.name))],
        ctx.draft.locks,
        (x) => x,
        paintExtra,
        tr("Таблицы для изменения"),
      );
  }
  function paintRail() {
    for (const [id, list, current, caption, choose] of [
      ["queryRail", ctx.batch, ctx.stmt, title, (s) => activate(s, s[0], ctx.page)],
      [
        "queryBranches",
        ctx.stmt,
        ctx.draft,
        (_, i) => tr("Запрос {i}", { i: (i + 1) + "" }),
        (q) => activate(ctx.stmt, q, ctx.page),
      ],
    ]) {
      const host = $(id);
      host.replaceChildren();
      host.hidden = list.length < 2;
      if (!host.hidden)
        list.forEach((item, i) => {
          const b = button(caption(item, i), () => choose(item));
          b.classList.toggle("chosen", item === current);
          host.append(b);
        });
    }
  }
  function listPanel(host, list, current, caption, add, duplicate, choose, options) {
    const panel = el("div", "qcol qpanel");
    const plus = button(tr("Добавить"), () => choose(add(), true), "plus");
    if (host.id === "queryBatch") plus.id = "queryBatchAdd";
    const clone = button("", () => choose(duplicate(current), true), "copy", tr("Скопировать"));
    const moves = moveButtons(
      list,
      current,
      () => list.splice(list.indexOf(current), 1),
      () => choose(list.includes(current) ? current : list[0]),
    );
    moves.lastElementChild.disabled = list.length === 1;
    panel.append(bar(plus, clone, moves));
    const rows = el("div", "qlist");
    list.forEach((item, i) => {
      const row = el("div", "qline");
      const b = button(caption(item, i), () => choose(item));
      row.classList.toggle("chosen", item === current);
      row.append(b);
      if (options) row.append(options(item, i));
      rows.append(row);
    });
    panel.append(rows);
    host.replaceChildren(panel);
  }
  function paintBatch() {
    listPanel(
      $("queryBatch"),
      ctx.batch,
      ctx.stmt,
      title,
      () => [blank()],
      (s) => s.map(copy),
      (s, add) => {
        if (add) ctx.batch.splice(ctx.batch.indexOf(ctx.stmt) + 1, 0, s);
        activate(s, s[0], "batch");
        if (add) preview();
      },
    );
    paintScheme();
  }
  // An edit paints the page first and then writes the text, the diagram is drawn once after both.
  let waiting = false;
  function paintScheme() {
    if (waiting) return;
    waiting = true;
    queueMicrotask(() => {
      waiting = false;
      drawScheme();
    });
  }
  function drawScheme() {
    const area = $("queryBatch").querySelector(".qscheme") || el("div", "qscheme");
    $("queryBatch").append(area);
    const statements = ctx.batch.map((s) => ({ tree: s.tree?.queries[0], text: s.text || "" }));
    window.queryBatch.draw(area, statements, ui, {
      current: ctx.batch.indexOf(ctx.stmt),
      open: (i) => {
        activate(ctx.batch[i], ctx.batch[i][0], "sources");
        $("queryTabs").querySelector('[aria-pressed="true"]').focus();
      },
    });
  }
  function paintUnion() {
    const host = $("queryUnion"),
      previous = ctx.stmt[0];
    listPanel(
      host,
      ctx.stmt,
      ctx.draft,
      (_, i) => tr("Запрос {i}", { i: (i + 1) + "" }),
      () => ({
        ...blank(),
        fields: ctx.stmt[0].fields.map(() => ({ expr: "NULL", fn: "", alias: "", group: false })),
      }),
      (q) => ({
        ...copy(q),
        mode: "",
        temp: "",
        indexes: [],
        sort: [],
        auto: false,
        lock: false,
        locks: [],
        totals: "",
      }),
      (q, add) => {
        if (add) ctx.stmt.splice(ctx.stmt.indexOf(ctx.draft) + 1, 0, q);
        const first = ctx.stmt[0];
        if (previous !== first) {
          const mapped = (f) => first.fields[previous.fields.indexOf(f)];
          const indexes = previous.indexes.map((x) => ({
            ...x,
            fields: x.fields.map(mapped).filter(Boolean),
          }));
          const sort = previous.sort
            .map((s) => ({ ...s, field: mapped(s.field) }))
            .filter((s) => s.field);
          previous.fields.forEach((f, i) => {
            if (first.fields[i] && f.alias) first.fields[i].alias = f.alias;
          });
          Object.assign(first, { indexes, sort });
          previous.sort = [];
          previous.indexes = [];
          for (const k of ["mode", "temp", "totals", "auto"]) {
            first[k] = previous[k];
            previous[k] = blank()[k];
          }
        }
        activate(ctx.stmt, q, "union");
        if (add) preview();
      },
      (q, i) => {
        const c = check(tr("Без дублей"), !q.unionAll, (v) => (q.unionAll = !v));
        c.firstChild.disabled = i === ctx.stmt.length - 1;
        return c;
      },
    );
    const table = el("table"),
      head = table.createTHead().insertRow(),
      body = table.createTBody();
    for (const name of [tr("Имя поля"), ...ctx.stmt.map((q, i) => tr("Запрос {i}", { i: (i + 1) + "" })), tr("Порядок")])
      head.append(el("th", "", name));
    const first = ctx.stmt[0];
    first.fields.forEach((f, i) => {
      const row = body.insertRow();
      row.insertCell().append(input(f.alias, tr("Псевдоним"), (v) => (f.alias = v)));
      for (const q of ctx.stmt) {
        const x = q.fields[i];
        if (x)
          row.insertCell().append(
            ui.hints.bind(
              input(x.expr, tr("Выражение"), (v) => (x.expr = v)),
              "field",
              { tables: q.tables },
            ),
          );
        else
          row.insertCell().append(
            button("NULL", () => {
              q.fields.splice(i, 0, { expr: "NULL", fn: "", alias: "" });
              paintUnion();
              preview();
            }),
          );
      }
      const cell = row.insertCell();
      for (const dir of [-1, 1, 0]) {
        const b = button(dir === -1 ? "↑" : dir ? "↓" : "×", () => {
          for (const q of ctx.stmt) {
            if (!q.fields[i]) continue;
            if (!dir) removeField(q, q.fields[i]);
            else q.fields.splice(i + dir, 0, ...q.fields.splice(i, 1));
          }
          paintUnion();
          preview();
        });
        b.disabled = !!dir && !first.fields[i + dir];
        cell.append(b);
      }
    });
    const scroll = el("div", "qlist");
    scroll.append(table);
    columnWidths.table(scroll, ctx.stmt);
    host.append(scroll);
  }
  function paintIndex() {
    const host = $("queryIndex"),
      q = ctx.stmt[0];
    if (!q.indexes.length) q.indexes.push({ fields: [], unique: false });
    if (!q.indexes.includes(idx)) idx = q.indexes[0];
    listPanel(
      host,
      q.indexes,
      idx,
      (_, i) => tr("Индекс {i}", { i: (i + 1) + "" }),
      () => ({ fields: [], unique: false }),
      (x) => ({ ...x, fields: [...x.fields] }),
      (x, add) => {
        if (add) q.indexes.push(x);
        idx = x;
        paintIndex();
        if (add) preview();
      },
      (x) => check(tr("Уникально"), x.unique, (v) => (x.unique = v)),
    );
    transfer(host, q.fields, idx.fields, output, paintIndex, tr("Поля индекса"));
  }
  function paintReport() {
    const host = $("queryReport"),
      tabs = bar();
    host.replaceChildren(tabs);
    for (const [key, name] of [
      ["tables", tr("Таблицы")],
      ["ВЫБРАТЬ", tr("Поля")],
      ["ГДЕ", tr("Условия")],
      ["УПОРЯДОЧИТЬ ПО", tr("Порядок")],
      ["ИТОГИ ПО", tr("Итоги")],
    ]) {
      const b = button(name, () => {
        report = key;
        paintReport();
      });
      b.classList.toggle("chosen", report === key);
      tabs.append(b);
    }
    if (report === "tables") {
      host.append(empty(tr("Отметьте необязательные соединения построителя.")));
      for (const t of ctx.draft.tables.slice(1).filter((t) => t.join))
        host.append(bar(check(t.alias, t.optional, (v) => (t.optional = v))));
      return;
    }
    const owner = ["УПОРЯДОЧИТЬ ПО", "ИТОГИ ПО"].includes(report) ? ctx.stmt[0] : ctx.draft;
    const selected = (owner.builder[report] ??= []);
    const names = report === "ГДЕ" ? fieldNames() : owner.fields.map(output);
    const open = (i = -1) =>
      edit(
        tr("Выражение построителя"),
        { Выражение: selected[i] || "" },
        (v) => {
          if (!v) return tr("Нужно выражение");
          selected[i < 0 ? selected.length : i] = v;
        },
        names,
        report === "ГДЕ" ? { kind: "condition" } : { outputs: names, tables: owner.tables },
      );
    tabs.append(
      el("div", "fill"),
      button(tr("Выражение"), () => open(), "plus"),
    );
    transfer(
      host,
      names,
      selected,
      (x) => x,
      paintReport,
      tr("Построитель · {report}", { report: (report) + "" }),
      (x) => {
        const i = selected.indexOf(x);
        const parts = split(x, ["КАК"]);
        if (!parts || parts.length > 2) return button(x, () => open(i));
        const name = parts[0][1].replace(/\.\*$/, "");
        let children = parts[0][1].endsWith(".*"),
          alias = parts[1]?.[1] || "";
        const update = () => {
          selected[i] = name + (children ? ".*" : "") + (alias ? " КАК " + alias : "");
        };
        const row = el("div", "builderField");
        const toggle = check("", children, (v) => {
          children = v;
          update();
        });
        toggle.firstChild.title = tr("Включить дочерние поля");
        toggle.firstChild.setAttribute("aria-label", toggle.firstChild.title);
        row.append(
          button(name, () => open(i)),
          toggle,
          input(alias, tr("Псевдоним"), (v) => {
            alias = v;
            update();
          }),
        );
        return row;
      },
    );
  }
  function paintTotals() {
    const host = $("queryTotals"),
      text = el("textarea");
    text.value = ctx.stmt[0].totals;
    text.placeholder = "СУММА(Сумма) ПО ОБЩИЕ";
    text.oninput = () => {
      ctx.stmt[0].totals = text.value;
      preview();
    };
    const names = ctx.stmt[0].fields.map(output);
    ui.hints.bind(text, "totals", { tables: [], outputs: names });
    const fields = select(names, names[0], tr("Поле итога"), () => {});
    const fn = select(aggregates, "СУММА", tr("Функция итога"), () => {});
    function add(mode) {
      const parts = split(text.value, ["ПО"]);
      if (!parts) return message(tr("Проверьте итоги"));
      const a = parts[0][1],
        b = parts[1]?.[1];
      const term = mode === "all" ? "ОБЩИЕ" : fields.value;
      if (!term) return;
      const agg = mode === "sum" ? [a, fn.value + "(" + term + ")"].filter(Boolean).join(", ") : a;
      const group = mode === "sum" ? b || "ОБЩИЕ" : [b, term].filter(Boolean).join(", ");
      text.value = (agg + " ПО " + group).trim();
      text.oninput();
    }
    host.replaceChildren(
      bar(
        fields,
        fn,
        button(tr("Добавить итог"), () => add("sum")),
        button(tr("По полю"), () => add("field")),
        button(tr("Общие"), () => add("all")),
        button(tr("Очистить"), () => {
          text.value = "";
          text.oninput();
        }),
      ),
      bar("ИТОГИ"),
      text,
    );
  }

  function paintCriteria() {
    ui.predicates($("queryCriteria"), ctx.draft.where, fieldNames(), (v) => {
      ctx.draft.where = v;
      $("queryWhere").value = v;
    });
  }
  function wherePage() {
    operands();
    paintCriteria();
    const host = $("queryWhereFields");
    host.replaceChildren(bar(tr("Поля")));
    for (const t of ctx.draft.tables) {
      const d = el("details", "qlist"),
        s = el("summary", "", t.alias);
      d.append(s);
      host.append(d);
      for (const f of t.fields || []) {
        if (f.sub || f.virtual) continue;
        const b = button(f.name, () => {
          $("queryOperand").value = t.alias + "." + f.name;
        });
        b.ondblclick = () => $("queryAddFilter").click();
        d.append(b);
      }
    }
  }
  function groups() {
    paintGroups();
    const host = $("queryGroups");
    host.prepend(
      bar(
        check(tr("Использовать несколько группировок"), ctx.draft.sets.length, (v) => {
          ctx.draft.sets = v ? [ctx.draft.fields.filter((f) => f.group && !f.fn)] : [];
          groups();
        }),
      ),
    );
    if (!ctx.draft.sets.length) return;
    const redraw = () => {
      groups();
      preview();
    };
    ctx.draft.sets.forEach((set, i) => {
      const row = bar(tr("Группа {i}", { i: (i + 1) + "" }));
      for (const f of ctx.draft.fields.filter((f) => !f.fn))
        row.append(
          check(output(f), set.includes(f), (v) => {
            if (v) set.push(f);
            else set.splice(set.indexOf(f), 1);
          }),
        );
      row.append(
        button(
          "",
          () => {
            ctx.draft.sets.splice(i, 1);
            redraw();
          },
          "x",
          tr("Удалить группу"),
        ),
      );
      host.append(row);
    });
    host.append(
      bar(
        button(
          tr("Группировка"),
          () => {
            ctx.draft.sets.push([]);
            redraw();
          },
          "plus",
        ),
      ),
    );
  }

  return {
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
    operands,
    fieldNames,
    reset() {
      idx = null;
      report = "ВЫБРАТЬ";
    },
  };
};
