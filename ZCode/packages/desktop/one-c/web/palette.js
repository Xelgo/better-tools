const kindNames = {
  predefined: tr.mark("Данные"),
  exchange: tr.mark("План обмена"),
  Catalog: tr.mark("Справочник"),
  Document: tr.mark("Документ"),
  Attribute: tr.mark("Реквизит"),
  TabularSection: tr.mark("Табличная часть"),
  StandardAttribute: tr.mark("Стандартный реквизит"),
  Dimension: tr.mark("Измерение"),
  Resource: tr.mark("Ресурс"),
  InformationRegister: tr.mark("Регистр сведений"),
  AccumulationRegister: tr.mark("Регистр накопления"),
  Enum: tr.mark("Перечисление"),
  EnumValue: tr.mark("Значение"),
  Form: tr.mark("Форма"),
  CommonForm: tr.mark("Общая форма"),
  Configuration: tr.mark("Конфигурация"),
  Command: tr.mark("Команда"),
  Column: tr.mark("Колонка"),
  Template: tr.mark("Макет"),
  Subsystem: tr.mark("Подсистема"),
  Report: tr.mark("Отчёт"),
  DataProcessor: tr.mark("Обработка"),
  ExternalDataProcessor: tr.mark("Внешняя обработка"),
  ExternalReport: tr.mark("Внешний отчёт"),
  Role: tr.mark("Роль"),
  CommonModule: tr.mark("Общий модуль"),
  ScheduledJob: tr.mark("Регламентное задание"),
  HTTPService: tr.mark("HTTP-сервис"),
  URLTemplate: tr.mark("Шаблон URL"),
  Method: tr.mark("Метод HTTP"),
  CommonAttribute: tr.mark("Общий реквизит"),
  InputField: tr.mark("Поле ввода"),
  CheckBoxField: tr.mark("Флажок"),
  LabelField: tr.mark("Поле надписи"),
  Button: tr.mark("Кнопка"),
  UsualGroup: "Группа",
  Table: tr.mark("Таблица"),
  Page: tr.mark("Страница"),
  Pages: tr.mark("Страницы"),
  AutoCommandBar: tr.mark("Командная панель"),
  Popup: tr.mark("Подменю"),
  LabelDecoration: tr.mark("Надпись"),
  CommandBar: tr.mark("Панель"),
  PictureDecoration: tr.mark("Картинка"),
  Parameter: tr.mark("Параметр"),
};
function showInspector(visible, reveal = false) {
  $("inspector").hidden = !visible;
  panelDock.refresh?.(reveal && visible ? "inspector" : null);
  $("panelToggle").classList.toggle("pressed", visible);
}
$("panelToggle").onclick = () => {
  const t = active;
  if (!t?.ready || t.mode === "xml") return;
  t.panelClosed = panelDock.isActive($("inspector"));
  if (t.mode === "bsl") panelDock.rememberInspector(!t.panelClosed);
  showInspector(!t.panelClosed, true);
  if (!t.panelClosed) paintPalette(t);
};
$("closePanel").onclick = () => $("panelToggle").click();
$("sortProps").onclick = () => {
  active.alphabetical = !active.alphabetical;
  paintPalette(active);
};
document.addEventListener("keydown", e => {
  if (e.defaultPrevented || e.isComposing || !e.ctrlKey || !e.altKey || e.shiftKey || e.metaKey ||
      e.code !== "KeyI" || active?.mode !== "form" || !$("palette").classList.contains("stringField") ||
      !$("filterProps").getClientRects().length || document.querySelector("dialog[open]")) return;
  e.preventDefault();
  $("filterProps").focus();
  $("filterProps").select();
});
$("filterProps").oninput = () => {
  active.propQuery = $("filterProps").value;
  paintPalette(active);
};
$("filterOutline").oninput = () => {
  active.outlineQuery = $("filterOutline").value;
  paintOutline(active);
};
$("layoutToggle").onclick = () => {
  active.onlyPreview = !active.onlyPreview;
  $("work").classList.toggle("onlyPreview", !!active.onlyPreview);
};
$("foldOutline").onclick = () => {
  if (!$("objectOtherFields").hidden) {
    window.toggleDataGroups(active);
    return;
  }
  if (active.collapsed.size) active.collapsed.clear();
  else if (active.mode === "form") {
    for (const el of $("outline").querySelectorAll("[data-fold]"))
      if (el.dataset.fold !== "0") active.collapsed.add(el.dataset.fold);
  }
  else
    for (const el of $("outline").querySelectorAll("details"))
      active.collapsed.add(el.dataset.group);
  paintOutline(active);
};
window.prepareDocument = function prepareDocument(t, doc, restore = false) {
  const previous = t.byId;
  const prev = previous?.get(t.ref);
  t.multi = restore && t.multi ? formSelection.restore(t, doc) : null;
  t.anchor = null;
  t.formMember = null;
  t.fieldSelection = null;
  t.structure = t.originalChildren = null;
  t.pictureDraft = null;
  t.scheduleDraft = null;
  t.subsystemMemberships = null;
  if (!restore) t.pictureIndex = null;
  t.removed = [];
  t.doc = doc;
  t.support = doc.support;
  t.supportId = doc.supportId;
  t.revision = doc.revision;
  t.changes = {};
  t.orders = {};
  t.history = [];
  t.redo = [];
  t.byId = new Map(doc.nodes.map((node) => [node.id, node]));
  t.props = new Map(doc.nodes.flatMap((node) => node.props.map((p) => [p.id, p])));
  if (restore && prev && t.mode === "object") {
    // 不同表格部分可能有同名字段，重排后按完整父链恢复选择。
    const path = [];
    for (let node = prev; node?.parent; node = previous.get(node.parent)) path.unshift(node);
    let restored = doc.nodes[0];
    for (const node of path) {
      const match = doc.nodes.find(n => n.parent === restored.id && n.kind === node.kind &&
        (n.sourceName || n.name) === (node.sourceName || node.name));
      if (!match) break;
      restored = match;
    }
    t.ref = restored.id;
  } else if (restore && prev)
    t.ref =
      doc.nodes.find(
        (n) => n.name === prev.name && n.kind === prev.kind && n.parent === prev.parent,
      )?.id || doc.nodes.find((n) => n.kind === prev.kind && n.name === prev.name)?.id;
  if (!t.byId.has(t.ref)) t.ref = doc.nodes[0].id;
};
function valueOfProp(t, p) {
  return t.changes[p.id] ?? p.value;
}
$("moveUp").onclick = e => { if (e.currentTarget.ariaDisabled !== "true") moveAdjacent(-1); };
$("moveDown").onclick = e => { if (e.currentTarget.ariaDisabled !== "true") moveAdjacent(1); };
$("undoDraft").onclick = () => window.historyStep(false);
$("redoDraft").onclick = () => window.historyStep(true);
window.historyStep = function historyStep(redo) {
  const t = active;
  if (!t || t.saving || t.support === 0) return;
  if (dataEditors[t.mode]) return dataEditors[t.mode].history(t, redo);
  if (t.mode === "dcs") return dcsEditor.history(t, redo);
  if (t.mode === "sheet") return sheetEditor.history(t,redo);
  if (t.model) {
    editor.trigger("toolbar", redo ? "redo" : "undo");
    refreshActions();
    return;
  }
  const h = (redo ? t.redo : t.history).pop();
  if (!h) return;
  (redo ? t.history : t.redo).push(h);
  t.ref = h.ref;
  t.formMember = null;
  t.fieldSelection = null;
  if (h.page) t.objectPage = h.page;
  t.multi = h.selection || null;
  t.anchor = h.ref;
  if (h.picture) pictureEditor.history(t, h, redo);
  else if (h.schedule) t.scheduleDraft = redo ? h.after : h.before;
  else if (h.memberships) t.subsystemMemberships = redo ? h.after : h.before;
  else if (h.values) {
    for (const item of h.values) applyValue(t, t.props.get(item.id), redo ? item.after : item.before);
  }
  else if (h.batch) formSelection.history(t,h,redo);
  else if (h.removed) formRemoval.history(t,h,redo);
  else if (h.structure) metadataTools.historyStep(t, redo ? h.after : h.before);
  else if (h.orders) {
    t.orders = redo ? h.orders : h.previous;
    if (t.mode === "object") paint();
  }
  else applyValue(t, t.props.get(h.id), redo ? h.after : h.before, redo ? h.reset : h.wasReset);
  mark(t);
  paintDocument(t, true);
};
function applyValue(t, p, value, reset = false) {
  if (p.value === value && !reset) delete t.changes[p.id];
  else t.changes[p.id] = value;
}
function selectItem(t, ref, focus = true, inspect = true, event, member = null, fieldSelection = null) {
  if (active !== t || !t.byId.has(ref)) return;
  const previous = t.mode === "form" && t.leftPane === "elements" && !t.outlineQuery && (t.formMember?.id || t.ref);
  const same = event?.type === "click" && previous === ref && !t.multi && !member && !t.formMember &&
    !t.dirty && !t.propQuery && !t.pendingOutline && !t.panelClosed && $("palette").dataset.at === t.path + "#" + ref;
  if (t.mode === "form") ref = formSelection.pick(t,ref,event);
  t.ref = ref;
  if (t.mode === "form") {
    t.formMember = member;
    t.fieldSelection = fieldSelection;
    let item = t.byId.get(ref);
    while (item.parent && item.parent !== "0") item = t.byId.get(item.parent);
    if (["Реквизиты","Команды","Параметры"].includes(item.group)) {
      t.dataPane = item.group;
      if (!event?.target?.closest("#formData")) t.dataQuery = "";
    } else if (!focus) {
      t.leftPane = "elements";
      t.outlineQuery = $("filterOutline").value = "";
    }
  }
  if ((inspect || t.multi) && (t.panelClosed || (t.mode === "form" && !panelDock.isActive($("inspector"))))) {
    t.panelClosed = false;
    showInspector(true, true);
  }
  if (t.mode === "object") {
    selected = walkTree(t.n.children || [], (n) => n.ref === ref) || t.n;
    if (selected !== t.n) pathOf(selected).slice(0, -1).forEach((p) => (p.open = true));
    paint();
    reveal();
  }
  t.propQuery = "";
  $("filterProps").value = "";
  if (t.mode === "object") window.renderObjectEditor(t);
  paintOutline(t, true, previous);
  if (!same || t.multi || t.ref !== previous) paintPalette(t);
  if (t.mode === "form") highlightControl(t, focus);
}
function paintDocument(t, focus = false, returningToForm = false) {
  clearTimeout(t.previewTimer);
  if (!t.byId.has(t.ref)) t.ref = t.doc.nodes[0].id;
  if (t.mode === "object") window.renderObjectEditor(t);
  const start = performance.now();
  if (returningToForm && !t.pendingOutline && window.formCoreBridge.reusable(t) &&
      renderedForms.get(t.doc) === $("outline").firstElementChild) updateFormActions(t);
  else paintOutline(t, true);
  const outline = performance.now();
  paintPalette(t);
  if (t.mode === "form") {
    window.formCoreBridge.panels(t, { outlineMs: outline - start, paletteMs: performance.now() - outline });
    catalogFormFields.toolbar(t);
    formBindings.toolbar(t);
    paintForm(t, focus);
  }
}
function paintOutline(t, focus = false, previous = null) {
  if ($("elementsPane").hidden) return;
  const q = normalized(t.outlineQuery),
    root = t.doc.nodes[0],
    current = t.byId.get(t.ref);
  if (t.mode !== "form") $("outlineTitle").textContent = tr(t.objectPage) || tr("Состав объекта");
  const groups = new Map();
  for (const n of ordered(t, t.doc.nodes, "id")) {
    if (!n.parent || t.removed.includes(n.id)) continue;
    if (n.parent === root.id && t.objectPage && (t.objectPage === "Команды") !== (n.kind === "Command")) continue;
    if (!groups.has(n.parent)) groups.set(n.parent, new Map());
    const group = groups.get(n.parent);
    if (!group.has(n.group)) group.set(n.group, []);
    group.get(n.group).push(n);
  }
  const lineage = new Set();
  for (let n = current; n; n = t.byId.get(n.parent)) lineage.add(n.id);
  const siblings = current?.orderGroup
    ? ordered(t, t.doc.nodes.filter((n) => n.orderGroup === current.orderGroup), "id")
      .filter(n => !t.removed.includes(n.id))
    : [];
  formRemoval.toolbar(t, current, siblings);
  if (t.mode === "form") {
    window.paintFormPanels(t, groups, lineage, focus, previous);
    return;
  }
  for (const id of ["moveUp","moveDown","foldOutline"]) $(id).hidden = false;
  if (!$("objectOtherFields").hidden) {
    window.paintObjectData(t, groups, lineage, focus);
    return;
  }
  const outline = $("outline"),
    scroll = outline.scrollTop;
  function item(n, level, all = false) {
    const hint =
      n.props.find((p) => p.key === "Type" || p.xdtoType) ||
      n.props.find((p) => p.key === "DataPath") ||
      n.props.find((p) => p.key === "Synonym" || p.key === "Title");
    let summary = hint ? valueOfProp(t, hint) : "";
    if (hint?.xdtoType) {
      const direction = n.props.find(p => p.key === "TransferDirection");
      const caption = direction && direction.choices?.[valueOfProp(t, direction)];
      summary = [caption, summary.split(" (")[0]].filter(Boolean).join(" · ");
    }
    const name = n === root ? t.n.label : n.name;
    const kind = n.kind === "UsualGroup" ? tr("Группа", {}, "form") : tr(kindNames[n.kind]) || n.kind;
    const match = all || !q || normalized(name + " " + kind + " " + summary).includes(q);
    let extra = "";
    for (const [group, nodes] of groups.get(n.id) || []) {
      const content = nodes
        .map((c) => item(c, level + 1, (match && n !== root) || normalized(group).includes(q) || normalized(tr(group)).includes(q)))
        .join("");
      if (!content) continue;
      const id = n.id + ":" + group;
      if (focus && nodes.some((c) => lineage.has(c.id))) t.collapsed.delete(id);
      const open = !!q || !t.collapsed.has(id);
      extra +=
        '<details data-group="' +
        esc(id) +
        '" ' +
        (open ? "open" : "") +
        '><summary style="--level:' +
        level +
        '">' +
        esc(group === "Элементы" && n !== root ? tr("Элементы · {name}", { name }) : tr(group)) +
        " <small>" +
        nodes.length +
        "</small></summary>" +
        content +
        "</details>";
    }
    if (!match && !extra && n !== root) return "";
    const changed = n.id in t.orders || n.props.some((p) => p.id in t.changes);
    return (
      '<button class="part ' +
      (n === current ? "picked " : "") +
      (changed ? "modified" : "") +
      '" data-ref="' +
      n.id +
      '" style="--level:' +
      level +
      '" title="' +
      esc(kind + " · " + name + (summary ? "\n" + summary : "")) +
      '">' +
      nodeIcon(n) +
      "<span>" +
      esc(name) +
      "</span><small>" +
      esc(summary && summary !== name ? summary : kind) +
      "</small></button>" +
      extra
    );
  }
  const related = relatedDocuments(t, q);
  outline.innerHTML = item(root, 0) + related.html;
  if (t.objectPage === "Команды" && !groups.has(root.id))
    outline.insertAdjacentHTML("beforeend", `<p>${esc(tr("У объекта нет собственных команд"))}</p>`);
  for (const el of outline.querySelectorAll("details"))
    el.ontoggle = () => {
      if (!q && el.isConnected) {
        if (el.open) t.collapsed.delete(el.dataset.group);
        else t.collapsed.add(el.dataset.group);
      }
    };
  outline.onclick = (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.link !== undefined) related.open(+b.dataset.link);
    else selectItem(t, b.dataset.ref);
  };
  outline.scrollTop = scroll;
  if (focus) outline.querySelector(".picked")?.scrollIntoView({ block: "nearest" });
}

