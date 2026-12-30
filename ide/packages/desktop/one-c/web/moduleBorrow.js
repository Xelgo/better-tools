// The editor owns the unsaved source snapshot and the undoable target edit.
window.moduleBorrow = (() => {
  const calls = {
    before: ["Перед", "Before"],
    after: ["После", "After"],
    instead: ["Вместо", "Around"],
    controlled: ["ИзменениеИКонтроль", "ChangeAndValidate"],
  };

  function annotations(model, line) {
    const result = [];
    while (--line > 0) {
      const text = model.getLineContent(line).trim();
      if (!text || text.startsWith("//")) continue;
      if (!text.startsWith("&")) break;
      result.unshift(text);
    }
    return result;
  }

  function methodAt(model, line) {
    const outline = bslOutline(model);
    const scope = outline.routines.findLast(r => r.line <= line && line <= r.end);
    if (!scope) return;
    const method = outline.methods.find(m => m.line === scope.line);
    const ending = method.kind === "Функция"
      ? /(?:^|(?<=[;)\s]))(?:КонецФункции|EndFunction)(?=[\s;/]|$)/i
      : /(?:^|(?<=[;)\s]))(?:КонецПроцедуры|EndProcedure)(?=[\s;/]|$)/i;
    const lines = [], masked = [];
    let complete = false;
    for (let i = scope.line; i <= Math.min(scope.end, model.getLineCount()); i++) {
      const text = model.getLineContent(i);
      const code = bslCodeLine(text);
      const end = code.search(ending);
      if (end >= 0) {
        if (line > i) return;
        if (text.slice(0, end).trim()) {
          lines.push(text.slice(0, end).trimEnd());
          masked.push(code.slice(0, end));
        }
        complete = true;
        break;
      }
      lines.push(text);
      masked.push(code);
    }
    if (!complete) return;
    const source = lines.join("\n");
    const code = masked.join("\n");
    const start = method.column - 1 + method.name.length;
    const open = code.indexOf("(", start);
    const close = code.indexOf(")", open);
    if (open < start || close < open) return;
    const args = code.slice(open + 1, close).split(",").filter(s => s.trim()).map(s =>
      /^\s*(?:(?:Знач|Val)\s+)?([\p{L}_][\p{L}\d_]*)/iu.exec(s)?.[1]);
    if (args.some(name => !name)) return;
    const context = annotations(model, scope.line).filter(s =>
      /^&(?:НаКлиенте|НаСервере|НаСервереБезКонтекста|НаКлиентеНаСервереБезКонтекста|НаКлиентеНаСервере|AtClient|AtServer|AtServerNoContext|AtClientAtServerNoContext|AtClientAtServer)(?=\s|\/|$)/i.test(s));
    return {
      name: method.name, kind: method.kind, version: outline.version, args, context,
      async: /^\s*(?:Асинх|Async)\s/i.test(code),
      parameters: source.slice(open, close + 1),
      body: source.slice(close + 1).replace(/^[ \t]*(?:Экспорт|Export)(?=\s|\/|$)/i, ""),
    };
  }

  // 与编辑器光标相同的过程描述，用于表单事件或命令动作里取到的名称。
  function named(model, name) {
    const wanted = String(name || "").toLowerCase();
    const method = bslOutline(model).methods.find(m => m.kind !== "Область" && m.name.toLowerCase() === wanted);
    return method ? methodAt(model, method.line) : undefined;
  }

  function existing(method, model, call, name) {
    const aliases = calls[call].map(s => s.toLowerCase());
    return annotations(model, method.line).some(text => {
      const hit = /^&(\S+?)\s*\(\s*"([^"]+)"\s*\)/.exec(text);
      return hit && aliases.includes(hit[1].toLowerCase()) && name.toLowerCase() === hit[2].toLowerCase();
    });
  }

  function insert(tab, method, prefix) {
    const {model} = tab;
    if (editor.getModel() !== model) return;
    const {name, kind, call, args, parameters, context} = method;
    const methods = bslOutline(model).methods.filter(m => m.kind !== "Область");
    const hit = methods.find(m => existing(m, model, call, name));
    if (hit) return window.jumpLine(hit.line, hit.column);
    if (tab.saving || tab.support === 0 || editor.getOption(monaco.editor.EditorOption.readOnly))
      throw Error(tr("Модуль расширения доступен только для чтения."));
    const annotation = calls[call][0];
    const base = (prefix || "Расш_") + name + (call === "before" || call === "after" ? annotation : "");
    const used = new Set(methods.map(m => m.name.toLowerCase()));
    let handler = base;
    for (let i = 2; used.has(handler.toLowerCase()); i++) handler = base + i;
    const fn = kind === "Функция";
    const declaration = (method.async ? "Асинх " : "") + kind + " " + handler + parameters;
    let body = "\n\t";
    if (call === "controlled") body = method.body;
    if (call === "instead")
      body += (fn ? "Возврат " : "") + "ПродолжитьВызов(" + args.join(", ") + ");";
    const code = [...context, '&' + annotation + '("' + name + '")',
      ...(declaration + body).split("\n"), fn ? "КонецФункции" : "КонецПроцедуры"];
    const start = moduleEvents.insertMethod(editor, model, code);
    updateMethods(tab);
    window.jumpLine(start + context.length + 1 + declaration.split("\n").length, 2);
  }

  function install(instance) {
    const enabled = instance.createContextKey("oneCBorrowModule", false);
    let click;
    instance.onDidChangeModel(() => {
      click = undefined;
      enabled.set(!!instance.getModel() && active?.mode === "bsl" && projects.isConfiguration(active.n));
    });
    // Monaco keeps the cursor at the selection end when clicking inside selected text.
    instance.onContextMenu(e => { click = e.target.position; });
    instance.onMouseDown(() => { click = undefined; });
    instance.onKeyDown(() => { click = undefined; });
    instance.addAction({
      id: "one-c.borrow-module",
      label: tr("Добавить в расширение"),
      contextMenuGroupId: "1_modification",
      contextMenuOrder: 0.4,
      precondition: "editorLangId == bsl && oneCBorrowModule",
      keybindings: [monaco.KeyMod.Alt | monaco.KeyMod.Shift | monaco.KeyCode.F2],
      run: () => {
        const position = click || instance.getPosition();
        click = undefined;
        if (!position || !active?.ready || active.model !== instance.getModel()) return;
        return projects.borrow(active.n, methodAt(active.model, position.lineNumber));
      },
    });
  }

  return {install, insert, named};
})();
