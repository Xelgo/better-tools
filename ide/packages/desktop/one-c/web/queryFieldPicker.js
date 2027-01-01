// One picker for the query and its nested tables. Selection belongs to visible
// rows (including the source alias), not to a shared metadata object.
window.createQueryFieldPicker = (ctx, ui, host, filter, onSelect, add, draggable = false) => {
  const { el, button } = ui;
  const rows = new Map(), selected = new Set();
  let anchor;
  const visible = () => [...host.querySelectorAll(".qfield")].filter(b => !b.closest("[hidden]"));
  function update() {
    for (const b of host.querySelectorAll(".qfield.chosen")) {
      if (!selected.has(b)) {
        b.classList.remove("chosen");
        b.setAttribute("aria-pressed", "false");
      }
    }
    for (const b of selected) {
      b.classList.add("chosen");
      b.setAttribute("aria-pressed", "true");
    }
    onSelect([...selected].map(b => rows.get(b)));
  }
  function select(b, e) {
    window.formSelection.extend(selected, b, anchor, e.shiftKey ? visible() : [], e);
    if (!e.shiftKey) anchor = b;
    update();
  }
  function clear() {
    selected.clear();
    anchor = null;
    update();
  }
  function reset() {
    rows.clear();
    host.replaceChildren();
    clear();
  }
  function search() {
    const term = normalized(filter?.value);
    for (const [b, { item }] of rows) {
      const match = normalized(item.name).includes(term);
      b.parentElement.hidden = !match;
      if (match && term) {
        for (let parent = b.closest(".qnested"); parent; parent = parent.parentElement.closest(".qnested"))
          parent.previousElementSibling.hidden = false;
      }
    }
    for (const b of selected) if (b.closest("[hidden]")) selected.delete(b);
    update();
  }
  if (filter) filter.oninput = search;
  if (filter) filter.onkeydown = (e) => {
    if (e.key === "Enter" && !e.ctrlKey && !e.metaKey) {
      e.preventDefault();
      const b = visible()[0];
      if (b) add([rows.get(b)]);
    }
  };
  function render(container, table, list, prefix = "") {
    for (const field of list) {
      const item = prefix ? { ...field, name: prefix + field.name } : field;
      const data = { table, item };
      const row = el("div", "qref");
      const b = button("", e => select(b, e), { kind: item.kind || "Attribute" }, [item.name, item.tip].filter(Boolean).join("\n"));
      b.className = "qfield";
      b.setAttribute("aria-pressed", "false");
      b.append(el("span", "", field.name));
      if (item.type || item.origin) b.append(el("small", "", (item.origin ? "+ " : "") + (item.type || "")));
      rows.set(b, data);
      if (draggable) ui.drag(b, "field", data);
      b.ondblclick = () => add([data]);
      b.onkeydown = e => {
        if (e.ctrlKey || e.metaKey) {
          if (e.code !== "KeyA") return;
          e.preventDefault();
          selected.clear();
          for (const other of visible()) {
            const { item } = rows.get(other);
            if (!item.sub && !item.virtual) selected.add(other);
          }
          update();
        } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          const buttons = visible(), next = buttons[buttons.indexOf(b) + (e.key === "ArrowDown" ? 1 : -1)];
          if (next) {
            next.focus();
            select(next, e);
          }
        } else if (e.key === "Enter") {
          e.preventDefault();
          add(selected.has(b) ? visible().filter(x => selected.has(x)).map(x => rows.get(x)) : [data]);
        }
      };
      const sources = window.queryMetadata.references(item, ctx.inventory);
      if (!sources.length) {
        row.append(el("span", "qspacer"), b);
        container.append(row);
        continue;
      }
      const sub = el("div", "qnested");
      sub.hidden = true;
      const toggle = button("›", async () => {
        sub.hidden = !sub.hidden;
        toggle.textContent = sub.hidden ? "›" : "⌄";
        toggle.setAttribute("aria-expanded", !sub.hidden);
        search();
        if (sub.hidden || sub.childElementCount) return;
        try {
          toggle.disabled = true;
          const fields = await window.queryMetadata.referenceFields(sources);
          if (!sub.isConnected) return;
          render(sub, table, fields.filter(f => f.name !== "Ссылка"), item.name + ".");
          search();
        } catch {
          ctx.message(tr("Не удалось загрузить поля ссылки"));
        } finally {
          toggle.disabled = false;
        }
      }, "", tr("Раскрыть {name}", { name: item.name }));
      toggle.setAttribute("aria-expanded", "false");
      row.append(toggle, b);
      container.append(row, sub);
    }
  }
  return { render, reset, search, clear, select, visible, rows };
};
