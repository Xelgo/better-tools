window.catalogFormFields = (() => {
  function render(box, names, owner) {
    const fields = new Map(owner.nodes.filter(n => n.parent === owner.nodes[0].id)
      .map(n => [n.name, n.kind]));
    const title = document.createElement("legend");
    title.textContent = "Поля формы";
    box.replaceChildren(title);
    for (const name of names) {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = name;
      label.append(input);
      label.insertAdjacentHTML("beforeend", nodeIcon(fields.get(name) || "StandardAttribute"));
      label.append(name);
      box.append(label);
    }
    if (!names.length) box.append("Нет доступных полей.");
  }

  function selected(box) {
    return Array.from(box.querySelectorAll("input:checked"), (input) => input.value);
  }

  async function open(t) {
    if (t.support === 0) throw Error("Изменение формы запрещено правилами поддержки.");
    if (t.dirty || t.saving) throw Error("Сначала сохраните изменения формы.");
    if (tabs.some(s => s.mode === "object" && s.n === t.n.parent.parent && s.structure))
      throw Error("Сначала сохраните новые реквизиты справочника.");
    const revision = t.revision;
    const owner = await api("document", t.n.parent.parent.path);
    function check() {
      if (t !== active || t.dirty || t.saving || t.revision !== revision)
        throw Error("Форма изменилась. Повторите выбор полей.");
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
      "Добавить поля · " + t.title,
      '<fieldset id="additionalFields" class="catalogFields"></fieldset>',
      "Добавить",
      async () => {
        check();
        const formFields = selected($("additionalFields"));
        if (!formFields.length) throw Error("Выберите поля для добавления.");
        t.saving = true;
        try {
          const doc = await metadataTools.post("save", {
            path: t.path,
            revision,
            changes: {},
            formFields,
          });
          window.prepareDocument(t, doc, true);
          if (active === t) paintDocument(t);
          status("Добавлено полей: " + formFields.length);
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
