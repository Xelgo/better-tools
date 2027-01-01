window.catalogFormFields = (() => {
  const LIMIT = 128; // The reader accepts no more fields in one request.

  function render(box, names, owner, checked = false, optional = []) {
    const fields = new Map(owner.nodes.filter(n => n.parent === owner.nodes[0].id)
      .map(n => [n.name, n.kind]));
    const title = document.createElement("legend");
    title.textContent = tr("Поля формы");
    const list = document.createElement("div");
    box.replaceChildren(title, list);
    // Tabular sections go last, so the attributes beyond the limit stay unchecked instead of them.
    const sections = names.filter(name => fields.get(name) === "TabularSection").length;
    const plain = names.length - sections;
    [...names, ...optional].forEach((name, i) => {
      const row = document.createElement("div");
      row.className = "formField";
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = name;
      input.checked = checked && i < names.length && (i < plain ? i < LIMIT - sections : i - plain < LIMIT);
      label.append(input);
      label.insertAdjacentHTML("beforeend", nodeIcon(fields.get(name) || "StandardAttribute"));
      label.append(name);
      row.append(label, mover(row, name, -1), mover(row, name, 1));
      list.append(row);
    });
    if (checked && names.length) {
      const clear = document.createElement("button");
      clear.type = "button";
      clear.textContent = tr("Снять все");
      clear.onclick = () => {
        for (const input of box.querySelectorAll("input:checked")) input.checked = false;
      };
      title.append(clear);
    }
    if (!names.length && !optional.length) list.append(tr("Нет доступных полей."));
    else multiSelect(box, title);
  }

  function multiSelect(box, title) {
    const picked = new Set();
    const rows = () => [...box.querySelectorAll(".formField")];
    const input = row => row.querySelector("input");
    let anchor;
    const hint = tr("Ctrl или ⌘ выделяет отдельные поля, Shift выделяет диапазон.");
    const note = document.createElement("span");
    note.setAttribute("role", "status");
    box.title = hint;

    function action(text, checked) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = text;
      button.title = hint;
      button.disabled = true;
      button.onclick = () => {
        const batch = [...picked].map(input);
        if (checked && selected(box).length + batch.filter(field => !field.checked).length > LIMIT) {
          note.textContent = tr("Можно отметить не более 128 полей.");
          return;
        }
        note.textContent = "";
        for (const field of batch) field.checked = checked;
      };
      title.append(button);
      return button;
    }

    const include = action(tr("Отметить выделенные"), true);
    const exclude = action(tr("Снять отметки с выделенных"), false);
    title.append(note);
    function pick(row, event) {
      const visible = rows();
      formSelection.extend(picked, row, anchor, visible, event);
      if (!event.shiftKey || !anchor) anchor = row;
      for (const item of visible) item.classList.toggle("selectedFormField", picked.has(item));
      include.disabled = exclude.disabled = !picked.size;
      note.textContent = "";
    }
    for (const row of rows()) {
      row.querySelector("label").onclick = event => {
        if (event.ctrlKey || event.metaKey || event.shiftKey) {
          event.preventDefault();
          input(row).focus({preventScroll:true});
        }
        pick(row, event);
      };
      input(row).onkeydown = event => {
        if (!event.shiftKey || !["ArrowUp", "ArrowDown"].includes(event.key)) return;
        event.preventDefault();
        anchor ??= row;
        const next = event.key === "ArrowUp" ? row.previousElementSibling : row.nextElementSibling;
        if (!next?.matches(".formField")) return;
        pick(next, event);
        input(next).focus();
      };
    }
  }

  function mover(row, name, step) {
    const button = document.createElement("button");
    button.type = "button";
    button.title = step < 0 ? tr("Переместить вверх") : tr("Переместить вниз");
    button.setAttribute("aria-label", button.title + " · " + name);
    button.innerHTML = icon(step < 0 ? "arrow-up" : "arrow-down");
    button.onclick = () => {
      const other = step < 0 ? row.previousElementSibling : row.nextElementSibling;
      if (!other?.matches(".formField")) return;
      if (step < 0) other.before(row);
      else other.after(row);
      button.focus();
    };
    return button;
  }

  function selected(box) {
    return Array.from(box.querySelectorAll("input:checked"), (input) => input.value);
  }

  async function open(t) {
    if (t.support === 0) throw Error(tr("Изменение формы запрещено правилами поддержки."));
    if (t.dirty || t.saving) throw Error(tr("Сначала сохраните изменения формы."));
    if (tabs.some(s => s.mode === "object" && s.n === t.n.parent.parent && s.structure))
      throw Error(tr("Сначала сохраните новые реквизиты справочника."));
    const revision = t.revision;
    const owner = await api("document", t.n.parent.parent.path);
    function check() {
      if (t !== active || t.dirty || t.saving || t.revision !== revision)
        throw Error(tr("Форма изменилась. Повторите выбор полей."));
    }
    check();
    const layout = t.doc.layout;
    const used = new Set();
    function visit(node) {
      if (node.data) used.add(node.data.toLowerCase());
      node.children.forEach(visit);
    }
    visit(layout);
    for (const [path, info] of Object.entries(t.doc.formPaths)) {
      if (info.standard && used.has(path.toLowerCase())) used.add(info.alias.toLowerCase());
    }
    const names = owner.catalogFields.filter(
      (name) => !used.has((layout.catalogMain + "." + name).toLowerCase()),
    );
    projects.modal(
      tr("Добавить поля · {title}", { title: (t.title) + "" }),
      '<fieldset id="additionalFields" class="catalogFields"></fieldset>',
      tr("Добавить"),
      async () => {
        check();
        const formFields = selected($("additionalFields"));
        if (!formFields.length) throw Error(tr("Выберите поля для добавления."));
        t.saving = true;
        try {
          const doc = await metadataTools.post("save", {
            path: t.path,
            revision,
            changes: {},
            formFields,
          });
          delete t.skippedWarning;
          window.prepareDocument(t, doc, true);
          if (active === t) paintDocument(t);
          status(tr("Добавлено полей: {length}", { length: (formFields.length) + "" }));
        } finally {
          t.saving = false;
          refreshActions();
        }
      },
    );
    render($("additionalFields"), names, owner);
    $("wsApply").disabled = !names.length;
  }

  function toolbar(t) {
    const button = $("placeFormFields");
    button.hidden = !(
      t.doc.layout?.catalogMain &&
      t.n.parent?.parent?.kind === "Catalog" &&
      t.doc.nodes.some(n => n.kind === "Attribute" && n.name === t.doc.layout.catalogMain &&
        formAttributeSource(t, n) === t.n.parent.parent) &&
      projects.forPath(t.path)?.schema?.catalogFormFields
    );
    button.onclick = () => open(t).catch((err) => status(err.message, true));
  }

  return { render, selected, toolbar };
})();
