window.formBindings = (() => {
  const error = (e) => status(e.message, true);
  const field = (label, id, attrs = "") =>
    '<label class="wsField"><span>' +
    esc(label) +
    '</span><span class="wsInput"><input autocomplete="off" maxlength="80" id="' +
    id +
    '" ' +
    attrs +
    "></span></label>";
  const val = (id) => $(id).value.trim();
  const list = (id, names) => $(id).replaceChildren(...names.map((name) => new Option(name, name)));

  async function syncModule(t) {
    if (!t.doc.bindingInfo || t.doc.bindingInfo.moduleRevision === "missing") return;
    if (!t.n.children.some((n) => n.kind === "bsl")) {
      refreshChildren(t, await api("children", t.n.path));
      // Строки под мышью не меняем: форму с кнопкой модуля нарисует конец переноса.
      const show = async () => {
        if (formDrag.holds(t)) formDrag.defer(t, () => show().catch(error));
        else if (active === t) await activate(t);
      };
      await show();
    }
    const m = t.moduleTab;
    if (!m?.ready || m.dirty || m.saving || m.revision === t.doc.bindingInfo.moduleRevision) return;
    const previous = m.revision;
    const doc = await api("document", m.path);
    if (m.dirty || m.saving || !tabs.includes(m) || m.revision !== previous) return;
    window.reloadModule(m, doc);
  }

  function guard(t, allowDraft = false) {
    if (
      active !== t ||
      !t.ready ||
      t.support === 0 ||
      t.saving ||
      t.previewing ||
      (t.dirty && !allowDraft) ||
      t.moduleTab?.dirty ||
      t.moduleTab?.saving ||
      t.moduleTab?.loading
    )
      throw Error(tr("Проверьте права и сохраните изменения формы и её модуля."));
  }
  async function save(t, doc, options) {
    guard(t);
    if (t.revision !== doc.revision) throw Error(tr("Форма изменилась. Откройте диалог ещё раз."));
    window.checkFormSource(doc, {refs:[options.elementRef], controls:[options.button, options.before], command:options.command});
    t.saving = true;
    try {
      const result = await metadataTools.post("save", {
        path: t.path,
        revision: doc.revision,
        bindCommand: { ...options, moduleRevision: doc.bindingInfo.moduleRevision },
      });
      delete t.skippedWarning;
      window.prepareDocument(t, result, true);
      await syncModule(t);
      const selected = options.event
        ? t.byId.get(options.elementRef || "0")
        : t.doc.nodes.find(
            (n) =>
              n.kind === (options.button ? "Button" : "Command") &&
              n.name === (options.button || options.command),
          );
      t.multi = null;
      if (selected) t.ref = selected.id;
      if (options.command) t.dataPane = "Команды";
      t.leftPane = "elements";
      t.dataQuery = t.outlineQuery = "";
      $("filterOutline").value = "";
      if (active === t) paintDocument(t, true);
      borrowStatus(t, result, options.handler ? tr("Привязка сохранена · {handler}", { handler: (options.handler) + "" }) : tr("Привязка снята"));
    } finally {
      t.saving = false;
      refreshActions();
    }
    if (active === t && options.createHandler && doc.bindingInfo.moduleRevision !== t.doc.bindingInfo.moduleRevision) {
      await openHandler(t, options.handler);
      if ($("wsDialog").open) $("wsDialog").addEventListener("close", () => {
        if (t.moduleTab && active === t.moduleTab) editor.focus();
      }, {once:true});
    }
  }

  const { calls, contexts } = formHandler;
  function radio(group, key, title, initial = false, disabled = false) {
    return '<label><input type="radio" name="'+group+'" value="'+key+'"'+
      (initial ? " checked" : "")+(disabled ? " disabled" : "")+'>'+esc(title)+'</label>';
  }
  function generationFields() {
    return `<fieldset class="bindingOptions" id="bindGeneration"><legend>${esc(tr("Создание обработчика события"))}</legend>`+
      radio("generation", "client", tr("Создать на клиенте"), true)+
      radio("generation", "serverNoContext", tr("Создать на клиенте и процедуру на сервере без контекста"))+
      radio("generation", "server", tr("Создать на клиенте и процедуру на сервере"))+"</fieldset>";
  }
  function callFields({server, methodKind}) {
    const isFunction = methodKind === "Функция";
    return `<fieldset class="bindingOptions" id="bindCallType" aria-label="${esc(tr("Тип вызова"))}">`+
      (methodKind ? "" : `<legend>${esc(tr("Тип вызова"))}</legend>`)+
      Object.entries(calls).map(([key, label]) =>
        radio("callType", key, tr("Вызывать {value}", { value: tr(label).toLowerCase() }),
          key === (isFunction ? "instead" : "after"), isFunction && key !== "instead")).join("")+
      (server || methodKind ? radio("callType","controlled",tr("Вызывать вместо (с контролем)"),false,!methodKind) : "")+"</fieldset>";
  }
  function selectedOption(group) {
    return $("wsFields").querySelector('input[name="'+group+'"]:checked')?.value;
  }
  function handlerFields() {
    return field(tr("Обработчик"), "bindMethod", 'required list="bindingMethods"') +
      '<datalist id="bindingMethods"></datalist><div id="bindSignature" class="bindingInfo"></div>' +
      `<label class="bindingCheck"><input id="bindCreate" type="checkbox">${esc(tr("Создать процедуру, если её нет"))}</label>` +
      '<div id="bindNotice" class="bindingInfo"></div>';
  }
  function action(info, name, event) {
    const methods = info.methods.filter(m => formPropertyGroups.parameters(event, m) !== undefined);
    list("bindingMethods", methods.map(m => m.name));
    const input = $("bindMethod"), check = $("bindCreate");
    input.value = name;
    check.onchange = () => {
      if ($("bindGeneration")) $("bindGeneration").hidden = !check.checked;
    };
    input.oninput = () => {
      const key = input.value.trim();
      const method = methods.find(m => m.name.toLowerCase() === key.toLowerCase());
      const args = formPropertyGroups.parameters(event, method) ?? event.args;
      const warning = method?.async && /Отказ|СтандартнаяОбработка/.test(args)
        ? " " + tr("В 1С изменения параметров асинхронной процедуры не вернутся в форму.") : "";
      $("bindSignature").textContent = "&" + event.context + " · " + (method?.async ? "Асинх " : "") +
        (key || tr("Обработчик")) + "(" + args + ")" + warning;
      check.disabled = !!method;
      check.checked = !check.disabled;
      check.onchange();
    };
    input.oninput();
  }

  function openEvent(t, doc, elementRef, eventName, choice, callType) {
    const info = doc.bindingInfo;
    const target = info.eventTargets?.[elementRef];
    const borrowed = elementRef === "0" ? info.borrowed : target?.borrowed;
    const { eventLabel } = formPropertyGroups;
    const events = formPropertyGroups.events(info, elementRef);
    let row = events.find(e => e.event === (eventName || "OnOpen")) || (!eventName && events[0]);
    if (!row) throw Error(tr("Для элемента нет доступных событий."));
    const [operation, value] = choice.split(":");
    const named = operation === "use" ? value : "";
    const helper = eventName && (operation === "new" || operation === "edit" && !row.handler);
    const selectedBinding = row.bindings?.find(b => b.callType === callType) || row.bindings?.[0];
    if (operation === "remove") {
      const options = {event: row.event, elementRef, handler: ""};
      if (borrowed) options.callType = selectedBinding.callType;
      projects.modal(tr("Снять привязку"),
        "<p>" + esc(eventLabel(row) + " → " + (selectedBinding?.handler || row.handler)) +
        `</p><p>${esc(tr("Процедура останется в модуле."))}</p>`, tr("Снять привязку"), () => save(t, doc, options));
      return;
    }
    const client = () => row.context === contexts.client;
    const current = () => borrowed ? row.bindings?.find(b => b.callType === selectedOption("callType"))?.handler : row.handler;
    function generated(generation, callType) {
      return formHandler.generated(info, { elementRef, event: row.event, generation, callType });
    }
    function apply() {
      const options = {event: row.event, elementRef, createHandler: helper || $("bindCreate").checked};
      if (borrowed) options.callType = selectedOption("callType");
      if (options.createHandler) options.generation = client() ? selectedOption("generation") :
        row.context === contexts.serverNoContext ? "serverNoContext" : "server";
      options.handler = helper ? generated(options.generation, options.callType) : val("bindMethod");
      if (!options.handler) throw Error(current()
        ? tr('Введите имя обработчика или нажмите "Снять привязку". Процедура останется в модуле.')
        : tr("Введите имя обработчика."));
      return save(t, doc, options);
    }
    if (helper && !borrowed && !client()) return apply();
    const eventSelect = `<label class="wsField"><span>${esc(tr("Событие"))}</span><select id="bindEvent"></select></label>`;
    const title = helper ? eventLabel(row) : target ? tr("События · {name}", { name: (target.name) + "" }) : tr("События формы");
    projects.modal(title, (eventName ? "" : eventSelect) + (helper ? "" : handlerFields()) +
      '<div id="bindOptions"></div>', helper ? tr("ОК") : tr("Сохранить"), apply);
    // 浏览器的必填提示取决于系统语言，事件窗口自行解释如何解除绑定。
    if (!helper) $("bindMethod").required = false;
    function changeCall() {
      if (helper) return;
      $("wsError").textContent = "";
      const handler = current();
      if (!eventName && borrowed)
        $("bindEvent").selectedOptions[0].text = eventLabel(row) + (handler ? " → " + handler : "");
      const defaultName = generated(selectedOption("generation"), selectedOption("callType"));
      action(info, named || handler || defaultName, row);
      const notice = $("bindNotice");
      notice.textContent = handler ? tr("Назначен обработчик {handler}", { handler: (handler) + "" }) : tr("Обработчик ещё не назначен");
      if (handler) {
        const unlink = document.createElement("button");
        unlink.type = "button";
        unlink.textContent = tr("Снять привязку");
        unlink.onclick = () => openEvent(t, doc, elementRef, row.event, "remove", selectedOption("callType"));
        notice.append(" ", unlink);
      }
    }
    function changeEvent() {
      $("bindOptions").innerHTML = (client() ? generationFields() : "") + (borrowed ? callFields({server: !client()}) : "");
      if (borrowed) {
        const occupied = new Set(row.bindings.map(b => b.callType));
        const controls = [...$("bindCallType").querySelectorAll("input:enabled")];
        for (const control of controls) {
          const key = control.value;
          control.disabled = operation === "new" && occupied.has(key) ||
            key === "instead" && occupied.has("before") || key === "before" && occupied.has("instead");
          control.onchange = changeCall;
        }
        const preferred = eventName && operation !== "new" && selectedBinding ? selectedBinding.callType :
          row.bindings[0]?.callType || "after";
        const selected = controls.find(c => c.value === preferred && !c.disabled) || controls.find(c => !c.disabled);
        if (!selected) throw Error(tr("Нет свободного типа вызова."));
        selected.checked = true;
      }
      changeCall();
    }
    if (!eventName) {
      const select = $("bindEvent");
      const compare = (a, b) => eventLabel(a).localeCompare(eventLabel(b), document.documentElement.lang);
      for (const e of events.slice().sort(compare))
        select.add(new Option(eventLabel(e) + (e.handler ? " → " + e.handler : ""), e.event));
      select.value = row.event;
      select.onchange = () => {
        row = events.find(e => e.event === select.value);
        changeEvent();
      };
    }
    changeEvent();
    if (helper) $("bindOptions").querySelector("input:checked")?.focus();
  }

  async function open(t, mode, commandName = "", before = "", elementRef = "0", callType = "") {
    guard(t, mode === "event");
    if (t.dirty) {
      const original = t.byId.get(elementRef);
      projects.modal(
        tr("События · {name}", { name: (original.name) + "" }),
        `<p>${esc(tr("Для назначения события нужно записать изменения формы. Затем откроется выбор обработчика."))}</p>`,
        tr("Сохранить и продолжить"),
        async () => {
          guard(t, true);
          if (t.byId.get(elementRef) !== original) throw Error(tr("Выберите элемент заново."));
          await saveActive();
          if (active !== t || t.dirty) throw Error(tr("Форма не сохранена. Проверьте сообщение в строке состояния."));
          // 保存属性或重新排序会改变位置地址，不能把事件绑定到旧地址上的其他控件。
          const matches = t.doc.nodes.filter(n => n.kind === original.kind && n.name === original.name);
          if (matches.length !== 1) throw Error(tr("Не удалось однозначно определить элемент. Выберите его заново."));
          await open(t, mode, commandName, before, matches[0].id, callType);
        },
      );
      return;
    }
    const doc = await api("document", t.path);
    guard(t);
    if (t.revision !== doc.revision) throw Error(tr("Форма изменилась. Обновите навигатор."));
    const info = doc.bindingInfo;
    if (mode === "event") return openEvent(t, doc, elementRef, commandName, before, callType);
    const create = mode === "create";
    const place = mode === "place";
    const selected = t.byId.get(t.ref);
    const commandFields =
      field(tr("Кнопка"), "bindButton", 'list="bindingButtons"') +
      '<datalist id="bindingButtons"></datalist>' +
      field(tr("Команда формы"), "bindName", 'required list="bindingCommands"') +
      '<datalist id="bindingCommands"></datalist>' +
      field(tr("Заголовок"), "bindTitle");
    projects.modal(
      create ? tr("Создать команду") : place ? tr("Разместить на форме") : tr("Привязать команду"),
      commandFields + handlerFields() + generationFields(),
      tr("Сохранить"),
      async () => {
        const options = { handler: val("bindMethod"), createHandler: $("bindCreate").checked, command: val("bindName") };
        if (create && info.commands.some((c) => c.name === options.command)) throw Error(tr("Команда уже существует."));
        if (!create) options.button = val("bindButton");
        if (before) options.before = before;
        if (!$("bindTitle").disabled) options.title = val("bindTitle");
        if (options.createHandler) options.generation = selectedOption("generation");
        await save(t, doc, options);
      },
    );
    const button = $("bindButton"),
      command = $("bindName");
    list(
      "bindingButtons",
      info.buttons.map((b) => b.name),
    );
    if (!create)
      list(
        "bindingCommands",
        info.commands.map((c) => c.name),
      );
    command.readOnly = place;
    button.closest("label").hidden = create;
    button.required = !create;
    button.value = !create && !place && selected.kind === "Button" ? selected.name : "";
    command.value = create ? "" : commandName || (selected.kind === "Command" ? selected.name : "");
    let autoButton = !button.value;
    command.oninput = () => {
      const name = val("bindName");
      const existing = info.commands.find((c) => c.name === name);
      if (autoButton && !create) {
        const base = name ? "Кнопка" + name : "";
        let next = base;
        for (let i = 2; info.buttons.some((b) => b.name === next); i++) next = base + i;
        button.value = next;
      }
      $("bindTitle").disabled = !!existing;
      $("bindTitle").closest("label").hidden = !!existing;
      if (existing) $("bindTitle").value = "";
      action(info, existing?.handler || name, {context: "НаКлиенте", args: "Команда", parameterless: existing?.handler});
      const used = info.buttons.filter((b) => b.command === "Form.Command." + name);
      $("bindNotice").textContent = used.length
        ? tr("Обработчик изменится для всех кнопок команды · {value}", { value: (used.map((b) => b.name).join(", ")) + "" })
        : create
          ? tr("Команда появится в списке без кнопки.")
          : before ? tr("Новая кнопка будет размещена перед «{before}».", { before }) : tr("Новая кнопка будет размещена в конце формы.");
    };
    button.oninput = () => {
      autoButton = false;
      const existing = info.buttons.find((b) => b.name === val("bindButton"));
      if (existing && !place) {
        command.value = existing.command.startsWith("Form.Command.")
          ? existing.command.slice(13)
          : "";
        command.oninput();
      }
    };
    if (button.value) button.oninput();
    else command.oninput();
    if (create) command.focus();
  }
  function launch(t, ...args) {
    open(t, ...args).catch(error);
  }
  function writable(t, node) {
    return node?.kind === "Command" && t.doc.bindingInfo && node.support && t.support &&
      !["borrowed", "source"].includes(node.extensionOrigin);
  }
  function handlers(t) {
    const model = t.moduleTab?.model;
    if (!model) return t.doc.bindingInfo.handlers;
    // 模块未保存时，以编辑器当前版本为准，不能使用打开表单时的过程列表。
    const { methods, routines } = bslOutline(model);
    const procedures = new Set(methods.filter(m => m.kind === "Процедура").map(m => m.line));
    return routines.filter(r => procedures.has(r.line) &&
      ["наклиенте", "atclient", "наклиентенасерверебезконтекста", "atclientatservernocontext"].includes(r.directive) &&
      [...r.variables.values()].filter(v => v.kind === "Параметр").length === 1).map(r => r.name);
  }
  function actionField(t, node, box, label) {
    const current = formProp(t, node, "Action");
    const locked = !writable(t, node);
    const input = label && document.createElement("input");
    const picker = document.createElement("select");
    box.classList.add("commandAction");
    const reset = () => {
      if (input) input.value = current;
      picker.value = current;
    };
    function change(value) {
      const name = value.trim();
      if (locked || t.byId.get(node.id) !== node || name === current) return reset();
      const handler = name && handlers(t).find(n => n.toLowerCase() === name.toLowerCase());
      if (name && !handler) {
        reset();
        return status(tr("Выберите клиентскую процедуру с одним параметром."), true);
      }
      formElementsDraft.editCommand(t, {name: node.name, handler}).catch(e => {
        reset();
        error(e);
      });
    }
    if (input) {
      input.id = label.htmlFor = "commandAction";
      input.value = current;
      input.disabled = locked;
      input.autocomplete = "off";
      input.onchange = () => change(input.value);
      input.onkeydown = e => {
        if (e.key === "Escape") reset();
        if (e.key === "Enter") {
          e.preventDefault();
          input.blur();
        }
      };
      box.append(input);
    }
    picker.title = tr("Выбрать обработчик");
    picker.setAttribute("aria-label", picker.title + " · " + node.name);
    picker.disabled = locked;
    function populate() {
      const names = handlers(t);
      picker.replaceChildren(new Option(tr("Нет привязки"), ""));
      for (const name of names) picker.add(new Option(name, name));
      if (current && !names.includes(current)) {
        const missing = new Option(current, current);
        missing.disabled = true;
        picker.add(missing);
      }
      picker.value = current;
      picker.onfocus = picker.onpointerdown = null;
    }
    if (input) populate();
    else {
      // 仅展开行内下拉框时填充，避免为每条命令重复解析模块和创建所有选项。
      picker.add(new Option(current || tr("Нет привязки"), current));
      picker.onfocus = picker.onpointerdown = populate;
    }
    picker.onchange = () => change(picker.value);
    box.append(picker);
    function tool(glyph, title, click, disabled) {
      const button = document.createElement("button");
      button.type = "button";
      button.title = title;
      button.setAttribute("aria-label", title);
      button.innerHTML = icon(glyph);
      button.disabled = disabled;
      button.onclick = click;
      box.append(button);
    }
    if (current) tool("x", tr("Снять привязку · {handler}", {handler: current}), () => change(""), locked);
    if (input && current) tool("search", tr("Открыть обработчик · {handler}", {handler: current}),
      () => openHandler(t, current, true), false);
  }
  async function remove(t, node) {
    const doc = t.doc;
    const key = "form.command." + node.name.toLowerCase();
    const buttons = doc.bindingInfo.buttons.filter(b => b.command.trim().toLowerCase() === key).map(b => b.name);
    const message = [tr("Удалить команду «{name}»?", {name: node.name}),
      buttons.length && tr("Кнопки останутся без команды · {buttons}", {buttons: buttons.join(", ")}),
      tr("Процедура останется в модуле.")].filter(Boolean).join("\n");
    if (!await ask(message, {title: tr("Удалить команду"), yes: tr("Удалить"), danger: true})) return;
    if (active !== t || t.doc !== doc) throw Error(tr("Форма изменилась. Повторите действие."));
    await formElementsDraft.editCommand(t, {name: node.name, remove: true});
  }
  async function openSourceAction(t, name) {
    const doc = t.doc;
    const source = await projects.resolveOriginal(t.n);
    if (!source || active !== t || t.doc !== doc) return;
    if (!source.children) await bslContext.expandMetadata(source);
    if (active !== t || t.doc !== doc) return;
    await openHandler(t, name, true, source);
  }

  function buttonActions(t, button, add) {
    if (button.kind !== "Button") return;
    const match = /^Form\.Command\.([^.]+)$/i.exec(formProp(t, button, "CommandName"));
    if (!match) return;
    const linked = n => n.kind === "Command" && n.name.toLowerCase() === match[1].toLowerCase();
    const node = t.doc.nodes.find(linked) || t.doc.baseFormMembers?.find(linked);
    if (!node) return;
    const inherited = node.extensionOrigin === "source";
    add(tr("Перейти к команде формы"), "arrow-up-right", false, () => {
      t.dataPane = "Команды";
      t.dataQuery = "";
      t.changedFormOnly = false;
      if (inherited) selectItem(t, node.parent, true, true, null, node);
      else selectItem(t, node.id);
      $("formData").querySelector('[data-field="' + CSS.escape(node.id) + '"]')?.focus();
    });
    const handler = formProp(t, node, "Action");
    add(tr("Перейти к обработчику"), "code", !handler, () => {
      if (inherited) openSourceAction(t, handler).catch(error);
      else openHandler(t, handler, true).catch(error);
    });
  }
  function commandActions(t, node) {
    const locked = !writable(t, node) || t.previewing || t.saving;
    const handler = node && formProp(t, node, "Action");
    function properties(edit) {
      t.propQuery = $("filterProps").value = "";
      selectItem(t, node.id, false, true);
      if (edit) $("commandAction")?.select();
      else $("filterProps").focus();
    }
    return [
      [tr("Создать команду"), "plus", !t.doc.bindingInfo || !t.support, () => launch(t, "create")],
      [tr("Изменить"), "pencil", locked, () => properties(true), "F2"],
      [tr("Удалить"), "trash-2", locked, () => remove(t, node).catch(error), "Alt+Shift+Del"],
      [tr("Перейти"), "arrow-up-right", !handler, () => openHandler(t, handler, true), "F12"],
      // 命令的动作随表单一起进入扩展；没有动作时只采用表单。
      ...(projects.borrowTargets(t.n).length
        ? [[tr("Добавить в расширение"), "file-plus", false, () => projects.borrowHandler(t, handler).catch(error)]]
        : []),
      [tr("Свойства"), "sliders-horizontal", !node, () => properties(false), "Alt+Enter"],
    ];
  }
  function toolbar(t) {
    $("formPurpose").hidden = !t.doc.documentPurpose;
    $("formPurpose").disabled = !t.support;
    $("formPurpose").onclick = () => metadataTools.editPurpose(t);
    for (const id of ["bindCommand", "formEvents"]) $(id).hidden = !t.doc.bindingInfo;
    $("bindCommand").onclick = () => launch(t, "bind");
    $("formEvents").onclick = () =>
      launch(t, "event", "", "", t.doc.bindingInfo?.eventTargets?.[t.ref] ? t.ref : "0");
  }
  function commands(t, host) {
    if (!t.doc.bindingInfo || t.dataPane !== "Команды") return;
    const bar = document.createElement("div");
    bar.className = "commandActions";
    for (const [label, mode] of [
      [tr("Создать команду"), "create"],
      [tr("Разместить на форме"), "place"],
    ]) {
      const b = document.createElement("button");
      b.textContent = label;
      b.disabled = mode === "place" && t.byId.get(t.ref)?.kind !== "Command";
      b.onclick = () => launch(t, mode);
      bar.append(b);
    }
    host.prepend(bar);
  }
  return { toolbar, commands, launch, syncModule, callFields, actionField, commandActions, buttonActions };
})();
