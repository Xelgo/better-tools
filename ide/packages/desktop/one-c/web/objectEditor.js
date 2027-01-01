// Page selection belongs to the open document. Fields are projections of its draft.
const objectRelations = {
  "Функциональные опции": "FunctionalOption",
  "Последовательности": "Sequence",
  "Журналы": "DocumentJournal",
  "Регистраторы": "Document",
  "Права": "Role",
  "Обмен данными": "ExchangePlan",
};

function objectGroup(parent, title) {
  const group = document.createElement("div");
  group.className = "objectGroup";
  const heading = document.createElement("h3");
  heading.textContent = tr(title);
  group.append(heading);
  parent.append(group);
  return group;
}

function objectLink(parent, label, detail, action, symbol) {
  const row = document.createElement(action ? "button" : "div");
  row.className = "objectLink";
  row.innerHTML = icon(symbol || "file-text") + "<span>" + esc(label) + "</span>" +
    (detail ? "<small>" + esc(detail) + "</small>" : "") + (action ? icon("arrow-up-right") : "");
  if (action) row.onclick = action;
  parent.append(row);
  return row;
}

function objectNote(parent, text) {
  const note = document.createElement("p");
  note.textContent = text;
  parent.append(note);
  return note;
}

function objectReferences(group, items, kind, unlink) {
  for (const [index, item] of items.entries()) {
    const action = item.target
      ? () => window.openReference(item.target).catch(e => status(e.message, true))
      : null;
    const row = unlink ? document.createElement("div") : group;
    objectLink(row, item.name, item.detail, action, { kind: kind || item.name.split(".")[0] });
    if (unlink) {
      row.className = "documentLink";
      const remove = document.createElement("button");
      remove.title = tr("Убрать связь");
      remove.setAttribute("aria-label", tr("Убрать связь с {name}", { name: item.name }));
      remove.innerHTML = icon("x");
      remove.onclick = () => unlink(index);
      row.onkeydown = e => {
        if (e.key !== "Delete" || e.repeat) return;
        e.preventDefault();
        e.stopPropagation();
        remove.click();
      };
      row.append(remove);
      group.append(row);
    }
  }
  if (!items.length) objectNote(group, tr("В выгрузке нет связанных объектов"));
}

async function objectMemberships(t, parent, page) {
  const kind = objectRelations[page];
  const group = objectGroup(parent, page === "Права" ? tr("Явно заданные права ролей") : page);
  const loading = objectNote(group, tr("Загрузка…"));
  try {
    const result = await api("relations/" + kind, t.path);
    if (!group.isConnected || active !== t) return;
    loading.remove();
    if (kind==="Role") roleEditor.links(t, group, result.items);
    else objectReferences(group, result.items, kind);
    if (result.missing) objectNote(group, tr("В выгрузке отсутствует файлов: {missing}", { missing: (result.missing) + "" }));
    if (result.damaged?.length) objectNote(group, tr("Не удалось прочитать документы: {names}", { names: result.damaged.join(", ") }));
  } catch (err) {
    loading.textContent = err.message;
  }
}

function objectFields(t, parent, title, keys, node = t.doc.nodes[0]) {
  const fields = keys.split(" ").flatMap(key => node.props.filter(p => p.key === key));
  if (!fields.length) return;
  const group = objectGroup(parent, title);
  for (const p of fields) group.append(propertyRow(t, node, p, true));
  return group;
}

