// The metadata outline and both form panes read the same XML draft.
function formProp(t, node, key) {
  const p = node.props.find(p => p.key === key);
  return p ? valueOfProp(t, p) : "";
}
// 主属性的类型可指向其他对象，不能按表单所在目录推断字段。
function formAttributeSource(t, node) {
  if (node.objectSource) return node.objectSource;
  const type = node.props.find(p => p.key === "Type");
  if (!type?.sourceKind) return;
  const owner = t.n.kind === "Form" && t.n.parent?.parent;
  if (owner && owner.path === type.target) return owner;
  // Внешний объект лежит вне каталогов конфигурации, его имя может отличаться от имени файла.
  if (type.sourceKind.startsWith("External"))
    return owner?.kind === type.sourceKind && type.value.endsWith("." + owner.label) ? owner : undefined;
  return projects.objects(type.sourceKind, projects.forPath(t.path)).find(n => n.path === type.target);
}
function formObjectFields(obj, standard = false) {
  return (obj?.children || []).filter(g =>
    (standard && g.type === "StandardAttribute") ||
    ["Attribute","TabularSection","Dimension","Resource","AddressingAttribute"].includes(g.type)).flatMap(g => g.children);
}
// Стандартных реквизитов нет в дереве метаданных, их состав приходит вместе с путями к данным.
function formStandardFields(t, prefix, owner) {
  return Object.entries(t.doc.formPaths || {})
    .filter(([path, info]) => info.standard && path.slice(0, path.lastIndexOf(".")) === prefix)
    .map(([path, info]) => ({ label: info.alias.split(".").at(-1), dataName: path.split(".").at(-1),
      kind: "StandardAttribute", synonym: info.title, dataType: info.dataType, owner, ref: "standard-" + path }));
}
async function openFormSource(target) {
  if (!target.parent && (target.owner || target.path)) {
    const owner = await resolveFileNode(target.owner || target.path);
    if (!owner) return status(tr("Объект отсутствует в дереве"), true);
    if (!owner.children) await expand(owner);
    const member = walkTree(owner.children, n => n.ref === target.ref && n.label === target.label);
    target = member || owner;
  }
  await showInTree(target, true);
}
window.formDataPathAction = function (t, [name, ...parts]) {
  const attr = t.doc.nodes.find(n => n.kind === "Attribute" && n.parent === "0" && n.name === name)
    || t.doc.baseFormAttributes?.find(n => n.name === name);
  if (!attr) return;
  if (parts.length) {
    let target = formAttributeSource(t, attr);
    for (const part of parts) target = formObjectFields(target, true).find(n => (n.dataName || n.label) === part);
    if (target?.ref) return () => openFormSource(target);
  }
  return () => attr.extensionOrigin === "source"
    ? selectItem(t, "0", false, true, undefined, attr) : selectItem(t, attr.id);
};
window.formPreviewAttributes = function (t) {
  const fields = new Map((t.doc.layout.previewAttributes || []).map(a => [a.name, a]));
  const attrs = t.doc.nodes.filter(n => n.parent === "0" && n.kind === "Attribute");
  for (const n of [...(t.doc.baseFormAttributes || []), ...attrs]) {
    const base = fields.get(n.name) || {};
    function prop(key, fallback) {
      const item = n.props.find(p => p.key === key);
      return item && (item.id in t.changes || (!item.implicit && item.value)) ? valueOfProp(t,item) : fallback;
    }
    fields.set(n.name, {
      name: n.name,
      main: prop("MainAttribute", String(base.main)) === "true",
      owner: formAttributeSource(t, n),
      synonym: prop("Title", base.synonym || ""),
      dataType: prop("Type", base.dataType || ""),
      length: prop("Length", base.length || ""),
      digits: prop("Digits", base.digits || ""),
      required: prop("FillCheck", base.required ? "ShowError" : "") === "ShowError",
    });
  }
  return [...fields.values()];
};
window.formResetButton = function (row, label, text, hidden, onReset) {
  const reset = document.createElement("button");
  reset.className = "resetProperty";
  reset.title = tr("Вернуть значение по умолчанию — {text}", { text: (text) + "" });
  reset.setAttribute("aria-label", reset.title);
  reset.innerHTML = icon("rotate-ccw");
  reset.hidden = hidden;
  reset.onclick = onReset;
  const caption = document.createElement("div");
  caption.className = "formPropertyLabel";
  caption.append(label, reset);
  row.append(caption);
  return reset;
};
function paneTabs(host, selected) {
  for (const button of $(host).querySelectorAll("[data-pane]")) {
    button.setAttribute("aria-selected", String(button.dataset.pane === selected));
  }
}
function formOrigin(node) {
  if (node.extensionOrigin === "source" && node.group) return tr("Из основной конфигурации · Только чтение");
  return ({source: node.owner ? tr("Основная конфигурация") : tr("Основная конфигурация · доступно заимствование"),
    borrowed: tr("Заимствовано из основной конфигурации"), own: tr("Добавлено в расширении"),
    extension: tr("Форма заимствована из основной конфигурации")})[node.extensionOrigin] || "";
}
function borrowedForm(t) {
  const project = projects.forPath(t.path)?.project;
  return t.mode === "form" && !!t.doc.extensionForm && project?.kind === "extension" && !!project.owner;
}
function formNodeIcon(t, node, glyph = node) {
  const image = nodeIcon(glyph);
  if (!borrowedForm(t) || !["source","borrowed","extension"].includes(node?.extensionOrigin)) return image;
  return borrowedIcon(image, formOrigin(node));
}
function changedFormNode(t, n) {
  if (!n) return false;
  return n.extensionChanged || n.extensionOrigin === "own" || n.id in t.orders ||
    n.props?.some(p => p.id in t.changes) || t.removed.some(id => t.byId.get(id)?.parent === n.id);
}
function updateFormActions(t) {
  const enabled = borrowedForm(t);
  const badge = $("extensionFormStatus"), toggle = $("changedFormOnly"), reload = $("refreshExtensionForm");
  const source = enabled && t.doc.extensionForm.minimal && (t.formMember || t.byId.get(t.ref))?.extensionOrigin === "source";
  $("bindCommand").disabled = source;
  $("formEvents").disabled = source;
  badge.hidden = toggle.hidden = reload.hidden = !enabled;
  if (!enabled) {
    t.changedFormOnly = false;
    return;
  }
  toggle.setAttribute("aria-pressed", String(!!t.changedFormOnly));
  const state = t.doc.extensionForm;
  const unavailable = state?.reason || tr("Нет связи с основной конфигурацией");
  const message = !state?.available ? unavailable : state.minimal ? tr("Заимствован только модуль") :
    state.outdated ? tr("Основная форма изменилась") : tr("Основа актуальна");
  const removed = (state?.removed || []).map(item => item.name).filter(Boolean);
  badge.textContent = message + (removed.length ? tr(" · Удалено объектов {length}", { length: (removed.length) + "" }) : "");
  badge.title = [message, ...removed].join("\n");
  if (state.minimal) {
    const note = document.createElement("div");
    note.textContent = tr("Разметка из основной конфигурации · Только чтение");
    badge.append(note);
    const add = document.createElement("button");
    add.textContent = tr("Добавить разметку");
    add.title = t.dirty ? tr("Сначала сохраните изменения формы") : tr("Заимствовать элементы формы и используемые поля");
    add.disabled = !t.support || t.dirty || t.saving || !!t.previewing;
    add.onclick = () => projects.borrowFormAttribute(t, "", "Form").catch(err => status(err.message, true));
    badge.append(add);
  }
  badge.classList.toggle("outdated", !state?.available || state.outdated);
  reload.disabled = !state?.available || !state.outdated || !t.support || t.dirty || t.saving || !!t.previewing || !!t.refreshingForm;
  reload.title = !state?.available ? unavailable : t.dirty ? tr("Сначала сохраните изменения формы") :
    !state.outdated ? tr("Основа актуальна") : tr("Обновить форму");
}
$("changedFormOnly").onclick = () => {
  if (!active || !borrowedForm(active)) return;
  active.changedFormOnly = !active.changedFormOnly;
  paintOutline(active);
};
$("refreshExtensionForm").onclick = () => {
  const t = active;
  if (!t || !borrowedForm(t) || !t.doc.extensionForm?.outdated || $("refreshExtensionForm").disabled) return;
  const revision = t.revision, stamp = t.doc.stamp;
  const project = projects.forPath(t.path);
  projects.modal(tr("Обновить форму"), `<p>${esc(tr("Применить изменения основной формы «{value}» к расширению «{value2}»? Изменения будут записаны в файлы расширения.", { value: String((t.n.label) ?? ""), value2: String((project.project.label) ?? "") })
    )}</p>`,
    tr("Обновить", {}, "update"), async () => {
      if (active !== t || t.revision !== revision || t.dirty || t.previewing || t.saving || t.refreshingForm)
        throw Error(tr("Вкладка изменилась. Проверьте и сохраните изменения формы."));
      t.refreshingForm = true;
      updateFormActions(t);
      try {
        const result = await projects.post({op:"refreshForm", path:t.path, formRevision:revision, stamp});
        await window.refreshBorrowedMetadata(project, result.paths);
        const message = result.updated ? tr("Форма обновлена · {label}", { label: (t.n.label) + "" }) : tr("Основа актуальна");
        borrowStatus(t, result, message);
      } finally {
        t.refreshingForm = false;
        if (active === t) updateFormActions(t);
      }
    });
};
// 首次打开可分帧填充。后续选择、展开和拖动要在事件返回前更新行和处理函数。
function paintPanelRows(panel) {
  for (const { host, rows } of panel) host.innerHTML = rows.join("");
}
// Перерисовка заменяет строки под клавиатурой. Возвращаем фокус только на ту же строку, если он ушёл
// на страницу: уход в другой элемент (например, в поле фильтра) отменяет возврат. Реквизиты списка
// сравниваем по полному пути, поэтому одноимённая колонка другой таблицы — чужая строка. У команд и
// параметров пути нет, а идентификаторы унаследованных строк позиционные: их сверяем по имени строки.
window.rememberRowFocus = function rememberRowFocus(t) {
  const rowPath = element => {
    const cell = element?.closest("[data-form-path], [data-unavailable]");
    return cell?.dataset.formPath ?? cell?.dataset.unavailable;
  };
  const rowName = element => element?.querySelector("span")?.textContent;
  for (const [panel, key] of [["formData", "field"], ["outline", "ref"]]) {
    const host = $(panel);
    const doc = host.ownerDocument;
    const row = doc.activeElement;
    const id = row?.dataset[key];
    if (!id || !host.contains(row)) continue;
    const path = rowPath(row);
    // Строки дерева элементов сверяем только по идентификатору.
    const name = key === "field" && !path ? rowName(row) : null;
    return (move = null) => {
      if (row.isConnected || doc.activeElement !== doc.body || active !== t ||
          host.ownerDocument !== doc) return;
      const target = move ? move(id) : id;
      let next = target ? host.querySelector(`button[data-${key}="${CSS.escape(target)}"]`) : null;
      if (path) {
        if (rowPath(next) !== path)
          next = host.querySelector(`[data-form-path="${CSS.escape(path)}"] button[data-${key}], ` +
            `[data-unavailable="${CSS.escape(path)}"] button[data-${key}]`);
      } else if (name && rowName(next) !== name) {
        next = [...host.querySelectorAll(`button[data-${key}]`)].find(button => rowName(button) === name);
      }
      next?.focus({ preventScroll: true });
    };
  }
};
function* formElements(t, groups, lineage, focus, incremental) {
  const q = normalized(t.outlineQuery);
  const outline = $("outline");
  const scroll = outline.scrollTop;
  const commands = t.leftPane === "interface";
  $("outlineTitle").textContent = commands ? tr("Интерфейс") : tr("Элементы");
  paneTabs("elementTabs", t.leftPane);
  for (const id of ["moveUp", "moveDown", "foldOutline"]) $(id).hidden = commands;
  function item(n, depth, matched) {
    const name = n.kind === "Form" && n.name === "Форма" ? tr("Форма") :
      ({AutoCommandBar:tr("Командная панель"), ContextMenu:tr("Контекстное меню"), ExtendedTooltip:tr("Подсказка")})[n.kind] || n.name;
    const tip = [name, formPropertyGroups.description(n), formProp(t,n,"DataPath"),formProp(t,n,"Title"),formOrigin(n)].filter(Boolean).join(" · ");
    const hit = matched || !q || normalized(tip).includes(q);
    const children = Array.from(groups.get(n.id) || []).filter(([key]) =>
      ["Элементы","Командная панель"].includes(key)).flatMap(([,nodes])=>nodes);
    if (focus && lineage.has(n.id) && n.id !== t.ref) t.collapsed.delete(n.id);
    const closed = !q && t.collapsed.has(n.id);
    // A filter can match a descendant even when the branch is collapsed.
    const nested = closed && !t.changedFormOnly ? children.length : children.map(c=>item(c,depth+1,hit && depth>0)).join("");
    const changed = changedFormNode(t, n);
    if (!nested && depth && (!hit || (t.changedFormOnly && !changed))) return "";
    const marker = nested ? '<button class="twist" data-fold="'+n.id+'" aria-expanded="'+!closed+'" title="'+(closed?tr("Развернуть"):tr("Свернуть"))+'">'+icon(closed?"chevron-right":"chevron-down")+'</button>' : '<i></i>';
    return '<div class="elementLine" style="--level:'+depth+'">'+marker+
      '<button data-ref="'+n.id+'" class="part '+(n.id===t.ref || t.multi?.has(n.id)?"picked ":"")+(changed?"modified":"")+'" title="'+esc(tip)+'">'+
      formNodeIcon(t,n)+'<span>'+esc(name)+(n.extensionOrigin==="extension"?tr(" (расширение)"):"")+'</span></button></div>'+(closed?"":nested);
  }
  if (commands) {
    const panels = {NavigationPanel:tr("Панель навигации"),CommandBar:tr("Командная панель")};
    const commands = [...(t.doc.layout.interface || [])];
    const seen = new Set(commands.map(c=>c.command));
    for (const n of t.doc.nodes) {
      const command = formProp(t,n,"CommandName");
      if (!command || command === "0" || seen.has(command)) continue;
      seen.add(command);
      commands.push({panel:"CommandBar",command,ref:n.id,visible:formProp(t,n,"Visible")});
    }
    outline.innerHTML = commands.filter(c=>(!t.changedFormOnly || (c.ref && changedFormNode(t,t.byId.get(c.ref)))) &&
      normalized(c.command+" "+(panels[c.panel] || c.panel)).includes(q)).map(c=>
      '<button class="part" '+(c.ref?'data-ref="'+c.ref+'"':"disabled")+'>'+formNodeIcon(t,t.byId.get(c.ref),"Command")+
      '<span>'+esc(c.command==="1"?tr("Авто · {index}", { index: (c.index) + "" }):c.command)+'</span><small>'+esc(panels[c.panel]||c.panel)+(c.visible==="false"?tr(" · скрыта"):"")+'</small></button>').join("") || `<p>${esc(tr("Нет команд"))}</p>`;
  } else {
    const html = item(t.doc.nodes[0],0,false);
    yield { host: outline, rows: incremental ? html.split(/(?=<div class="elementLine")/) : [html] };
  }
  outline.scrollTop = scroll;
  outline.onclick = e => {
    const button = e.target.closest("button");
    if (!button) return;
    const {ref,fold} = button.dataset;
    if (fold) {
      if (t.collapsed.has(fold)) t.collapsed.delete(fold);
      else t.collapsed.add(fold);
      paintOutline(t);
    } else if (ref) selectItem(t,ref,true,e.detail === 2,e);
  };
  if (focus) outline.querySelector(".picked")?.scrollIntoView({block:"nearest"});
}
// Флажок получают типы, которые встречаются в списках сохранения выгрузок 1С. Динамические списки,
// документы, наборы записей, оформление, колонки таблиц и стандартные реквизиты там не встречаются.
const savedType = /^(Строка|Число|Булево|Дата|Время|Дата и время|УникальныйИдентификатор|СписокЗначений|ТаблицаЗначений|ДеревоЗначений|СтандартныйПериод|СтандартнаяДатаНачала|Произвольный|[^., ]+Ссылка(\.[^., ]+)?|(ОпределяемыйТип|Характеристика)\.[^., ]+)$/;
function canSaveField(type) {
  return type.replace(/ \([^)]*\)/g, "").split(", ").every(part => savedType.test(part));
}
function toggleSavedField(t, root, path, checked) {
  const prop = root.props.find(p => p.savedFields);
  const before = valueOfProp(t, prop);
  const inside = field => field === path || field.startsWith(path + ".");
  const lines = value => value ? value.split("\n") : [];
  const stored = lines(prop.value);
  let fields = lines(before);
  if (checked) {
    // Повторная установка возвращает вложенные пути из файла, строки файла остаются на своих местах.
    const wanted = new Set([...fields, path, ...stored.filter(inside)]);
    fields = stored.filter(field => wanted.has(field));
    for (const added of wanted) {
      if (stored.includes(added)) continue;
      // Конфигуратор хранит пути по возрастанию.
      const index = fields.findIndex(field => field > added);
      fields.splice(index < 0 ? fields.length : index, 0, added);
    }
  } else fields = fields.filter(field => !inside(field));
  const after = fields.join("\n");
  t.history.push({ ref: root.id, id: prop.id, before, after });
  t.redo = [];
  applyValue(t, prop, after);
  mark(t);
  paintOutline(t);
  if (t.ref === root.id && !t.panelClosed) paintPalette(t);
}
function attributeActions(t, node, member) {
  const column = node?.kind === "Column";
  const root = column ? t.byId.get(node.parent) : node;
  const table = root?.props.some(p => p.canAddColumn);
  const section = member?.kind === "TabularSection" && t.doc.formPaths?.[member.path]?.kind === "Table";
  const local = !member && (root?.kind === "AdditionalColumns" || root?.kind === "Attribute" && root.parent === "0");
  const writable = (local || section) && node.support && root.support && t.support && t.doc.formPaths && !t.previewing;
  const path = column ? root.name + "." + node.name : node?.name;
  const bound = local && t.doc.nodes.find(n => n.orderGroup && !t.removed.includes(n.id) && formProp(t,n,"DataPath") === path);
  const target = member?.field?.listField || member?.field?.composerParent ? null : member?.field || (local && !column && formAttributeSource(t, root));
  const typeLink = local && node.props.find(p => p.key === "Type" && p.target);
  const properties = () => {
    selectItem(t, member?.parent || node.id, false, true, undefined, member);
    $("filterProps").focus();
  };
  function go() {
    if (target) openFormSource(target).catch(err => status(err.message, true));
    else if (bound) selectItem(t, bound.id);
    else if (typeLink) bindingAction(t, typeLink)();
    else properties();
  }
  if (!member?.field && member?.extensionOrigin === "source") {
    const main = formProp(t, member, "MainAttribute") === "true";
    const disabled = !t.support || t.dirty || t.previewing || t.saving;
    const borrow = mode => projects.borrowFormAttribute(t, member.name, mode)
      .catch(err => status(err.message, true));
    return [
      [tr("Заимствовать"), "file-plus", disabled, () => borrow(main ? "Form" : ""), "Alt+Shift+F2"],
      ...(main ? [[tr("Заимствовать со всеми реквизитами объекта"), "list-tree", disabled, () => borrow("All")]] : []),
      [tr("Свойства"), "sliders-horizontal", false, properties, "Alt+Enter"],
    ];
  }
  const remove = () => formElementsDraft.removeAttribute(t, { name: node.name, table: column ? root.name : undefined })
    .catch(err => status(err.message, true));
  return [
    [tr("Добавить реквизит"), "plus", $("addFormAttribute").disabled, () => metadataTools.add(t, "Attribute")],
    [tr("Добавить динамический список…"), "plus", $("addFormAttribute").disabled || !!t.previewing, () => formList.create(t)],
    [tr("Добавить колонку реквизита"), "plus", !writable || !(table || section), () => metadataTools.addFormColumn(t, section ? {name: member.path} : root)],
    local && formList.settings(t, node)
      ? [tr("Настройки списка…"), "pencil", !writable, () => formList.open(t, node), "F2"]
      : [tr("Изменить"), "pencil", !local || !metadataTools.editableType(t, node), () => metadataTools.changeType(t, node), "F2"],
    [tr("Удалить"), "trash-2", !local || !writable || (column && !table) || !!bound || formProp(t,node,"MainAttribute") === "true", remove, "Alt+Shift+Del"],
    [tr("Перейти к реквизиту"), "arrow-up-right", !node, go, "F12"],
    [tr("Свойства"), "sliders-horizontal", !node, properties, "Alt+Enter"],
  ];
}

