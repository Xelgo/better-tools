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
    function refuse() {
      throw Error(tr("Не удалось выбрать место для метода. Проверьте переменные и границы блоков."));
    }
    const stack = [], regions = [];
    let first, last, branches, body, beforeBody, head, tail, guard, variables = -1;
    let method = false, variable = false;
    for (let i = 0; i < lines.length; i++) {
      const text = lines[i].trimStart();
      if (!text || text.startsWith("//")) continue;
      head ??= i;
      tail = i;
      if (text.startsWith("#")) {
        const directive = codeFolding.keyword(text.replace(/^#\s*/, "#").split(/[\s/]/, 1)[0]);
        if (!directive) continue;
        const { kind, role } = directive;
        if (role === "open") {
          const block = { kind, start: i };
          if (kind === "#if" && i === head) guard = block;
          if (!method && /^#\s*(?:Область\s+ОбработчикиСобытий|Region\s+EventHandlers)/i.test(text)) {
            const condition = stack.findLast(b => b.kind === "#if");
            regions.push({ index: i, condition, start: condition?.start });
          }
          stack.push(block);
        } else {
          const block = stack.at(-1);
          if (block?.kind !== kind) refuse();
          if (role === "mid") {
            block.otherwise ??= i;
            block.start = i;
          } else stack.pop().end = i;
        }
        continue;
      }
      let declaration = method || variable || text.startsWith("&");
      codeFolding.scan(text, (word, keyword) => {
        if (keyword?.kind === "method") {
          declaration = true;
          method = keyword.role === "open";
          if (method) first ??= i;
          else {
            last = i;
            // Each branch has its own start but shares the final #EndIf.
            branches = stack.filter(b => b.kind === "#if").map(block => ({ block, start: block.start }));
          }
        } else if (!method && (word === "перем" || word === "var")) {
          declaration = variable = true;
        } else if (variable && word === ";") {
          variables = i;
          variable = false;
        } else if (!variable && variables === i) refuse();
      });
      if (!declaration && body === undefined) {
        body = i;
        beforeBody = stack.find(b => b.start > variables)?.start ?? i;
        while (beforeBody && lines[beforeBody - 1].trimStart().startsWith("//")) beforeBody--;
      }
    }
    if (stack.length || method || variable) refuse();
    if (guard && guard.end !== tail) guard = undefined;
    let line = beforeBody ?? lines.length;
    if (last !== undefined) {
      const local = branches.find(({ block, start }) => first < start || body > block.end);
      line = (local ? local.block.end : last) + 1;
    } else if (guard && body === undefined) {
      line = guard.otherwise > variables ? guard.otherwise : guard.end;
    }
    const region = regions.find(({ index, condition, start }) => {
      if (index <= variables || index > body) return false;
      if (!condition) return true;
      if (!branches) return condition === guard && index < (guard.otherwise ?? guard.end);
      // All methods must share the region's branch. The outer #Else may raise an exception.
      if (first < start || !branches.some(b => b.start === start)) return false;
      return body === undefined || body < condition.end ||
        (condition.end < guard?.otherwise && body > guard.otherwise);
    });
    if (region) line = region.index + 1;
    if (line <= variables || line > body) refuse();
    return line + 1;
  }

  function insertMethod(instance, model, code) {
    const lines = model.getLinesContent();
    const eol = model.getEOL();
    const line = insertionLine(lines);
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
      throw Error(tr("Не удалось вставить обработчик"));
    instance.pushUndoStop();
    return row + before.split(eol).length - 1;
  }

  async function openServiceHandler(t, prop) {
    const node = t.byId.get(t.ref);
    if (active !== t || !node?.props.includes(prop) || t.saving || t.previewing) return;
    const mod = t.n.children.find(n => n.kind === "bsl" && /\/Module\.bsl$/i.test(n.path));
    if (!mod) throw Error(tr("Для этого сервиса модуль отсутствует"));
    const http = node.kind === "Method";
    const before = valueOfProp(t, prop);
    const requested = before.trim();
    const identifier = /^[\p{L}_][\p{L}\d_]*$/u;
    if (requested && !identifier.test(requested)) throw Error(tr("Укажите корректное имя обработчика"));
    const tab = await show(mod);
    if (active !== tab || !tab?.ready || editor.getModel() !== tab.model || !tabs.includes(t) ||
        t.byId.get(t.ref) !== node || t.saving || t.previewing || valueOfProp(t, prop) !== before) return;

    const methods = bslOutline(tab.model).methods.filter(m => m.kind !== "Область");
    const hit = methods.find(m => m.name.toLowerCase() === requested.toLowerCase());
    if (hit) {
      window.jumpLine(hit.line, hit.column);
      if (http && hit.kind !== "Функция") status(tr("Для HTTP-метода нужна функция. Имя занято процедурой."), true);
      return;
    }
    if (!t.support || !node.support || !tab.support || tab.saving || editor.getOption(monaco.editor.EditorOption.readOnly))
      throw Error(tr("Обработчик не создан. Сервис или модуль недоступен для изменения"));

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
    if (![name, ...args].every(s => identifier.test(s))) throw Error(tr("Проверьте имена обработчика и параметров"));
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
    if (owner !== tab && owner.dirty) return tr(" · Сохраните также свойства сервиса");
    const key = owner.n.kind === "HTTPService" ? "Handler" : "ProcedureName";
    const missing = owner.doc?.nodes.find(n => n.props.some(p => p.key === key && !valueOfProp(owner, p).trim()));
    if (missing) return tr(" · Для импорта в 1С задайте обработчик «{name}»", { name: (missing.name) + "" });
    if (tabs.some(t => t.objectTab === owner && t.dirty)) return tr(" · Сохраните также модуль сервиса");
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
        throw Error(tr("Выберите событие в текущем модуле"));
      let pos = existing(model, selected);
      if (!pos) {
        if (t.saving || t.support === 0 || instance.getOption(monaco.editor.EditorOption.readOnly))
          throw Error(tr("Модуль доступен только для чтения"));
        pos = insert(instance, model, selected);
      }
      requestAnimationFrame(() => {
        if (active === t && instance.getModel() === model) window.jumpLine(pos.line, pos.column);
      });
    };
    projects.modal(
      tr("Добавить обработчик события"),
      '<div class="eventModuleTitle">' +
        esc(t.title) +
        "</div>" +
        `<input type="search" id="moduleEventSearch" aria-label="${esc(tr("Поиск события"))}" placeholder="${esc(tr("Поиск по имени или параметрам"))}" autocomplete="off">` +
        `<select size="9" id="moduleEventList" aria-label="${esc(tr("События модуля"))}"></select>` +
        '<div id="eventSignature"></div>',
      tr("Добавить"),
      apply,
    );
    const input = $("moduleEventSearch"),
      list = $("moduleEventList");
    function update() {
      selected = all.find((e) => e.name === list.value);
      const hit = selected && existing(model, selected);
      $("eventSignature").textContent = selected
        ? "Процедура " + selected.name + "(" + selected.args + ")"
        : tr("События не найдены");
      $("wsApply").textContent = hit ? tr("Перейти") : tr("Добавить");
      $("wsApply").disabled = !selected || (!hit && (t.saving || t.support === 0));
    }
    function render() {
      const q = input.value.trim().toLowerCase();
      list.replaceChildren();
      for (const e of all) {
        if (![e.name, e.alias, e.args].join(" ").toLowerCase().includes(q)) continue;
        const hit = existing(model, e);
        list.add(new Option(e.name + (hit ? tr("  ·  строка {line}", { line: (hit.line) + "" }) : ""), e.name));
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
    const command = $("commandHandler");
    const readOnly = monaco.editor.EditorOption.readOnly;
    function showCommand() {
      command.hidden = active?.mode !== "bsl" || !active.path.endsWith("/Ext/CommandModule.bsl") ||
        active.n.parent?.extensionOrigin === "borrowed" ||
        !active.model || instance.getModel() !== active.model || instance.getOption(readOnly) ||
        active.support === 0 || !!active.model.getValue().trim();
    }
    instance.onDidChangeModel(showCommand);
    instance.onDidChangeModelContent(showCommand);
    instance.onDidChangeConfiguration(e => { if (e.hasChanged(readOnly)) showCommand(); });
    command.onclick = () => {
      showCommand();
      if (command.hidden || active.saving) return;
      const line = insertMethod(instance, active.model, [
        "&НаКлиенте", "Процедура ОбработкаКоманды(ПараметрКоманды, ПараметрыВыполненияКоманды)",
        "\t", "КонецПроцедуры",
      ]);
      updateMethods(active);
      window.jumpLine(line + 2, 2);
    };
    const key = instance.createContextKey("oneCModuleEvents", false);
    instance.onDidChangeModel(() => key.set(!!instance.getModel() && !!entries(active).length));
    instance.addAction({
      id: "one-c.module-event",
      label: tr("Добавить обработчик события"),
      contextMenuGroupId: "1_modification",
      contextMenuOrder: 0.5,
      precondition: "editorLangId == bsl && oneCModuleEvents",
      keybindings: [monaco.KeyMod.CtrlCmd | monaco.KeyMod.Alt | monaco.KeyCode.KeyE],
      run: () => open(instance),
    });
  }
  return { install, insert, insertMethod, openServiceHandler, serviceSaveNote };
})();
