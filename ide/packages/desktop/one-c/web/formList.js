// List settings belong to one form step. The constructor edits only the text in this dialog.
window.formList = (() => {
  const settings = (t, n) => n?.kind === "Attribute" && n.parent === "0" && !n.field &&
    t.doc.layout?.listSources?.[n.name]?.settings;
  const tableName = value => {
    const [kind, ...path] = value.split(".");
    return [queryModel.types[kind] || kind, ...path].join(".");
  };
  const pending = new WeakMap();
  function expand(t, path) {
    const doc = t.doc, paths = doc.formPaths, field = paths[path];
    if (pending.has(field)) return pending.get(field);
    const ownerDraft = formElementsDraft.ownerDraft(t);
    const request = metadataTools.post("preview", {
      path: t.path, revision: t.revision, structure: t.structure, ownerDraft, listReference: path,
    }).then(({ fields }) => {
      if (active !== t || t.doc !== doc || doc.formPaths !== paths || ownerDraft !== formElementsDraft.ownerDraft(t)) return;
      Object.assign(paths, fields);
      field.loaded = true;
      return fields;
    }).finally(() => pending.delete(field));
    pending.set(field, request);
    return request;
  }

  function fields(t, node) {
    const rows = [], byPath = new Map();
    for (const [path, f] of Object.entries(t.doc.formPaths || {})) {
      if (f.listPart && path.startsWith(node.name + ".")) {
        rows.push({ kind: "Column", label: f.listPart === "ConditionalAppearance" ?
          tr("Условное оформление") : tr(f.alias.split(".").at(-1)), dataName: f.listPart, owner: t.path,
          dataType: f.dataType, standard: true });
        continue;
      }
      if (!f.listField || f.table !== node.name) continue;
      if (f.listParameter && !byPath.has(node.name + ".DataParameters")) {
        const folder = { kind: "Column", label: tr("Параметры данных"), dataName: "DataParameters",
          owner: t.path, dataType: tr("Папка полей"), listFolder: true, standard: true };
        rows.push(folder);
        byPath.set(node.name + ".DataParameters", folder);
      }
      const row = { kind: "Column", label: f.listField, dataName: path.split(".").at(-1),
        owner: t.path, listField: !f.listParameter, lazy: f.reference && !f.loaded, standard: f.standard, synonym: f.title, dataType: f.dataType || "Произвольный" };
      byPath.set(path, row);
      const parent = f.nested && byPath.get(path.slice(0, path.lastIndexOf(".")));
      if (parent) {
        parent.children ??= [{ type: "Attribute", children: [] }];
        parent.children[0].children.push(row);
      } else rows.push(row);
    }
    return rows;
  }
  function columnPicker(t, name, host) {
    if (host.dataset.list === name) return;
    host.dataset.list = name;
    host.replaceChildren();
    host.hidden = !t.doc.formPaths?.[name]?.dynamicList;
    if (host.hidden) return;
    const drop = t.doc.formPaths[name].dropList;
    const first = drop && !t.doc.nodes.some(n => n.kind === "Table" && !t.removed.includes(n.id) &&
      formProp(t, n, "DataPath") === name);
    const options = new Map(first ? drop.columns.map(path => [path, t.doc.formPaths[path]]) : []);
    const defaults = first ? new Set(options.keys()) : null;
    for (const [path, field] of Object.entries(t.doc.formPaths))
      if (field.table === name && field.listField) options.set(path, field);
    const summary = document.createElement("summary");
    host.append(summary);
    const boxes = [];
    function count() {
      summary.textContent = tr("Колонки") + " · " + boxes.filter(input => input.checked).length + " / " + boxes.length;
    }
    for (const [caption, checked] of [[tr("Выбрать все"), true], [tr("Снять все отметки"), false]]) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = caption;
      button.onclick = () => {
        for (const input of boxes) input.checked = checked;
        count();
      };
      host.append(button);
    }
    function add(parent, path, info) {
      const input = document.createElement("input");
      input.type = "checkbox";
      input.checked = defaults ? defaults.has(path) : !info.nested && !info.standard;
      input.value = path;
      input.onchange = count;
      const label = document.createElement("label");
      label.className = "wsCheck";
      label.append(input, (info.alias || path).slice(name.length + 1));
      label.title = path;
      parent.append(label);
      boxes.push(input);
    }
    for (const [path, info] of options) {
      if (info.nested && !info.listParameter) continue;
      add(host, path, info);
      if (!info.reference) continue;
      const group = document.createElement("details");
      group.dataset.listReference = path;
      const header = document.createElement("summary");
      header.textContent = (info.alias || path).slice(name.length + 1) + "…";
      group.append(header);
      host.append(group);
      group.ontoggle = async () => {
        if (!group.open || group.childElementCount > 1) return;
        try {
          const children = info.loaded ? Object.fromEntries(Object.entries(t.doc.formPaths).filter(([key]) => key.startsWith(path + ".")))
            : await expand(t, path);
          if (!children || !group.isConnected || group.childElementCount > 1) return;
          for (const [child, entry] of Object.entries(children)) add(group, child, entry);
          count();
        } catch (error) {
          group.open = false;
          $("wsError").textContent = error.message;
        }
      };
    }
    count();
  }
  function chosenColumns(host) {
    return [...host.querySelectorAll("input:checked")].map(input => input.value);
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
  function sectionsEditor(t, node, locked, creating) {
    const source = creating ? null : t.doc.layout.listSources[node.name];
    const userSettings = source?.userSettings ?? { filter: true, order: true, appearance: true, groups: true };
    const flags = { ...userSettings };
    const include = $("listInclude");
    include.disabled = locked;
    include.onchange = () => { flags[tab] = include.checked; };
    const names = { source: tr("Запрос"), fields: tr("Поля"), calculated: tr("Вычисляемые поля"),
      parameters: tr("Параметры"), dataParameters: tr("Значения параметров"), filter: tr("Отбор"), order: tr("Порядок"),
      functionalOptions: tr("Функциональные опции"), groups: tr("Группировка"), appearance: tr("Условное оформление") };
    const types = { "xs:string": tr("Строка"), "xs:decimal": tr("Число"),
      "xs:boolean": tr("Булево"), "xs:dateTime": tr("Дата") };
    const comparisons = { Equal: tr("Равно"), NotEqual: tr("Не равно"), Less: tr("Меньше"),
      LessOrEqual: tr("Меньше или равно"), Greater: tr("Больше"), GreaterOrEqual: tr("Больше или равно"),
      Contains: tr("Содержит"), NotContains: tr("Не содержит"), BeginsWith: tr("Начинается с"),
      NotBeginsWith: tr("Не начинается с"), Like: tr("Подобно"), NotLike: tr("Не подобно"),
      InHierarchy: tr("В иерархии"), NotInHierarchy: tr("Не в иерархии"),
      Filled: tr("Заполнено"), NotFilled: tr("Не заполнено") };
    const empty = () => ({ field: "", comparison: "Equal", type: "xs:string", value: "" });
    const templates = {
      functionalOptions: { name: "" }, fields: { path: "", field: "" }, calculated: { name: "", expression: "" },
      parameters: { name: "", type: "xs:string", value: "" },
      dataParameters: { name: "", type: "xs:string", value: "" }, filter: empty(),
      order: { field: "", direction: "Asc" }, groups: { field: "" },
      appearance: { field: "", parameter: "ЦветФона", value: "#FFFFCC", filter: [] },
    };
    const initial = source?.sections ?? Object.fromEntries(Object.keys(templates).map(key => [key, []]));
    const draft = structuredClone(initial);
    const labels = { field: tr("Поле"), path: tr("Путь к данным"), name: tr("Имя"), type: tr("Тип"),
      value: tr("Значение"), expression: tr("Выражение"), comparison: tr("Вид сравнения"),
      direction: tr("Направление"), group: tr("Группа условий"), parameter: tr("Оформление"), filter: tr("Условие") };
    const pick = { comparison: comparisons, group: { AndGroup: tr("И"), OrGroup: tr("ИЛИ"), NotGroup: tr("НЕ") },
      direction: { Asc: tr("По возрастанию"), Desc: tr("По убыванию") },
      parameter: { ЦветФона: tr("Цвет фона"), ЦветТекста: tr("Цвет текста") } };
    const paths = Object.entries(t.doc.formPaths || {}).filter(([, info]) => info.listField && !info.listParameter && info.table === node.name);
    const choices = $("listFieldNames");
    const options = $("listOptionNames");
    for (const option of projects.group("FunctionalOption", t.n)) options.append(new Option(option.label, option.label));
    for (const [path, info] of paths) {
      const option = document.createElement("option");
      option.value = path.slice(node.name.length + 1);
      option.label = (info.alias || path).slice(node.name.length + 1);
      choices.append(option);
    }
    let tab = "source";
    const rows = $("listRows");
    function button(parent, label, action, disabled = false) {
      const el = document.createElement("button");
      el.type = "button";
      el.textContent = label;
      el.disabled = disabled;
      el.onclick = action;
      parent.append(el);
      return el;
    }
    function cell(parent, row, key) {
      const label = document.createElement("label");
      label.textContent = labels[key];
      const condition = Object.hasOwn(row, "comparison");
      const unary = condition && ["Filled", "NotFilled"].includes(row.comparison);
      const typeOptions = condition ? { ...types, "dcscor:Field": tr("Поле") } : types;
      let options = key === "type" ? typeOptions : pick[key];
      if (key === "value" && row.type === "xs:boolean") options = { true: tr("Да"), false: tr("Нет") };
      const input = document.createElement(options ? "select" : "input");
      if (options) for (const [value, text] of Object.entries(options)) input.add(new Option(text, value));
      input.value = row[key];
      input.disabled = locked || unary && ["type", "value"].includes(key);
      if (key === "field" || key === "value" && row.type === "dcscor:Field") input.setAttribute("list", choices.id);
      if (tab === "functionalOptions" && key === "name") input.setAttribute("list", "listOptionNames");
      if (key === "field" && row.parameter) input.placeholder = tr("Вся строка");
      if (key === "value" && row.type === "xs:dateTime") input.placeholder = "2026-12-31T00:00:00";
      const color = row.parameter && key === "value";
      const box = document.createElement("span");
      box.append(input);
      if (color) oneCColors.swatch(box, input.value);
      input.oninput = () => {
        row[key] = input.value;
        if (color) {
          box.querySelector(".colorSwatch")?.remove();
          oneCColors.swatch(box, input.value);
        }
      };
      input.onchange = () => {
        if (key === "comparison") {
          if (["Filled", "NotFilled"].includes(input.value)) Object.assign(row, { type: "", value: "" });
          else if (!row.type) row.type = "xs:string";
          paint();
        }
        if (key === "type") {
          if (row.type === "xs:boolean" && !["true", "false"].includes(row.value)) row.value = "false";
          paint();
        }
      };
      label.append(box);
      parent.append(label);
    }
    function draw(list, nested = false) {
      list.forEach((row, index) => {
        const line = document.createElement("div");
        line.className = nested ? "listEditRow nested" : "listEditRow";
        if (["filter", "order", "appearance"].includes(tab)) {
          const toggle = document.createElement("input");
          toggle.type = "checkbox";
          toggle.className = "listUse";
          toggle.checked = row.use !== false;
          toggle.disabled = locked;
          toggle.title = tr("Использовать");
          toggle.setAttribute("aria-label", toggle.title);
          toggle.onchange = () => {
            if (toggle.checked) delete row.use;
            else row.use = false;
          };
          line.append(toggle);
        }
        for (const key of Object.keys(row)) if (!["filter", "items", "use"].includes(key)) cell(line, row, key);
        const actions = document.createElement("div");
        actions.className = "listRowActions";
        if (!locked) {
          function move(delta) {
            list.splice(index + delta, 0, ...list.splice(index, 1));
            paint();
          }
          const children = row.filter || row.items;
          if (children) button(actions, tr("Добавить условие"), () => { children.push(empty()); paint(); });
          if (row.filter) button(actions, tr("Добавить группу условий"), () => addGroup(row.filter));
          button(actions, "↑", () => move(-1), !index).title = tr("Вверх");
          button(actions, "↓", () => move(1), index === list.length - 1).title = tr("Вниз");
          button(actions, "×", () => { list.splice(index, 1); paint(); }).title = tr("Удалить");
        }
        line.append(actions);
        rows.append(line);
        if (row.filter || row.items) draw(row.filter || row.items, true);
      });
    }
    function addGroup(list) {
      list.push({ group: "AndGroup", items: [empty()] });
      paint();
    }
    const addFilterGroup = button($("listSection"), tr("Добавить группу условий"), () => addGroup(draft.filter));
    const copy = button($("listSection"), tr("Добавить текущие поля"), () => {
      const calculated = t.doc.formPaths[node.name].calculated || [];
      const used = new Set(draft.fields.map(row => row.path));
      for (const [, info] of paths) {
        if (info.standard || info.nested || calculated.includes(info.listField) || used.has(info.listField)) continue;
        draft.fields.push({ path: info.listField, field: info.listField });
      }
      paint();
    });
    rows.before(addFilterGroup, copy);
    function paint() {
      const source = tab === "source";
      $("listSource").hidden = !source;
      $("listSection").hidden = source;
      for (const button of $("listTabs").children) button.setAttribute("aria-pressed", String(tab === button.dataset.listTab));
      if (source) return;
      rows.replaceChildren();
      include.parentElement.hidden = !Object.hasOwn(flags, tab);
      include.disabled = locked || flags[tab] == null;
      include.checked = flags[tab] === true;
      const list = draft[tab];
      $("listAddRow").hidden = locked || !list;
      copy.hidden = creating || locked || tab !== "fields" || !list;
      addFilterGroup.hidden = locked || tab !== "filter" || !list;
      if (!list) rows.textContent = tr("Раздел содержит сложные настройки. Остальные разделы можно изменить отдельно.");
      else if (!list.length) rows.textContent = tr("Нет записей");
      else draw(list);
    }
    for (const [key, title] of Object.entries(names))
      button($("listTabs"), title, () => { tab = key; paint(); }).dataset.listTab = key;
    $("listAddRow").onclick = () => {
      draft[tab].push(structuredClone(templates[tab]));
      paint();
      rows.lastElementChild.querySelector("input")?.focus();
    };
    paint();
    return patch => {
      const sections = Object.fromEntries(Object.entries(draft).filter(([key, list]) =>
        JSON.stringify(initial[key]) !== JSON.stringify(list)));
      const changed = Object.entries(flags).filter(([key, enabled]) => userSettings[key] !== enabled);
      if (Object.keys(sections).length) patch.sections = sections;
      if (changed.length) patch.userSettings = Object.fromEntries(changed);
    };
  }

  function create(t) {
    if (!t.support || !t.doc.formPaths) return;
    const used = new Set([...t.doc.nodes, ...(t.doc.baseFormAttributes || [])].map(n => n.name.toLowerCase()));
    let name = "Список";
    for (let i = 1; used.has(name.toLowerCase()); i++) name = "Список" + i;
    open(t, { name, support: true }, null, true);
  }

  function open(t, node, focus, creating = false) {
    const doc = t.doc;
    const s = creating ? { table: "", manual: false, read: true, query: "", keyType: "", keys: [],
      autoFill: true, autoSave: true, getInvisible: true } : settings(t, node);
    if (!s || t.saving || t.previewing || active !== t || $("wsDialog").open) return;
    const locked = !t.support || !node.support || node.extensionOrigin === "source";
    projects.modal(creating ? tr("Добавить динамический список") : tr("Динамический список · {name}", { name: (node.name) + "" }),
      '<div id="listSettings">' +
      (creating ? `<label class="wsField">${esc(tr("Имя"))}<input id="listName" required maxlength="80" spellcheck="false"></label>` : "") +
      '<div id="listTabs"></div><div id="listSource">' +
      `<label class="wsField">${esc(tr("Основная таблица"))}<select id="listTable"></select></label>` +
      `<label class="wsCheck"><input type="checkbox" id="listRead">${esc(tr("Динамическое считывание данных"))}</label>` +
      `<label class="wsCheck"><input type="checkbox" id="listManual">${esc(tr("Произвольный запрос"))}</label>` +
      `<label class="wsCheck"><input type="checkbox" id="listAutoSave">${esc(tr("Автоматически сохранять пользовательские настройки"))}</label>` +
      `<label class="wsCheck"><input type="checkbox" id="listGetInvisible">${esc(tr("Получать представления невидимых полей"))}</label>` +
      '<div id="listManualOptions">' +
      `<label class="wsCheck"><input type="checkbox" id="listAutoFill">${esc(tr("Автозаполнение доступных полей"))}</label>` +
      '<div id="listKeyOptions">' +
      `<label class="wsField">${esc(tr("Тип ключа"))}<select id="listKeyType"><option value="">${esc(tr("По умолчанию"))}</option>` +
      `<option value="RowNumber">${esc(tr("Номер строки"))}</option><option value="FieldValue">${esc(tr("Значение поля"))}</option>` +
      `<option value="RowKey">${esc(tr("Ключ строки"))}</option></select></label>` +
      `<label class="wsField">${esc(tr("Поля ключа"))}<input id="listKeys" placeholder="${esc(tr("Имена через запятую"))}"></label></div>` +
      `<div class="wsInput"><button type="button" id="listBuilder">${esc(tr("Конструктор запроса…"))}</button>` +
      `<button type="button" id="listText">${esc(tr("Текст запроса…"))}</button></div>` +
      `<textarea id="listQuery" spellcheck="false" aria-label="${esc(tr("Запрос списка"))}"></textarea></div>` +
      `<p class="warning" id="listNotice" hidden>${esc(tr("После применения список вернётся к основной таблице. Текст запроса будет удалён."))}</p></div>` +
      '<div id="listSection" hidden><datalist id="listFieldNames"></datalist><datalist id="listOptionNames"></datalist>' +
      `<label class="wsCheck"><input type="checkbox" id="listInclude">${esc(tr("Включать в пользовательские настройки"))}</label>` +
      `<button type="button" id="listAddRow">${esc(tr("Добавить"))}</button><div id="listRows"></div></div></div>`,
      locked ? "" : tr("Применить"), async () => {
        if (locked) return;
        if (t.doc !== doc) throw Error(tr("Форма изменилась. Откройте настройки заново."));
        const next = { manual: manual.checked, table: table.value,
          autoSave: $("listAutoSave").checked, getInvisible: $("listGetInvisible").checked };
        if (table.value) next.read = $("listRead").checked;
        else if (creating) next.read = false;
        if (manual.checked) {
          if (query.value !== initialQuery) next.query = query.value;
          next.autoFill = $("listAutoFill").checked;
          if (!table.value) {
            if (key.value !== initialKey) next.keyType = key.value;
            if (!keys.disabled && keys.value !== initialKeys) next.keys = keys.value.split(/[,\s]+/).filter(Boolean);
          }
        }
        const patch = { name: creating ? $("listName").value.trim() : node.name };
        const changed = Object.entries(next).filter(([k, value]) => JSON.stringify(value) !== JSON.stringify(s[k]));
        if (changed.length) patch.settings = Object.fromEntries(changed);
        changes(patch);
        if (patch.settings || patch.sections || patch.userSettings) await formElementsDraft.changeList(t, patch, creating);
      });
    const changes = sectionsEditor(t, node, locked, creating);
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
    $("listAutoFill").checked = s.autoFill;
    $("listAutoSave").checked = s.autoSave;
    $("listGetInvisible").checked = s.getInvisible;
    query.value = s.query;
    key.value = s.keyType;
    keys.value = s.keys.join(", ");
    const initialQuery = query.value, initialKey = key.value, initialKeys = keys.value;
    function refresh() {
      $("listManualOptions").hidden = !manual.checked;
      $("listNotice").hidden = manual.checked || !s.manual;
      $("listKeyOptions").hidden = !!table.value;
      keys.disabled = locked || !["FieldValue", "RowKey"].includes(key.value);
      $("listRead").disabled = locked || !table.value;
      table.required = !manual.checked;
      query.required = creating && manual.checked;
    }
    table.oninvalid = query.oninvalid = () => $("listTabs").firstElementChild.click();
    manual.onchange = () => {
      if (manual.checked && !query.value && table.value) {
        const initial = table.value === s.table && !s.manual ? fields(t, node) : [];
        const calculated = doc.formPaths?.[node.name]?.calculated || [];
        const select = initial.filter(f => !f.standard && !calculated.includes(f.dataName)).map(f => "Т." + f.label).join(",\n    ");
        query.value = "ВЫБРАТЬ\n    " + (select || "*") + "\nИЗ\n    " + tableName(table.value) + " КАК Т";
      }
      refresh();
    };
    table.onchange = refresh;
    key.onchange = () => {
      refresh();
      if (keys.disabled) keys.value = "";
    };
    refresh();
    if (locked) {
      for (const el of $("listSource").querySelectorAll("select, input, button")) el.disabled = true;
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
    if (creating) {
      $("listName").value = node.name;
      $("listName").focus();
      $("listName").select();
    } else (control[focus] || table).focus();
  }
  return { settings, fields, expand, properties, create, open, warning, columnPicker, chosenColumns };
})();