// An object field and a form attribute may have the same name. Follow the exact
// binding through the owning tabular section, never the first name match.
function bindingAction(t, p) {
  if (p.target)
    return () => window.openReference(p.target).catch((err) => status(err.message, true));
  if (p.kind === "handler") return () => openHandler(t, p.value);
  if (t.mode !== "form") return;
  const parts = p.value.split(".");
  if (p.key === "CommandName" && parts[0] === "Form" && parts[1] === "Command") {
    const command = t.doc.nodes.find((n) => n.kind === "Command" && n.name === parts[2]);
    if (command) return () => selectItem(t, command.id);
  }
  if (p.key === "DataPath") return window.formDataPathAction(t, parts);
}
const symbolStyles = {
  [tr.mark("Область")]: "region",
  [tr.mark("Процедура")]: "procedure",
  [tr.mark("Функция")]: "function",
  [tr.mark("Переменная")]: "variable",
};

function paintModuleStructure(t, arranged, query) {
  const area = $("palette");
  const foldAll = $("foldMethods");
  const collapsed = query ? new Set() : t.collapsed;
  const rows = [];
  function render(items, level, filtering) {
    return arranged(items).map((item) => {
      const filterChildren = filtering && !normalized(item.name).includes(query);
      const content = item.children?.length ? render(item.children, level + 1, filterChildren) : "";
      if (filterChildren && !content) return "";
      const index = rows.push(item) - 1;
      const type = symbolStyles[item.kind];
      const name = esc(item.name);
      const toggle = content
        ? '<button class="methodFold" data-fold="' + index + '">' + icon("chevron-right") + '</button>'
        : "";
      return `<div class="methodRow ${type}Row" style="--level:${level}">
        ${toggle}
        <button class="method ${type}" data-method="${index}" title="${esc(tr(item.kind))} ${name}"
          aria-label="${esc(tr("{kind} {name}, строка {line}", { kind: tr(item.kind), name: item.name, line: item.line }))}">
          ${nodeIcon("bsl-" + type)}<span>${name}</span><small>${item.line}</small>
        </button>
      </div>` + (content ? "<div>" + content + "</div>" : "");
    }).join("");
  }
  area.innerHTML = render(bslOutline(t.model).roots, 0, !!query) || `<p>${esc(tr("Нет совпадений"))}</p>`;
  const toggles = [...area.querySelectorAll(".methodFold")];
  const topGroups = [...area.querySelectorAll(":scope > .methodRow > .methodFold")];
  const allClosed = () => topGroups.every((button) => collapsed.has(rows[button.dataset.fold].key));
  function syncToggle(button) {
    const item = rows[button.dataset.fold];
    const closed = collapsed.has(item.key);
    button.parentElement.nextElementSibling.hidden = closed;
    button.setAttribute("aria-expanded", String(!closed));
    button.title = closed ? tr("Развернуть {name}", { name: item.name }) : tr("Свернуть {name}", { name: item.name });
  }
  function syncToolbar() {
    const expand = allClosed();
    foldAll.hidden = !toggles.length;
    foldAll.title = expand ? tr("Развернуть все группы") : tr("Свернуть все группы");
    foldAll.innerHTML = icon(expand ? "unfold-vertical" : "fold-vertical");
  }
  toggles.forEach(syncToggle);
  syncToolbar();
  foldAll.onclick = () => {
    const close = !allClosed();
    collapsed.clear();
    for (const button of toggles) {
      if (close) collapsed.add(rows[button.dataset.fold].key);
      syncToggle(button);
    }
    syncToolbar();
  };
  area.onclick = (event) => {
    // 属性链接切换到已打开的模块时，原点击仍会冒泡到新面板。
    const button = event.target.closest("button[data-method], button[data-fold]");
    if (!button || !area.contains(button)) return;
    if (button.hasAttribute("data-fold")) {
      const key = rows[button.dataset.fold].key;
      if (!collapsed.delete(key)) collapsed.add(key);
      syncToggle(button);
      syncToolbar();
    } else {
      const item = rows[button.dataset.method];
      window.jumpLine(item.line, item.column);
    }
  };
}