window.objectHandlerField = function objectHandlerField(t, node, p, field) {
  if (p.referenceKind && !field.disabled) {
    const items = projects.group(p.referenceKind, t.n);
    if (!items.length) return field;
    const box = document.createElement("div"), picker = document.createElement("select");
    box.className = "rootReferences";
    const title = p.referenceKind === "Role" ? tr("Добавить роль") : tr("Добавить общий макет");
    picker.setAttribute("aria-label", title + " · " + p.label);
    picker.add(new Option(title + "…", ""));
    for (const item of items) picker.add(new Option(item.label, p.referenceKind + "." + item.label));
    picker.onchange = () => {
      const selected = picker.value;
      picker.value = "";
      if (!selected || t.saving || active !== t || field.disabled) return;
      const values = field.value.split("\n").map(s => s.trim()).filter(Boolean);
      if (values.includes(selected)) return;
      field.value = [...values, selected].join("\n");
      field.dispatchEvent(new Event("input"));
    };
    box.append(field, picker);
    return box;
  }
  if (t.doc.schedule && p.key === "MethodName") return scheduledJobs.methodField(t, p, field);
  if (t.doc.subscriptionTypes && node.kind === "EventSubscription" && p.key === "Handler")
    return subscriptions.handlerField(t, node, p, field);
  const http = t.n.kind === "HTTPService" && node.kind === "Method" && p.key === "Handler";
  const service = t.n.kind === "WebService" && node.kind === "Operation" && p.key === "ProcedureName";
  if (!http && !service) return field;
  const box = document.createElement("div"), go = document.createElement("button");
  box.className = "formatProperty";
  field.placeholder = tr("Не задано");
  if (!field.disabled) field.title = tr("Для импорта в 1С укажите имя или нажмите стрелку для создания обработчика");
  go.title = tr("Перейти к обработчику или создать его");
  go.setAttribute("aria-label", go.title);
  go.innerHTML = icon("arrow-up-right");
  go.onclick = () => moduleEvents.openServiceHandler(t, p).catch(err => status(err.message, true));
  box.append(field, go);
  return box;
};

window.addModuleProperties = function addModuleProperties(t, props) {
  if (t.doc.schedule) props.splice(props.findIndex(p => p.key === "Key") + 1, 0, scheduledJobs.property(t));
  const key = {HTTPService: "RootURL", WebService: "Namespace"}[t.n.kind];
  const anchor = props.findIndex(p => p.key === key);
  const modules = (t.n.children || []).filter(child => child.kind === "bsl").map(child => ({
    kind: "readonly", id: child.path, key: "Module",
    label: child.path.endsWith("/Ext/Module.bsl") ? tr("Модуль") : child.label,
    value: tr("Открыть"), group: "Основные", target: child.path,
  }));
  props.splice(anchor < 0 ? props.length : anchor + 1, 0, ...modules);
};

window.updateObjectDependencies = function updateObjectDependencies(t) {
  if (t.n.kind === "DocumentNumerator") {
    const type = t.doc.nodes[0].props.find(p => p.key === "NumberType");
    // 数字编号不显示长度模式，切回字符串时仍使用草稿中的原值。
    const numeric = type && valueOfProp(t, type) === "Number";
    for (const row of document.querySelectorAll('.property[data-key="NumberAllowedLength"]')) row.hidden = numeric;
    return;
  }
  if (t.doc.picture) return pictureEditor.availability(t);
  if (t.doc.webService || t.n.kind === "HTTPService") {
    const reuse = t.doc.nodes[0].props.find(p => p.key === "ReuseSessions");
    const disabled = t.support === 0 || t.doc.nodes[0].support === 0 || (reuse && valueOfProp(t, reuse) === "DontUse");
    for (const el of document.querySelectorAll('.property[data-key="SessionMaxAge"] input')) el.disabled = !!disabled;
    return;
  }
  const history = t.doc.nodes[0].props.find(p => p.key === "DataHistory");
  if (!history || history.kind !== "choice") return;
  const disabled = t.support === 0 || valueOfProp(t, history) === "DontUse";
  for (const key of ["UpdateDataHistoryImmediatelyAfterWrite", "ExecuteAfterWriteDataHistoryVersionProcessing"]) {
    for (const el of document.querySelectorAll('.property[data-key="' + key + '"] input')) el.disabled = disabled;
  }
};