function* formDataRows(t, groups, focus) {
  // Повторная отрисовка одного списка: обновление ветки владельца и раскрытие ссылочных полей.
  const refresh = () => {
    const restore = window.rememberRowFocus(t);
    paintPanelRows(formDataRows(t, groups, false));
    restore?.();
  };
  const host = $("formData");
  const top = host.scrollTop;
  const tab = t.dataPane;
  const attr = tab==="Реквизиты";
  const cmd = tab==="Команды";
  const q = normalized(t.dataQuery);
  paneTabs("dataTabs", tab);
  $("dataTitle").textContent = tr(tab);
  $("addFormAttribute").hidden = !attr;
  $("addFormAttribute").disabled = !t.support || !t.doc.formPaths;
  $("editFormAttribute").hidden = !attr;
  if (t.formMember && t.formMember.parent !== t.ref) t.formMember = null;
  $("editFormAttribute").disabled = !!t.formMember || !metadataTools.editableType(t, t.byId.get(t.ref));
  $("editFormAttribute").onclick = () => metadataTools.changeType(t, t.byId.get(t.ref));
  $("dataFilter").value = t.dataQuery || "";
  const entries = (groups.get("0")?.get(tab) || []).filter(n => !attr || n.kind === "Attribute");
  if (attr) entries.push(...(t.doc.baseFormAttributes || []));
  else entries.push(...(t.doc.baseFormMembers || []).filter(n => n.kind === (cmd ? "Command" : "Parameter")));
  // Обновление ветки владельца меняет только поля связанных реквизитов.
  // Замена строк дерева под мышью прерывает перенос.
  host.refreshSource = source => {
    if (attr && entries.some(n => formAttributeSource(t, n) === source)) refresh();
  };
  const main = n => formProp(t,n,"MainAttribute")==="true";
  const listed = attr && formProp(t,t.doc.nodes[0],"SaveDataInSettings") === "UseList";
  entries.sort((a,b)=>Number(main(b))-Number(main(a)) || a.name.localeCompare(b.name,"ru"));
  const members = new Map();
  const composer = new Map();
  if (attr) {
    for (const [key, info] of Object.entries(t.doc.formPaths || {})) {
      const parent = info.composerParent;
      if (!parent) continue;
      if (!composer.has(parent)) composer.set(parent, []);
      composer.get(parent).push({kind: info.table ? "Column" : "Attribute", label: info.title,
        dataName: key.split(".").at(-1), dataType: info.composerType || info.dataType,
        owner: t.path, composerParent: parent});
    }
  }
  if (!attr) t.fieldSelection = null;
  let current = t.formMember?.id || t.ref;
  let selected = t.fieldSelection?.ids || new Set([current]);
  const loading = new Set();
  function savedCell(n, depth, path, root, type) {
    const prop = root.props.find(p => p.key === "Save");
    const fields = prop ? valueOfProp(t, prop).split("\n") : [];
    const checked = fields.includes(path);
    const nested = fields.filter(field => field.startsWith(path + "."));
    const rootType = depth ? formProp(t,root,"Type") : "";
    const suitable = canSaveField(type) && (!depth || (depth === 1 && n.owner &&
      !["StandardAttribute","TabularSection"].includes(n.kind) && /Объект\.|МенеджерЗаписи\./.test(rootType)));
    const partial = !checked && nested.length && (suitable || depth || !formAttributeSource(t,n));
    if (!suitable && !checked && !partial) return '<span class="saved"></span>';
    const available = t.support && root.support && prop?.savedFields && (suitable || checked) &&
      (!depth || !borrowedForm(t) || Object.hasOwn(t.doc.formPaths || {},path));
    const hint = tr("Сохранение · {path}{value}", { path: (path) + "", value: (nested.length ? tr(" · Вложенные поля — {value}", { value: (nested.join(", ")) + "" }) : "") + "" });
    return '<span class="saved"><input type="checkbox" data-saved="'+esc(path)+'" data-root="'+esc(root.id)+'"'+
      (checked?" checked":"")+(partial?' data-partial':"")+(available?"":" disabled")+
      ' title="'+esc(hint)+'" aria-label="'+esc(tr("Сохранение · {path}", { path: (path) + "" }))+'"></span>';
  }
  function row(n, depth=0, prefix="", root=n) {
    const fromOwner = !!n.owner;
    const get = key => fromOwner ? "" : formProp(t,n,key);
    const name = fromOwner ? n.label : n.name;
    const path = prefix ? prefix+"."+(n.dataName || name) : name;
    const id = fromOwner ? "owner-" + root.id + "-" + path : n.id;
    const type = cmd ? get("Action") : n.dataType || get("Type") || (n.kind==="TabularSection"?tr.mark("Табличная часть"):tr.mark("Произвольный"));
    const title = get("Title") || n.synonym || "";
    const primary = !fromOwner && main(n);
    const inherited = n.extensionOrigin === "source";
    const standard = owner => root.objectSource ? [] : formStandardFields(t, path, owner);
    const columns = id => groups.get(id)?.get("Колонки") || [];
    const subs = fromOwner ? [...formObjectFields(n, true)] : columns(n.id).filter(c => c.kind !== "AdditionalColumns");
    if (composer.has(path)) subs.push(...composer.get(path));
    if (fromOwner && n.kind === "TabularSection") {
      subs.unshift(...standard(n.owner));
      const extra = columns(root.id).find(c => c.kind === "AdditionalColumns" && c.name === path);
      if (extra) subs.push(...columns(extra.id));
    }
    if (fromOwner) {
      const props = [["Name", tr("Имя"), name], ["Title", tr("Заголовок"), title], ["Type", tr("Тип"), type]]
        .map(([key,label,value]) => ({ id: id+"@"+key, key, label, value, kind:"readonly", group:tr.mark("Основные") }));
      members.set(id, { id, parent:root.extensionOrigin === "source" ? root.parent : root.id,
        field:n, kind:n.kind, name, path, props, support:0, extensionOrigin:n.extensionOrigin });
    } else {
      if (inherited) members.set(id, {...n, path});
      if (attr && !depth) {
        const source = formAttributeSource(t,n);
        if (source && !source.children) loading.add(source);
        if (formList.settings(t, n)) subs.push(...formList.fields(t, n));
        if (source) subs.push(...standard(source.path));
        subs.push(...formObjectFields(source, true));
      }
    }
    const open = !!q || t.openFields.has(path);
    if (n.lazy && t.openFields.has(path)) {
      const doc = t.doc;
      // 多次重绘可等待同一个请求。只更新仍在显示的属性面板，保留元素树和预览。
      const currentRows = () => active === t && t.doc === doc && host.firstChild === head && t.openFields.has(path);
      formList.expand(t, path).then(fields => {
        if (fields && currentRows()) refresh();
      }).catch(error => {
        if (!currentRows()) return;
        t.openFields.delete(path);
        status(error.message, true);
        refresh();
      });
    }
    const inner = open || t.changedFormOnly ? subs.map(c=>row(c,depth+1,path,root)).join("") : "";
    if (t.changedFormOnly && !inner && !changedFormNode(t,n)) return "";
    if (!inner && q && !normalized([name,type,title].join(" ")).includes(q)) return "";
    const arrow = (t.changedFormOnly ? inner : subs.length || n.lazy) ? '<button class="twist" data-expand="'+esc(path)+'" aria-expanded="'+open+'" title="'+(open?tr("Свернуть"):tr("Развернуть"))+'">'+icon(open?"chevron-down":"chevron-right")+'</button>' : '<i></i>';
    const used = get("UseAlways")==="true" || t.doc.layout.always?.includes(path);
    const canToggle = n.listField && t.support && root.support && root.extensionOrigin !== "source" &&
      Array.isArray(t.doc.layout.listSources?.[root.name]?.sections?.always);
    const usage = canToggle
      ? `<input type="checkbox" data-always="${esc(path)}" data-root="${esc(root.id)}" ${used ? "checked" : ""}
          aria-label="${esc(tr("Использовать всегда"))} · ${esc(path)}">`
      : used ? "☑" : /^(Строка|ФорматированнаяСтрока|Число)/.test(type) ? "▫" : "";
    const short = type.replace(/ \([0-9, ]+\)| \(неограниченная\)/g, "");
    const english = !cmd && document.documentElement.lang === "en";
    const translateType = value => value.replace(/(^|, )([^,(.]+?)(?= \(|, |\.|$)/g,
      (_, separator, kind) => separator + tr(kind));
    const text = english ? translateType(short) : short;
    const tooltip = english ? translateType(type).replaceAll(" (неограниченная)", " (" + tr("неограниченная") + ")") : type;
    const kinds = t.doc.formPaths?.[path]?.kinds;
    const drag = attr && t.support && !n.listFolder && (!kinds || Object.keys(kinds).length) && ((fromOwner && !borrowedForm(t)) || Object.hasOwn(t.doc.formPaths || {},path) || Object.hasOwn(t.doc.mainPaths || {},path))
      ? ' draggable="true" data-form-path="'+esc(path)+'"' : attr ? ' data-unavailable="'+esc(path)+'"' : '';
    const hint = [title || name, formOrigin(n)].filter(Boolean).join(" · ");
    return '<div'+drag+' class="dataRow '+(inherited ? "inheritedField " : "")+(selected.has(id)?"picked ":"")+(primary?"mainAttribute":"")+'" style="--level:'+depth+'">'+
      '<div>'+arrow+'<button data-field="'+esc(id)+'" title="'+esc(hint)+'">'+formNodeIcon(t,n)+'<span>'+esc(name)+'</span></button></div>'+
      (attr?'<span class="usage">'+usage+'</span>':"")+
      (listed?savedCell(n,depth,path,root,type):"")+
      (cmd && !inherited && t.doc.bindingInfo ? '<div data-action-ref="'+esc(id)+'">'+
        (type ? '<button class="formActionLink" data-handler="'+esc(type)+`" title="${esc(tr("Открыть обработчик · {handler}", { handler: type }))}`+'"><span>'+esc(type)+'</span>'+icon("arrow-up-right")+'</button>' : "") + '</div>' :
      '<span title="'+esc(tooltip)+'">'+esc(primary?"("+text+")":text)+'</span>')+'</div>'+(open ? inner : "");
  }
  host.classList.toggle("attributeList",attr);
  host.classList.toggle("withSaved",listed);
  const heading = '<div class="dataRow dataHead"><span>'+(attr?tr("Реквизит"):cmd?tr("Команда"):tr("Параметр"))+'</span>'+
    (attr?`<span>${esc(tr("Использовать всегда"))}</span>`:"")+(listed?`<span>${esc(tr("Сохранение"))}</span>`:"")+'<span>'+(cmd?tr("Действие"):tr("Тип"))+'</span></div>';
  const rows = entries.map(n=>row(n)).filter(Boolean);
  if (!rows.length) rows.push('<p>'+(q?tr("Ничего не найдено"):tr("Нет записей"))+'</p>');
  yield { host, rows: [heading, ...rows] };
  columnWidths.grid(host.querySelector(".dataHead"));
  for (const box of host.querySelectorAll("[data-partial]")) box.indeterminate = true;
  if (loading.size && t.loadingAttributeSources !== t.doc) {
    const doc = t.doc;
    t.loadingAttributeSources = doc;
    Promise.all([...loading].map(source => bslContext.expandMetadata(source))).then(() => {
      if (active !== t || t.doc !== doc) return;
      const restore = window.rememberRowFocus(t);
      paintOutline(t);
      paintForm(t);
      restore?.();
    }).catch(err => {
      if (active === t && t.doc === doc) status(err.message,true);
    }).finally(() => {
      if (t.loadingAttributeSources === doc) t.loadingAttributeSources = null;
    });
  }
  formBindings.commands(t,host);
  for (const box of host.querySelectorAll("[data-action-ref]"))
    formBindings.actionField(t, t.byId.get(box.dataset.actionRef), box);
  host.scrollTop=top;
  const fields = new Map(Array.from(host.querySelectorAll("[data-field]"), el => [el.dataset.field, el]));
  const visible = [...fields.keys()];
  function syncSelection() {
    if (!t.fieldSelection) return;
    for (const id of selected) if (!fields.has(id)) selected.delete(id);
    if (host.querySelector(".picked[data-form-path]")) {
      for (const row of host.querySelectorAll(".picked[data-unavailable]")) row.draggable = true;
    }
  }
  syncSelection();
  // Обработчики клавиатуры и мыши читают тот же диапазон, что показан в списке.
  const head = host.firstChild;
  dataSelections.set(t.doc, (previous, line, focusData) => {
    if (!attr || t.dataPane !== tab || q !== normalized(t.dataQuery) || previous !== current ||
        host.firstChild !== head) return false;
    const next = t.formMember?.id || t.ref;
    if (!line && !fields.has(next)) return false;
    for (const id of selected) {
      const row = fields.get(id)?.closest(".dataRow");
      row?.classList.remove("picked");
      if (row?.hasAttribute("data-unavailable")) row.removeAttribute("draggable");
    }
    current = next;
    selected = t.fieldSelection?.ids || new Set([current]);
    for (const id of selected) fields.get(id)?.closest(".dataRow").classList.add("picked");
    syncSelection();
    $("editFormAttribute").disabled = !!t.formMember || !metadataTools.editableType(t, t.byId.get(t.ref));
    if (!line && focusData) fields.get(current)?.scrollIntoView({block:"nearest"});
    return true;
  });
  if (focus) fields.get(current)?.scrollIntoView({block:"nearest"});
  const rowId = e => e.target.closest(".dataRow")?.querySelector("[data-field]")?.dataset.field;
  function pick(e, id, inspect, all = false) {
    const member = members.get(id);
    let selection = null;
    if (attr && inspect) {
      const anchor = t.fieldSelection?.anchor || current;
      const ids = all ? new Set(visible) : formSelection.extend(
        new Set([...selected].filter(key => fields.has(key))), id, anchor, visible, e);
      selection = { ids, anchor: e.shiftKey && fields.has(anchor) ? anchor : id };
    }
    selectItem(t, member?.parent || id, false, inspect, e, member, selection);
    const button = host.querySelector('[data-field="' + CSS.escape(id) + '"]');
    button?.focus({preventScroll:true});
    if (e.type === "keydown") button?.scrollIntoView({block:"nearest"});
  }
  const actionsFor = (node, member) => cmd ? formBindings.commandActions(t, member ? null : node) : attributeActions(t, node, member);
  host.oncontextmenu = attr || cmd ? e => {
    if (active !== t || t.saving) return;
    e.preventDefault();
    const id = rowId(e);
    if (id) pick(e,id,false);
    const member = members.get(id);
    const actions = actionsFor(t.byId.get(member?.parent || id), member);
    formRemoval.showMenu(t, e, add => actions.forEach(args => add(...args)));
  } : null;
  host.onkeydown = attr || cmd ? e => {
    if (active !== t || t.saving || !e.target.closest("[data-field]")) return;
    const id = rowId(e);
    if (attr && (e.ctrlKey || e.metaKey) && !e.altKey && e.code === "KeyA") {
      e.preventDefault();
      return pick(e, id, true, true);
    }
    // У реквизита формы нет своего копирования: пустое копирование страницы забирает
    // буфер обмена, и скопированные элементы пропадают. Выделенный текст копируется как обычно.
    // Панель может лежать в окне своего документа, поэтому выделение берём у него.
    if (attr && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.code === "KeyC" &&
        !host.ownerDocument.getSelection()?.toString()) {
      e.preventDefault();
      return;
    }
    if (!e.altKey && (e.shiftKey || !(e.ctrlKey || e.metaKey)) && ["ArrowUp", "ArrowDown"].includes(e.key)) {
      e.preventDefault();
      const next = visible[visible.indexOf(id) + (e.key === "ArrowUp" ? -1 : 1)];
      if (next) pick(e, next, true);
      return;
    }
    if (e.repeat) return;
    const key = e.altKey && e.shiftKey && e.key === "Delete" ? "Alt+Shift+Del"
      : e.altKey && e.key === "Enter" ? "Alt+Enter" : e.key;
    const shortcut = e.altKey && e.shiftKey && e.key === "F2" ? "Alt+Shift+F2" : key;
    if (!["Alt+Shift+Del","Alt+Enter","F2","F12","Alt+Shift+F2"].includes(shortcut)) return;
    e.preventDefault();
    $("context").hidden = true;
    pick(e, rowId(e), false);
    const action = actionsFor(t.byId.get(t.ref), t.formMember).find(item => item[4] === shortcut);
    if (action && !action[2]) action[3]();
  } : null;
  host.onchange = e => {
    const box = e.target.closest("[data-saved], [data-always]");
    if (!box) return;
    if (active !== t || t.saving || t.previewing) {
      box.checked = !box.checked;
      return;
    }
    const {saved, root, always} = box.dataset;
    if (always) {
      const name = t.byId.get(root).name;
      const paths = new Set(t.doc.layout.listSources[name].sections.always);
      if (box.checked) paths.add(always);
      else paths.delete(always);
      formElementsDraft.changeList(t, { name, sections: { always: [...paths] } }).catch(err => {
        box.checked = !box.checked;
        status(err.message, true);
      });
      return;
    }
    toggleSavedField(t, t.byId.get(root), saved, box.checked);
    [...host.querySelectorAll("[data-saved]")].find(item => item.dataset.saved === saved)?.focus({preventScroll:true});
  };
  host.onclick = e => {
    if (e.target.closest("[data-saved], [data-always]")) return;
    const handler=e.target.closest("[data-handler]")?.dataset.handler;
    if(handler) return openHandler(t,handler,true);
    if (e.target.closest(".commandAction")) return;
    const key = e.target.closest("[data-expand]")?.dataset.expand;
    if (key) {
      if (t.openFields.has(key)) t.openFields.delete(key);
      else t.openFields.add(key);
      refresh();
      return;
    }
    const id = rowId(e);
    if (!id) return;
    const node = members.get(id) || t.byId.get(id);
    if (e.detail === 2 && cmd && node?.kind === "Command" && formProp(t, node, "Action")) {
      openHandler(t, formProp(t, node, "Action"), true);
    } else if (e.detail === 2 && formList.settings(t, node)) {
      formList.open(t, node);
    } else if (e.detail === 2 && metadataTools.editableType(t, t.byId.get(id))) {
      // 第一次选择会重建行，浏览器可能不再向原节点发送 dblclick。
      metadataTools.changeType(t, t.byId.get(id));
    } else pick(e,id,attr || cmd || members.has(id));
  };
}
// Selecting another visible control changes neither the tree rows nor the data panel.
// A filtered or collapsed branch still needs the normal rebuild to reveal its target.
const renderedForms = new WeakMap();
const dataSelections = new WeakMap();
function scheduleFormEdit(t, node, prop) {
  window.formCoreBridge.invalidate(t);
  const sizeEdit = prop.kind === "number" && ["Width", "Height"].includes(prop.key);
  // Mark each changed row even when the next edit supersedes the pending render.
  if (t.panelWork || !sizeEdit || !updateFormSizeMarker(t, node)) {
    t.panelWork?.abort();
    t.pendingOutline = true;
  }
  const redraw = () => {
    if (active !== t) return;
    const restore = t.pendingOutline ? window.rememberRowFocus(t) : null;
    if (t.pendingOutline) paintOutline(t);
    paintForm(t);
    restore?.();
  };
  if (sizeEdit) t.previewTimer = setTimeout(redraw, 120);
  else if (["text", "multiline"].includes(prop.kind)) t.previewTimer = setTimeout(redraw, 300);
  else t.frame = requestAnimationFrame(redraw);
}
function updateFormSizeMarker(t, node) {
  if (t.changedFormOnly || t.leftPane !== "elements" || renderedForms.get(t.doc) !== $("outline").firstElementChild)
    return false;
  const line = $("outline").querySelector('[data-ref="' + CSS.escape(node.id) + '"]');
  if (!line) return false;
  line.classList.toggle("modified", changedFormNode(t, node));
  updateFormActions(t);
  return true;
}
function moveFormSelection(t, previous, focus) {
  if (!previous || renderedForms.get(t.doc) !== $("outline").firstElementChild || t.leftPane !== "elements" ||
      t.pendingOutline || t.changedFormOnly || t.outlineQuery) return false;
  const outline = $("outline");
  const selected = outline.querySelectorAll(".picked");
  const current = !t.formMember && outline.querySelector('[data-ref="' + CSS.escape(t.ref) + '"]');
  if (t.dataPane === "Реквизиты") {
    if (!dataSelections.get(t.doc)?.(previous, current, focus)) return false;
  } else if (!current || ![...selected].some(el => el.dataset.ref === previous)) return false;
  for (const el of selected) el.classList.remove("picked");
  if (!current) return true;
  current.classList.add("picked");
  if (t.multi) {
    for (const el of outline.querySelectorAll("[data-ref]"))
      if (t.multi.has(el.dataset.ref)) el.classList.add("picked");
  }
  current.scrollIntoView({block:"nearest"});
  return true;
}
window.paintFormPanels = (t,groups,lineage,focus,previous) => {
  updateFormActions(t);
  t.openFields ??= new Set();
  t.leftPane ??= "elements";
  t.dataPane ??= "Реквизиты";
  t.panelWork?.abort();
  if (moveFormSelection(t, previous, focus)) return;
  const elements = formElements(t, groups, lineage, focus, t.firstPanels);
  const data = formDataRows(t, groups, focus);
  const finish = () => {
    formDrag.prepare(t);
    t.pendingOutline = false;
    renderedForms.set(t.doc, $("outline").firstElementChild);
  };
  if (t.firstPanels) {
    delete t.firstPanels;
    t.panelsReady = formOpening.panels(t, elements, data, finish);
    return;
  }
  paintPanelRows(elements);
  paintPanelRows(data);
  finish();
};
for (const id of ["elementTabs","dataTabs"]) {
  $(id).onclick = e => {
    const pane = e.target.closest("[data-pane]")?.dataset.pane;
    if (!pane || active?.mode!=="form" || !active.ready) return;
    if (id==="elementTabs") {
      active.leftPane=pane;
      active.outlineQuery=$("filterOutline").value="";
    } else {
      active.dataPane=pane;
      active.dataQuery="";
      $("formData").scrollTop=0;
    }
    paintOutline(active);
  };
}
$("dataFilter").oninput = () => {
  active.dataQuery=$("dataFilter").value;
  paintOutline(active);
};
const formLook = $("formLook");
formLook.value = document.documentElement.dataset.formLook || "auto";
let savingLook = Promise.resolve();
formLook.onchange = () => {
  const value = formLook.value;
  if (active?.mode === "form" && active.ready) paintForm(active);
  savingLook = savingLook.then(() => projects.post({ formLook: value }, "form-look"))
    .catch(error => status(tr("Не удалось сохранить вид формы. {message}", { message: (error.message) + "" }), true));
};
function previewLook(layout) {
  const legacy = layout.previewInterface === "legacy";
  const auto = legacy ? "taxi" : layout.previewInterface || "taxi";
  const choice = formLook.querySelector('[value="' + auto + '"]');
  formLook.options[0].text = tr("Авто: {text}", { text: (choice.text) + "" });
  formLook.title = legacy && formLook.value === "auto"
    ? tr("Вместо интерфейса 8.2 показано Такси") : tr("Вид формы для всей рабочей области");
  return formLook.value === "auto" ? auto : formLook.value;
}

// 打开属性面板会缩小预览区，浮层必须跟随可用空间调整。
let previewWidth = 0, previewHeight = 0, fitTimer;
new ResizeObserver(([entry]) => {
  const pane = $("preview").firstElementChild;
  clearTimeout(fitTimer);
  if (pane?.resizePreview) {
    const { width, height } = entry.contentRect;
    pane.resizePreview(Math.round(width), Math.round(height));
  } else if (pane?.fitPages) {
    const timer = setTimeout(async () => {
      if (panelDock.resizing) await panelDock.resizing;
      if (timer === fitTimer && pane === $("preview").firstElementChild) fitFallbackPreview(pane);
    }, 160);
    fitTimer = timer;
  }
}).observe($("preview"));

function fitFallbackPreview(pane) {
  const width = $("preview").clientWidth;
  const height = $("preview").clientHeight;
  if (width && height && (width !== previewWidth || height !== previewHeight) && pane?.fitPages) {
    // The selected command can move to the menu or back: keep it in sight.
    const selected = pane.querySelector(".controlSelected")?.parentElement;
    const menu = selected?.closest(".moreCommands");
    const open = menu?.open;
    if (menu) menu.open = false;
    pane.fitPages(true);
    const next = selected && pane.querySelector(".controlSelected").parentElement.closest(".moreCommands");
    if (next) next.open = open ?? true;
  }
  previewWidth = width;
  previewHeight = height;
  pane.fitGroups?.();
}
$("preview").onclick = (e) => {
  const c = e.target.closest("[data-control]");
  if (c && active?.byId?.has(c.dataset.control)) selectItem(active, c.dataset.control, false, true, e);
};
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || active?.mode !== "form" || document.querySelector("dialog[open]")) return;
  if ($("preview").firstElementChild?.closeGroup?.()) event.preventDefault();
});
$("formProperties").onclick=()=>$("panelToggle").click();
for(const id of ["outline","formData"]) $(id).ondblclick = e=>{
  if (e.target.closest("[data-saved],.commandAction")) return;
  const row = e.target.closest(id === "formData" ? ".dataRow" : "[data-ref]");
  const ref = id === "formData" ? row?.querySelector("[data-field]")?.dataset.field : row?.dataset.ref;
  const target = active?.byId?.get(ref);
  if (target && !e.target.closest("[data-expand]") && metadataTools.editableType(active, target) &&
      !document.querySelector("dialog[open]")) {
    metadataTools.changeType(active, target);
    return;
  }
  if (active.mode==="form" && active.panelClosed && e.target.closest("[data-ref],[data-field]")) $("panelToggle").click();
};
