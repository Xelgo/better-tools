window.formElementsDraft = (() => {
  const containers = new Set(["UsualGroup", "Page", "Table", "ColumnGroup"]);
  const button = $("addFormElement");
  const owner = (t) => (t.n.kind === "Form" ? t.n.parent?.parent : null);

  // Read the shared navigator branch, including attributes added after the form was opened.
  function paths(t) {
    const result = new Map(
      Object.entries(t.doc.formPaths || {}).filter(([, item]) => !item.member && (!item.kinds || Object.keys(item.kinds).length)),
    );
    for (const [path, field] of Object.entries(t.doc.mainPaths || {})) result.set(path, field);
    function members(obj, prefix, table = "") {
      for (const child of formObjectFields(obj)) {
        const key = prefix + "." + child.label;
        if (child.extensionOrigin && !Object.hasOwn(t.doc.formPaths || {}, key)) continue;
        const collection = child.kind === "TabularSection";
        const source = t.doc.formPaths?.[key];
        result.set(key, {
          ...source,
          title: child.synonym || child.label,
          table,
          kind: source?.kind ?? (collection ? "Table" : child.dataType === "Булево" ? "CheckBoxField" : "InputField"),
        });
        if (collection) members(child, key, key);
      }
    }
    for (const attr of t.doc.nodes) {
      if (attr.kind !== "Attribute" || attr.parent !== "0") continue;
      members(formAttributeSource(t, attr), attr.name);
    }
    return result;
  }

  function snapshot(t) {
    return {
      doc: t.doc,
      structure: t.structure,
      ref: t.ref,
      changes: { ...t.changes },
      orders: t.orders,
      removed: t.removed,
      formMember: t.formMember,
      fieldSelection: t.fieldSelection,
      multi: t.multi,
      anchor: t.anchor,
      openFields: new Set(t.openFields),
      collapsed: new Set(t.collapsed),
    };
  }
  function restore(t, state) {
    t.formMember = state.formMember;
    t.fieldSelection = state.fieldSelection;
    t.orders = state.orders;
    t.removed = state.removed;
    t.multi = state.multi;
    t.anchor = state.anchor;
    t.openFields = new Set(state.openFields);
    t.collapsed = new Set(state.collapsed);
  }

  // A click on another item while the answer is awaited wins over the pasted items.
  function sameSelection(t, before) {
    const same = (a, b) => !a || !b ? !a && !b : a.size === b.size && [...a].every(id => b.has(id));
    return t.ref === before.ref && same(t.multi, before.multi) &&
      (t.formMember?.id || null) === (before.formMember?.id || null) && t.fieldSelection === before.fieldSelection;
  }
  function keptSelection(t, doc) {
    // An insertion shifts the ids of the nodes: the item is found again by its kind, name and table,
    // since two tables may hold columns with the same name.
    const now = new Map(doc.nodes.map(n => [n.id, n]));
    const table = (byId, node) => byId.get(node?.parent)?.name || "";
    const find = node => node && doc.nodes.find(c => c.kind === node.kind && c.name === node.name &&
      table(now, c) === table(t.byId, node));
    const ref = find(t.byId.get(t.ref));
    if (!ref) return null;
    const ids = t.multi ? [...t.multi].map(id => find(t.byId.get(id))).filter(Boolean).map(n => n.id) : [];
    return {ref: ref.id, multi: ids.length > 1 ? new Set(ids) : null, anchor: find(t.byId.get(t.anchor))?.id || ref.id};
  }

  async function preview(t, operation) {
    if (active !== t || !t.ready || t.saving || !t.support || t.previewing)
      throw Error(tr("Форма занята или недоступна для изменения"));
    const before = snapshot(t);
    const editingControl = operation.renameItem || operation.changeKind || operation.changeDataPath || operation.changeVisibility || operation.changeChoices ||
      operation.changeCommandSet || operation.editCommand;
    const rename = operation.renameItem;
    if (rename && (t.moduleTab?.dirty || t.moduleTab?.saving || t.moduleTab?.loading))
      throw Error(tr("Сначала сохраните модуль формы."));
    const { purpose, move, attribute, attributeType, removeAttribute, renameAttribute, dynamicList } = operation;
    const formSteps = [...(t.structure?.formSteps || [])];
    const pending = { changes: before.changes, orders: t.orders, removed: t.removed };
    // As in form_dynamic_list, create the attribute before setting its source. One preview, one undo.
    const creatingList = attribute && dynamicList;
    if (creatingList) formSteps.push({ ...pending, attribute });
    const step = creatingList ? { dynamicList } : { ...pending, ...operation };
    formSteps.push(step);
    const structure = { formSteps };
    const card = tabs.find((tab) => tab.mode === "object" && tab.n === owner(t));
    const ownerDraft = card?.structure;
    const doc = await metadataTools.post("preview", {
      path: t.path,
      revision: t.revision,
      structure,
      ownerDraft,
    });
    if (
      active !== t ||
      t.doc !== before.doc ||
      (editingControl && (t.ref !== before.ref || t.multi !== before.multi || t.formMember !== before.formMember)) ||
      t.orders !== before.orders ||
      t.removed !== before.removed ||
      JSON.stringify(t.changes) !== JSON.stringify(before.changes) ||
      ownerDraft !== card?.structure
    )
      throw Error(tr("Форма изменилась. Повторите действие."));
    // A paste of the items does not replace the item the user has clicked during the wait.
    const kept = operation.element?.paste && !sameSelection(t, before) ? keptSelection(t, doc) : null;
    if (operation.appearance && doc.previewRevision === (before.doc.previewRevision || t.revision)) return;
    step.previewRevision = doc.previewRevision;
    if (doc.clearedHandlers) step.element.clearedHandlers = doc.clearedHandlers;
    if (rename && doc.renameReview) {
      const review = doc.renameReview;
      delete doc.renameReview;
      rename.moduleRevision = review.revision;
      if (review.rows.length) return review;
      rename.selected = [];
    }
    doc.pictureStamps = before.doc.pictureStamps;
    // 跨组移动后所有位置地址都可能变化。使用表单内唯一的元素名称恢复选择。
    const controls = new Map(doc.nodes.filter(n => n.orderGroup).map(n => [n.name, n]));
    let selected;
    if (operation.editCommand) {
      const commands = doc.nodes.filter(n => n.kind === "Command");
      selected = [doc.addedElement ? commands.find(n => n.name === doc.addedElement) : commands[0] || doc.nodes[0]];
    } else if (move) selected = move.names.map(name => controls.get(name));
    else if (operation.element?.dataPaths || operation.element?.paste) selected = doc.addedElement.names.map(name => controls.get(name));
    else if (attribute || attributeType || renameAttribute || removeAttribute || dynamicList) {
      const table = (attribute || attributeType || renameAttribute)?.table;
      const root = table?.includes(".")
        ? doc.nodes.find(n => n.kind === "AdditionalColumns" && n.name === table)
        : doc.nodes.find(n => n.kind === "Attribute" && n.parent === "0" && n.name === (table || doc.addedElement));
      selected = [table ? doc.nodes.find(n => n.parent === root?.id && n.kind === "Column" && n.name === doc.addedElement)
        : removeAttribute && !root ? doc.nodes[0] : root];
    } else selected = [purpose || operation.appearance ? doc.nodes[0] : controls.get(doc.addedElement)];
    if (selected.some(n => !n)) throw Error(tr("Элемент не найден в предпросмотре"));
    const node = selected[0];
    if ((operation.element || operation.changeKind) && node.kind === "PictureDecoration")
      (t.pages.newPictures ??= new Set()).add(node.name);
    const after = {
      doc,
      structure,
      ref: node.id,
      changes: {},
      orders: {},
      removed: [],
      multi: selected.length > 1 ? new Set(selected.map(n => n.id)) : null,
      anchor: node.id,
      openFields: new Set(before.openFields),
      collapsed: before.collapsed,
    };
    if (kept) {
      after.ref = kept.ref;
      after.multi = kept.multi;
      after.anchor = kept.anchor;
      after.openFields = new Set(t.openFields);
      after.collapsed = new Set(t.collapsed);
    }
    // The first ChildItems section shifts the XML positions of all attributes.
    if (node.kind === "Column") {
      const table = doc.nodes.find(n => n.id === node.parent).name;
      after.openFields.add(table.split(".")[0]).add(table);
    }
    if (dynamicList || ((attribute || attributeType) && formAttributeSource(t, node))) after.openFields.add(node.name);
    if (renameAttribute && !renameAttribute.table && after.openFields.delete(renameAttribute.name))
      after.openFields.add(node.name);
    // Вложенные пути прежнего типа убрал сервер. Отметка самого реквизита остаётся только у сохраняемого типа.
    const saved = attributeType && node.props.find(p => p.savedFields);
    if (saved && !canSaveField(node.props.find(p => p.key === "Type").value || "Произвольный")) {
      const fields = saved.value.split("\n");
      if (fields.includes(node.name)) after.changes[saved.id] = fields.filter(f => f !== node.name).join("\n");
    }
    t.history.push({ structure: true, before, after });
    t.redo = [];
    metadataTools.restore(t, after);
    if (attribute || renameAttribute) {
      t.dataPane = "Реквизиты";
      t.dataQuery = "";
    }
    if (!kept) {
      t.leftPane = "elements";
      t.outlineQuery = $("filterOutline").value = "";
      t.propQuery = $("filterProps").value = "";
    }
    mark(t);
    paintDocument(t, true);
    if (rename) status(tr("Новое имя \"{name}\" · Замен в модуле при сохранении — {length} · {value}", { name: (node.name) + "", length: (rename.selected.length) + "", value: (ideSettings.saveHint()) + "" }));
    else if (move) status(tr("Перемещено элементов — {length} · {value}", { length: (selected.length) + "", value: (ideSettings.saveHint()) + "" }));
    else if (operation.element?.paste) {
      const {cleared} = doc.addedElement;
      status(cleared.length ? tr("Вставлено элементов — {count}. Очищены ссылки · {links}", { count: selected.length, links: cleared.join(" · ") }) :
        tr("Вставлено элементов — {count} · {hint}", { count: selected.length, hint: ideSettings.saveHint() }), !!cleared.length);
    }
    else if (operation.element?.dataPaths) status(tr("Добавлено элементов — {length} · {value}", { length: (selected.length) + "", value: (ideSettings.saveHint()) + "" }));
    else if (renameAttribute) status(tr("Новое имя «{name}» · Проверьте обращения в модуле · {value}", { name: (node.name) + "", value: (ideSettings.saveHint()) + "" }));
    else if (removeAttribute) status(tr("Удалено с формы «{name}» · Отменить — {value}", { name: (removeAttribute.name) + "", value: (ideSettings.commandKey("Ctrl+Z")) + "" }));
    else if (operation.appearance) status(tr("Условное оформление изменено · {hint}", { hint: ideSettings.saveHint() }));
    else if (dynamicList) {
      const warning = formList.warning(t, node.name);
      if (warning.error) window.eventLog?.report("error", warning.text);
      status(warning.text || tr("Настройки списка изменены · {value}", { value: (ideSettings.saveHint()) + "" }), !!warning.error, false);
    }
    else if (attributeType) {
      const missing = doc.nodes.flatMap(n => n.props)
        .filter(p => p.key === "DataPath" && p.value.startsWith(node.name + ".") &&
          Object.hasOwn(before.doc.formPaths, p.value) && !Object.hasOwn(doc.formPaths, p.value));
      if (missing.length) status(tr("У нового типа нет поля «{value}». Проверьте привязки на форме.", { value: (missing[0].value) + "" }), true);
      else status(tr("Изменён тип реквизита «{name}» · {value}", { name: (node.name) + "", value: (ideSettings.saveHint()) + "" }));
    }
    else if (attribute) status(tr("Перетащите реквизит на форму или нажмите «Добавить элемент» · {value}", { value: (ideSettings.saveHint()) + "" }));
    else if (operation.editCommand?.remove)
      status(tr("Удалено с формы «{name}» · Отменить — {value}", { name: operation.editCommand.name, value: ideSettings.commandKey("Ctrl+Z") }));
    else if (editingControl)
      status(tr("Изменён элемент «{name}» · {hint}", { name: node.name, hint: ideSettings.saveHint() }));
    else if (operation.element?.kind === "Button" && !operation.element.command)
      status(tr("Добавлена кнопка \"{name}\" без команды. 1С её не покажет", { name: (node.name) + "" }), true);
    else status(purpose ? tr("Изменён тип формы · {value}", { value: (ideSettings.saveHint()) + "" }) : tr("Добавлен элемент «{name}» · {value}", { name: (node.name) + "", value: (ideSettings.saveHint()) + "" }));
  }
  async function change(t, operation, afterRename) {
    if (t.previewing) throw Error(tr("Подождите завершения предыдущей операции"));
    const element = operation.element;
    if (element && t.doc.mainPaths && !operation.borrowMain) {
      const path = (element.dataPaths || [element.dataPath]).find(p => Object.hasOwn(t.doc.mainPaths, p));
      if (path) {
        const main = path.split(".")[0], doc = t.doc;
        projects.modal(tr("Заимствовать главный реквизит"),
          "<p>" + esc(tr('Для поля "{path}" нужен главный реквизит формы "{main}". Заимствовать его вместе с используемыми полями исходной формы и добавить поле?',
            { path, main })) + "</p>", tr("Заимствовать и добавить"), () => {
            if (t.doc !== doc) throw Error(tr("Форма изменилась. Повторите действие."));
            return change(t, {...operation, borrowMain: main});
          });
        return;
      }
    }
    t.previewing = preview(t, operation);
    try {
      const review = await t.previewing;
      if (review) return reviewModule(t, operation.renameItem, review, afterRename);
    } finally {
      t.previewing = null;
    }
    if (afterRename) await afterRename();
  }

  function placement(t, target, after = false, inside = false, parents = containers) {
    if (!target || target.id === "0") return {};
    if (inside) return { parent: target.name };
    const parent = t.byId.get(target.parent);
    if (!target.orderGroup || !(parent?.id === "0" || parents.has(parent?.kind))) return {};
    const siblings = ordered(
      t,
      t.doc.nodes.filter((n) => n.orderGroup === target.orderGroup),
      "id",
    ).filter((n) => !t.removed.includes(n.id));
    const next = siblings[siblings.indexOf(target) + Number(after)];
    return { parent: parent.id === "0" ? "" : parent.name, before: next?.name };
  }

  $("addFormAttribute").onclick = () => metadataTools.add(active, "Attribute");

  function changeAttribute(t, spec, editing) {
    return change(t, editing ? { attributeType: spec } : { attribute: spec });
  }

  function renameItem(t) {
    const node = t.byId.get(t.ref);
    if (t.multi || !node?.orderGroup || t.formMember) return status(tr("Выберите один элемент формы."), true);
    if (node.extensionOrigin === "borrowed")
      return status(tr("Элемент можно переименовать только в основной конфигурации."), true);
    if (!node.support || !t.support || !t.doc.formPaths) return status(tr("Элемент доступен только для чтения."), true);
    projects.modal(tr("Переименовать элемент формы"),
      `<label class="wsField"><span>${esc(tr("Имя"))}</span><span class="wsInput"><input id="formItemName" required maxlength="80"></span></label>` +
      `<p>${esc(tr("Ссылки на форме обновятся. Вы сможете выбрать, какие обращения заменить в модуле."))}</p>`,
      tr("Переименовать"), async () => {
        const newName = $("formItemName").value.trim();
        if (newName !== node.name) await change(t, { renameItem: { name: node.name, newName } });
      });
    $("formItemName").value = node.name;
    $("formItemName").select();
  }

  function reviewModule(t, rename, {rows, locked}, afterRename) {
    const hint = locked ? tr("Правила поддержки запрещают менять модуль. Изменится только форма.")
      : tr("Выберите замены в модуле. Редактор внесёт их при сохранении формы.");
    const list = rows.map(({line, before, name, after, certain}, i) =>
      '<label><input type="checkbox" value="' + i + '"' + (locked ? " disabled" : certain ? " checked" : "") + ">" +
      '<span>' + line + (certain ? "" : tr(" · возможно")) + " — <code>" + esc(before) + "<strong>" +
      esc(name) + "</strong>" + esc(after) + "</code></span></label>").join("");
    projects.modal(rename.name + " → " + rename.newName, "<p>" + hint + "</p>" +
      `<fieldset id="formItemUses" class="bindingOptions"><legend>${esc(tr("Модуль формы"))}</legend>` + list + "</fieldset>",
      tr("Переименовать"), () => {
        const selected = [...$("formItemUses").querySelectorAll("input:checked")].map(input => Number(input.value));
        return change(t, {renameItem: {...rename, selected}}, afterRename);
      });
  }

  function renameAttribute(t, node) {
    const table = node.kind === "Column" ? t.byId.get(node.parent).name : undefined;
    projects.modal(table ? tr("Переименовать колонку") : tr("Переименовать реквизит формы"),
      `<label class="wsField"><span>${esc(tr("Имя"))}</span><span class="wsInput"><input id="formAttributeName" required maxlength="80"></span></label>` +
      `<p>${esc(tr("Пути к данным на форме обновятся. Обращения в модуле нужно проверить отдельно."))}</p>`,
      tr("Переименовать"), async () => {
        const newName = $("formAttributeName").value.trim();
        if (newName !== node.name) await change(t, { renameAttribute: { name: node.name, table, newName } });
      });
    $("formAttributeName").value = node.name;
    $("formAttributeName").select();
  }

  function open(t, selected) {
    if (active !== t || button.hidden || button.disabled || t.saving || t.previewing) return;
    const batch = selectedPaths(t);
    if (batch) {
      const choices = paths(t);
      const table = choices.get(batch.dataPaths[0])?.table;
      const target = table && batch.dataPaths.every(path => choices.get(path)?.table === table) &&
        t.doc.nodes.find(n => n.kind === "Table" &&
        !t.removed.includes(n.id) && formProp(t, n, "DataPath") === table);
      return drop(t, batch, target, false, !!target);
    }
    const current = t.byId.get(t.ref);
    const kinds = t.doc.formElementKinds;
    if (!kinds || t.formMember || current?.kind === "Attribute" || current?.kind === "Column")
      return openByPath(t);
    const inside = !!kinds[current?.kind]?.length;
    const parent = inside ? current : current?.orderGroup && t.byId.get(current.parent);
    const host = parent || t.byId.get("0");
    const allowed = kinds[host.kind];
    if (!allowed?.length || host.support === 0)
      return status(tr("В выбранную группу нельзя добавить элемент."), true);
    const place = placement(t, current, true, inside, new Set(Object.keys(kinds)));
    const byPath = host.id === "0" || containers.has(host.kind)
      ? kind => openByPath(t, () => open(t, kind)) : null;
    const tables = t.doc.nodes.filter(n => n.kind === "Table" && n.extensionOrigin !== "source" && !t.removed.includes(n.id)).map(n => n.name);
    const commands = t.doc.nodes.filter(n => n.kind === "Command").map(n => n.name);
    const fields = ["Table", "ColumnGroup"].includes(host.kind) ? t.doc.formColumnKinds : t.doc.formFieldKinds;
    window.chooseFormElementKind(allowed, spec => change(t, { element: {...spec, ...place} }), byPath, selected, tables, commands, fields);
  }

  function openByPath(t, back) {
    const choices = paths(t);
    const current = t.byId.get(t.ref);
    const place = placement(t, current, true, containers.has(current?.kind));
    const field = (label, id, attrs = "") =>
      '<label class="wsField"><span>' +
      label +
      '</span><span class="wsInput"><input autocomplete="off" id="' +
      id +
      '" ' +
      attrs +
      "></span></label>";
    const select = (label, id) =>
      '<label class="wsField"><span>' + label + '</span><select id="' + id + '"></select></label>';
    const value = (id) => $(id).value.trim();
    projects.modal(
      tr("Добавить элемент"),
      `<div id="newElementEditor"><div class="wsField"><label for="newDataPath">${esc(tr("Путь к данным"))}</label>` +
        `<div class="wsInput"><input required autocomplete="off" id="newDataPath" placeholder="${esc(tr("Выберите или введите путь"))}">` +
        `<button type="button" id="chooseDataPath" aria-label="${esc(tr("Выбрать путь к данным"))}" aria-controls="newPathOptions" aria-expanded="false">` +
        icon("chevron-down") +
        "</button></div></div>" +
        `<select hidden size="6" id="newPathOptions" aria-label="${esc(tr("Доступные пути к данным"))}"></select>` +
        select(tr("Вид элемента"), "newElementKind") +
        field(tr("Имя"), "newElementName", `maxlength="80" placeholder="${esc(tr("Автоматически"))}"`) +
        field(tr("Заголовок"), "newElementTitle", `placeholder="${esc(tr("По реквизиту"))}"`) +
        select(tr("Расположение"), "newElementParent") +
        '<details id="newListColumns" hidden></details>' +
        "</div>",
      tr("Добавить"),
      async () => {
        const parent = value("newElementParent");
        const element = {
          dataPath: value("newElementKind") === "UsualGroup" ? "" : value("newDataPath"),
          name: value("newElementName"),
          title: value("newElementTitle"),
          kind: value("newElementKind"),
          parent,
          before: parent === (place.parent || "") ? place.before : undefined,
        };
        if (element.dataPath && !$("newListColumns").hidden)
          element.columns = formList.chosenColumns($("newListColumns"));
        await change(t, { element });
      },
      back,
    );
    const options = $("newPathOptions");
    const picker = $("chooseDataPath");
    const parent = $("newElementParent");
    parent.add(new Option(tr("Форма"), ""));
    for (const node of t.doc.nodes)
      if (containers.has(node.kind) && node.support && node.orderGroup && !t.removed.includes(node.id))
        parent.add(new Option(node.name, node.name));
    parent.value = place.parent || "";
    const input = $("newDataPath");
    const kind = $("newElementKind");
    if (t.formMember && choices.has(t.formMember.path)) input.value = t.formMember.path;
    else if (current?.kind === "Column") {
      const path = t.byId.get(current.parent)?.name + "." + current.name;
      if (choices.has(path)) input.value = path;
    } else if (current?.kind === "Attribute" && current.parent === "0" && choices.has(current.name))
      input.value = current.name;
    kind.onchange = () => {
      const group = kind.value === "UsualGroup";
      $("wsError").textContent = "";
      for (const option of parent.options) {
        const table = t.doc.nodes.some(n => n.kind === "Table" && n.name === option.value);
        option.disabled = group && table;
      }
      input.closest(".wsField").hidden = group;
      if (group) formList.columnPicker(t, "", $("newListColumns"));
      input.disabled = group;
      $("newElementName").required = group;
      if (!group) {
        const previous = kind.value;
        sync();
        kind.value = previous;
        return;
      }
      display(false);
      $("newElementName").placeholder = tr("Имя группы");
      $("newElementTitle").placeholder = tr("По имени группы");
      if (t.doc.nodes.some(n => n.name === parent.value && n.kind === "Table")) parent.value = "";
      $("newElementName").focus();
    };
    function sync() {
      $("wsError").textContent = "";
      const entry = choices.get(input.value.trim());
      formList.columnPicker(t, input.value.trim(), $("newListColumns"));
      kind.replaceChildren(new Option(tr("Автоматически"), ""));
      if (entry?.kinds) {
        for (const [key, label] of Object.entries(entry.kinds)) kind.add(new Option(label, key));
      } else if (entry?.kind === "Table") kind.add(new Option(tr("Таблица"), "Table"));
      else {
        kind.add(new Option(tr("Поле ввода"), "InputField"));
        kind.add(new Option(tr("Поле надписи"), "LabelField"));
        if (!entry || entry.kind === "CheckBoxField")
          kind.add(new Option(tr("Поле флажка"), "CheckBoxField"));
      }
      kind.add(new Option(tr("Обычная группа"), "UsualGroup"));
      $("newElementName").placeholder = entry ? entry.controlName || input.value.split(".").at(-1) : tr("Автоматически");
      $("newElementTitle").placeholder = entry?.title || tr("По реквизиту");
      if (entry?.table) {
        const table = t.doc.nodes.find(
          (n) =>
            n.kind === "Table" &&
            !t.removed.includes(n.id) &&
            formProp(t, n, "DataPath") === entry.table,
        );
        if (table) parent.value = table.name;
      } else if (entry && t.doc.nodes.some((n) => n.kind === "Table" && n.name === parent.value))
        parent.value = "";
    }
    function display(show, search = "") {
      picker.setAttribute("aria-expanded", String(show));
      options.hidden = !show;
      if (!show) return;
      options.replaceChildren();
      for (const [path, info] of choices) {
        if (!normalized(path + " " + info.title).includes(normalized(search))) continue;
        const label =
          info.title && info.title !== path.split(".").at(-1) ? path + " · " + info.title : path;
        options.add(new Option(label, path, false, input.value === path));
      }
      if (!options.length) {
        const empty = new Option(tr("Нет подходящих реквизитов"), "");
        empty.disabled = true;
        options.add(empty);
      }
    }
    function choose() {
      if (!options.value) return;
      input.value = options.value;
      display(false);
      sync();
      input.focus();
    }
    picker.onclick = () => {
      display(options.hidden);
      input.focus();
      input.select();
    };
    options.onclick = (e) => {
      if (e.target.tagName === "OPTION") choose();
    };
    options.onkeydown = input.onkeydown = (e) => {
      if (e.key === "Escape" && !options.hidden) {
        e.preventDefault();
        e.stopPropagation();
        display(false);
        input.focus();
      } else if (e.key === "ArrowDown" && e.target === input) {
        e.preventDefault();
        if (options.hidden) display(true);
        if (options.selectedIndex === -1) options.selectedIndex = 0;
        options.focus();
      } else if (e.key === "Enter" && !options.hidden && options.value) {
        e.preventDefault();
        choose();
      }
    };
    input.oninput = () => {
      sync();
      display(!choices.has(input.value.trim()), input.value.trim());
    };
    $("newElementEditor").oninput = () => {
      $("wsError").textContent = "";
    };
    $("newElementEditor").onfocusin = (e) => {
      if (![options, input, picker].includes(e.target)) display(false);
    };
    sync();
    input.focus();
  }

  function selectedPaths(t) {
    if (!t.fieldSelection) return;
    const rows = [...$("formData").querySelectorAll(".dataRow.picked")];
    if (rows.length === 1 && t.fieldSelection.ids.has(t.formMember?.id || t.ref)) return;
    const dataPaths = [], skipped = [];
    for (const { dataset } of rows) {
      if (dataset.formPath) dataPaths.push(dataset.formPath);
      else skipped.push(dataset.unavailable);
    }
    return { dataPaths, skipped };
  }
  async function drop(t, batch, target, after, inside) {
    const position = placement(t, target, after, inside);
    const { dataPaths, skipped } = batch;
    if (!dataPaths.length && !skipped.length) return status(tr("Выберите реквизиты формы."), true);
    try {
      if (dataPaths.length) {
        const element = dataPaths.length > 1 || skipped.length ? { dataPaths } : { dataPath: dataPaths[0] };
        const doc = t.doc;
        const info = doc.formPaths?.[element.dataPath];
        if (info?.listPart) {
          projects.modal(tr("Вид элемента"), '<select id="listPartKind"></select>', tr("Добавить"), async () => {
            if (t.doc !== doc) throw Error(tr("Форма изменилась. Повторите действие."));
            await change(t, { element: { ...element, ...position, kind: $("listPartKind").value } });
          });
          for (const [value, label] of Object.entries(info.kinds)) $("listPartKind").add(new Option(label, value));
          return;
        }
        if (info?.dynamicList) {
          projects.modal(tr("Колонки динамического списка"), '<details id="newListColumns" open></details>',
            tr("Добавить"), async () => {
              if (t.doc !== doc) throw Error(tr("Форма изменилась. Повторите действие."));
              const columns = formList.chosenColumns($("newListColumns"));
              await change(t, { element: { ...element, ...position, columns } });
            });
          formList.columnPicker(t, element.dataPath, $("newListColumns"));
          return;
        }
        await change(t, { element: { ...element, ...position } });
        if (element.dataPaths && t.doc !== doc) skipped.push(...t.doc.addedElement.skipped);
      }
    } catch (err) {
      if (!skipped.length) return status(err.message, true);
      skipped.push(err.message);
    }
    if (skipped.length) status(tr("Не добавлены поля · {value}", { value: (skipped.join(" · ")) + "" }), true);
  }
  function move(t, refs, source, target, after, inside) {
    const names = [source.name, ...[...refs].filter(id => id !== source.id).map(id => t.byId.get(id).name)];
    const position = placement(t, target, after, inside);
    change(t, { move: { names, ...position } }).catch((err) => status(err.message, true));
  }
  button.onclick = () => open(active);
  document.addEventListener("keydown", (e) => {
    if (
      active?.mode !== "form" ||
      !active.ready ||
      e.key !== "Insert" ||
      e.repeat ||
      e.ctrlKey ||
      e.altKey ||
      e.shiftKey ||
      e.metaKey ||
      document.querySelector("dialog[open]") ||
      e.target.closest("input,textarea,select,[contenteditable]")
    )
      return;
    e.preventDefault();
    $("context").hidden = true;
    open(active);
  });
  return { open, restore, drop, move, paths, selectedPaths, changeAttribute, renameAttribute, renameItem,
    submitName: (t, name, newName, afterRename) => change(t, { renameItem: {name, newName} }, afterRename),
    placement, paste: (t, element) => change(t, {element}),
    ownerDraft: t => tabs.find(tab => tab.mode === "object" && tab.n === owner(t))?.structure,
    removeAttribute: (t, removeAttribute) => change(t, { removeAttribute }),
    changeAppearance: (t, appearance) => change(t, { appearance }),
    changeList: (t, dynamicList, create = false) => change(t, create
      ? { attribute: { name: dynamicList.name, type: "DynamicList" }, dynamicList }
      : { dynamicList }),
    changeKind: (t, changeKind) => change(t, { changeKind }),
    changeDataPath: (t, changeDataPath) => change(t, { changeDataPath }),
    changeVisibility: (t, changeVisibility) => change(t, { changeVisibility }),
    changeCommandSet: (t, changeCommandSet) => change(t, { changeCommandSet }),
    editCommand: (t, editCommand) => change(t, { editCommand }),
    changeChoices: (t, changeChoices) => change(t, { changeChoices }),
    changePurpose: (t, purpose) => change(t, { purpose }) };
})();