function paintPalette(t, editing) {
  if (active === t && t.mode !== "bsl" && !t.dirty && !t.borrowWarning)
    status(supportEditor.label(t.byId?.get(t.ref)?.support ?? t.support));
  const area = $("palette"), help = $("propHelp"), subject = $("subject");
  const compare = formPropertyGroups.comparison(t);
  const q = normalized(t.propQuery);
  const match = (s) => normalized(s).includes(q);
  const code = t.mode === "bsl";
  const layout = !t.multi && !t.formMember && t.mode === "form" &&
    formControlLayout(t.byId.get(t.ref), t.doc.formPaths, t.changes);
  area.classList.toggle("stringField", !!layout);
  area.classList.toggle("numeratorCard", t.mode === "object" && t.n.kind === "DocumentNumerator");
  $("panelTitle").textContent = code ? tr("Структура модуля") : tr("Свойства");
  $("filterProps").placeholder = code ? tr("Найти область, метод, переменную") :
    layout ? tr("Поиск") + " (Ctrl+Alt+I)" : tr("Найти свойство");
  $("sortProps").title = code ? tr("Сортировать внутри групп по алфавиту") : tr("По алфавиту или по группам");
  $("sortProps").classList.toggle("pressed", !!t.alphabetical);
  function arranged(list) {
    return t.alphabetical
      ? list.slice().sort((a, b) => (a.label || a.name).localeCompare(b.label || b.name, "ru"))
      : list;
  }
  if (code) {
    subject.textContent = tabCaption(t);
    subject.title = t.path;
    paintModuleStructure(t, arranged, q);
    const click = ideSettings.commandKey(tr("Ctrl+клик"));
    help.textContent = tr("{value} · Перейти к определению", { value: ([click, ideSettings.hint("definition")].filter(Boolean).join(tr(" или "))) + "" });
    return;
  }
  $("foldMethods").hidden = true;
  $("foldMethods").onclick = null;
  const node = t.formMember || t.byId.get(t.ref);
  const description = t.mode === "form" && formPropertyGroups.description(node);
  const family = description || (t.mode === "form" && node.kind === "Column" ? tr("Колонка") :
    node.kind === "UsualGroup" ? tr("Группа", {}, "form") : tr(kindNames[node.kind]) || node.kind);
  subject.textContent = family + " · " + (node.parent ? node.name : t.n.label);
  subject.title = subject.textContent;
  area.onclick = null;
  const scroll = area.dataset.at === t.path + "#" + node.id ? area.scrollTop : 0;
  area.dataset.at = t.path + "#" + node.id;
  const lists = t.mode === "form" && !t.multi && !compare
    ? new Map([...area.querySelectorAll("select[data-field-options]:enabled")].map(el => [el.dataset.fieldOptions, el]))
    : null;
  area.replaceChildren();
  help.textContent = node.support === 0 ? tr("Только чтение по правилам поддержки") : tr("Сохранение изменений · {value}", { value: (ideSettings.saveHint()) + "" });
  if (t.formMember) help.textContent = t.formMember.field
    ? tr("Поле объекта · Перейти к реквизиту — F12")
    : t.formMember.kind === "Attribute"
      ? tr("Основная конфигурация · Заимствовать — Alt+Shift+F2")
      : tr("Основная конфигурация · Только чтение");
  const groups = new Map();
  const props = t.multi ? formSelection.props(t,subject,help) : t.mode==="form" ? formPropertyGroups.properties(t,node,layout) : node.props.slice();
  if (!compare?.only && !t.multi && !t.formMember && node.extensionOrigin !== "source" && t.mode === "form" && t.doc.bindingInfo && ["Button", "Command"].includes(node.kind)) {
    const action = document.createElement("button");
    action.textContent = tr("Привязать команду…");
    action.onclick = () => formBindings.launch(t, "bind");
    area.append(action);
  }
  if (t.mode === "object" && !node.parent) addModuleProperties(t, props);
  for (const p of arranged(props)) {
    if (compare?.only && !compare.changed(p)) continue;
    const value = valueOfProp(t, p);
    const caption = layout && formPropertyGroups.designerLabel(p);
    if (!match(p.label + " " + (caption || "") + " " + p.key + " " + value + " " + (p.choices?.[value] || p.display || ""))) continue;
    const group = t.alphabetical ? tr.mark("Все свойства") : p.group;
    if (!groups.has(group)) {
      const g = document.createElement("details");
      g.open = !!q || !!compare?.only || ![tr.mark("Служебные"),tr.mark("Дополнительно")].includes(group);
      const title = document.createElement("summary");
      title.textContent = tr(group);
      g.append(title);
      area.append(g);
      groups.set(group, g);
    }
    if (editing && editing.dataset.property === p.id) {
      groups.get(group).append(editing);
      continue;
    }
    const row = ["formEvent","formDetail"].includes(p.kind) ? formPropertyGroups.row(t,node,p) : propertyRow(t, node, p, false, lists);
    if (layout) formPropertyGroups.designerRow(t, node, row, p, caption);
    compare?.decorate(row, p);
    groups.get(group).append(row);
  }
  if (layout && !t.alphabetical) {
    const width = area.querySelector('[data-key="Width"]'), height = width?.nextElementSibling;
    if (height?.dataset.key === "Height") {
      const pair = document.createElement("div");
      pair.className = "dimensionPair";
      width.before(pair);
      pair.append(width, height);
    }
  }
  if (!area.children.length) area.innerHTML = compare?.only && !q ? `<p>${esc(tr("Нет изменённых свойств"))}</p>` : `<p>${esc(tr("Свойства не найдены"))}</p>`;
  area.scrollTop = scroll;
  if (t.mode === "object") updateObjectDependencies(t);
}

