window.formPropertyGroups = (() => {
  const sections = [
    [tr.mark("Основные"), "Title AutoTitle Enabled Customizable Group"],
    [
      tr.mark("Использование"),
      "CommandBarLocation MobileDeviceCommandBarContent CommandSet WindowOpeningMode EnterKeyBehavior AutoFillCheck AutoURL AutoTime UsePostingMode RepostOnWrite ChildrenAlign ShowTitle ShowCloseButton ConversationsRepresentation CollapseItemsByImportanceVariant UseForFoldersAndItems AutoSaveDataInSettings SaveDataInSettings SaveWindowSettings",
    ],
    [
      tr.mark("Оформление"),
      "ScalingMode ScaleVariant ConditionalAppearance HorizontalSpacing VerticalSpacing",
    ],
    [
      tr.mark("Расположение"),
      "HorizontalAlign VerticalAlign ChildItemsTitleLocation Width Height Scale VerticalScroll",
    ],
  ];
  const labels = {
    Customizable: tr("Разрешить изменять форму"),
    Group: tr("Группировка"),
    CommandSet: tr("Состав команд"),
    WindowOpeningMode: tr("Режим блокировки при открытии окна"),
    ChildrenAlign: tr("Выравнивание элементов и заголовков"),
    HorizontalAlign: tr("Горизонтальное положение подчинённых"),
    VerticalAlign: tr("Вертикальное положение подчинённых"),
    ChildItemsTitleLocation: tr("Положение заголовков подчинённых"),
    ConditionalAppearance: tr("Условное оформление"),
    ShowTitle: tr("Отображать заголовок"),
    CommandBarLocation: tr("Положение командной панели"),
  };
  const links = new Set(["CommandSet", "MobileDeviceCommandBarContent", "ConditionalAppearance"]);
  const special = {
    OnOpen: tr("При открытии на клиенте"),
    OnClose: tr("При закрытии на клиенте"),
    BeforeClose: tr("Перед закрытием на клиенте"),
    ActivationProcessing: tr("Обработка активации объекта на клиенте"),
    ChoiceProcessing: tr("Обработка выбора на клиенте"),
    NewWriteProcessing: tr("Обработка записи нового объекта на клиенте"),
    ExternalEvent: tr("Внешнее событие на клиенте"),
  };
  function events(info, ref) {
    if (!info) return [];
    if (ref === "0") return info.events;
    const target = info.eventTargets?.[ref];
    return target
      ? (info.eventTypes[target.type] || []).map((e) => ({
          ...e,
          handler: target.handlers[e.event] || "",
          bindings: target.bindings?.[e.event] || [],
        }))
      : [];
  }
  function parameters(event, method) {
    if (!method || method.context !== event.context || (method.async && event.context !== "НаКлиенте")) return;
    if (!method.count && method.name === event.parameterless) return "";
    return [event.args, ...(event.alternatives || [])].find(
      args => (args ? args.split(",").length : 0) === method.count);
  }
  function eventLabel(event) {
    return document.documentElement.lang === "en" ? event.event : event.name;
  }
  function caption(name) {
    return name
      .replace(/([а-яёa-z])([А-ЯЁA-Z])/g, "$1 $2")
      .replace(/ ([А-ЯЁ])(?=[а-яё])/g, (_, l) => " " + l.toLowerCase());
  }
  function properties(t, node) {
    if (!t.formMember && node.extensionOrigin === "source") $("propHelp").textContent = formOrigin(node);
    const info = t.doc.bindingInfo;
    const root = node.kind === "Form";
    const rows = events(info, node.id);
    const known = new Set(rows.map((e) => e.event));
    const props = node.props.filter((p) => p.key !== "BaseForm" && !known.has(p.event));
    const result = [];
    if (node.kind === "Attribute" && node.parent === "0") {
      const otherMain = t.doc.nodes.some(n => n !== node && n.kind === "Attribute" &&
        n.parent === "0" && formProp(t,n,"MainAttribute") === "true");
      const mainKeys = ["Name", "Title", "Type", "MainAttribute"];
      const usageKeys = ["SavedData", "View", "Edit", "FunctionalOptions", "FillCheck", "UseAlways", "Save"];
      const captions = { View:tr("Просмотр"), Edit:tr("Редактирование") };
      const list = formList.properties(t, node);
      for (const key of [...mainKeys, ...usageKeys]) {
        if (key === usageKeys[0]) result.push(...list);
        for (const p of props.filter(p => p.key === key)) {
          result.push({ ...p, group: mainKeys.includes(key) ? tr.mark("Основные") : tr.mark("Использование"),
            ...(p.savedFields && { display: valueOfProp(t, p).replaceAll("\n", ", ") }),
            label: captions[key] || p.label, disabled: p.disabled || (key === "MainAttribute" && otherMain) });
        }
      }
      return result.concat(props.filter(p => !mainKeys.includes(p.key) && !usageKeys.includes(p.key) &&
        !(list.length && p.key === "Settings")));
    }
    if (root) {
      const byKey = Map.groupBy(props, (p) => p.key);
      const owner = info?.ownerKind || t.n.parent?.parent?.kind;
      for (const [group, keys] of sections)
        for (const key of keys.split(" ")) {
          const fields = byKey.get(key) || [];
          byKey.delete(key);
          if (["AutoTime", "UsePostingMode", "RepostOnWrite"].includes(key) && owner !== "Document")
            continue;
          if (
            key === "UseForFoldersAndItems" &&
            !["Catalog", "ChartOfCharacteristicTypes"].includes(owner)
          )
            continue;
          if (links.has(key)) {
            result.push({
              key,
              group,
              label: labels[key] || fields[0]?.label || key,
              kind: "formDetail",
              value: tr("Открыть"),
            });
          } else {
            for (const prop of fields) result.push({ ...prop, group, label: labels[key] || prop.label });
          }
        }
      for (const p of props) {
        if (!byKey.has(p.key) || p.kind === "handler") continue;
        if (
          p.implicit &&
          /^(Report|DetailsData|VariantAppearance|AutoShowState|CustomSettingsFolder|ViewModeApplicationOnSetReportResult)/.test(
            p.key,
          ) &&
          owner !== "Report"
        )
          continue;
        result.push({ ...p, group: tr.mark("Дополнительно") });
      }
    } else result.push(...props.filter((p) => p.kind !== "handler"));
    for (const e of rows) {
      result.push({
        key: e.event,
        label: e.name,
        display: (root && special[e.event]) || caption(eventLabel(e)),
        kind: "formEvent",
        group: tr.mark("События"),
        value: e.bindings?.map(b => b.handler).join(" ") || e.handler,
        signature: e,
      });
    }
    result.push(...props.filter((p) => p.kind === "handler"));
    return result;
  }
  async function details(t, p) {
    if (p.key === "ConditionalAppearance") return formAppearance.open(t);
    const raw = await api("text", t.path);
    if (active !== t) return;
    const root = new DOMParser().parseFromString(raw, "application/xml").documentElement;
    const items = Array.from(root.children).filter((c) => c.localName === p.key);
    const lines = items.flatMap((c) =>
      Array.from(c.querySelectorAll("*"))
        .filter((x) => !x.childElementCount && x.textContent.trim())
        .map((x) => x.textContent.trim()),
    );
    const text = lines.join("\n") || tr("В сохранённой форме отдельные настройки не заданы.");
    projects.modal(tr("{label} · просмотр", { label: (p.label) + "" }), "<pre>" + esc(text) + "</pre>", tr("Закрыть"), () => {});
  }
  function row(t, node, p) {
    const div = document.createElement("div");
    div.className = "property eventProperty";
    div.dataset.key = p.key;
    const label = document.createElement("label");
    const name = p.kind === "formEvent" ? eventLabel(p.signature) : p.label;
    for (const word of name.split(/(?<=[а-яёa-z])(?=[А-ЯЁA-Z])/)) {
      if (label.childNodes.length) label.append(document.createElement("wbr"));
      label.append(word);
    }
    label.title = p.display || p.label;
    div.append(label);
    if (p.kind === "formDetail") {
      const open = document.createElement("button");
      open.textContent = p.list ? p.value : tr("Открыть");
      if (p.removeAlways) {
        open.title = tr("Убрать только эти поля из списка \"Использовать всегда\" — {value}", { value: (p.removeAlways.join(", ")) + "" });
        open.onclick = () => formElementsDraft.changeList(t, { name: node.name, removeAlways: p.removeAlways })
          .catch(e => status(e.message, true));
      } else if (p.list) {
        open.title = tr("Открыть настройки списка");
        open.onclick = () => formList.open(t, node, p.key);
        div.ondblclick = () => formList.open(t, node, p.key);
      } else open.onclick = () => details(t, p).catch((e) => status(e.message, true));
      div.append(open);
      return div;
    }
    const event = p.signature;
    const info = t.doc.bindingInfo;
    const borrowed = node.id === "0" ? info.borrowed : info.eventTargets?.[node.id]?.borrowed;
    const bound = borrowed && event.bindings?.length ? event.bindings :
      [{callType:"", handler:event.handler || ""}];
    div.classList.toggle("boundEvent", bound.some(b => b.handler));
    const list = document.createElement("div");
    list.className = "eventBindings";
    const locked = node.support === 0 || t.support === 0;
    for (const [index, binding] of bound.entries()) {
      const {handler, callType} = binding;
      const box = document.createElement("div");
      box.className = "eventPicker eventBinding";
      box.dataset.callType = callType;
      const call = callType && tr(formHandler.calls[callType]);
      if (call) {
        const mark = document.createElement("i");
        mark.className = "callTypeMark";
        mark.title = tr("Вызывать {value}", { value: (call.toLowerCase()) + "" });
        mark.setAttribute("aria-hidden","true");
        box.append(mark);
      }
      const select = document.createElement("select");
      select.id = "event-" + event.event + (index ? "-" + callType : "");
      if (!index) label.htmlFor = select.id;
      select.setAttribute("aria-label", name + (call ? " · " + call : ""));
      select.title = (call ? call + " · " : "") + "&" + event.context + " · " +
        (handler || event.name) + "(" +
        (parameters(event, info.methods.find(m => m.name === handler)) ?? event.args) + ")";
      label.title += "\n" + select.title;
      select.add(new Option(handler, ""));
      select.add(new Option(handler ? tr("Изменить обработчик…") : tr("Создать обработчик…"), "edit"));
      if (bound.length === 1 && call) select.add(new Option(tr("Добавить обработчик…"), "new"));
      for (const method of info.methods) {
        if (method.name !== handler && parameters(event, method) !== undefined)
          select.add(new Option(method.name, "use:" + method.name));
      }
      if (handler) select.add(new Option(tr("Снять привязку…"), "remove"));
      const launch = choice => formBindings.launch(t, "event", event.event, choice, node.id, callType);
      select.disabled = locked;
      select.onchange = () => {
        const choice = select.value;
        select.value = "";
        if (choice) launch(choice);
      };
      box.append(select);
      function tool(cls, glyph, title, disabled, click) {
        const button = document.createElement("button");
        button.className = cls;
        button.title = title;
        button.setAttribute("aria-label", title);
        button.disabled = disabled;
        button.innerHTML = icon(glyph);
        button.onclick = click;
        box.append(button);
      }
      tool("clearEvent", "x", handler ? tr("Снять привязку · {handler}", { handler: (handler) + "" }) : tr("Нет привязки"),
        locked || !handler, () => launch("remove"));
      tool("openEvent", "search", handler ? tr("Открыть обработчик · {handler}", { handler: (handler) + "" }) : tr("Создать обработчик…"),
        !handler && locked, () => handler ? openHandler(t, handler) : launch("edit"));
      list.append(box);
    }
    div.append(list);
    return div;
  }

  function comparison(t) {
    const toggle = $("changedPropsOnly");
    const node = t.mode === "form" && (t.formMember || t.byId.get(t.ref));
    const original = n => ["extension", "borrowed", "source"].includes(n?.extensionOrigin);
    const enabled = node && borrowedForm(t) && original(node) &&
      (!t.multi || [...t.multi].every(id => original(t.byId.get(id))));
    toggle.hidden = !enabled;
    toggle.classList.toggle("pressed", !!enabled && !!t.changedPropsOnly);
    toggle.setAttribute("aria-pressed", String(!!enabled && !!t.changedPropsOnly));
    toggle.onclick = () => {
      t.changedPropsOnly = !t.changedPropsOnly;
      paintPalette(t);
    };
    if (!enabled) return;
    function changed(p) {
      if (p.ids) return p.ids.some(id => changed(t.props.get(id)));
      if (p.kind === "formEvent") return !!node.changedEvents?.includes(p.key);
      if (p.kind === "formDetail") return !!node.changedProperties?.includes(p.list ? "Settings" : p.key);
      if (node.field) return !!node.field.changedProperties?.includes(p.key);
      return p.extensionChanged || valueOfProp(t, p) !== (p.baseValue ?? p.value);
    }
    function decorate(row, p) {
      function update() {
        const edited = !!changed(p);
        row.classList.toggle("changedProperty", edited);
        row.classList.toggle("inheritedProperty", !edited);
        if (!edited && t.changedPropsOnly) {
          const repaint = () => {
            if (active === t && row.isConnected && !changed(p)) paintPalette(t);
          };
          // Keep a text editor usable when the current keystroke happens to match the original.
          if (row.querySelector("textarea:focus, input:not([type=checkbox]):focus"))
            row.addEventListener("focusout", repaint, {once:true});
          else queueMicrotask(repaint);
        }
      }
      update();
      for (const control of row.querySelectorAll("input, select, textarea")) control.addEventListener("input", update);
    }
    return {changed, decorate, only: !!t.changedPropsOnly};
  }
  return { events, eventLabel, parameters, properties, row, comparison };
})();
