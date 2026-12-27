// The shared DCS grid infers a type from the spelling of a literal. Form
// conditions have a declaration, so supply the typed operand to its XML edit.
window.formAppearanceValues = (doc, host, paths, model, commit, child) => {
  const design = "dcscor:DesignTimeValue", other = "dcscor:Field";
  const labels = { "xs:string": tr("Строка"), "xs:decimal": tr("Число"), "xs:dateTime": tr("Дата"),
    "xs:boolean": tr("Булево"), [design]: tr("Ссылка"), [other]: tr("Поле") };
  const aliases = new Map([...paths].map(([key, field]) => [field.alias, key]));
  const canonical = s => paths.has(s.trim()) ? s.trim() : aliases.get(s.trim());
  const unary = comparison => ["Filled", "NotFilled"].includes(comparison);
  const unavailable = tr("Нет значений перечисления или предопределённых элементов для этого реквизита.");
  const required = tr("Выберите реквизит формы.");
  const option = (title, value) => new doc.defaultView.Option(title, value);
  const input = (tag, label, css) => {
    const el = doc.createElement(tag);
    el.setAttribute("aria-label", label);
    el.className = css;
    return el;
  };

  function date(text) {
    const local = /^(\d{1,2})\.(\d{1,2})\.(\d{4})/.exec(text);
    if (local) text = local[3] + "-" + local[2].padStart(2, "0") + "-" + local[1].padStart(2, "0") + text.slice(local[0].length);
    const match = /^(\d{4}-\d\d-\d\d)(?:[ T](\d\d:\d\d)(?::(\d\d))?)?$/.exec(text);
    if (match) {
      const iso = match[1] + "T" + (match[2] || "00:00") + ":" + (match[3] || "00");
      const parsed = new Date(iso + "Z");
      if (Number.isFinite(parsed.getTime()) && parsed.toISOString().startsWith(iso)) return iso;
    }
    throw Error(tr("Проверьте дату и время. Пример ввода — 31.12.2026 12:30."));
  }

  function picker(container, path, right, changed) {
    const field = paths.get(path);
    const kind = input("select", tr("Тип значения"), "apKind");
    if (field?.choose) kind.append(option(tr("Выберите тип"), ""));
    for (const type of field?.types || []) kind.append(option(labels[type], type));
    if (changed) kind.append(option(labels[other], other));
    if (right) kind.value = right.getAttribute("xsi:type");
    container.replaceChildren();
    if (changed || field?.choose) container.append(kind);
    let control;
    function show(initial) {
      const type = kind.value;
      const choices = type === design ? field.choices :
        type === "xs:boolean" ? ["true", "false"] : null;
      control?.remove();
      control = input(choices ? "select" : "input", type === other ? tr("Сравнить с полем") : tr("Значение"),
        "apRight" + (changed ? "" : " dcs-add-input"));
      if (choices) {
        if (type === design) control.append(option(choices.length ? tr("Выберите значение") : unavailable, ""));
        for (const v of choices) {
          const title = type === design ? v.split(".").slice(field.choose ? 1 : 2).join(".") :
            v === "true" ? tr("Да") : tr("Нет");
          control.append(option(title, v));
        }
      } else if (type === other) {
        control.setAttribute("list", "attributes");
        control.value = path;
      } else if (type === "xs:dateTime") control.placeholder = tr("ДД.ММ.ГГГГ");
      if (initial != null) control.value = initial;
      if (type === design) control.title = control.value || (choices.length ? tr("Выберите значение") : unavailable);
      control.disabled = !type || type === design && !choices.length;
      if (changed) control.onchange = () => {
        if (type === design) control.title = control.value;
        changed();
      };
      container.prepend(control);
    }
    kind.onchange = () => {
      show();
      changed?.();
      control.focus();
    };
    show(right?.textContent);
    return () => {
      const type = kind.value;
      let text = control.value;
      if (!field) throw Error(required);
      if (!type) throw Error(tr("Выберите тип значения."));
      if (type === other) {
        text = canonical(text);
        if (!text) throw Error(required);
      } else if (type === design && !text) {
        throw Error(field.choices.length ? tr("Выберите значение.") : unavailable);
      } else if (type === "xs:decimal") {
        text = text.trim().replace(",", ".");
        if (!/^[+-]?\d+(?:\.\d+)?$/.test(text)) throw Error(tr("Введите число."));
      } else if (type === "xs:dateTime") text = date(text.trim());
      return '<dcsset:right xsi:type="' + type + '">' + esc(text) + "</dcsset:right>";
    };
  }

  function popup(form) {
    const [original, raw] = form.querySelectorAll("input");
    if (!raw || form.readOperand) return;
    const comparison = form.querySelector("select");
    const area = doc.createElement("span");
    area.className = "apOperand";
    const focus = doc.activeElement === raw;
    raw.replaceWith(area);
    raw.value = "";
    const left = original.cloneNode();
    original.replaceWith(left);
    left.setAttribute("list", "attributes");
    let read;
    left.oninput = () => {
      original.value = canonical(left.value) || "";
      read = picker(area, original.value);
    };
    left.oninput();
    comparison.onchange = () => { area.hidden = unary(comparison.value); };
    comparison.onchange();
    if (focus) area.firstChild.focus();
    else left.focus();
    form.readOperand = () => {
      const path = canonical(left.value);
      if (!path) throw Error(required);
      left.value = path;
      return unary(comparison.value) ? "" : read();
    };
  }

  function rowEditor(row, owner) {
    const left = child(owner, "left");
    if (!left) return;
    const field = input("input", tr("Поле отбора"), "apLeft");
    field.value = left.textContent;
    field.setAttribute("list", "attributes");
    row.cells[1].replaceChildren(field);
    const cell = row.cells[3], key = row.dataset.id;
    const single = unary(child(owner, "comparisonType").textContent);
    const right = child(owner, "right");
    let read;
    function change() {
      try {
        const path = canonical(field.value);
        if (!path) throw Error(required);
        const operand = read?.() || "";
        const m = model(), item = m.source.owners[key].el;
        const a = m.source.pos.rec(child(item, "left"));
        const b = m.source.pos.rec(child(item, "comparisonType"));
        const end = m.source.pos.rec(child(item, "right") || child(item, "comparisonType")).close;
        const text = '<dcsset:left xsi:type="dcscor:Field">' + esc(path) + "</dcsset:left>" +
          m.source.xml.slice(a.close, b.close) + operand;
        commit({ start: a.start, end, text });
        delete row.dataset.invalid;
      } catch (err) {
        row.dataset.invalid = err.message;
        $("wsError").textContent = err.message;
      }
    }
    field.onchange = () => {
      const path = canonical(field.value);
      if (!path) return change();
      if (!single) {
        const current = child(model().source.owners[key].el, "right");
        const type = current?.getAttribute("xsi:type");
        const info = paths.get(path);
        const keep = type === design ? info.choices.includes(current.textContent) : info.types.includes(type) || type === other;
        read = picker(cell, path, keep ? current : null, change);
      }
      change();
    };
    if (single) cell.replaceChildren();
    else {
      read = picker(cell, canonical(field.value), right, change);
      if (!right) row.dataset.invalid = tr("Укажите значение или выберите поле.");
    }
  }

  return {
    decorate() {
      const form = host.querySelector(".dcs-add-form");
      if (form) popup(form);
      const rows = host.querySelectorAll(".dcs-settings-grid tr[data-id]:not([data-ready])");
      if (!rows.length) return;
      const current = model();
      for (const row of rows) {
        row.dataset.ready = "1";
        rowEditor(row, current.source.owners[row.dataset.id]?.el);
      }
    },
    check() {
      const invalid = host.querySelector("tr[data-invalid]");
      if (invalid) throw Error(invalid.dataset.invalid);
    },
    apply(compute) {
      try {
        this.check();
        const operand = host.querySelector(".dcs-add-form")?.readOperand?.();
        const edit = compute(model());
        if (operand && edit && !edit.error) {
          const end = "</dcsset:comparisonType>";
          if (!edit.text.includes(end)) throw Error(tr("Проверьте поле, вид сравнения и значение."));
          edit.text = edit.text.replace(end, () => end + "\n\t\t\t\t\t\t" + operand);
        }
        return commit(edit);
      } catch (err) { return { error: err.message }; }
    },
  };
};
