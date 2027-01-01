window.openRoleMatrix = async function (t, roles, items, {label, dependentChanges, prepare}) {
  const dialog = document.createElement("dialog");
  dialog.id = "roleMatrix";
  dialog.innerHTML = '<header><b></b><select></select><button data-more></button></header>' +
    '<p></p><div><table></table></div><pre></pre><footer><span role="alert"></span>' +
    '<button data-close></button><button data-save disabled></button></footer>';
  const find = s => dialog.querySelector(s);
  const more = find("[data-more]"), close = find("[data-close]"), save = find("[data-save]");
  const picker = find("select"), table = find("table"), error = find("[role=alert]");
  const visible = new Set(items.map(item => item.target));
  const pending = roles.filter(role => visible.has(role.path));
  const rows = new Map(), revision = t.revision;
  let rights, deps, busy = false;
  const body = roleMatrix => ({path: t.path, revision, roleMatrix});
  const changed = () => [...rows.values()].filter(row => Object.keys(row.changes).length);
  const current = (row, r) => row.changes[r] ?? row.assigned[r];
  function editing(row) {
    return tabs.some(tab => (tab.dirty || tab.saving || tab.loading) &&
      (tab.path === row.path || tab.path === row.file));
  }
  function state(v) {
    return v == null ? tr("Не задано") : v ? tr("Разрешено") : tr("Запрещено");
  }
  function refresh() {
    const affected = changed();
    save.disabled = busy || !affected.length;
    picker.disabled = busy;
    more.disabled = busy;
    more.hidden = !pending.length;
    for (const option of picker.options) option.hidden = rows.has(option.value);
    picker.value = "";
    find("pre").textContent = affected.map(row => row.name + " · " +
      Object.entries(row.changes).map(([r, v]) => label(r) + " → " + state(v) +
        (row.automatic.has(r) ? tr(" (зависимое)") : "")).join(", ")).join("\n");
  }
  function paint(row, line) {
    const locked = !row.revision || editing(row);
    const first = line.insertCell();
    first.textContent = row.name + (locked ? " · " + tr("Только чтение") : "");
    const reset = document.createElement("button");
    reset.textContent = tr("Сбросить");
    reset.onclick = () => {
      row.changes = {};
      row.automatic.clear();
      sync();
    };
    first.append(reset);
    line.insertCell().textContent = row.unavailable ? "?" : row.restricted.map(label).join(", ") || "—";
    const inputs = new Map();
    function sync() {
      for (const [r, box] of inputs) {
        const v = current(row, r);
        box.checked = v === true;
        box.indeterminate = v == null;
        box.title = label(r) + " · " + state(v) + (row.automatic.has(r) ? tr(" (зависимое)") : "");
        box.parentElement.className = row.automatic.has(r) ? "dependent" :
          Object.hasOwn(row.changes, r) ? "explicit" : "";
      }
      reset.disabled = !Object.keys(row.changes).length;
      refresh();
    }
    for (const r of rights) {
      const box = document.createElement("input");
      box.type = "checkbox";
      box.disabled = locked;
      box.setAttribute("aria-label", row.name + " · " + label(r));
      box.onchange = () => {
        const delta = dependentChanges(deps, other => current(row, other), r, box.checked);
        for (const [right, v] of Object.entries(delta)) {
          if (right !== r && v === current(row, right)) continue;
          row.automatic.delete(right);
          if (v === row.assigned[right]) delete row.changes[right];
          else {
            row.changes[right] = v;
            if (right !== r) row.automatic.add(right);
          }
        }
        sync();
      };
      line.insertCell().append(box);
      inputs.set(r, box);
    }
    sync();
  }
  async function load(batch) {
    if (!batch.length || busy) return;
    busy = true;
    refresh();
    error.textContent = tr("Загрузка…");
    try {
      const data = await metadataTools.post("preview", body(batch.map(n => ({name:n.label}))));
      if (!dialog.open) return;
      if (!rights) {
        ({rights, deps} = data);
        const header = table.createTHead().insertRow();
        for (const title of [tr("Роль"), "RLS", ...rights.map(label)]) {
          const th = document.createElement("th");
          th.textContent = title;
          header.append(th);
        }
        table.createTBody();
      }
      data.rows.forEach((row, i) => {
        const role = batch[i];
        const index = pending.indexOf(role);
        if (index >= 0) pending.splice(index, 1);
        row.path = role.path;
        row.file = role.path.slice(0, -4) + "/Ext/Rights.xml";
        row.changes = {};
        row.automatic = new Set();
        rows.set(row.path, row);
        paint(row, table.tBodies[0].insertRow());
      });
      error.textContent = "";
    } catch (e) {
      error.textContent = e.message;
    } finally {
      busy = false;
      refresh();
    }
  }
  find("b").textContent = tr("Права") + " · " + t.n.label;
  dialog.setAttribute("aria-label", find("b").textContent);
  find("p").textContent = tr("Прочерк означает, что право не задано. Внизу показаны все изменения, включая зависимые.");
  picker.add(new Option(tr("Добавить роль…"), ""));
  for (const role of roles) picker.add(new Option(role.label, role.path));
  picker.onchange = async () => {
    const role = roles.find(r => r.path === picker.value);
    if (role) await load([role]);
  };
  more.textContent = tr("Ещё роли");
  more.onclick = () => load(pending.slice(0, 20));
  close.textContent = tr("Отмена");
  close.onclick = () => dialog.close();
  save.textContent = tr("Сохранить");
  save.onclick = async () => {
    const batch = changed();
    if (!batch.length || busy) return;
    if (t.revision !== revision || active !== t || t.dirty || t.saving || batch.some(editing)) {
      error.textContent = tr("Сохраните изменения объекта и ролей и откройте таблицу заново.");
      return;
    }
    busy = close.disabled = table.inert = true;
    refresh();
    try {
      await metadataTools.post("save", body(batch.map(({name, revision, changes}) => ({name, revision, changes}))));
      dialog.close();
      if (active === t) window.renderObjectEditor(t);
      for (const row of batch) {
        const tab = tabs.find(o => o.path === row.file && o.mode === "rights");
        if (tab && !editing(row)) {
          const data = await api("document", row.file);
          if (tabs.includes(tab) && !editing(row)) prepare(tab, data);
        }
        await refreshSourceTabs(row.file);
      }
    } catch (e) {
      if (dialog.open) error.textContent = e.message;
      else status(e.message, true);
    } finally {
      busy = close.disabled = table.inert = false;
      refresh();
    }
  };
  dialog.oncancel = e => { if (close.disabled) e.preventDefault(); };
  dialog.onclose = () => dialog.remove();
  document.body.append(dialog);
  dialog.showModal();
  refresh();
  await load(pending.slice(0, 20));
};
