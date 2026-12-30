// The dialog owns the selection until OK. Filtering only changes visible rows.
window.dataTypeEditor = (schema, initial, {
  numeric, focusType, formAttribute, objectOnly, adopted, sourceGroups, extension, external, borrowType,
}) => {
  // 1C builds an external file only with the objects of the main configuration.
  const linked = external && projects.nodes.find(n => n.workspaceId === external.owner);
  const extensions = linked ? projects.nodes.filter(n => n.project.kind === "extension" && n.project.owner === external.owner) : [];
  const typeSource = external ? linked || null : extension || undefined;
  const field = key => $("metadata" + key);
  const tree = field("Types"), search = field("Search"), compound = field("Compound");
  const labels = sourceGroups ? Object.create(null) : { ...schema.typeLabels };
  const groups = sourceGroups ? Object.create(null) : { ...schema.typeGroups };
  const folders = new Set(sourceGroups ? [] : ["DefinedType", "Characteristic"]);
  const enums = formAttribute ? schema.systemEnums : {};
  if (sourceGroups) {
    for (const [key, group] of sourceGroups) {
      labels[key] = group.title;
      if (group.names.length) groups[key] = group.kind;
      if (!group.generic && !initial.some(item => item.type === key && !item.reference)) folders.add(key);
    }
    for (const item of initial) if (!item.reference) labels[item.type] = item.label;
  }
  if (formAttribute) {
    for (const [key, label] of Object.entries(schema.formTypeLabels)) {
      labels[key] = label;
      if (key === "StandardPeriod") labels.SystemEnums = tr("Системные перечисления");
    }
    Object.assign(groups, schema.formTypeGroups);
    for (const key of Object.keys(schema.formTypeGroups)) folders.add(key);
    folders.add("SystemEnums");
  }
  const keys = objectOnly ? Object.keys(schema.formTypeGroups).filter(k => /Object$|RecordManager$/.test(k))
    : numeric ? ["decimal", "DefinedType"] : Object.keys(labels);
  const keyOf = item => [item.type, item.reference].filter(Boolean).join(".");
  const selected = new Set(initial.map(keyOf));
  const modes = new Map(initial.map(item => [keyOf(item), item.mode]));
  const modeNames = { Extend:tr("＋ Расширяемое"), Check:tr("✓✓ Проверять, не подключать"), Notify:tr("✓ Проверять, подключать") };
  // undefined 会切换当前状态，所以每次打开都显式设置模式。
  field("Dialog").classList.toggle("adoptedType", !!adopted);
  field("TypeEditor").setAttribute("aria-label", sourceGroups ? tr("Источник") : tr("Тип данных"));
  tree.setAttribute("aria-label", sourceGroups ? tr("Источники") : tr("Типы данных"));
  search.setAttribute("aria-label", sourceGroups ? tr("Поиск источника") : tr("Поиск типа данных"));
  compound.parentElement.hidden = field("TypeEditor").querySelector(".typeOptions").hidden = !!sourceGroups;
  field("ModeHint").hidden = !adopted;
  const expanded = new Set(initial.filter(item => item.reference).map(item => item.type));
  if (initial.some(item => enums[item.type])) expanded.add("SystemEnums");
  const collapsedSearch = new Set();
  let current = focusType || [...selected][0] || "string";
  const options = { string: field("String"), decimal: field("Number"), dateTime: field("Date") };
  const string = initial.find(v => v.type === "string");
  const number = initial.find(v => v.type === "decimal");
  const unlimited = field("Unlimited"), length = field("Length"), allowed = field("AllowedLength");
  search.value = "";
  compound.checked = !!sourceGroups || selected.size > 1 || (adopted && !numeric);
  compound.disabled = !!sourceGroups || numeric || objectOnly || adopted;
  length.value = string?.length || 10;
  allowed.value = string?.allowedLength || "Variable";
  unlimited.checked = string?.length === 0;
  unlimited.onchange = () => {
    length.disabled = allowed.disabled = unlimited.checked;
  };
  unlimited.onchange();
  field("Digits").value = number?.digits ?? 15;
  field("Fraction").value = number?.fraction ?? 2;
  field("Nonnegative").checked = number?.sign === "Nonnegative";
  field("Fractions").value = initial.find(v => v.type === "dateTime")?.fractions || "DateTime";

  function read() {
    if (sourceGroups) return [...selected];
    if (!selected.size) throw Error(tr("Выберите хотя бы один тип данных"));
    const entries = Array.from(selected, key => {
      const [type, reference] = key.split(".");
      if (type === "string") {
        if (!unlimited.checked && !length.validity.valid) throw Error(tr("Укажите длину строки от 1 до 1024"));
        return { type, length: unlimited.checked ? 0 : length.valueAsNumber,
          allowedLength: unlimited.checked ? "Variable" : allowed.value };
      }
      if (type === "decimal") {
        const digits = field("Digits"), fraction = field("Fraction");
        if (!digits.validity.valid || !fraction.validity.valid || fraction.valueAsNumber > digits.valueAsNumber)
          throw Error(tr("Длина числа должна быть от 1 до 38, точность — от 0 до длины числа"));
        return { type, digits: digits.valueAsNumber, fraction: fraction.valueAsNumber,
          sign: field("Nonnegative").checked ? "Nonnegative" : "Any" };
      }
      if (type === "dateTime") return { type, fractions: field("Fractions").value };
      return reference ? { type, reference } : { type };
    });
    if (adopted) for (const entry of entries) entry.mode = modes.get(keyOf(entry)) || "Extend";
    return entries;
  }

  function refresh() {
    for (const [key, panel] of Object.entries(options)) {
      panel.hidden = panel.disabled = !!sourceGroups || key !== current || !selected.has(key);
    }
    for (const row of tree.querySelectorAll("[data-type]")) {
      const key = row.dataset.type;
      row.classList.toggle("current", key === current);
      const input = row.querySelector("input");
      if (input) input.checked = selected.has(key);
      if (adopted && input) {
        let mode = row.querySelector(".typeMode");
        if (!input.checked) mode?.remove();
        else if (!mode) {
          mode = document.createElement("select");
          mode.className = "typeMode";
          mode.setAttribute("aria-label", tr("Режим · {value}", { value: (input.getAttribute("aria-label")) + "" }));
          for (const [value, label] of Object.entries(modeNames)) mode.add(new Option(label, value));
          mode.value = modes.get(key) || "Extend";
          mode.title = modeNames[mode.value];
          row.append(mode);
        }
      }
    }
  }

  function row(type, title, name = "", open = false) {
    const key = esc(name ? type + "." + name : type);
    const folder = !name && folders.has(type);
    const branch = !name && (folder || groups[type]);
    const typeLabel = sourceGroups ? labels[type] : tr(name ? labels[type] : title);
    const label = esc(name ? title : typeLabel);
    const kind = sourceGroups ? sourceGroups.get(type)?.kind || "Type" : groups[type] || (enums[type] ? "Enum" : type);
    const glyph = nodeIcon(kind);
    const twist = branch ? '<button type="button" data-toggle="' + esc(type) + '" aria-expanded="' + open +
      '" aria-label="' + esc(open ? tr("Свернуть {name}", { name: typeLabel }) : tr("Развернуть {name}", { name: typeLabel })) + '">' +
      icon(open ? "circle-minus" : "circle-plus") + '</button>' : '<i></i>';
    const check = folder ? "" : '<input type="checkbox" value="' + key + '" aria-label="' +
      (name ? esc(typeLabel) + "." : "") + label + '">';
    return '<div class="typeRow' + (name || enums[type] ? " child" : "") + '" data-type="' + key + '">' +
      twist + check + glyph + '<span title="' + label + '">' + label + '</span></div>';
  }
  const unlinked = tr("Внешний объект не связан с конфигурацией. Выберите её в настройках проекта или папки, чтобы указать ссылочный тип.");
  const candidates = new Map();
  const hint = field("Hint"), defaultHint = hint.textContent, hideHint = hint.hidden;
  function render() {
    candidates.clear();
    const query = normalized(search.value);
    const rows = [];
    for (const type of keys) {
      const label = labels[type];
      const aliases = sourceGroups ? [type, sourceGroups.get(type)?.label].filter(Boolean) : [];
      const match = normalized(label).includes(query) || aliases.some(alias => normalized(alias).includes(query));
      const open = query ? !collapsedSearch.has(type) : expanded.has(type);
      if (!sourceGroups && type === "SystemEnums") {
        const items = Object.entries(enums).filter(([, text]) => match || normalized(text).includes(query));
        if (match || items.length) rows.push(row(type, label, "", open));
        if (open) for (const [key, text] of items) rows.push(row(key, text));
        continue;
      }
      let names = [], available = [], refused = [];
      if (groups[type] && (open || query)) {
        if (sourceGroups) names = sourceGroups.get(type).names;
        else {
          names = projects.objects(groups[type], typeSource).map(n => n.label);
          refused = [...new Set(extensions.flatMap(p => projects.objects(groups[type], p).map(n => n.label)))]
            .filter(name => !names.includes(name) && (match || normalized(label + "." + name).includes(query)));
          if (query && extension) {
            available = projects.group(groups[type], extension).filter(n =>
              n.workspaceId === extension.project.owner && n.exists !== false &&
              (match || normalized(label + "." + n.label).includes(query)));
          }
          for (const item of initial) {
            if (item.type === type && item.reference && !names.includes(item.reference)) names.push(item.reference);
          }
        }
        if (!match) names = names.filter(n => normalized(label + "." + n).includes(query) ||
          aliases.some(alias => normalized(alias + "." + n).includes(query)));
      }
      if (!match && !names.length && !available.length && !refused.length) continue;
      rows.push(row(type, label, "", open));
      if (!open) continue;
      for (const name of names) rows.push(row(type, name, name));
      for (const node of available) {
        const key = type + "." + node.label;
        candidates.set(key, node);
        rows.push('<div class="typeRow child typeCandidate" data-borrow="' + esc(key) + '">' +
          nodeIcon(node.kind) + '<span title="' + esc(node.label) + '">' + esc(node.label) + '</span>' +
          `<small>${esc(tr("Основная конфигурация"))}</small><button type="button">${esc(tr("Добавить в расширение"))}</button></div>`);
      }
      if (refused.length) rows.push(`<div class="typeEmpty">${esc(tr("Есть только в расширении: {names}. 1С не принимает такие типы во внешних отчётах и обработках.", {
        names: refused.slice(0, 5).join(", ") + (refused.length > 5 ? "…" : "") }))}</div>`);
      else if (groups[type] && !names.length && !available.length)
        rows.push(`<div class="typeEmpty">${esc(external && !linked ? unlinked : tr("Нет объектов"))}</div>`);
    }
    tree.innerHTML = rows.join("") || `<div class="typeEmpty">${esc(external && !linked ? unlinked : tr("Ничего не найдено"))}</div>`;
    hint.hidden = !candidates.size && hideHint;
    hint.textContent = candidates.size
      ? tr('"Добавить в расширение" сразу запишет файлы. Если нажать "Отмена", объект останется в расширении.')
      : defaultHint;
    refresh();
  }
  function focus() {
    const row = tree.querySelector(".current");
    (row?.querySelector("input") || tree.querySelector("input") || search).focus({ preventScroll: true });
    row?.scrollIntoView({ block: "nearest" });
  }
  function choose(key, checked) {
    current = key;
    if (!compound.checked) selected.clear();
    if (checked || !compound.checked) {
      const [type, name] = key.split(".");
      if (name) expanded.add(type);
      if (enums[type]) expanded.add("SystemEnums");
      // A whole reference family already covers every individual member.
      if (!sourceGroups && groups[type]) {
        if (name) selected.delete(type);
        else for (const item of selected) if (item.startsWith(type + ".")) selected.delete(item);
      }
      selected.add(key);
    } else selected.delete(key);
    refresh();
  }
  tree.onchange = e => {
    if (e.target.matches(".typeMode")) {
      modes.set(e.target.closest("[data-type]").dataset.type, e.target.value);
      e.target.title = modeNames[e.target.value];
    } else choose(e.target.value, e.target.checked);
  };
  tree.onclick = async e => {
    const candidate = e.target.closest(".typeCandidate button");
    if (candidate) {
      const key = candidate.parentElement.dataset.borrow;
      if (await borrowType(candidates.get(key))) {
        choose(key, true);
        render();
        focus();
      }
      return;
    }
    const row = e.target.closest("[data-type]");
    if (!row || e.target.closest("input, select")) return;
    const key = row.dataset.type;
    if (e.target.closest("button") || folders.has(key)) {
      const state = normalized(search.value) ? collapsedSearch : expanded;
      if (state.has(key)) state.delete(key);
      else state.add(key);
      render();
      tree.querySelector('[data-toggle="' + key + '"]')?.focus({ preventScroll: true });
    } else {
      choose(key, !sourceGroups || !selected.has(key));
      row.querySelector("input").focus({ preventScroll: true });
    }
  };
  compound.onchange = () => {
    if (!compound.checked && selected.size) choose(selected.has(current) ? current : [...selected][0], true);
  };
  search.oninput = () => {
    collapsedSearch.clear();
    render();
    tree.scrollTop = 0;
    if (!search.value) tree.querySelector(".current")?.scrollIntoView({ block: "nearest" });
  };
  tree.onkeydown = e => {
    const row = e.target.closest("[data-type]");
    if (!row || e.target.matches("select")) return;
    const twist = row.querySelector("button");
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      const next = e.key === "ArrowDown" ? row.nextElementSibling : row.previousElementSibling;
      (next?.querySelector("input") || next?.querySelector("button"))?.focus();
    } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      if (twist && (twist.ariaExpanded === "true") === (e.key === "ArrowLeft")) twist.click();
    } else if (e.key === "Enter" && e.target.matches("input")) choose(e.target.value, true);
    else return;
    e.preventDefault();
  };
  search.onkeydown = e => {
    if (!["ArrowDown", "Enter"].includes(e.key)) return;
    e.preventDefault();
    const first = tree.querySelector(".child input, .typeCandidate button") || tree.querySelector("input");
    first?.focus();
    if (first?.matches("input") && e.key === "Enter") choose(first.value, true);
  };
  render();
  return { read, focus };
};

$("metadataDialog").addEventListener("keydown", e => {
  if (e.ctrlKey && e.altKey && e.code === "KeyM" && !$("metadataTypeEditor").hidden) {
    e.preventDefault();
    $("metadataSearch").focus();
    $("metadataSearch").select();
  }
});
