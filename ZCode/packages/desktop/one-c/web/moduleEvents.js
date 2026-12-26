window.moduleEvents = (() => {
  function entries(t) {
    return t?.mode === "bsl" ? t.moduleEvents || [] : [];
  }

  function existing(model, event) {
    const keys = [event.name, event.alias].map((n) => n.toLowerCase());
    return bslOutline(model).methods.find(
      (f) => ["Процедура", "Функция"].includes(f.kind) && keys.includes(f.name.toLowerCase()),
    );
  }

  function insert(instance, model, item) {
    const keyword = item.result ? "Функция" : "Процедура";
    const declaration = keyword + " " + item.name + "(" + item.args + ")" + (item.exported ? " Экспорт" : "");
    const statement = item.result ? "Возврат " + item.result + ";" : "";
    const endKeyword = item.result ? "КонецФункции" : "КонецПроцедуры";
    const start = insertMethod(instance, model, [declaration, "\t" + statement, endKeyword]);
    return { line: start + 1, column: 2 };
  }

  function insertionLine(lines) {
    const ending = (s) => /^\s*(КонецПроцедуры|КонецФункции|EndProcedure|EndFunction)(?:\s|;|$)/i.test(s);
    const statement = (s) => !/^\s*(?:$|\/\/|#|(?:Перем|Var)\s+.*;)/i.test(s);
    const first = lines.findIndex(ending);
    const last = lines.findLastIndex(ending);
    const body = lines.findIndex((s, i) => i > last && statement(s));
    let line = last >= 0 ? last + 2 : body < 0 ? lines.length + 1 : body + 1;
    const stack = [];
    for (let i = 0; i < lines.length; i++) {
      if (/^\s*#\s*(?:Если|If)(?=\s|$)/i.test(lines[i])) stack.push(i);
      if (!/^\s*#\s*(?:КонецЕсли|EndIf)(?=[\s/]|$)/i.test(lines[i])) continue;
      const start = stack.pop();
      if (start === undefined) continue;
      // Keep a common module guard, including its alternative branch.
      if (last < 0 && start < body && body < i) line = start + 1;
      if (start < last && last < i && (body > i || (body < 0 && first < start)))
        line = i + 2;
    }
    return line;
  }

  function insertMethod(instance, model, code) {
    const lines = model.getLinesContent();
    const eol = model.getEOL();
    const region = lines.findIndex((s) =>
      /^\s*#\s*(?:Область\s+ОбработчикиСобытий|Region\s+EventHandlers)/i.test(s),
    );
    const line = region >= 0 ? region + 2 : insertionLine(lines);
    const last = lines.length;
    const end = line > last;
    const row = end ? last : line,
      col = end ? model.getLineMaxColumn(last) : 1;
    const before = end && col !== 1 ? eol + eol : row > 1 && lines[row - 2]?.trim() ? eol : "";
    const body = before + [...code, ""].join(eol) + (end ? "" : eol);
    const range = new monaco.Range(row, col, row, col);
    instance.pushUndoStop();
    if (
      !instance.executeEdits("one-c.module-event", [{ range, text: body, forceMoveMarkers: true }])
    )
      throw Error("Не удалось вставить обработчик");
    instance.pushUndoStop();
    return row + before.split(eol).length - 1;
  }

  async function openServiceHandler(t, prop) {
    const node = t.byId.get(t.ref);
    if (active !== t || !node?.props.includes(prop) || t.saving || t.previewing) return;
    const mod = t.n.children.find(n => n.kind === "bsl" && /\/Module\.bsl$/i.test(n.path));
    if (!mod) throw Error("Для этого сервиса модуль отсутствует");
    const http = node.kind === "Method";
    const before = valueOfProp(t, prop);
    const requested = before.trim();
    const identifier = /^[\p{L}_][\p{L}\d_]*$/u;
    if (requested && !identifier.test(requested)) throw Error("Укажите корректное имя обработчика");
    const tab = await show(mod);
    if (active !== tab || !tab?.ready || editor.getModel() !== tab.model || !tabs.includes(t) ||
        t.byId.get(t.ref) !== node || t.saving || t.previewing || valueOfProp(t, prop) !== before) return;

    const methods = bslOutline(tab.model).methods.filter(m => m.kind !== "Область");
    const hit = methods.find(m => m.name.toLowerCase() === requested.toLowerCase());
    if (hit) {
      window.jumpLine(hit.line, hit.column);
      if (http && hit.kind !== "Функция") status("Для HTTP-метода нужна функция. Имя занято процедурой.", true);
      return;
    }
    if (!t.support || !node.support || !tab.support || tab.saving || editor.getOption(monaco.editor.EditorOption.readOnly))
      throw Error("Обработчик не создан. Сервис или модуль недоступен для изменения");

    let name = requested;
    if (!name) {
      const base = http ? t.byId.get(node.parent).name + node.name : node.name;
      const used = new Set(methods.map(m => m.name.toLowerCase()));
      for (const p of t.props.values()) {
        if (p.key === prop.key) used.add(valueOfProp(t, p).trim().toLowerCase());
      }
      name = base;
      for (let i = 2; used.has(name.toLowerCase()); i++) name = base + i;
    }
    const args = http ? ["Запрос"] : ordered(t, t.doc.nodes.filter(n =>
      n.parent === node.id && n.kind === "Parameter"), "id").map(n => n.name);
    if (![name, ...args].every(s => identifier.test(s))) throw Error("Проверьте имена обработчика и параметров");
    const type = node.props.find(p => p.key === "XDTOReturningValueType");
    const result = http ? "Новый HTTPСервисОтвет(200)" : type && valueOfProp(t, type).trim() ? "Неопределено" : "";
    const pos = insert(editor, tab.model, { name, args: args.join(", "), result });
    if (name !== before) {
      t.history.push({ ref: node.id, page: t.objectPage, id: prop.id, before, after: name });
      t.redo = [];
      applyValue(t, prop, name);
      mark(t);
    }
    updateMethods(tab);
    window.jumpLine(pos.line, pos.column);
  }

  function serviceSaveNote(tab) {
    const owner = ownerTab(tab);
    if (!["HTTPService", "WebService"].includes(owner.n.kind) || owner.mode !== "object") return "";
    if (owner !== tab && owner.dirty) return " · Сохраните также свойства сервиса";
    const key = owner.n.kind === "HTTPService" ? "Handler" : "ProcedureName";
    const missing = owner.doc?.nodes.find(n => n.props.some(p => p.key === key && !valueOfProp(owner, p).trim()));
    if (missing) return " · Для импорта в 1С задайте обработчик «" + missing.name + "»";
    if (tabs.some(t => t.objectTab === owner && t.dirty)) return " · Сохраните также модуль сервиса";
    return "";
  }

  function open(instance) {
    const t = active,
      model = instance.getModel();
    const all = entries(t);
    if (!all.length || model !== t.model || !t.ready) return;
    const dialog = $("wsDialog");
    let selected;
    const apply = () => {
      if (!selected || active !== t || instance.getModel() !== model)
        throw Error("Выберите событие в текущем модуле");
      let pos = existing(model, selected);
      if (!pos) {
        if (t.saving || t.support === 0 || instance.getOption(monaco.editor.EditorOption.readOnly))
          throw Error("Модуль доступен только для чтения");
        pos = insert(instance, model, selected);
      }
      requestAnimationFrame(() => {
        if (active === t && instance.getModel() === model) window.jumpLine(pos.line, pos.column);
      });
    };
    projects.modal(
      "Добавить обработчик события",
      '<div class="eventModuleTitle">' +
        esc(t.title) +
        "</div>" +
        '<input type="search" id="moduleEventSearch" aria-label="Поиск события" placeholder="Поиск по имени или параметрам" autocomplete="off">' +
        '<select size="9" id="moduleEventList" aria-label="События модуля"></select>' +
        '<div id="eventSignature"></div>',
      "Добавить",
      apply,
    );
    const input = $("moduleEventSearch"),
      list = $("moduleEventList");
    function update() {
      selected = all.find((e) => e.name === list.value);
      const hit = selected && existing(model, selected);
      $("eventSignature").textContent = selected
        ? "Процедура " + selected.name + "(" + selected.args + ")"
        : "События не найдены";
      $("wsApply").textContent = hit ? "Перейти" : "Добавить";
      $("wsApply").disabled = !selected || (!hit && (t.saving || t.support === 0));
    }
    function render() {
      const q = input.value.trim().toLowerCase();
      list.replaceChildren();
      for (const e of all) {
        if (![e.name, e.alias, e.args].join(" ").toLowerCase().includes(q)) continue;
        const hit = existing(model, e);
        list.add(new Option(e.name + (hit ? "  ·  строка " + hit.line : ""), e.name));
      }
      list.selectedIndex = list.options.length ? 0 : -1;
      update();
    }
    list.onchange = update;
    list.ondblclick = () => $("wsApply").click();
    input.oninput = render;
    input.onkeydown = (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        list.selectedIndex = Math.min(
          list.length - 1,
          Math.max(0, list.selectedIndex + (e.key === "ArrowDown" ? 1 : -1)),
        );
        update();
      }
    };
    list.onkeydown = input.onkeypress = (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        $("wsApply").click();
      }
    };
    dialog.addEventListener(
      "close",
      () => {
        if (active === t) instance.focus();
      },
      { once: true },
    );
    render();
    input.focus();
  }
  function install(instance) {
    const key = instance.createContextKey("oneCModuleEvents", false);
    instance.onDidChangeModel(() => key.set(!!instance.getModel() && !!entries(active).length));
    instance.addAction({
      id: "one-c.module-event",
      label: "Добавить обработчик события",
      contextMenuGroupId: "1_modification",
      contextMenuOrder: 0.5,
      precondition: "editorLangId == bsl && oneCModuleEvents",
      keybindings: [monaco.KeyMod.CtrlCmd | monaco.KeyMod.Alt | monaco.KeyCode.KeyE],
      run: () => open(instance),
    });
  }
  return { install, insert, insertMethod, openServiceHandler, serviceSaveNote };
})();