window.serviceTypeList = function serviceTypeList(t, row, field) {
  const list = document.createElement("datalist");
  list.id = field.id + "-types";
  field.setAttribute("list", list.id);
  field.title = field.value || tr("Имя типа (URI пространства имен)");
  row.append(list);
  const {references, types, standard} = t.doc.webService;
  const packages = t.doc.nodes[0].props.find(p => p.key === "XDTOPackages");
  const keys = packages ? valueOfProp(t, packages).split("\n") : [];
  const names = new Set([...standard, ...keys.map(key => references[key] ?? key)]);
  const add = (name, uri) => {
    const label = name + " (" + uri + ")";
    list.append(new Option(label, label));
  };
  for (const uri of names) {
    if (Object.hasOwn(types, uri)) {
      for (const name of types[uri]) add(name, uri);
      continue;
    }
    // Newly attached packages are absent from the saved service's type list.
    const ref = Object.keys(references).find(key => references[key] === uri);
    if (!ref) continue;
    const path = projects.forPath(t.path).project.prefix + "XDTOPackages/" + ref.split(".")[1] + "/Ext/Package.bin";
    api("document", path).then(({xdto}) => {
      if (!list.isConnected || active !== t || xdto.values.targetNamespace !== uri) return;
      for (const item of xdto.children) {
        if (["valueType", "objectType"].includes(item.kind) && item.values.name) add(item.values.name, uri);
      }
    }).catch(error => {
      if (list.isConnected && active === t) status(error.message, true);
    });
  }
};

function servicePackages(t, parent) {
  const group = objectFields(t, parent, tr("Схема данных"), "XDTOPackages");
  const area = group?.querySelector("textarea");
  const entries = Object.entries(t.doc.webService?.references || {});
  if (!area || area.disabled || !entries.length) return;
  const picker = document.createElement("select");
  picker.className = "servicePackages";
  picker.setAttribute("aria-label", tr("Добавить пакет XDTO из конфигурации"));
  picker.add(new Option(tr("Добавить пакет из конфигурации…"), ""));
  for (const [ref, uri] of entries) picker.add(new Option(ref.split(".")[1] + " · " + uri, uri));
  picker.onchange = () => {
    const uri = picker.value;
    picker.value = "";
    if (!uri || t.saving) return;
    if (!area.value.split("\n").some(s => s.trim() === uri)) {
      area.value = [area.value.trimEnd(), uri].filter(Boolean).join("\n");
      area.dispatchEvent(new Event("input"));
    }
    area.focus();
  };
  group.append(picker);
}

