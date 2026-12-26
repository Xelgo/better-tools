window.subscriptions = (() => {
  const prop = (node, key) => node.props.find(p => p.key === key);
  const read = (t, node, key) => {
    const p = prop(node, key);
    return p ? valueOfProp(t, p) : "";
  };
  const sources = value => value.split("\n").filter(Boolean);
  const typeKey = ref => ref.split(".")[0].replace(/^cfg:/, "");
  const collator = new Intl.Collator("ru");

  function events(t, value) {
    const groups = sources(value).map(ref => t.doc.subscriptionTypes[typeKey(ref)]?.events || []);
    return (groups[0] || []).filter(event => groups.every(group =>
      group.some(other => other.alias === event.alias && other.args === event.args)));
  }

  function selected(t, node) {
    const alias = read(t, node, "Event");
    return events(t, read(t, node, "Source")).find(e => e.alias === alias);
  }

  function eventField(t, node, p) {
    const source = read(t, node, "Source");
    const items = events(t, source);
    // 未识别的外部类型仍允许沿用原来的文本编辑方式。
    if (source && sources(source).some(ref => !t.doc.subscriptionTypes[typeKey(ref)])) return p;
    const choices = { "": "" };
    for (const e of items) choices[e.alias] = e.name;
    const current = valueOfProp(t, p);
    if (current && !Object.hasOwn(choices, current)) choices[current] = current;
    return { ...p, kind: "choice", choices, disabled: !items.length && !current };
  }

  function changeSource(t, node, p, after) {
    const before = valueOfProp(t, p);
    if (before === after || active !== t || t.saving || t.support === 0 || node.support === 0) return;
    const values = [{ id: p.id, before, after }];
    const event = prop(node, "Event");
    const current = event && valueOfProp(t, event);
    if (current && !events(t, after).some(e => e.alias === current)) {
      values.push({ id: event.id, before: current, after: "" });
    }
    t.history.push({ ref: node.id, page: t.objectPage, values });
    t.redo = [];
    for (const item of values) applyValue(t, t.props.get(item.id), item.after);
    mark(t);
    paintDocument(t);
  }

  function button(title, symbol, action) {
    const b = document.createElement("button");
    b.title = title;
    b.setAttribute("aria-label", title);
    b.innerHTML = icon(symbol);
    b.onclick = () => Promise.resolve(action()).catch(err => status(err.message, true));
    return b;
  }

  function sourceField(t, node, p, label, central) {
    const box = document.createElement("div"), field = document.createElement("select");
    box.className = "formatProperty";
    label.htmlFor = field.id = (central ? "page-" : "prop-") + p.id;
    const value = valueOfProp(t, p);
    const entries = new Map();
    for (const [key, type] of Object.entries(t.doc.subscriptionTypes)) {
      const ref = "cfg:" + key;
      if (type.generic) entries.set(ref, type.label);
      for (const item of projects.group(type.kind, t.n)) {
        entries.set(ref + "." + item.label, type.label + "." + item.label);
      }
    }
    for (const ref of sources(value)) {
      if (!entries.has(ref)) entries.set(ref, ref.replace(/^cfg:/, ""));
    }
    const choices = Array.from(entries).sort((a, b) => collator.compare(a[1], b[1]));
    field.append(new Option("", ""));
    if (value.includes("\n")) field.append(new Option(sources(value).map(v => entries.get(v)).join(", "), value));
    for (const [ref, title] of choices) field.append(new Option(title, ref));
    field.value = value;
    field.title = field.selectedOptions[0]?.text || tr("Выбрать источник");
    field.onchange = () => changeSource(t, node, p, field.value);
    const more = button(tr("Выбрать источники"), "ellipsis", () => {
      const checked = new Set(sources(value));
      projects.modal(tr("Выбор источников"),
        `<input id="eventSearch" type="search" aria-label="${esc(tr("Поиск источника"))}" placeholder="${esc(tr("Поиск источника"))}">` +
        `<select id="moduleEventList" multiple aria-label="${esc(tr("Источники"))}"></select>` +
        '<div id="eventSignature"></div>', tr("ОК"), () => {
          if (field.isConnected) changeSource(t, node, p, [...checked].join("\n"));
        });
      const search = $("eventSearch"), list = $("moduleEventList");
      const summary = () => $("eventSignature").textContent = tr("Выбрано источников — {size}. Удерживайте {modifier} для выбора нескольких строк.",
        { size: (checked.size) + "", modifier: (ideSettings.modifier) + "" });
      search.oninput = () => {
        const query = search.value.trim().toLowerCase();
        const fragment = document.createDocumentFragment();
        for (const [ref, title] of choices) {
          if (title.toLowerCase().includes(query)) fragment.append(new Option(title, ref, false, checked.has(ref)));
        }
        list.replaceChildren(fragment);
      };
      list.onchange = () => {
        for (const item of list.options) {
          if (item.selected) checked.add(item.value);
          else checked.delete(item.value);
        }
        summary();
      };
      search.oninput();
      summary();
      search.focus();
    });
    field.disabled = more.disabled = t.support === 0 || node.support === 0;
    box.append(field, more);
    return box;
  }

  function handlerField(t, node, p, field) {
    const box = document.createElement("div");
    box.className = "formatProperty";
    const create = button(tr("Создать обработчик"), "ellipsis", () => chooseModule(t, node, p));
    const go = button(tr("Перейти к обработчику"), "arrow-up-right", () => navigate(t, valueOfProp(t, p)));
    create.className = "createHandler";
    go.className = "goHandler";
    create.disabled = field.disabled || !selected(t, node);
    go.disabled = !valueOfProp(t, p).trim();
    box.append(field, create, go);
    return box;
  }

  function update(t, node) {
    const disabled = t.support === 0 || node.support === 0 || !selected(t, node);
    for (const b of document.querySelectorAll(".property .createHandler")) b.disabled = disabled;
    for (const b of document.querySelectorAll(".property .goHandler")) b.disabled = !read(t, node, "Handler").trim();
  }

  async function navigate(t, reference) {
    const match = /^(?:CommonModule\.)?([^.]+)\.([^.]+)$/i.exec(reference.trim());
    if (!match) throw Error(tr("Укажите общий модуль и имя процедуры"));
    const owner = projects.group("CommonModule", t.n).find(n => n.label.toLowerCase() === match[1].toLowerCase());
    if (!owner) throw Error(tr("Общий модуль не найден"));
    const mod = await resolveFileNode(owner.path.slice(0, -4) + "/Ext/Module.bsl");
    if (active !== t) return;
    if (!mod) throw Error(tr("Модуль не найден в дереве конфигурации"));
    const tab = await show(mod);
    if (active !== tab || !tab?.ready) return;
    const method = bslOutline(tab.model).methods.find(m =>
      m.kind === "Процедура" && m.name.toLowerCase() === match[2].toLowerCase());
    if (method) window.jumpLine(method.line, method.column);
    else status(tr("Обработчик не найден в этом модуле · {value}", { value: (match[2]) + "" }), true);
  }

  function canEdit(item) {
    const draft = tabs.find(tab => tab.path === item.path && tab.mode === "object" && tab.ready);
    if (!draft) return true;
    return draft.support !== 0 && read(draft, draft.doc.nodes[0], "Server") !== "false";
  }

  async function chooseModule(t, node, p) {
    const event = selected(t, node);
    if (!event) return;
    return createHandler(t, node, p, ["Источник", event.args].filter(Boolean).join(", "),
      () => selected(t, node) === event);
  }

  async function createHandler(t, node, p, args, stillSelected = () => true) {
    const before = valueOfProp(t, p);
    const valid = () => tabs.includes(t) && !t.saving && t.support !== 0 && node.support !== 0 &&
      t.props.get(p.id) === p && stillSelected() && valueOfProp(t, p) === before;
    if (active !== t || !valid()) return;
    const modules = (await api("subscription-modules", t.path)).filter(canEdit);
    if (active !== t || !valid() || $("wsDialog").open) return;
    projects.modal(tr("Выбор модуля"),
      `<label for="moduleEventList">${esc(tr("Серверный общий модуль"))}</label>` +
      '<select id="moduleEventList" size="9"></select>' +
      `<label for="eventSearch">${esc(tr("Имя процедуры"))}</label><input id="eventSearch" autocomplete="off">` +
      '<div id="eventSignature"></div>', tr("ОК"), async () => {
        const item = modules[list.selectedIndex];
        const name = input.value.trim();
        if (!item || active !== t || !valid()) throw Error(tr("Выберите модуль для текущего объекта"));
        if (!/^[\p{L}_][\p{L}\d_]*$/u.test(name)) throw Error(tr("Укажите корректное имя процедуры"));
        const mod = await resolveFileNode(item.path.slice(0, -4) + "/Ext/Module.bsl");
        const [allowed] = await api("subscription-modules", item.path);
        // 展开的树节点可能保留旧的锁状态。以重新读取的支持规则和编辑器的只读状态为准。
        if (!mod || allowed?.path !== item.path || !canEdit(item))
          throw Error(tr("Модуль больше недоступен для создания обработчика"));
        if (active !== t || !valid() || !list.isConnected || !$("wsDialog").open) return;
        const tab = await show(mod);
        if (active !== tab || !tab?.ready || editor.getModel() !== tab.model || !valid() ||
            !list.isConnected || !$("wsDialog").open) return;
        if (tab.saving || tab.support === 0 || editor.getOption(monaco.editor.EditorOption.readOnly))
          throw Error(tr("Модуль доступен только для чтения"));
        const hit = bslOutline(tab.model).methods.find(m =>
          m.kind !== "Область" && m.name.toLowerCase() === name.toLowerCase());
        if (hit) {
          window.jumpLine(hit.line, hit.column);
          status(tr("Имя уже занято в модуле · {name}", { name: (hit.name) + "" }), true);
          return;
        }
        const pos = moduleEvents.insert(editor, tab.model, { name, args, exported: true });
        const after = "CommonModule." + item.name + "." + name;
        if (after !== before) {
          t.history.push({ ref: node.id, page: t.objectPage, id: p.id, before, after });
          t.redo = [];
          applyValue(t, p, after);
          mark(t);
        }
        updateMethods(tab);
        window.jumpLine(pos.line, pos.column);
      });
    const list = $("moduleEventList"), input = $("eventSearch");
    for (const m of modules) list.append(new Option(m.name, m.path));
    list.selectedIndex = modules.length ? 0 : -1;
    input.value = node.name;
    input.oninput = () => {
      $("eventSignature").textContent = "Процедура " + input.value.trim() + "(" + args + ") Экспорт";
    };
    input.oninput();
    list.ondblclick = () => $("wsApply").click();
    if (!modules.length) {
      $("wsApply").disabled = input.disabled = true;
      $("wsError").textContent = tr("Нет доступных для изменения серверных общих модулей");
    }
    list.focus();
  }

  return { sourceField, eventField, handlerField, update, navigate, createHandler };
})();
