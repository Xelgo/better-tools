window.formPropertyGroups = (() => {
  const sections = [
    ["Основные", "Title AutoTitle Enabled Customizable Group"],
    [
      "Использование",
      "CommandBarLocation MobileDeviceCommandBarContent CommandSet WindowOpeningMode EnterKeyBehavior AutoFillCheck AutoURL AutoTime UsePostingMode RepostOnWrite ChildrenAlign ShowTitle ShowCloseButton ConversationsRepresentation CollapseItemsByImportanceVariant UseForFoldersAndItems AutoSaveDataInSettings SaveDataInSettings SaveWindowSettings",
    ],
    [
      "Оформление",
      "ScalingMode ScaleVariant ConditionalAppearance HorizontalSpacing VerticalSpacing",
    ],
    [
      "Расположение",
      "HorizontalAlign VerticalAlign ChildItemsTitleLocation Width Height Scale VerticalScroll",
    ],
  ];
  const labels = {
    Customizable: "Разрешить изменять форму",
    Group: "Группировка",
    CommandSet: "Состав команд",
    WindowOpeningMode: "Режим блокировки при открытии окна",
    ChildrenAlign: "Выравнивание элементов и заголовков",
    HorizontalAlign: "Горизонтальное положение подчинённых",
    VerticalAlign: "Вертикальное положение подчинённых",
    ChildItemsTitleLocation: "Положение заголовков подчинённых",
    ConditionalAppearance: "Условное оформление",
    ShowTitle: "Отображать заголовок",
    CommandBarLocation: "Положение командной панели",
  };
  const links = new Set(["CommandSet", "MobileDeviceCommandBarContent", "ConditionalAppearance"]);
  const special = {
    OnOpen: "При открытии на клиенте",
    OnClose: "При закрытии на клиенте",
    BeforeClose: "Перед закрытием на клиенте",
    ActivationProcessing: "Обработка активации объекта на клиенте",
    ChoiceProcessing: "Обработка выбора на клиенте",
    NewWriteProcessing: "Обработка записи нового объекта на клиенте",
    ExternalEvent: "Внешнее событие на клиенте",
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
    if (method?.context !== event.context || (method.async && event.context !== "НаКлиенте")) return;
    if (!method.count && method.name === event.parameterless) return "";
    return [event.args, ...(event.alternatives || [])].find(
      args => (args ? args.split(",").length : 0) === method.count);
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
      const captions = { View:"Просмотр", Edit:"Редактирование" };
      const list = formList.properties(t, node);
      for (const key of [...mainKeys, ...usageKeys]) {
        if (key === usageKeys[0]) result.push(...list);
        for (const p of props.filter(p => p.key === key)) {
          result.push({ ...p, group: mainKeys.includes(key) ? "Основные" : "Использование",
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
              value: "Открыть",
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
        result.push({ ...p, group: "Дополнительно" });
      }
    } else result.push(...props.filter((p) => p.kind !== "handler"));
    for (const e of rows) {
      result.push({
        key: e.event,
        label: e.name,
        display: (root && special[e.event]) || caption(e.name),
        kind: "formEvent",
        group: "События",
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
    const text = lines.join("\n") || "В сохранённой форме отдельные настройки не заданы.";
    projects.modal(p.label + " · просмотр", "<pre>" + esc(text) + "</pre>", "Закрыть", () => {});
  }
  function row(t, node, p) {
    const div = document.createElement("div");
    div.className = "property eventProperty";
    div.dataset.key = p.key;
    const label = document.createElement("label");
    for (const word of p.label.split(/(?<=[а-яёa-z])(?=[А-ЯЁA-Z])/)) {
      if (label.childNodes.length) label.append(document.createElement("wbr"));
      label.append(word);
    }
    label.title = p.display || p.label;
    div.append(label);
    if (p.kind === "formDetail") {
      const open = document.createElement("button");
      open.textContent = p.list ? p.value : "Открыть";
      if (p.removeAlways) {
        open.title = "Убрать только эти поля из списка \"Использовать всегда\" — " + p.removeAlways.join(", ");
        open.onclick = () => formElementsDraft.changeList(t, { name: node.name, removeAlways: p.removeAlways })
          .catch(e => status(e.message, true));
      } else if (p.list) {
        open.title = "Открыть настройки списка";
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
    const calls = {before:"Перед", after:"После", instead:"Вместо"};
    const locked = node.support === 0 || t.support === 0;
    for (const [index, binding] of bound.entries()) {
      const {handler, callType} = binding;
      const box = document.createElement("div");
      box.className = "eventPicker eventBinding";
      box.dataset.callType = callType;
      const call = calls[callType];
      if (call) {
        const mark = document.createElement("i");
        mark.className = "callTypeMark";
        mark.title = "Вызывать " + call.toLowerCase();
        mark.setAttribute("aria-hidden","true");
        box.append(mark);
      }
      const select = document.createElement("select");
      select.id = "event-" + event.event + (index ? "-" + callType : "");
      if (!index) label.htmlFor = select.id;
      select.setAttribute("aria-label", p.label + (call ? " · " + call : ""));
      select.title = (call ? call + " · " : "") + "&" + event.context + " · " +
        (handler || event.name) + "(" +
        (parameters(event, info.methods.find(m => m.name === handler)) ?? event.args) + ")";
      label.title += "\n" + select.title;
      select.add(new Option(handler, ""));
      select.add(new Option(handler ? "Изменить обработчик…" : "Создать обработчик…", "edit"));
      if (bound.length === 1 && call) select.add(new Option("Добавить обработчик…", "new"));
      for (const method of info.methods) {
        if (method.name !== handler && parameters(event, method) !== undefined)
          select.add(new Option(method.name, "use:" + method.name));
      }
      if (handler) select.add(new Option("Снять привязку…", "remove"));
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
      tool("clearEvent", "x", handler ? "Снять привязку · " + handler : "Нет привязки",
        locked || !handler, () => launch("remove"));
      tool("openEvent", "search", handler ? "Открыть обработчик · " + handler : "Создать обработчик…",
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
  return { events, parameters, properties, row, comparison };
})();