function objectMain(t, parent) {
  if (t.doc.picture) return pictureEditor.render(t, parent);
  const columns = document.createElement("div");
  columns.className = "objectColumns";
  const left = document.createElement("div"), right = document.createElement("div");
  columns.append(left, right);
  parent.append(columns);
  if (t.n.kind === "HTTPService") return httpServicePage(t, parent, left, right);
  if (t.n.kind === "Configuration") {
    columns.classList.add("configurationCard");
    const root = t.doc.nodes[0];
    for (const [side, titles] of [
      [left, ["Основные", tr.mark("Представление")]],
      [right, [tr.mark("Разработка"), tr.mark("Справочная информация"), tr.mark("Совместимость"), tr.mark("Функциональность мобильного приложения")]],
    ]) {
      for (const title of titles) {
        const props = root.props.filter(p => p.configuration && p.group === title);
        if (!props.length) continue;
        const group = objectGroup(side, title);
        if (title === "Функциональность мобильного приложения") {
          const details = document.createElement("details"), summary = document.createElement("summary");
          summary.textContent = tr(title);
          group.firstChild.remove();
          side.append(details);
          details.append(summary, group);
        }
        for (const p of props) group.append(propertyRow(t, root, p, true));
        if (title === "Основные" && !root.props.some(p => p.key === "ConfigurationExtensionPurpose")) {
          const general = projects.forPath(t.path)?.children.find(n => n.type === "General");
          for (const mod of general?.children || [])
            if (mod.kind === "bsl") objectLink(group, tr(mod.label), tr("Открыть"), () => choose(mod), mod);
        }
      }
    }
    return;
  }
  const fields = (side, title, keys) => objectFields(t, side, title, keys);
  fields(left, "Основные", "Name Synonym Comment");
  if (t.n.kind === "DocumentNumerator") {
    columns.classList.add("numeratorCard");
    right.remove();
    fields(left, "Данные", "NumberType NumberLength NumberAllowedLength NumberPeriodicity CheckUnique");
    return;
  }
  if (t.doc.schedule) {
    columns.classList.add("jobCard");
    right.remove();
    const run = fields(left, tr("Выполнение"), "MethodName Description Key");
    run.append(propertyRow(t, t.doc.nodes[0], scheduledJobs.property(t), true));
    for (const p of t.doc.nodes[0].props.filter(p => ["Use", "Predefined"].includes(p.key)))
      run.append(propertyRow(t, t.doc.nodes[0], p, true));
    fields(left, tr("Повторный запуск"), "RestartCountOnFailure RestartIntervalOnFailure");
    return;
  }
  if (t.n.kind === "FilterCriterion") {
    columns.classList.add("criterionCard");
    right.remove();
    fields(left, tr("Отбор"), "Type Content");
    const manager = t.n.children?.find(n => n.kind === "bsl" && /\/ManagerModule\.bsl$/i.test(n.path));
    if (manager) objectLink(left, tr(manager.label), tr("Открыть"), () => choose(manager), manager);
    fields(left, tr("Представление"), "UseStandardCommands DefaultForm ListPresentation ExtendedListPresentation Explanation");
    return;
  }
  if (t.n.kind === "WebService") {
    servicePackages(t, left);
    const publication = objectFields(t, right, tr("Публикация"), "Namespace DescriptorFileName");
    const mod = t.n.children?.find(c => c.kind === "bsl" && /\/Module\.bsl$/i.test(c.path));
    if (mod) objectLink(publication || right, tr("Модуль"), tr("Открыть"), () => choose(mod), mod);
    fields(right, tr("Сеансы"), "ReuseSessions SessionMaxAge");
    return;
  }
  const composition = t.n.children?.find(n => n.kind === "exchange");
  if (composition) objectLink(left, tr("Состав"), tr("Объекты и авторегистрация"), () => choose(composition), composition);
  if (t.n.kind === "CommonCommand") fields(right, tr("Командный интерфейс"), "Picture");
  if (t.n.kind === "Subsystem") {
    fields(right, tr("Командный интерфейс"), "IncludeInCommandInterface UseOneCommand Explanation Picture");
    return;
  }
  fields(left, tr("Представление"), "DefaultPresentation ObjectPresentation ExtendedObjectPresentation RecordPresentation ExtendedRecordPresentation ListPresentation ExtendedListPresentation Explanation");
  fields(left, tr("Прочее"), "DataLockFields DataLockControlMode FullTextSearch DataHistory UpdateDataHistoryImmediatelyAfterWrite ExecuteAfterWriteDataHistoryVersionProcessing IncludeHelpInContents");
  const help = t.n.children?.find(n => n.kind === "xml" && n.label === "Справка");
  if (help) objectLink(left, tr("Справочная информация"), tr("Открыть"), () => choose(help), "book-open");
  if (t.n.kind === "ExternalReport") {
    const main = t.doc.nodes[0].props.find(p => p.key === "MainDataCompositionSchema")?.value?.split(".").at(-1);
    const templates = t.n.children?.find(n => n.type === "Template")?.children || [];
    const schema = main && templates.find(n => n.label === main);
    const group = objectGroup(right, tr("Основная схема компоновки данных"));
    if (schema) objectLink(group, schema.label, tr("Открыть"), () => choose(schema), schema);
    else if (main) objectNote(group, main);
    else objectLink(group, tr("Создать схему…"), "", () => metadataTools.addMainSchema(t), "plus").disabled = !t.support;
  }
  if (t.n.kind === "Catalog" || t.n.kind === "ChartOfCharacteristicTypes") {
    fields(right, tr("Код и наименование"), "CodeType CodeLength CodeAllowedLength CodeSeries DescriptionLength Autonumbering CheckUnique");
    fields(right, tr("Иерархия"), "Hierarchical HierarchyType LimitLevelCount LevelCount FoldersOnTop Owners SubordinationUse");
  } else {
    fields(right, tr("Нумерация"), "NumberType NumberLength NumberAllowedLength Autonumbering CheckUnique NumberPeriodicity Numerator");
  }
  fields(right, tr("Поле ввода"), "QuickChoice ChoiceMode CreateOnInput InputByString SearchStringModeOnInputByString ChoiceDataGetModeOnInputByString FullTextSearchOnInputByString ChoiceHistoryOnInput");
  fields(right, tr("Настройки"), "RegisterType InformationRegisterPeriodicity WriteMode Periodicity Type RegisteredDocuments Documents Source Event Handler MethodName Location Task ChartOfAccounts ChartOfCalculationTypes RootURL Namespace LanguageCode Use DependenceOnCalculationTypes BaseCalculationTypes NameInDataSource TableDataType KeyFields Vendor Version CompatibilityMode Global Server ServerCall ClientManagedApplication ClientOrdinaryApplication ExternalConnection Privileged");
  if (!right.children.length) right.remove();
}

