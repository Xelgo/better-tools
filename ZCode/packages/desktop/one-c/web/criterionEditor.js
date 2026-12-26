// Selection is local to the dialog. Only OK projects a new object draft.
window.criterionEditor = (() => {
  const prop = (t, key) => t.doc.nodes[0].props.find(p => p.key === key);
  async function candidates(t, types, refs) {
    const doc = t.doc;
    const rows = await metadataTools.post("criterion-fields", { path: t.path, revision: t.revision, types, refs });
    if (active !== t || t.doc !== doc || t.saving) throw Error(tr("Вкладка изменилась"));
    return rows;
  }

  async function reconcile(t, next, types) {
    const doc = t.doc;
    const current = prop(t, "Content").criterionRefs;
    if (!current.length) return true;
    const allowed = new Set((await candidates(t, types, current)).map(item => item.ref));
    const keep = current.filter(ref => allowed.has(ref));
    if (keep.length === current.length) return true;
    if (!await ask(tr("С новым типом несовместимы поля: {value}. Исключить их из состава и изменить тип?",
      { value: (current.length - keep.length) + "" }), { title: tr("Критерий отбора"), yes: tr("Исключить поля") })) return false;
    if (active !== t || t.doc !== doc || t.saving) throw Error(tr("Вкладка изменилась"));
    next.criterionContent = keep;
    return true;
  }

  function field(t, p) {
    const box = document.createElement("div");
    box.className = "formatProperty";
    const button = document.createElement("button");
    button.className = "criterionChoice";
    button.textContent = tr("Выбрано полей · {length}", { length: (p.criterionRefs.length) + "" });
    button.insertAdjacentHTML("beforeend", icon("chevron-down"));
    button.onclick = () => open(t);
    box.append(button);
    return box;
  }

  function selected(host, refs) {
    const group = objectGroup(host, tr("Выбранные реквизиты"));
    if (!refs.length) objectNote(group, tr("В составе пока нет реквизитов"));
    for (const ref of refs) {
      const [kind, object, section, name, , field] = ref.split(".");
      const parts = [metadataTools.title(kind), object];
      if (section === "TabularSection") parts.push(name, field);
      else parts.push(name);
      objectLink(group, object && name ? parts.join(" › ") : ref, "", null, { kind });
    }
  }

  function draw(tree, rows, checked, update) {
    tree.replaceChildren();
    const folders = new Map();
    function branch(parent, id, label, kind, expanded = true) {
      if (folders.has(id)) return folders.get(id);
      const folder = document.createElement("details");
      folder.open = expanded;
      folder.innerHTML = "<summary>" + nodeIcon(kind) + "<span>" + esc(label) + "</span></summary>";
      folder.firstChild.title = label;
      parent.append(folder);
      folders.set(id, folder);
      return folder;
    }
    const groups = new Map();
    for (const item of rows) {
      const [kind, object] = item.ref.split(".");
      const key = item.missing ? "missing" : kind + "." + object;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(item);
    }
    const buffer = document.createDocumentFragment();
    for (const [key, items] of groups) {
      const [kind, object] = key.split(".");
      const common = kind === "ExchangePlan" ? branch(buffer, "General", tr("Общие"), "General") : buffer;
      const parent = kind === "missing" ? branch(buffer, key, tr("Недоступные поля"), "Attribute")
        : branch(branch(common, kind, items[0].group, kind), key, object, kind,
          rows.length <= 500 || items.some(item => checked.has(item.ref)));
      function fill() {
        if (!parent.open || parent.childElementCount > 1) return;
        for (const { ref, type, missing } of items) {
          const parts = ref.split(".");
          let target = parent;
          if (!missing && parts[2] === "TabularSection") {
            const tables = branch(parent, key + ".tables", tr("Табличные части"), "TabularSection");
            target = branch(tables, key + ".tables." + parts[3], parts[3], "TabularSection");
          } else if (!missing) target = branch(parent, key + ".fields", tr("Реквизиты"), "Attribute");
          const row = document.createElement("label");
          row.className = "subMember";
          row.title = ref + " · " + type;
          row.innerHTML = '<input type="checkbox">' + nodeIcon("Attribute") +
            "<span>" + esc(missing ? ref : parts.at(-1)) + "</span><small>" + esc(type) + "</small>";
          const input = row.firstChild;
          input.value = ref;
          input.checked = checked.has(ref);
          input.onchange = () => {
            if (input.checked) checked.add(ref);
            else checked.delete(ref);
            update();
          };
          target.append(row);
        }
      }
      if (parent.open) fill();
      else parent.ontoggle = fill;
    }
    tree.append(buffer);
    if (!rows.length) objectNote(tree, tr("Нет подходящих реквизитов"));
  }

  async function open(t) {
    if (t.saving || t.previewing || active !== t) return;
    const types = prop(t, "Type").types;
    if (!types?.length) {
      if (types) metadataTools.changeType(t, t.doc.nodes[0]);
      else status(tr("Тип критерия недоступен для редактирования"), true);
      return;
    }
    const dialog = $("criterionDialog"), search = $("criterionSearch"), tree = $("criterionTree");
    const done = $("criterionDone"), cancel = $("criterionCancel"), clear = $("criterionClear");
    const count = $("criterionCount"), error = $("criterionError");
    const doc = t.doc;
    const initial = prop(t, "Content").criterionRefs;
    const checked = new Set(initial);
    const close = () => dialog.close();
    let busy = false;
    done.disabled = clear.disabled = true;
    cancel.disabled = false;
    search.value = error.textContent = count.textContent = "";
    search.oninput = done.onclick = clear.onclick = null;
    cancel.onclick = $("criterionClose").onclick = () => { if (!busy) close(); };
    dialog.oncancel = event => { if (busy) event.preventDefault(); };
    dialog.onclose = () => {
      if (dialog.open) return;
      tree.replaceChildren();
      search.oninput = done.onclick = clear.onclick = cancel.onclick = $("criterionClose").onclick = null;
      dialog.onkeydown = dialog.oncancel = dialog.onclose = null;
    };
    dialog.onkeydown = event => {
      if (event.ctrlKey && (event.code === "KeyF" || (event.altKey && event.code === "KeyM"))) {
        event.preventDefault();
        search.focus();
        search.select();
      }
    };
    tree.replaceChildren();
    const loading = objectNote(tree, tr("Поиск подходящих реквизитов…"));
    dialog.showModal();
    search.focus();
    try {
      const rows = await candidates(t, types);
      if (!dialog.open || !tree.contains(loading)) return;
      const existing = new Set(rows.map(row => row.ref));
      for (const ref of initial) {
        if (!existing.has(ref)) rows.push({ ref, type: tr("Снимите отметку для исключения"), missing: true });
      }
      for (const row of rows) row.query = normalized([row.group, row.ref, row.type].join(" "));
      const update = () => {
        count.textContent = tr("Выбрано {size} из {length}", { size: (checked.size) + "", length: (rows.length) + "" });
        clear.disabled = !checked.size;
      };
      search.oninput = () => {
        const query = normalized(search.value);
        draw(tree, query ? rows.filter(row => row.query.includes(query)) : rows, checked, update);
        tree.scrollTop = 0;
      };
      clear.onclick = () => {
        checked.clear();
        search.oninput();
        update();
      };
      search.oninput();
      update();
      done.disabled = false;
      done.onclick = async () => {
        if (initial.length === checked.size && initial.every(ref => checked.has(ref))) return close();
        if (t.doc !== doc || t.saving || active !== t) {
          error.textContent = tr("Вкладка изменилась. Откройте состав заново.");
          return;
        }
        busy = done.disabled = cancel.disabled = true;
        tree.inert = clear.disabled = true;
        try {
          t.previewing = metadataTools.editCriterion(t, [...checked]);
          await t.previewing;
          close();
        } catch (err) {
          error.textContent = err.message;
        } finally {
          busy = done.disabled = cancel.disabled = tree.inert = false;
          t.previewing = null;
          update();
        }
      };
    } catch (err) {
      if (tree.contains(loading)) loading.textContent = err.message;
    }
  }
  return { field, selected, reconcile };
})();
