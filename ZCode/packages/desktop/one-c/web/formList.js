// List settings belong to one form step. The constructor edits only the text in this dialog.
window.formList = (() => {
  const settings = (t, n) => n?.kind === "Attribute" && n.parent === "0" && !n.field &&
    t.doc.layout?.listSources?.[n.name]?.settings;
  const tableName = value => {
    const [kind, ...path] = value.split(".");
    return [queryModel.types[kind] || kind, ...path].join(".");
  };
  function fields(t, node) {
    const rows = [], byPath = new Map();
    for (const [path, f] of Object.entries(t.doc.formPaths || {})) {
      if (!f.listField || f.table !== node.name) continue;
      const row = { kind: "Column", label: f.listField, dataName: path.split(".").at(-1),
        owner: t.path, listField: true, synonym: f.title, dataType: f.dataType || "Произвольный" };
      byPath.set(path, row);
      const parent = f.nested && byPath.get(path.slice(0, path.lastIndexOf(".")));
      if (parent) {
        parent.children ??= [{ type: "Attribute", children: [] }];
        parent.children[0].children.push(row);
      } else rows.push(row);
    }
    return rows;
  }
  function warning(t, name) {
    const info = t.doc.formPaths?.[name];
    if (!info || info.unchecked) return { text: tr("Поля списка не удалось проверить. Проверьте запрос и пути к данным.") };
    const prefix = name.toLowerCase() + ".";
    const known = new Set((info.implicitFields || []).map(f => prefix + f));
    for (const [path, f] of Object.entries(t.doc.formPaths || {}))
      if (f.table === name) for (const p of [path, f.alias || path]) known.add(p.toLowerCase());
    const tables = new Set(t.doc.nodes.filter(n => n.kind === "Table" && formProp(t, n, "DataPath") === name)
      .map(n => n.name.toLowerCase()));
    const missing = new Set();
    function check(path, label) {
      const key = path.trim().toLowerCase(), parts = key.split(".");
      const current = ["items", "элементы"].includes(parts[0]) && tables.has(parts[1]) &&
        ["currentdata", "текущиеданные"].includes(parts[2]);
      const field = current ? parts[3] : key.startsWith(prefix) && parts[1];
      if (field && !known.has(prefix + field)) missing.add(label + path);
    }
    for (const n of t.doc.nodes) {
      if (t.removed.includes(n.id)) continue;
      check(formProp(t, n, "DataPath"), tr("Путь к данным — "));
      if (n.kind === "Table") check(formProp(t, n, "RowPictureDataPath"), tr("Данные картинки строки — "));
    }
    for (const path of info.lostAlways || []) missing.add(tr("\"Использовать всегда\" — {path}", { path: (path) + "" }));
    if (!missing.size) return { text: "" };
    return { error: true, text: tr("1С не загрузит форму, пока путь не исправлен. {value}. Проверьте отбор, порядок и условное оформление.",
      { value: ([...missing].join(". ")) + "" }), lostAlways: info.lostAlways };
  }
  function properties(t, node) {
    const s = settings(t, node);
    if (!s) return [];
    const rows = [
      ["Settings", tr("Настройки списка"), tr("Открыть…")],
      ["ManualQuery", tr("Произвольный запрос"), s.manual ? tr("Да") : tr("Нет")],
      ["MainTable", tr("Основная таблица"), tableName(s.table) || tr("Не выбрана")],
      ["DynamicDataRead", tr("Динамическое считывание данных"), s.read ? tr("Да") : tr("Нет")],
    ];
    const lost = node.extensionOrigin !== "source" && warning(t, node.name);
    if (lost?.text) rows.push([lost.error ? "MissingPaths" : "ListNotice", tr("Пути к данным"), lost.text]);
    if (lost?.lostAlways?.length && t.support && node.support)
      rows.push(["RemoveAlways", tr("Использовать всегда"), tr("Убрать из списка"), lost.lostAlways]);
    if (s.manual) {
      rows.push(["QueryText", tr("Текст запроса"), s.query.length > 80 ? s.query.slice(0, 80) + "…" : s.query || tr("Открыть…")]);
      if (!s.table) rows.push(["KeyField", tr("Поля ключа"), s.keys.join(", ") || tr("Не выбраны")]);
    }
    return rows.map(([key, label, value, removeAlways]) =>
      ({ key, label, value, removeAlways, group: tr.mark("Динамический список"), kind: "formDetail", list: true }));
  }
  function open(t, node, focus) {
    const doc = t.doc, s = settings(t, node);
    if (!s || t.saving || t.previewing || active !== t || $("wsDialog").open) return;
    const locked = !t.support || !node.support || node.extensionOrigin === "source";
    projects.modal(tr("Динамический список · {name}", { name: (node.name) + "" }),
      '<div id="listSettings">' +
      `<label class="wsField">${esc(tr("Основная таблица"))}<select id="listTable"></select></label>` +
      `<label class="wsCheck"><input type="checkbox" id="listRead">${esc(tr("Динамическое считывание данных"))}</label>` +
      `<label class="wsCheck"><input type="checkbox" id="listManual">${esc(tr("Произвольный запрос"))}</label>` +
      '<div id="listManualOptions"><div id="listKeyOptions">' +
      `<label class="wsField">${esc(tr("Тип ключа"))}<select id="listKeyType"><option value="">${esc(tr("По умолчанию"))}</option>` +
      `<option value="RowNumber">${esc(tr("Номер строки"))}</option><option value="FieldValue">${esc(tr("Значение поля"))}</option>` +
      `<option value="RowKey">${esc(tr("Ключ строки"))}</option></select></label>` +
      `<label class="wsField">${esc(tr("Поля ключа"))}<input id="listKeys" placeholder="${esc(tr("Имена через запятую"))}"></label></div>` +
      `<div class="wsInput"><button type="button" id="listBuilder">${esc(tr("Конструктор запроса…"))}</button>` +
      `<button type="button" id="listText">${esc(tr("Текст запроса…"))}</button></div>` +
      `<textarea id="listQuery" spellcheck="false" aria-label="${esc(tr("Запрос списка"))}"></textarea></div>` +
      `<p class="warning" id="listNotice" hidden>${esc(tr("После применения список вернётся к основной таблице. Текст запроса будет удалён."))}</p></div>`,
      locked ? "" : tr("Применить"), async () => {
        if (locked) return;
        if (t.doc !== doc) throw Error(tr("Форма изменилась. Откройте настройки заново."));
        const customKey = manual.checked && !table.value;
        const next = {
          manual: manual.checked, read: $("listRead").checked,
          query: manual.checked ? query.value : s.manual ? "" : s.query, table: table.value,
          keyType: customKey ? key.value : "",
          keys: customKey && key.value !== "RowNumber" ? keys.value.split(/[,\s]+/).filter(Boolean) : [],
        };
        if (JSON.stringify(next) !== JSON.stringify(s))
          await formElementsDraft.changeList(t, { name: node.name, settings: next });
      });
    const table = $("listTable"), query = $("listQuery"), manual = $("listManual");
    const key = $("listKeyType"), keys = $("listKeys");
    const choices = new Set();
    for (const kind of Object.keys(queryModel.types)) {
      if (kind !== "Constant")
        for (const item of projects.group(kind, t.n)) choices.add(kind + "." + item.label);
    }
    if (s.table) choices.add(s.table);
    table.add(new Option(tr("Без основной таблицы"), ""));
    for (const value of choices) table.add(new Option(tableName(value), value));
    table.value = s.table;
    manual.checked = s.manual;
    $("listRead").checked = s.read;
    query.value = s.query;
    key.value = s.keyType;
    keys.value = s.keys.join(", ");
    function refresh() {
      $("listManualOptions").hidden = !manual.checked;
      $("listNotice").hidden = manual.checked || !s.manual;
      $("listKeyOptions").hidden = !!table.value;
      keys.disabled = locked || key.value === "RowNumber";
      table.required = !manual.checked;
    }
    manual.onchange = () => {
      if (manual.checked && !query.value && table.value) {
        const initial = table.value === s.table && !s.manual ? fields(t, node) : [];
        const calculated = doc.formPaths?.[node.name]?.calculated || [];
        const select = initial.filter(f => !calculated.includes(f.dataName)).map(f => "Т." + f.label).join(",\n    ");
        query.value = "ВЫБРАТЬ\n    " + (select || "*") + "\nИЗ\n    " + tableName(table.value) + " КАК Т";
      }
      refresh();
    };
    table.onchange = key.onchange = refresh;
    refresh();
    if (locked) {
      for (const el of $("listSettings").querySelectorAll("select, input, button")) el.disabled = true;
      query.readOnly = true;
      $("wsCancel").textContent = tr("Закрыть");
      return;
    }
    const edit = textOnly => queryEditor.openList(query.value, text => {
      if (t.doc !== doc || !query.isConnected || !$("wsDialog").open) return false;
      query.value = text;
      return true;
    }, textOnly).catch(err => $("wsError").textContent = err.message);
    $("listBuilder").onclick = () => edit(false);
    $("listText").onclick = () => edit(true);
    const control = { ManualQuery: manual, DynamicDataRead: $("listRead"), KeyField: keys, QueryText: query };
    (control[focus] || table).focus();
  }
  return { settings, fields, properties, open, warning };
})();