function objectForms(t, host, forms, canCreate) {
  const columns = document.createElement("div");
  columns.className = "formsColumns";
  host.append(columns);
  const left = objectGroup(columns, tr("Формы")), right = objectGroup(columns, tr("Основные формы"));
  left.id = "ownerForms";
  right.id = "mainForms";
  const root = t.doc.nodes[0], editable = !!t.support && !!t.doc.formSlots;
  const slots = t.doc.formSlots || [];
  const settings = t.structure?.forms || {};
  async function update(change) {
    if (!editable || t.saving || t.previewing || active !== t) return;
    columns.inert = true;
    try {
      t.previewing = metadataTools.editForms(t, {...settings, ...change});
      await t.previewing;
    } catch (err) {
      if (active === t) {
        window.renderObjectEditor(t);
        status(err.message, true);
      }
    } finally {
      t.previewing = null;
      columns.inert = false;
    }
  }
  function tool(parent, glyph, title, run) {
    const b = document.createElement("button");
    b.type = "button";
    b.title = title;
    b.setAttribute("aria-label", title);
    b.innerHTML = icon(glyph);
    b.onclick = run;
    parent.append(b);
    return b;
  }
  const rows = t.sortForms ? [...forms].sort((a,b) => a.label.localeCompare(b.label, "ru", {numeric:true})) : forms;
  const list = document.createElement("div");
  list.className = "ownerFormList";
  list.setAttribute("role","listbox");
  list.setAttribute("aria-label",tr("Формы"));
  left.append(list);
  const header = left.querySelector("h3");
  let index;
  function open(n) {
    if (!n) return;
    t.selectedForm = n.path;
    choose(n);
  }
  function move(step) {
    const names = forms.map(n => n.label);
    const other = index + step;
    if (t.sortForms || !rows[other]) return;
    [names[index], names[other]] = [names[other], names[index]];
    return update({order:names});
  }
  const add = tool(header,"file-plus",tr("Создать форму…"), () => metadataTools.add(t,"Form"));
  add.disabled = !editable || !canCreate;
  const remove = tool(header,"trash-2",tr("Удалить форму…"), () => attributeRemoval.fromTree(rows[index]));
  remove.className = "removeOwnerForm";
  const up = tool(header,"arrow-up",tr("Переместить вверх"), () => move(-1));
  const down = tool(header,"arrow-down",tr("Переместить вниз"), () => move(1));
  const sort = tool(header,"arrow-down-a-z",tr("По алфавиту"), () => {
    t.sortForms = !t.sortForms;
    window.renderObjectEditor(t);
  });
  sort.setAttribute("aria-pressed",String(!!t.sortForms));
  sort.disabled = rows.length < 2;
  const launch = tool(header,"external-link",tr("Открыть выбранную форму"), () => open(rows[index]));
  function select(i, focus = false) {
    index = i;
    const n = rows[i];
    t.selectedForm = n?.path;
    launch.disabled = !n;
    remove.disabled = !attributeRemoval.formAction(n);
    up.disabled = !editable || t.sortForms || i <= 0;
    down.disabled = !editable || t.sortForms || !rows[i+1];
    for (const [j, row] of Array.from(list.children).entries()) {
      row.setAttribute("aria-selected", String(j === i));
      row.tabIndex = j === i ? 0 : -1;
    }
    if (focus) list.children[i]?.focus();
    list.children[i]?.scrollIntoView({block:"nearest"});
  }
  rows.forEach((n,i) => {
    const row = document.createElement("button");
    row.setAttribute("role","option");
    row.title = tr("{label} · Двойной щелчок или Enter для открытия", { label: (n.label) + "" });
    row.innerHTML = projects.metadataIcon(n) + esc(n.label);
    row.onclick = () => select(i);
    row.oncontextmenu = e => projects.borrowMenu(e, n, () => select(i, true), [attributeRemoval.formAction(n)]);
    row.ondblclick = () => open(n);
    row.onkeydown = e => {
      if (projects.borrowShortcut(e, n)) return;
      if (e.key === "Enter") open(n);
      else if (e.key === "Delete" && !e.repeat) remove.click();
      else if (e.key === "ArrowUp" || e.key === "ArrowDown")
        select(Math.max(0,Math.min(rows.length-1,i+(e.key === "ArrowUp" ? -1 : 1))),true);
      else return;
      e.preventDefault();
    };
    list.append(row);
  });
  select(Math.max(0, rows.findIndex(n => n.path === t.selectedForm)));
  if (!rows.length) objectNote(list, tr("У объекта пока нет форм"));
  const titles = {
    DefaultObjectForm:tr("Основная форма объекта"), DefaultFolderForm:tr("Основная форма группы"),
    DefaultListForm:tr("Основная форма списка"), DefaultChoiceForm:tr("Основная форма выбора"),
    DefaultFolderChoiceForm:tr("Основная форма выбора группы"), DefaultForm:tr("Основная форма"),
    DefaultRecordForm:tr("Основная форма записи"), DefaultSaveForm:tr("Основная форма сохранения"),
    DefaultLoadForm:tr("Основная форма загрузки"),
  };
  for (const key of slots) {
    const prop = root.props.find(p => p.key === key);
    const name = prop?.value?.split(".").at(-1) || "";
    const chosen = forms.find(n => n.label === name);
    const row = document.createElement("div"), label = document.createElement("label");
    row.className = "formAssignment";
    row.dataset.key = key;
    row.classList.toggle("modified",Object.hasOwn(settings.defaults || {},key));
    label.textContent = titles[key] || prop?.label || key;
    const field = document.createElement("div"), picker = document.createElement("select");
    label.htmlFor = picker.id = "pick" + key;
    picker.title = name || tr("Выбрать форму");
    picker.add(new Option("", ""));
    for (const n of rows) picker.add(new Option(n.label, n.label));
    if (name && !chosen) picker.add(new Option(name,name));
    picker.value = name;
    picker.disabled = !editable || !rows.length;
    const assign = value => {
      picker.value = name;
      if (name !== value) return update({defaults:{...settings.defaults, [key]:value}});
    };
    picker.onchange = () => assign(picker.value);
    field.append(picker);
    field.insertAdjacentHTML("beforeend", icon("ellipsis","formPickerMark"));
    tool(field,"x",tr("Очистить"), () => assign("")).disabled = !name || !editable;
    tool(field,"search",tr("Открыть форму"), () => open(chosen)).disabled = !chosen;
    row.append(label,field);
    right.append(row);
  }
  const other = root.props.filter(p => p.key.endsWith("Form") && !slots.includes(p.key));
  if (other.length) {
    const details = document.createElement("details");
    details.innerHTML = `<summary>${esc(tr("Другие назначения"))}</summary>`;
    for (const p of other) details.append(propertyRow(t,root,p,true));
    right.append(details);
  } else if (!slots.length) objectNote(right,tr("У объекта нет назначений основных форм"));
}

