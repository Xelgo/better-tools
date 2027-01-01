// One wizard for descriptors, children and replacement of a field's type.
window.metadataTools = (() => {
  let schema;
  const field = (key) => $("metadata" + key);
  const titles = {
    Form: tr.mark("Форма"), Template: tr.mark("Макет"), Command: tr.mark("Команда"), URLTemplate: tr.mark("Шаблон URL"),
    Method: tr.mark("Метод HTTP"), Operation: tr.mark("Операция"), Parameter: tr.mark("Параметр"),
    Recalculation: tr.mark("Перерасчёт"), IntegrationServiceChannel: tr.mark("Канал сервиса интеграции"),
    Table: tr.mark("Таблица"), Cube: tr.mark("Куб"), DimensionTable: tr.mark("Таблица измерения"), Field: tr.mark("Поле"), Function: tr.mark("Функция"),
    ColumnAttribute: tr.mark("Реквизит табличной части"),
    Column: tr.mark("Графа журнала"),
    AddressingAttribute: tr.mark("Реквизит адресации"),
    AccountingFlag: tr.mark("Признак учёта"),
    ExtDimensionAccountingFlag: tr.mark("Признак учёта субконто"),
  };
  const typed = (kind) => schema.typed.includes(kind);
  const sourceTitle = k => titles[k] || schema.kinds[k] || kindNames[k] || k;
  const title = k => tr(sourceTitle(k));
  const objects = (kind) => projects.objects(kind);
  const children = (kind) => schema.children[kind] || [];
  const descriptors = (kind) => schema.descriptors[kind] || [];
  const members = (kind) => [...children(kind), ...descriptors(kind)];
  function init(data) {
    schema = data;
    Object.assign(kindNames, data.kinds, titles);
    $("createObject").onclick = () => open(null, selected?.type || selected?.kind);
    field("Cancel").onclick = () => field("Dialog").close();
    field("Close").onclick = () => field("Cancel").click();
  }
  async function post(op, body, file, signal) {
    if (file && file.size > 128 * 1024 * 1024) throw Error(tr("Максимальный размер файла макета — 128 МБ"));
    const json = JSON.stringify(body);
    const headers = op === "save" ? formCoreBridge.headers(body.path) : {};
    const r = await apiFetch(op, {
      method: "POST", signal,
      headers: { ...headers, "Content-Type": file ? "application/octet-stream" : "application/json", "X-1C-Editor": "1" },
      body: file ? new Blob([json, "\n", file]) : json,
    });
    const result = await r.json();
    if (!r.ok) throw Error(result.error);
    if (result?.propertyTemplates) formCoreBridge.expand(result);
    return result;
  }
  async function created({ item, general, group }) {
    const project = projects.forPath(item.path);
    subsystemEditor.invalidate(project);
    if (item.kind === "Subsystem") window.refreshSubsystems(project.cfg.path);
    let folder = projects.folder(item.kind, project);
    if (!folder) {
      const parent = general ? project.children[0] : project;
      folder = { kind: "group", label: group, type: item.kind, children: [], parent, workspaceId:parent.workspaceId };
      parent.children.push(folder);
    }
    folder.children.push(...link([item], folder));
    configuration.count++;
    if (!subsystemPaths) $("total").textContent = tr("{value} объектов метаданных", { value: (configuration.count.toLocaleString(document.documentElement.lang)) + "" });
    window.clearSubsystems();
    locate(item);
    reveal();
    await expand(item);
    if (["Role","CommonForm","CommonTemplate","XDTOPackage"].includes(item.kind)) await choose(item);
    else await show(item, "object");
    for (const tab of tabs.filter((t) => t.path === configuration.path)) {
      if (tab.loading) await tab.loading;
      if (tab.mode === "xml") tab.model?.setValue(await api("text", configuration.path));
      else if (!tab.dirty && !tab.saving) {
        const doc = await api("document", configuration.path);
        if (!tab.dirty && !tab.saving) window.prepareDocument(tab, doc, true);
      }
    }
  }
  function snapshot(t) {
    return {
      doc: t.doc,
      structure: t.structure,
      ref: t.ref,
      changes: { ...t.changes },
      page: t.objectPage,
      orders: t.orders,
    };
  }
  function restore(t, state) {
    t.doc = state.doc;
    t.structure = state.structure;
    if (t.mode === 'form') formElementsDraft.restore(t, state);
    else if (state.orders) t.orders = state.orders;
    if (t.doc.draftChildren) refreshChildren(t, structuredClone(t.doc.draftChildren));
    t.ref = state.ref;
    t.changes = { ...state.changes };
    t.objectPage = state.page;
    t.byId = new Map(t.doc.nodes.map((n) => [n.id, n]));
    t.props = new Map(t.doc.nodes.flatMap((n) => n.props.map((p) => [p.id, p])));
  }
  function editSubsystem(t, refs, original) {
    const before = snapshot(t);
    const next = { ...t.structure, subsystemContent: refs };
    if (refs.length === original.length && refs.every((ref, i) => ref === original[i]))
      delete next.subsystemContent;
    t.structure = Object.keys(next).length ? next : null;
    t.history.push({ structure: true, before, after: snapshot(t) });
    t.redo = [];
    mark(t);
    paintPalette(t);
  }
  async function preview(t, structure, added, editing, removing=false) {
    const before = snapshot(t);
    const doc = await post("preview", {
      structure, path: t.path, revision: t.revision,
      includeChildren: true, includeOriginal: !before.structure,
    });
    if (
      active !== t ||
      t.saving ||
      t.doc !== before.doc || t.orders !== before.orders ||
      JSON.stringify(t.changes) !== JSON.stringify(before.changes)
    )
      throw Error(tr("Вкладка изменилась"));
    if (doc.originalChildren) {
      before.doc.draftChildren = t.originalChildren = doc.originalChildren;
      delete doc.originalChildren;
    }
    const changes = removing ? {} : { ...t.changes };
    if (editing) {
      for (const p of editing.props) if (p.group === "Тип данных") delete changes[p.id];
    }
    const selected = added?.paste
      ? doc.nodes.findLast(n => n.parent === added.parent && n.kind === added.kind)
      : added ? doc.nodes.find((n) => n.parent === added.parent && n.kind === added.kind && n.name === added.name)
      : editing;
    const after = {
      structure,
      doc,
      changes,
      ref: removing ? doc.nodes[0].id : selected?.id || t.ref,
      orders: removing ? {} : before.orders,
      page: added ? (t.n.kind === "WebService" ? "Операции" : "Данные") : t.objectPage,
    };
    t.history.push({ structure: true, before, after });
    t.redo = [];
    restore(t, after);
    t.outlineQuery = $("filterOutline").value = "";
    mark(t);
    selectItem(t, t.ref);
  }
  function selectedTable(t) {
    let n = t.byId.get(t.ref);
    while (n && n.kind !== "TabularSection") n = t.byId.get(n.parent);
    return n;
  }
  function groups(kind) {
    return new Map(children(kind).map((k) => [schema.groups[k], k]));
  }
  function addButton(kind, ref = "") {
    if (!kind) return "";
    const caption = kind === "ColumnAttribute" ? tr("Добавить колонку") : tr("Добавить · {value}", { value: (title(kind)) + "" });
    return (
      '<button data-add="' +
      kind +
      '" data-parent="' +
      ref +
      '" title="' +
      esc(caption) +
      '" aria-label="' +
      esc(caption) +
      '">' +
      icon("plus") +
      "</button>"
    );
  }
  function toolbar(t, page) {
    const add = $("addField");
    add.hidden = !["Данные","Команды","Операции"].includes(page) || !members(t.n.kind).length;
    add.onclick = () => open(t, page === "Команды" ? "Command" :
      page === "Операции" && t.byId.get(t.ref)?.kind === "Operation" ? "Parameter" : undefined);
  }
  // 树节点的 owner 指向文件，parent 则保留同一文件内的分组和具体表格。
  function additions(n) {
    if (["ExternalDataProcessor", "ExternalReport"].includes(configuration?.kind)) return [];
    const group = n.kind === "group" ? n : n.parent;
    const container = group?.kind === "group" ? group.parent : null;
    const root = pathOf(n).reverse().find(p => p.path && members(p.kind).length);
    const result = [];
    function add(kind, owner, parent) {
      const disabled = !(owner || configuration).support || parent?.support === 0;
      async function run() {
        if (!owner) return open(null, kind);
        const loading = show(owner, "object", false, parent?.ref);
        const request = treeRequest;
        const t = await loading;
        if (request !== treeRequest || !t?.ready || active !== t || t.n !== owner) return;
        if (parent && (t.ref !== parent.ref || t.byId.get(parent.ref)?.name !== parent.label))
          throw Error(tr("Состав объекта изменился. Выберите элемент заново."));
        selected = n;
        paint();
        open(t, kind);
      }
      result.push({kind, run, disabled, label:title(kind)});
    }
    if (n.kind === "TabularSection" && root) {
      add("ColumnAttribute", root, n);
      add("TabularSection", root);
    } else if (container?.kind === "TabularSection" && group.type === "Attribute" && root) {
      add("ColumnAttribute", root, container);
    } else if (container?.path && members(container.kind).includes(group.type)) {
      add(group.type, container);
    } else if (n.kind === "group" && (schema.kinds[n.type] || n.type === "General")) {
      add(n.type);
    } else if (n.top && schema.kinds[n.kind]) {
      const allowed = members(n.kind);
      const sequence = ["Attribute", "Form", "TabularSection", "Template", "Command"];
      for (const kind of new Set([...sequence, ...allowed]))
        if (allowed.includes(kind)) add(kind, n);
      add(n.kind);
    }
    return result;
  }
  function canCreate(n) {
    if (["ExternalDataProcessor", "ExternalReport"].includes(configuration?.kind)) return n === configuration;
    return (
      n.top ||
      (n.kind === "group" &&
        (n.type === "General" ||
          !!schema.kinds[n.type] ||
          (!!n.parent?.path && members(n.parent.kind).includes(n.type)))) ||
      (n.path && members(n.kind).length > 0) || ["TabularSection", "URLTemplate", "Operation"].includes(n.kind)
    );
  }
  function actions(n, action) {
    const root = pathOf(n).reverse().find((v) => v.path && (v.top || members(v.kind).length));
    if (!root || n.top) action(tr("Создать объект…"), "plus", () => open(null, n.type || n.kind));
    if (root && members(root.kind).length) {
      for (const kind of descriptors(root.kind)) {
        action(tr("Создать · {value}…", { value: (title(kind)) + "" }), "plus", async () => {
          await show(root, "object");
          if (active?.n === root && active.ready) open(active, kind);
        });
      }
      if (root === configuration) return;
      const table = n.kind === "TabularSection";
      const nested = {URLTemplate: "Method", HTTPService: "URLTemplate", WebService: "Operation", Operation: "Parameter"}[n.kind];
      action(table ? tr("Добавить колонку…") : nested ? tr("Добавить · {value}…", { value: (title(nested)) + "" }) : tr("Добавить в состав…"), "list-plus", async () => {
        if (n.kind === "Subsystem" || n.kind === "FilterCriterion")
          return show(n, "object", false, undefined, "Состав");
        const composition = n.children?.find(c => c.kind === "exchange");
        if (composition) return choose(composition);
        await show(root, "object", false, n.ref);
        if (active?.n === root && active.ready) open(active, table ? "ColumnAttribute" : nested || n.type);
      });
    }
  }
  function showField(key, visible) {
    field(key).parentElement.hidden = !visible;
    field(key).disabled = !visible;
  }
  function options(select, entries, value) {
    select.replaceChildren(...entries.map(([k, v]) => new Option(v, k, false, k === value)));
  }
  function purposeOptions(box, purposes, current) {
    const labels = { OBJECT:tr("Форма объекта", {}, "purpose"), LIST:tr("Форма списка"), CHOICE:tr("Форма выбора"),
      CUSTOM:tr("Произвольная форма"), RECORD:tr("Форма записи"), RECORD_SET:tr("Форма набора записей"),
      SAVE:tr("Форма сохранения"), LOAD:tr("Форма загрузки"), FOLDER:tr("Форма группы"), FOLDER_CHOICE:tr("Форма выбора группы") };
    const legend = document.createElement("legend");
    legend.textContent = tr("Тип формы");
    box.replaceChildren(legend);
    for (const key of [...purposes, "CUSTOM"]) {
      const label = document.createElement("label"), radio = document.createElement("input");
      Object.assign(radio, {type:"radio", name:box.id, value:key, checked:key === current});
      label.append(radio, labels[key]);
      box.append(label);
    }
  }
  function editPurpose(t) {
    const current = t.doc.documentPurpose;
    projects.modal(tr("Тип формы · {label}", { label: (t.n.label) + "" }),
      '<fieldset id="editPurpose" class="purposeOptions"></fieldset>' +
      `<p>${esc(tr("Реквизиты и элементы сохранятся. Основные формы документа останутся прежними. Проверьте обработчики после смены типа."))}</p>`,
      tr("Применить"), async () => {
        const purpose = $("editPurpose").querySelector(":checked").value;
        if (purpose !== current) await formElementsDraft.changePurpose(t, purpose);
      });
    purposeOptions($("editPurpose"), schema.formPurposes.Document, current);
  }
  function editableType(t, node) {
    if (!node?.support || !t.support) return;
    if (t.mode === "form") {
      if (!["Attribute", "Column"].includes(node.kind) || !t.doc.formPaths) return;
    } else if (t.mode !== "object" || !typed(node.kind) ||
               (node.kind === "Dimension" && ["Cube", "Recalculation"].includes(t.n.kind))) return;
    return node.props.find(p => p.key === "Type" && Array.isArray(p.types));
  }
  function changeType(t, node, focusType) {
    const prop = editableType(t, node);
    if (prop) open(t, null, node, prop, focusType);
  }
  function chooseSources(t, groups, initial, accept) {
    const dialog = field("Dialog"), done = field("Done");
    if (dialog.open || t.saving || active !== t) return;
    dialog.classList.remove("formAttribute");
    dialog.classList.add("withTypes");
    dialog.querySelector(".metadataInputs").hidden = true;
    field("TypeEditor").hidden = false;
    field("Hint").hidden = field("Support").hidden = true;
    field("Error").textContent = "";
    field("Title").textContent = tr("Выбор источников");
    field("Project").textContent = t.title;
    field("Icon").innerHTML = nodeIcon("EventSubscription");
    done.textContent = tr("ОК");
    done.disabled = field("Cancel").disabled = false;
    done.formNoValidate = true;
    dialog.oncancel = null;
    const editor = dataTypeEditor(schema, initial, { sourceGroups: groups });
    field("Form").onsubmit = e => {
      e.preventDefault();
      const selection = editor.read();
      dialog.close();
      accept(selection);
    };
    dialog.showModal();
    editor.focus();
  }
  function open(t, preferred, editing, prop, focusType, columnParent, templateType = "SpreadsheetDocument") {
    if (t?.saving || t?.previewing) return;
    const formAttribute = t?.mode === "form";
    if (t) projects.focus(t.n);
    let revision = t
      ? null
      : api("metadata",configuration.path).then(
          (data) => data.revision,
          () => null,
        );
    const dialog = field("Dialog"),
      kind = field("Kind"),
      name = field("Name");
    field("Done").formNoValidate = false;
    dialog.classList.remove("adoptedType");
    dialog.classList.toggle("formAttribute", formAttribute);
    const table = t && selectedTable(t);
    const current = t?.byId.get(t.ref);
    const selectedNode = t?.n.kind === "WebService" && current?.kind === "Parameter"
      ? t.byId.get(current.parent) : current;
    const nested = selectedNode?.parent && selectedNode.kind !== "TabularSection"
      ? children(selectedNode.kind) : [];
    const available = formAttribute ? ["Attribute"] : t
      ? [...nested, ...members(t.n.kind)]
      : Object.keys(schema.kinds).sort((a, b) => title(a).localeCompare(title(b), document.documentElement.lang));
    if (table) available.unshift("ColumnAttribute");
    if (!t && !available.includes(preferred)) preferred = "Document";
    field("Form").reset();
    const template = field("Template"), upload = field("TemplateFile");
    options(template, Object.entries(schema.templateTypes), templateType);
    template.onchange = () => update();
    const showUpload = () => {
      upload.value = "";
      const file = schema.templateFiles[template.value];
      showField("TemplateFile", !template.disabled && !!file);
      upload.accept = file === "Template.xml" ? ".xml" : "";
    };
    field("Error").textContent = "";
    for (const k of ["Name", "Synonym", "Comment", "Kind"]) showField(k, !editing && (!formAttribute || k === "Name"));
    dialog.querySelector(".metadataInputs").hidden = !!editing;
    field("Hint").hidden = !!editing || formAttribute;
    options(
      kind,
      available.map((k) => [k, title(k)]),
      preferred,
    );
    const actual = () => editing?.kind || (kind.value === "ColumnAttribute" ? "Attribute" : kind.value);
    const parent = () => kind.value === "ColumnAttribute" ? table :
      nested.includes(kind.value) ? selectedNode : t?.doc.nodes[0];
    const separate = () => t && !editing && descriptors(t.n.kind).includes(kind.value);
    const cubeDimension = () => t?.n.kind === "Cube" && actual() === "Dimension";
    // The first schema of an external report becomes its main one, the server also writes the property.
    const mainSchema = () => t?.n.kind === "ExternalReport" && !editing && kind.value === "Template" &&
      template.value === "DataCompositionSchema";
    let manual = false,
      suggested = "",
      busy = false;
    const prefix = t ? "" : schema.prefix;
    const project = projects.forPath(configuration.path);
    async function borrowType(node) {
      if (busy || field("Done").disabled) return false;
      busy = field("Form").inert = true;
      field("Error").textContent = "";
      try {
        await projects.borrowType(node, project.workspaceId);
        if (!projects.objects(node.kind, project).some(n => n.label === node.label))
          throw Error(tr("Не удалось обновить список типов"));
        if (!t) revision = project.schema.revision;
        return true;
      } catch (err) {
        field("Error").textContent = err.message;
        return false;
      } finally {
        busy = field("Form").inert = false;
      }
    }
    const suggest = () => {
      if (manual) return;
      const raw = name.value.startsWith(prefix) ? name.value.slice(prefix.length) : name.value;
      const s = raw
        .replaceAll("_", " ")
        .replace(/([а-яёa-z0-9])([А-ЯЁA-Z])/g, "$1 $2")
        .trim();
      field("Synonym").value = s.slice(0, 1).toUpperCase() + s.slice(1).toLowerCase();
    };
    name.oninput = suggest;
    field("Synonym").oninput = () => (manual = true);
    let editor;
    const update = () => {
      const k = actual(),
        label = title(kind.value);
      const locked = t ? !t.support || (!formAttribute && !(editing || parent()).support) : !configuration.support;
      field("Support").hidden = !locked;
      field("Support").onclick = () => {
        dialog.close();
        supportEditor.open((editing || parent())?.supportId || t?.supportId || configuration.supportId);
      };
      field("Done").disabled = locked;
      field("Error").textContent = locked ? tr("Изменение запрещено правилами поддержки.") : "";
      field("Title").textContent = editing
        ? tr("Редактирование типа данных")
        : columnParent ? tr("Добавить колонку реквизита · {name}", { name: (columnParent.name) + "" })
        : formAttribute ? tr("Добавить реквизит формы")
        : t
          ? tr("Добавить · {label}", { label: (label) + "" })
          : tr("Создание · {label}", { label: (label) + "" });
      field("Project").textContent = [
        configuration.label,
        t?.title,
        editing ? editing.name : parent()?.parent ? parent().name : "",
      ]
        .filter(Boolean)
        .join("  ›  ");
      field("Icon").innerHTML = nodeIcon(k);
      field("Hint").textContent = editing
        ? tr("Новый тип заменит текущее описание типа после сохранения.")
        : t && !separate()
          ? tr("Изменения останутся в черновике до сохранения объекта.")
          : tr("Объект будет записан в выгрузку и открыт для настройки.");
      if (!editing && (!name.value || name.value === suggested)) {
        const main = mainSchema();
        const base = main ? "ОсновнаяСхемаКомпоновкиДанных" :
          prefix + (columnParent || kind.value === "ColumnAttribute" ? "Колонка" : sourceTitle(kind.value).replace(/[^а-яёa-z0-9]/gi, ""));
        const used = new Set(
          (separate() ? (t.n.children.find(g => g.type === k)?.children || []).map(n => n.label)
            : t ? t.doc.nodes.map((n) => n.name) : objects(k).map((n) => n.label)).map((s) => s.toLowerCase()),
        );
        let i = main ? 0 : 1;
        while (used.has((base + (i || "")).toLowerCase())) i++;
        suggested = name.value = base + (i || "");
        suggest();
      }
      const ref = cubeDimension() || t?.n.kind === "Recalculation";
      showField("Reference", ref);
      field("Reference").required = ref;
      field("Reference").value = "";
      if (ref) {
        const folder = cubeDimension() ? t.n.children.find(g => g.type === "DimensionTable")
          : t.n.parent.parent.children.find(g => g.type === "Dimension");
        field("References").replaceChildren(...(folder?.children || []).map(n => new Option(n.label, n.label)));
      }
      const hasType = !ref && (formAttribute || typed(k));
      dialog.classList.toggle("withTypes", hasType);
      field("Done").textContent = hasType ? tr("ОК") : tr("Готово");
      field("TypeEditor").hidden = !hasType;
      if (!hasType) for (const panel of field("TypeEditor").querySelectorAll("fieldset")) panel.disabled = true;
      const numeric = k === "Resource" && t?.n.kind !== "InformationRegister";
      const initial = prop?.types ?? [{ type: k === "Resource" ? "decimal" : "string" }];
      const objectOnly = formAttribute && editing && formProp(t, editing, "MainAttribute") === "true";
      editor = hasType ? dataTypeEditor(schema, initial, {
        numeric, focusType, formAttribute, objectOnly, adopted: prop?.adopted,
        extension: !locked && project.project.kind === "extension" && project.project.owner ? project : null,
        external: project.project.kind === "external" ? project.project : null,
        borrowType,
      }) : null;
      showField("Template", ["Template","CommonTemplate"].includes(k));
      showUpload();
      if (!editing && !formAttribute) for (const key of ["Synonym", "Comment"]) showField(key, !mainSchema());
      const property = key => t?.doc.nodes[0].props.find(p => p.key === key);
      let purposes = schema.formPurposes[t?.n.kind] || [];
      if (t?.n.kind === "Table") {
        // 外部表的对象类型和记录管理器不能同时用作表单主属性。
        purposes = property("TableDataType")?.value === "ObjectData" ? ["OBJECT","LIST","CHOICE"] : ["RECORD","LIST"];
      }
      if (property("Hierarchical")?.value !== "true") {
        purposes = purposes.filter(p => !p.startsWith("FOLDER"));
      } else if (property("HierarchyType")?.value === "HierarchyOfItems") {
        purposes = purposes.filter(p => p !== "FOLDER_CHOICE");
      }
      const form = k === "Form" && purposes.length > 0;
      const box = field("Purpose");
      box.hidden = box.disabled = !form;
      purposeOptions(box, purposes, ["Catalog","Document"].includes(t?.n.kind) ? "OBJECT" : "CUSTOM");
      box.onchange = () => {
        const purpose = box.querySelector(":checked").value;
        const slot = form && t.doc.formSlotsByPurpose?.[purpose];
        const assigned = slot && property(slot);
        const currentDefault = assigned && valueOfProp(t, assigned);
        field("Default").checked = !!slot && !currentDefault && !t.doc.inheritedFormDefaults?.includes(slot);
        const fields = field("Fields");
        const names = form && t.doc.formFields?.[purpose];
        fields.hidden = !names;
        if (names) {
          const checked = t.n.kind === "Document" || purpose !== "OBJECT";
          const optional = purpose === "LIST" || purpose.endsWith("CHOICE") ? t.doc.optionalChoiceFields : [];
          catalogFormFields.render(fields, names, t.doc, checked, optional);
        }
        showField("Default", !!slot);
        if (form && t.n.kind === "Document" && (!name.value || name.value === suggested)) {
          const base = {OBJECT:"ФормаДокумента",LIST:"ФормаСписка",CHOICE:"ФормаВыбора",CUSTOM:"Форма"}[purpose];
          const used = new Set((t.n.children.find(g => g.type === "Form")?.children || []).map(n => n.label.toLowerCase()));
          let i = purpose === "CUSTOM" ? 1 : 0;
          while (used.has((base + (i || "")).toLowerCase())) i++;
          suggested = name.value = base + (i || "");
          suggest();
        }
      };
      box.onchange();
    };
    kind.onchange = update;
    update();
    dialog.oncancel = (e) => {
      if (busy) e.preventDefault();
    };
    field("Form").onsubmit = async (e) => {
      e.preventDefault();
      if (busy || field("Done").disabled) return;
      busy = field("Done").disabled = field("Cancel").disabled = true;
      try {
        const spec = editor ? { types: editor.read() } : {};
        if (editing && JSON.stringify(spec.types) === JSON.stringify(prop.types)) {
          dialog.close();
          return;
        }
        if (formAttribute) {
          spec.name = editing ? editing.name : name.value.trim();
          if (columnParent) spec.table = columnParent.name;
          if (editing?.kind === "Column") spec.table = t.byId.get(editing.parent).name;
          await formElementsDraft.changeAttribute(t, spec, !!editing);
          dialog.close();
          return;
        }
        if (field("Reference").required) spec.reference = field("Reference").value;
        if (!editing)
          Object.assign(spec, {
            kind: actual(),
            templateType: field("Template").value,
            formType: field("Purpose").disabled ? "CUSTOM" : field("Purpose").querySelector(":checked").value,
            setAsDefault: field("Default").checked,
            createRights: actual() === "Role",
            name: name.value.trim(),
            synonym: field("Synonym").value,
            comment: field("Comment").value,
          });
        if (!field("Fields").hidden) {
          const names = catalogFormFields.selected(field("Fields"));
          if (names.length) spec.formFields = names;
        }
        const file = upload.disabled ? null : upload.files[0];
        if (separate()) {
          if (spec.kind === "Form" && t.dirty && !t.saving) {
            const error = await saveTab(t);
            if (error) throw Error(error);
          }
          if (t.dirty || t.saving) throw Error(tr("Сначала сохраните изменения владельца."));
          t.saving = true;
          try {
            const request = mainSchema() ? { name: spec.name, externalMainDcs: true } : spec;
            const result = await post("create", { ...request, path: t.path, revision: t.revision }, file);
            if (result.item.kind === "Subsystem") window.refreshSubsystems(projects.forPath(t.path).cfg.path);
            dialog.close();
            const doc = await api("document", t.path);
            if (doc.revision !== result.revision) throw Error(tr("Владелец изменился. Обновите вкладку."));
            window.prepareDocument(t, doc, true);
            refreshChildren(t, await api("children", t.path));
            const item = walkTree(t.n.children, n => n.path === result.item.path);
            locate(item);
            reveal();
            await choose(item);
          } finally {
            t.saving = false;
          }
        } else if (t) {
          const next = { ...t.structure };
          if (editing) {
            if (editing.kind === "FilterCriterion" && !await criterionEditor.reconcile(t, next, spec.types)) return;
            next.types = { ...next.types, [editing.id]: spec };
          } else {
            spec.parent = parent().id;
            spec.token = crypto.randomUUID();
            next.add = [...(next.add || []), spec];
          }
          await preview(t, next, editing ? null : spec, editing);
          dialog.close();
        } else {
          if (tabs.some((tab) => tab.n === configuration && (tab.dirty || tab.saving)))
            throw Error(tr("Сначала сохраните свойства конфигурации."));
          const current = await revision;
          if (!current) throw Error(tr("Не удалось прочитать конфигурацию."));
          const result = await post("create", { ...spec, path:configuration.path, revision: current }, file);
          dialog.close();
          await created(result);
        }
      } catch (err) {
        if (dialog.open) field("Error").textContent = err.message;
        else status(err.message, true);
      } finally {
        busy = field("Done").disabled = field("Cancel").disabled = false;
      }
    };
    dialog.showModal();
    if (editing) editor.focus();
    else {
      name.focus();
      name.select();
    }
  }
  function documentLinks(t, group, prop) {
    const selected = prop.items.map(item => item.name);
    const registers = prop.key === "RegisterRecords";
    const key = registers ? "registers" : "basedOn";
    const picker = document.createElement("div");
    picker.className = "registerPicker";
    picker.innerHTML = `<input list="registerOptions"><datalist id="registerOptions"></datalist><button>${esc(tr("Добавить"))}</button>`;
    const [input, list, button] = picker.children;
    input.placeholder = registers ? tr("Найти регистр") : tr("Найти основание");
    input.setAttribute("aria-label", registers ? tr("Регистр") : tr("Основание"));
    const choices = document.createElement("div");
    const project = projects.forPath(t.path);
    const options = [];
    for (const kind of schema.documentLinks[prop.key]) {
      for (const n of projects.objects(kind, project)) {
        const ref = kind + "." + n.label;
        const alias = queryModel.types[kind] + "." + n.label;
        const label = document.documentElement.lang === "en" ? ref : alias;
        options.push({ ref, label, alias, name: n.label });
        if (!selected.includes(ref)) list.append(new Option(label, ref));
      }
    }
    async function change(refs, removed) {
      if (t.saving || t.previewing || active !== t || !group.isConnected) return;
      try {
        const draft = { ...t.structure, [key]: refs };
        if (removed) draft[key + "Duplicates"] = [...(draft[key + "Duplicates"] || []), removed];
        t.previewing = preview(t, draft);
        await t.previewing;
      } catch (e) {
        status(e.message, true);
      } finally {
        t.previewing = null;
      }
    }
    function add(ref) {
      if (selected.includes(ref)) return status(tr("Связь уже есть"), true);
      return change([...selected, ref]);
    }
    input.oninput = () => choices.replaceChildren();
    button.onclick = () => {
      const query = normalized(input.value);
      const matches = options.filter(o => [o.name, o.ref, o.alias].some(v => normalized(v) === query));
      if (matches.length === 1) return add(matches[0].ref);
      choices.replaceChildren();
      if (!matches.length) return status(tr("Выберите объект из списка"), true);
      objectNote(choices, tr("Уточните вид объекта"));
      for (const { ref, label } of matches) {
        const choice = document.createElement("button");
        choice.textContent = label;
        choice.disabled = selected.includes(ref);
        choice.onclick = () => add(ref);
        choices.append(choice);
      }
      choices.querySelector("button:enabled")?.focus();
    };
    group.append(picker, choices);
    return index => {
      const ref = selected[index], refs = selected.filter((_, i) => i !== index);
      const occurrence = selected.slice(0, index).filter(name => name === ref).length;
      return change(refs, refs.includes(ref) ? [ref, occurrence] : null);
    };
  }
  return {
    init,
    editPurpose,
    title,
    post,
    groups,
    members,
    descriptors,
    addButton,
    add: (t, k) => open(t, k),
    addMainSchema: t => open(t, "Template", null, null, null, null, "DataCompositionSchema"),
    addFormColumn: (t, parent) => open(t, "Attribute", null, null, null, parent),
    additions,
    created,
    historyStep(t, state) {
      restore(t, state);
      if (t.mode !== "object" || !t.doc.draftChildren) return;
      selected = walkTree(t.n.children, n => n.ref === t.ref) || t.n;
      paint();
    },
    paste(t, items) {
      return preview(t, {...t.structure, add:[...(t.structure?.add || []), ...items]}, items.at(-1));
    },
    duplicate(t, spec) {
      return preview(t, {...t.structure, add:[...(t.structure?.add || []),spec]}, spec);
    },
    canCreate,
    actions,
    typed,
    toolbar,
    restore,
    editSubsystem,
    editCriterion: (t, criterionContent) => preview(t, { ...t.structure, criterionContent }),
    removeAttribute: (t,structure) => preview(t,structure,null,null,true),
    editForms: (t, forms) => preview(t, { ...t.structure, forms }),
    documentLinks,
    editableType,
    changeType,
    chooseSources,
  };
})();
