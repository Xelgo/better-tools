// A tabular section may be a separate FROM source or a single nested result
// column. Edit the latter on a copy, preserving aliases, expressions and order.
window.queryProjection = (() => {
  const { ident, parse, write } = window.queryModel;
  function read(field) {
    if (field.fn || !/\.\s*\(/u.test(field.expr) || field.expr.includes("//")) return;
    try {
      const { queries } = parse("ВЫБРАТЬ " + field.expr);
      const q = queries[0], e = q.fields[0].expression;
      if (queries.length !== 1 || q.fields.length !== 1 || e.type !== "TableProjection" ||
          q.fields[0].alias || q.from || q.where || q.orderBy) return;
      return { path: write(e.expression), fields: e.fields.map(f => ({ expr: write(f.expression), alias: f.alias || "" })) };
    } catch {
      // An unfinished expression is still editable as text.
    }
  }
  function open(ctx, ui, table, item, current, save, separate) {
    const { el, button, bar, moveButtons, actions } = ui;
    const dialog = $("querySub"), path = table.alias + "." + item.name;
    const fields = current ? read(current).fields : [];
    const nested = item.sub;
    const filter = el("input");
    filter.type = "search";
    filter.placeholder = tr("Найти поле");
    filter.setAttribute("aria-label", filter.placeholder);
    const left = el("div", "qcol"), right = el("div", "qcol"), pool = el("div", "qlist"), chosen = el("div", "qlist");
    const arrows = el("div", "qtransfer"), panel = el("div", "dual qprojection");
    const warning = el("span", "qwarning");
    const ok = button(tr("ОК"), apply);
    let selection = [], active = fields[0];
    const picker = window.createQueryFieldPicker(ctx, ui, pool, filter, values => (selection = values), add);
    function add(values) {
      for (const { item } of values) {
        if (fields.some(f => normalized(f.expr) === normalized(item.name))) continue;
        active = { expr: item.name, alias: "" };
        fields.push(active);
      }
      paint();
    }
    function remove(f) {
      const i = fields.indexOf(f);
      if (i < 0) return;
      fields.splice(i, 1);
      active = fields[Math.min(i, fields.length - 1)];
    }
    function paint() {
      warning.textContent = "";
      ok.disabled = !fields.length;
      chosen.replaceChildren();
      for (const f of fields) {
        const row = el("div", "qline");
        row.onclick = row.onfocusin = () => {
          active = f;
          chosen.querySelector(".chosen")?.classList.remove("chosen");
          row.classList.add("chosen");
        };
        row.classList.toggle("chosen", active === f);
        const alias = el("input", "alias");
        alias.value = f.alias;
        alias.placeholder = tr("Псевдоним");
        alias.setAttribute("aria-label", alias.placeholder);
        alias.oninput = () => (f.alias = alias.value.trim());
        const label = el("span", "", f.expr);
        label.title = f.expr;
        label.ondblclick = () => { remove(f); paint(); };
        row.append(label, alias, moveButtons(fields, f, () => remove(f), paint, false));
        chosen.append(row);
      }
    }
    function apply() {
      if (!fields.length) return;
      const names = new Set();
      for (const f of fields) {
        if (!f.expr || (f.alias && !ident.test(f.alias))) {
          warning.textContent = tr("Проверьте выражения и псевдонимы");
          return;
        }
        const name = normalized(f.alias || f.expr.split(".").at(-1));
        if (names.has(name)) {
          warning.textContent = tr("Псевдонимы полей должны различаться");
          return;
        }
        names.add(name);
      }
      const expression = path + ".(" + fields.map(f => f.expr + (f.alias ? " КАК " + f.alias : "")).join(", ") + ")";
      dialog.close();
      save(expression);
    }
    picker.render(pool, nested, nested.fields);
    const first = picker.visible()[0];
    if (first) picker.select(first, {});
    actions(arrows, () => add(selection),
      () => add(picker.visible().map(b => picker.rows.get(b))), () => { remove(active); paint(); },
      () => { fields.length = 0; active = null; paint(); });
    left.append(bar(filter), pool);
    right.append(bar(el("b", "", tr("Поля вложенной таблицы"))), chosen);
    panel.append(left, arrows, right);
    const title = el("strong", "", tr("Вложенная таблица") + " · " + path);
    const head = bar(title, el("div", "fill"));
    if (!current) head.append(button(tr("Как отдельную таблицу"), () => { dialog.close(); separate(nested); }));
    dialog.replaceChildren(head, panel, bar(warning, el("div", "fill"), ok, button(tr("Отмена"), () => dialog.close())));
    dialog.onkeydown = e => {
      e.stopPropagation();
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        apply();
      }
    };
    paint();
    dialog.showModal();
    filter.focus();
  }
  return { read, open };
})();