function isObjectModule(n) {
  return n.kind === "bsl" && n.parent?.path && (/\/(Object|Manager)Module\.bsl$/i.test(n.path) ||
    (["HTTPService", "WebService"].includes(n.parent.kind) && /\/Module\.bsl$/i.test(n.path)));
}

// The tree shows these files as their owner: a common module is its code, a form opens with its module,
// others open from the object page.
function isInlineModule(n) {
  return n.inline || isObjectModule(n) || (n.kind === "bsl" && n.parent?.kind === "CommonModule" && /\/Ext\/Module\.bsl$/i.test(n.path));
}

window.showModuleSections = async function showModuleSections(t) {
  const owner = t.objectTab || tabs.find(o => o.mode === "object" && o.n === t.n.parent && o.ready);
  if (!owner) return;
  if (!owner.ready) await ensureLoaded(owner);
  if (active === t) window.renderObjectEditor(owner, t.n);
};

function refreshObjectChanges() {
  if ($("objectModes").hidden) return;
  for (const button of $("objectTabs").querySelectorAll("[data-module-path]")) {
    const changed = tabs.some(t => t.dirty && t.mode === "bsl" && t.path === button.dataset.modulePath);
    button.classList.toggle("changed", changed);
    button.setAttribute("aria-label", button.textContent + (changed ? tr(", есть изменения") : ""));
  }
}