function propertyRow(t, node, p, central, lists) {
  const subscription = t.doc.subscriptionTypes && node.kind === "EventSubscription";
  if (subscription && p.key === "Event" && p.kind === "text") p = subscriptions.eventField(t, node, p);
  const help = $("propHelp");
  const value = p.members ? String((t.structure?.subsystemContent ?? p.members).length) : valueOfProp(t, p);
  const packages = p.key === "XDTOPackages" && t.doc.webService?.references;
  const displayValue = text => packages ? text.split("\n").map(key => packages[key] ?? key).join("\n") : text;
  const storedValue = text => {
    if (!packages) return text;
    const byUri = new Map(Object.entries(packages).map(([ref, uri]) => [uri, ref]));
    for (const key of p.value.split("\n")) byUri.set(packages[key] ?? key, key);
    return text.split("\n").map(uri => byUri.get(uri.trim()) ?? uri).join("\n");
  };
  const row = document.createElement("div");
  row.className = "property" + (p.id in t.changes || (p.members && t.structure?.subsystemContent) ? " modified" : "");
  row.dataset.key = p.key;
  row.dataset.property = p.id;
  const label = document.createElement("label");
  label.textContent = p.label;
  label.title = p.label + " · " + p.key;
  const hasDefault = p.default !== undefined;
  const defaultText = p.choices?.[p.default] ||
    ({ true: tr("Да"), false: tr("Нет"), auto: tr("Авто") })[p.default] || p.default || tr("не задано");
  if (hasDefault) label.title += tr(" · По умолчанию — {defaultText}", { defaultText: (defaultText) + "" });
  if (p.inheritedLink) label.title += tr(" · Из основной конфигурации");
  else if (p.implicit) label.title += tr(" · Отсутствует в XML");
  row.append(label);
  const describe = () => {
    help.textContent =
      label.title +
      (p.kind === "readonly" || (node.support === 0 && p.kind !== "handler")
        ? tr(" · Только чтение")
        : p.kind === "handler"
          ? tr(" · Открыть обработчик")
          : p.kind === "bool"
            ? tr(" · Да / нет")
            : p.kind === "number"
              ? tr(" · Целое число")
          : ["choice", "picture", "dataPath", "userVisible", "choiceList", "commandSet"].includes(p.kind) ? tr(" · Выбор из списка") : tr(" · Текст"));
  };
  row.onfocusin = describe;
  row.onpointerenter = describe;
  const qualifier = p.group === tr.mark("Тип данных");
  const editor = t.mode === "form" ? formPropertyEditor(p) : p.kind;
  if (editor === "commandSet") {
    row.append(formPropertyGroups.commandSet(t, node, p, label));
  } else if (editor === "userVisible") {
    row.append(formPropertyGroups.visibility(t, node, p, label));
  } else if (["elementKind", "dataPath"].includes(editor)) {
    row.append(formPropertyGroups.controlSelect(t, node, p, label, bindingAction(t, p), lists));
  } else if (editor === "choiceList") {
    row.append(formChoiceListButton(t, node, p, label));
  } else if (p.kind === "schedule") {
    scheduledJobs.scheduleField(t, row, label, central);
  } else if (subscription && p.key === "Source" && p.kind === "multiline") {
    row.append(subscriptions.sourceField(t, node, p, label, central));
  } else if (p.criterionRefs && t.mode === "object" && node.support && t.support) {
    row.append(criterionEditor.field(t, p));
    row.onfocusin = row.onpointerenter = () => help.textContent = tr("Состав · Выбрать реквизиты объектов и табличных частей");
  } else if (t.mode === "form" && p.key === "Name" && node.support && t.support && t.doc.formPaths &&
      (node.orderGroup || (node.kind === "Attribute" && node.parent === "0") ||
       (node.kind === "Column" && t.byId.get(node.parent)?.props.some(field => field.canAddColumn)))) {
    const rename = document.createElement("button");
    rename.textContent = value;
    rename.title = tr("Переименовать");
    rename.insertAdjacentHTML("beforeend", icon("pencil"));
    rename.onclick = () => node.orderGroup ? formElementsDraft.renameItem(t) : formElementsDraft.renameAttribute(t, node);
    if (node.extensionOrigin === "borrowed") {
      rename.disabled = true;
      rename.title = tr("Элемент можно переименовать только в основной конфигурации");
    }
    row.append(rename);
    row.onfocusin = row.onpointerenter = () => help.textContent = tr("Имя · {title}", { title: (rename.title) + "" });
  } else if ((p.key === "Type" || qualifier) && metadataTools.editableType(t, node)) {
    const box = document.createElement("div");
    box.className = "formatProperty";
    const change = document.createElement("button");
    const captions = { Variable: tr("Переменная"), Fixed: tr("Фиксированная"), Any: tr("Любой"), Nonnegative: tr("Неотрицательное") };
    change.textContent = (qualifier && captions[value]) || value || tr("Выбрать тип");
    if (node.kind === "FilterCriterion" && p.types?.length > 3) change.textContent = tr("Выбрано типов · {length}", { length: (p.types.length) + "" });
    change.title = tr("Изменить тип данных");
    change.className = qualifier ? "qualifierChoice" : "typeChoice";
    const focusType = qualifier ? (["Length", "AllowedLength"].includes(p.key) ? "string" : "decimal") : undefined;
    change.onclick = () => metadataTools.changeType(t, node, focusType);
    change.insertAdjacentHTML("beforeend", icon("chevron-down"));
    box.append(change);
    const link = bindingAction(t,p);
    if (link) {
      const go = document.createElement("button");
      go.innerHTML = icon("arrow-up-right");
      go.title = tr("Перейти к объекту");
      go.onclick = link;
      box.append(go);
    }
    row.append(box);
    row.onfocusin = row.onpointerenter = () => help.textContent = tr("Тип данных · Выбрать тип");
  } else if (p.titleMode && p.kind === "readonly") {
    const field = document.createElement("textarea");
    field.disabled = true;
    field.value = value;
    field.rows = 1;
    field.id = label.htmlFor = "prop-" + p.id;
    row.append(formTitleProperty(t, node, p, row, field));
  } else if (p.kind === "readonly" || p.kind === "handler") {
    const link = bindingAction(t, p);
    const out = document.createElement(link ? "button" : "span");
    out.textContent =
      p.display || (value === "true" ? tr("Да") : value === "false" ? tr("Нет") : value || "—");
    out.title = value;
    if (p.key.endsWith("Color") || (p.key === "Value" && ["StyleItem", "PaletteColor"].includes(node.kind))) {
      window.oneCColors.swatch(out, value, t.doc.layout?.styleColors);
    }
    if (link) {
      out.onclick = link;
      out.insertAdjacentHTML("beforeend", icon("arrow-up-right"));
    }
    row.append(out);
  } else {
    const link = lists && p.kind === "choice" && p.key === "TypeLink";
    const field = link ? formPropertyGroups.fieldOptions(p, Object.entries(p.choices), lists) :
      document.createElement(p.kind === "choice" ? "select" : p.kind === "multiline" ? "textarea" : "input");
    field.id = (central ? "page-" : "prop-") + p.id;
    field.disabled = t.support === 0 || node.support === 0;
    if (field.disabled) field.title = tr("Изменение запрещено правилами поддержки");
    if (p.disabled) field.disabled = true;
    if (p.kind === "choice" && !link) {
      for (const [key, name] of Object.entries(p.choices)) field.add(new Option(name, key));
    }
    label.htmlFor = field.id;
    field.setAttribute("aria-label", p.label);
    const bool = p.kind === "bool";
    if (bool) {
      field.type = "checkbox";
      field.checked = value === "true";
    } else {
      if (p.kind === "number") {
        field.type = "number";
        field.min = p.key === "Digits" ? 1 : 0;
        field.max = p.max || { Digits: 38, FractionDigits: 38, Length: 1024 }[p.key] || 9999;
      }
      if (p.kind === "multiline") {
        if (p.placeholder) {
          field.placeholder = p.placeholder;
          field.title = tr("По одному значению в строке · {placeholder}", { placeholder: (p.placeholder) + "" });
        }
        field.rows = p.placeholder ? 3 : central ? (p.key === "Explanation" ? 3 : 1) : (p.key === "Comment" || value.length > 28 ? 2 : 1);
      }
      field.value = displayValue(value);
      if (p.xdtoType && t.doc.webService) serviceTypeList(t, row, field);
    }
    if (p.ids) formSelection.initField(t,p,field,row);
    const explicitDefault = node.orderGroup && !p.ids && !p.implicit && hasDefault && p.value === p.default;
    const wasReset = () => explicitDefault && t.changes[p.id] === p.default;
    let session = {};
    const reset = hasDefault && !field.disabled
      ? window.formResetButton(row, label, defaultText, !p.mixed && value === p.default && (!explicitDefault || wasReset()), () => {
          if (t.saving) return;
          session = { reset: true };
          if (bool) field.checked = p.default === "true";
          else field.value = p.default;
          field.dispatchEvent(new Event("input"));
          session = {};
          field.focus();
        })
      : null;
    field.oninput = () => {
      if (t.saving || field.disabled) {
        if (bool) field.checked = valueOfProp(t, p) === "true";
        else field.value = displayValue(valueOfProp(t, p));
        return;
      }
      const after = bool ? String(field.checked) : storedValue(field.value),
        before = valueOfProp(t, p);
      if (p.xdtoType) field.title = after;
      if (p.ids) {
        if (reset) reset.hidden = after === p.default;
        formSelection.apply(t,p,field,row,session,after);
        formPropertyGroups.refreshDependent(t, p, field, before);
        return;
      }
      const last = t.history.at(-1);
      const clear = explicitDefault && session.reset === true;
      if (!bool && !["choice", "picture"].includes(p.kind) && last?.session === session && !t.redo.length) {
        last.after = after;
        last.reset = clear;
        if (last.before === after && last.wasReset === clear) t.history.pop();
      } else t.history.push({ ref: node.id, page: t.objectPage, session, id: p.id, before, after, wasReset: wasReset(), reset: clear });
      t.redo = [];
      applyValue(t, p, after, clear);
      formPropertyGroups.refreshDependent(t, p, field, before);
      if (reset) reset.hidden = after === p.default && (!explicitDefault || clear);
      mark(t);
      row.classList.toggle("modified", p.id in t.changes);
      if (t.mode === "object") {
        if (subscription) subscriptions.update(t, node);
        if (["DataHistory", "AvailabilityForChoice", "ReuseSessions", "NumberType"].includes(p.key))
          updateObjectDependencies(t);
        const other = $(central ? "palette" : "objectPage").querySelector('[data-property="' + p.id + '"]');
        const peer = other?.querySelector("input,textarea,select");
        if (peer) {
          if (bool) peer.checked = field.checked;
          else peer.value = displayValue(after);
          other.classList.toggle("modified", p.id in t.changes);
        }
      }
      clearTimeout(t.previewTimer);
      cancelAnimationFrame(t.frame);
      if (t.mode === "form") return scheduleFormEdit(t, node, p);
      t.frame = requestAnimationFrame(() => {
        if (active !== t) return;
        if (t.n.kind === "HTTPService" && t.mode === "object") updateHttpRoutes(t);
        paintOutline(t);
      });
    };
    if (p.titleMode) {
      row.append(formTitleProperty(t, node, p, row, field));
    } else if (p.kind === "picture") {
      // 分组只生成展示投影，图片编辑器通过原始属性对象识别过期文档。
      row.append(pictureEditor.reference(t, p.ids ? p : t.props.get(p.id), field));
    } else if (["color", "shortcut", "font"].includes(editor)) {
      const custom = editor === "color" ? oneCColors.editor : formPropertyGroups[editor];
      row.append(custom(t, field, label, p.label, value => {
        session = {};
        field.value = value;
        field.dispatchEvent(new Event("input"));
        session = {};
      }));
    } else if (editor === "format" || (t.mode !== "form" && ["Format", "EditFormat"].includes(p.key))) {
      const box = document.createElement("div");
      box.className = "formatProperty";
      const button = document.createElement("button");
      button.title = tr("Конструктор форматной строки");
      button.disabled = field.disabled;
      button.setAttribute("aria-label", button.title);
      button.innerHTML = icon("ellipsis");
      button.onclick = () => {
        if (t.saving) return;
        const initial = valueOfProp(t, p);
        const type = node.props.find(item => item.key === "Type")?.value;
        formatEditor.open(initial, (text) => {
          if (active !== t || t.saving || !field.isConnected || valueOfProp(t, p) !== initial) return false;
          session = {};
          field.value = text;
          field.dispatchEvent(new Event("input"));
          session = {};
          return true;
        }, type);
      };
      box.append(field, button);
      row.append(box);
    } else row.append(t.mode === "object" ? objectHandlerField(t, node, p, field) : field);
  }
  return row;
}