window.renderObjectEditor = function renderObjectEditor(t, moduleNode = null) {
  const root = t.doc.nodes[0], children = t.n.children || [];
  const related = type => children.find(n => n.type === type)?.children || [];
  const prop = key => root.props.find(p => p.key === key);
  const doc = root.kind === "Document";
  const modules = children.filter(n => n.kind === "bsl");
  const subsystem = root.kind === "Subsystem";
  const http = root.kind === "HTTPService";
  const service = root.kind === "WebService";
  const numerator = root.kind === "DocumentNumerator";
  const showRelations = t.n.top && !subsystem && !service && !numerator;
  const sections = subsystem ? ["Основные", "Функциональные опции", "Состав", "Прочее"]
    : root.kind === "FilterCriterion" ? ["Основные", "Состав", ...modules.filter(isObjectModule).map(n => n.label)]
    : service ? ["Основные", "Подсистемы", "Операции", "Права", "Прочее", ...modules.map(n => n.label)]
    : ["Основные", ...(http || numerator ? [] : ["Данные"]), ...modules.filter(isObjectModule).map(n => n.label)];
  if (showRelations) sections.push(tr.mark("Подсистемы"), tr.mark("Функциональные опции"));
  else if (!sections.includes("Подсистемы") && subsystemEditor.canJoin(t)) sections.push(tr.mark("Подсистемы"));
  const dataFile = children.find(n => ["predefined", "exchange", "xdto"].includes(n.kind));
  if (dataFile) sections.push(dataFile.label);
  if (doc) sections.push(tr.mark("Движения"), tr.mark("Последовательности"), tr.mark("Журналы"));
  // An adopted register may leave its write mode to the main configuration.
  if (/^(Accumulation|Accounting|Calculation|Information)Register$/.test(root.kind) && prop("WriteMode")?.value !== "Independent")
    sections.push(tr.mark("Регистраторы"));
  const members = metadataTools.members(root.kind);
  if (members.includes("Form") || related("Form").length || root.props.some(p => p.key.endsWith("Form"))) sections.push("Формы");
  if (members.includes("Command") || related("Command").length) sections.push("Команды");
  if (members.includes("Template") || related("Template").length) sections.push("Макеты");
  if (prop("BasedOn")) sections.push(tr.mark("Ввод на основании"));
  if (showRelations) sections.push("Права");
  if (!service) sections.push(...modules.filter(n => !isObjectModule(n)).map(n => n.label));
  if (showRelations) sections.push(tr.mark("Обмен данными"));

  let item = t.byId.get(t.ref);
  while (item?.parent && item.parent !== root.id) item = t.byId.get(item.parent);
  if (item?.parent) t.objectPage = http ? "Основные" : service ? "Операции" : item.kind === "Command" ? "Команды" : "Данные";
  if (!sections.includes(t.objectPage)) t.objectPage = "Основные";
  const page = moduleNode?.label || t.objectPage;
  const host = $("objectPage"), strip = $("objectTabs"), menu = $("objectSections");
  const outline = page === "Данные" || page === "Команды" || page === "Операции";
  $("objectModes").hidden = numerator && sections.length === 1;
  const choosePage = name => {
    if (name === "Права" && t.n.kind==="Role") return choose(t.n);
    if (name === dataFile?.label) return choose(dataFile);
    if (name === page) return;
    const mod = modules.find(n => n.label === name);
    if (mod) return choose(mod);
    t.objectPage = name;
    t.outlineQuery = $("filterOutline").value = "";
    $("outline").scrollTop = 0;
    if (moduleNode) {
      if (!(http && name === "Основные") && !(service && name === "Операции")) t.ref = root.id;
      t.propQuery = "";
      return activate(t);
    }
    selectItem(t, root.id, false, false);
  };
  const offset = strip.dataset.owner === t.key ? strip.scrollLeft : 0;
  strip.dataset.owner = t.key;
  strip.replaceChildren();
  menu.replaceChildren();
  for (const name of sections) {
    const button = document.createElement("button");
    button.setAttribute("role", "tab");
    button.setAttribute("aria-selected", String(name === page));
    button.textContent = tr(name);
    const mod = modules.find(n => n.label === name);
    if (mod) button.dataset.modulePath = mod.path;
    button.onclick = () => choosePage(name);
    strip.append(button);
    menu.add(new Option(tr(name), name, false, name === page));
  }
  refreshObjectChanges();
  strip.scrollLeft = offset;
  strip.querySelector('[aria-selected="true"]').scrollIntoView({inline:"nearest", block:"nearest"});
  strip.onwheel = e => {
    if (!e.deltaX && e.deltaY) strip.scrollLeft += e.deltaY;
  };
  menu.onchange = () => {
    const name = menu.value;
    menu.value = page;
    choosePage(name);
  };

  if (moduleNode) return;
  metadataTools.toolbar(t, page);
  $("elementsPane").hidden = !outline;
  window.setObjectDataMode(page === "Данные" && t.n.top && (
    ["Document", "Catalog", "Enum", "Report", "DataProcessor", "BusinessProcess", "Task", "ChartOfAccounts", "ChartOfCharacteristicTypes",
      "ChartOfCalculationTypes", "ExchangePlan"].includes(root.kind) || root.kind.endsWith("Register") ||
    t.doc.nodes.some(n => n.parent === root.id && ["Attribute", "TabularSection", "StandardAttribute"].includes(n.kind))
  ));
  host.hidden = outline;
  $("crumbs").innerHTML = [...pathOf(t.n).map(n => n.kind === "group" ? tr(n.label) : n.label), tr(page)]
    .map(label => "<span>" + esc(label) + "</span>").join(icon("chevron-right"));
  const same = host.dataset.view === t.key + "#" + page;
  const scroll = same ? host.scrollTop : 0;
  host.dataset.view = t.key + "#" + page;
  host.replaceChildren();
  if (outline) return;
  if (page === "Основные") objectMain(t, host);
  else if (page === "Состав" && root.kind === "FilterCriterion") {
    objectFields(t, host, tr("Отбор"), "Type Content");
    criterionEditor.selected(host, prop("Content").criterionRefs);
  } else if (page === "Состав") subsystemEditor.render(t, host, prop("Content"));
  else if (page === "Прочее") {
    if (service) objectFields(t, host, tr("Служебные"), "UUID");
    objectFields(t, host, tr("Справка"), "IncludeHelpInContents");
    const help = children.find(n => n.kind === "xml" && n.label === "Справка");
    if (help) objectLink(host, tr("Справочная информация"), tr("Открыть"), () => choose(help), "book-open");
    if (!host.children.length) objectNote(host, tr("В выгрузке нет дополнительных свойств"));
  } else if (page === "Подсистемы") void subsystemEditor.memberships(t, host);
  else if (objectRelations[page]) {
    // 异步读取在组内显示错误，不能阻塞下面的滚动位置恢复。
    void objectMemberships(t, host, page);
  }
  else if (page === "Движения" || page === "Ввод на основании") {
    const movements = page === "Движения";
    if (movements) objectFields(t, host, tr("Проведение"), "Posting RealTimePosting RegisterRecordsDeletion RegisterRecordsWritingOnPost SequenceFilling PostInPrivilegedMode UnpostInPrivilegedMode");
    const group = objectGroup(host, movements ? tr("Регистры") : tr("Вводится на основании"));
    const links = prop(movements ? "RegisterRecords" : "BasedOn");
    const unlink = doc && t.support && links?.items && metadataTools.documentLinks(t, group, links);
    objectReferences(group, links?.items || [], null, unlink);
    if (doc) documentWizard.render(t, group, links);
  } else if (page === "Формы") {
    objectForms(t, host, related("Form"), members.includes("Form"));
  } else if (page === "Макеты") {
    const kind = "Template";
    const group = objectGroup(host, page);
    if (members.includes(kind)) objectLink(group, tr("Создать макет…"),
      "", () => metadataTools.add(t, kind), "plus");
    for (const n of related(kind)) objectLink(group, n.label, "", () => choose(n), n);
    if (!related(kind).length) objectNote(group, tr("В объекте нет макетов"));
  }
  host.scrollTop = scroll;
};
