// Folding of BSL modules: the blocks are found by the keywords, the indent of the lines does not matter.
window.codeFolding = (() => {
  // A shorter comment, such as a title between two lines of slashes, is not folded.
  const longComment = 5;
  const keywords = new Map();
  for (const [kind, open, mid, close] of [
    ["method", "Процедура Функция Procedure Function", "", "КонецПроцедуры КонецФункции EndProcedure EndFunction"],
    ["if", "Если If", "ИначеЕсли Иначе ElsIf Else", "КонецЕсли EndIf"],
    ["loop", "Для Пока For While", "", "КонецЦикла EndDo"],
    ["try", "Попытка Try", "Исключение Except", "КонецПопытки EndTry"],
    ["#region", "#Область #Region", "", "#КонецОбласти #EndRegion"],
    ["#if", "#Если #If", "#ИначеЕсли #Иначе #ElsIf #Else", "#КонецЕсли #EndIf"],
  ]) {
    for (const [role, list] of Object.entries({ open, mid, close })) {
      for (const word of list.toLowerCase().split(" ").filter(Boolean)) keywords.set(word, { kind, role });
    }
  }
  // Strings (a line of a long string starts with "|"), comments, words after a dot, words and brackets.
  const token = /["|][^"]*("?)|\/\/.*|\.\s*[\w\u0400-\u04ff]+|[\w\u0400-\u04ff]+|[();]/g;
  const directive = /^#\s*([\w\u0400-\u04ff]+)/;

  const preprocessor = text => keywords.get("#" + directive.exec(text)?.[1].toLowerCase());
  function headerEnd(word) {
    if (word === "тогда" || word === "then") return "if";
    if (word === "цикл" || word === "do") return "loop";
  }

  // Shared with indentation. Return whether Enter here would split a string.
  function scan(text, visit) {
    let open = false;
    token.lastIndex = 0;
    for (let match; (match = token.exec(text));) {
      const first = match[0][0];
      if (first === '"' || first === "|") open = !match[1];
      else if (first !== "/" && first !== ".") {
        const word = match[0].toLowerCase();
        visit(word, keywords.get(word), match.index);
      }
    }
    return open;
  }

  /** Finds the blocks: the last hidden line by the first line, and the first line by a closing line that stays visible. */
  function find(lines, levels, formatting) {
    const ends = new Map(), closers = new Map();
    // One fold can start on a line, the outer block wins.
    const add = (start, end) => {
      if (end > Math.max(start, ends.get(start) || 0)) ends.set(start, end);
    };
    const close = (start, line) => {
      add(start, line - 1);
      if (!closers.has(line)) closers.set(line, start);
    };
    // Regions and preprocessor conditions may hold parts of the code blocks, so they are counted apart.
    const code = [], directives = [];
    let statement = 0;
    function level() {
      const method = formatting && !formatting.indentMethod && code[0]?.kind === "method";
      const extra = formatting && !formatting.flatDirectives ? directives.length : 0;
      return code.length - Number(!!method) + extra;
    }
    function block(stack, { kind, role }, line, first) {
      if (role === "open") {
        // Methods are not nested: a method without its end does not take the next one.
        if (kind === "method") {
          stack.length = 0;
          if (levels) levels[line] = { level: level(), start: line };
        }
        const item = { kind, line, branch: line };
        // 预处理分支互斥，下一分支应从 #If 之前的代码层级开始。
        if (levels && kind === "#if") item.saved = code.slice();
        stack.push(item);
        return;
      }
      const index = stack.findLastIndex(item => item.kind === kind);
      // A closing word without its block means nothing.
      if (index < 0) return;
      // The blocks inside have no end of their own, they are dropped.
      const [item] = stack.splice(index);
      if (levels && first) levels[line].level = level();
      if (item.saved && role === "mid") {
        code.splice(0, code.length, ...item.saved);
        statement = 0;
      }
      if (kind === "#region") {
        add(item.line, line);
        return;
      }
      // The first branch starts on the line of the whole block and has no fold of its own.
      if (item.branch !== item.line) add(item.branch, line - 1);
      if (role === "close") close(item.line, line);
      else stack.push({ ...item, branch: line });
    }
    let comment = 0, // The first line of the comment.
      string = 0, // The line where the string over several lines starts.
      call = 0, depth = 0; // The line of the outer bracket and the number of open brackets.
    lines.forEach((source, index) => {
      const line = index + 1, text = source.trimStart();
      if (levels && text && text[0] !== "#") levels[line] = { level: level(), start: statement || line };
      if (text.startsWith("//")) {
        comment ||= line;
        if (line - comment + 1 >= longComment) add(comment, line);
        return;
      }
      comment = 0;
      if (!text) return;
      if (text[0] === "#") {
        const keyword = preprocessor(text);
        if (formatting) {
          const closing = keyword && keyword.role !== "open" && directives.length;
          levels[line] = { level: formatting.flatDirectives ? 0 : level() - (closing ? 1 : 0), start: line };
        }
        if (keyword) block(directives, keyword, line);
        return;
      }
      if (text[0] !== "|") string = 0;
      else if (string) add(string, line);
      if (levels && text[0] === "&") levels[line] = { level: formatting ? level() : 0, start: line };
      let complete = text[0] === "&" || text[0] === "~", closing = true;
      const open = scan(text, (word, keyword, offset) => {
        if (word === ";" || headerEnd(word)) complete = true;
        if (word !== ";" && keyword?.role !== "close") closing = false;
        if (word === "(") {
          if (!depth++) call = line;
        } else if (word === ")") {
          if (!depth || --depth || line === call) return;
          if (offset) add(call, line);
          else close(call, line);
        } else if (word === ";") depth = 0;
        else if (keyword) {
          // A bracket that was not closed ends at the next statement.
          depth = 0;
          if (levels && !offset) levels[line].start = line;
          complete = keyword.kind === "method" || keyword.kind === "try" || keyword.role === "close" ||
            word === "иначе" || word === "else";
          block(code, keyword, line, !offset || closing);
        }
      });
      string = open ? string || line : 0;
      // 续行跟随语句首行移动，不能按块深度逐行重排。
      if (levels) {
        const start = levels[line].start;
        const method = code.at(-1);
        const declaration = method?.kind === "method" && method.line === start;
        statement = open || depth || (!complete && !declaration) ? start : 0;
      }
    });
    return { ends, closers };
  }

  // The provider and the commands share the blocks of one version of the text.
  const found = new WeakMap();
  function blocks(model) {
    const version = model.getVersionId();
    let result = found.get(model);
    if (result?.version !== version) {
      result = { version, ...find(model.getLinesContent()) };
      found.set(model, result);
    }
    return result;
  }
  const ranges = model => [...blocks(model).ends].map(([start, end]) => ({ start, end }));

  /** The line for the folding commands of the editor, counted from zero as they expect. */
  function commandLine(model, line) {
    const { ends, closers } = blocks(model);
    // The closing line stays visible below the fold, but the cursor there means this block.
    return (ends.has(line) ? line : closers.get(line) ?? line) - 1;
  }

  function install(editor) {
    // The same keys as the editor has for these commands.
    const bracket = monaco.KeyMod.CtrlCmd | (/Mac/.test(navigator.platform) ? monaco.KeyMod.Alt : monaco.KeyMod.Shift);
    for (const [id, label, key] of [["fold", tr("Свернуть блок под курсором"), monaco.KeyCode.BracketLeft],
      ["unfold", tr("Развернуть блок под курсором"), monaco.KeyCode.BracketRight]]) {
      editor.addAction({
        id: "one-c." + id, label, keybindings: [bracket | key], keybindingContext: "editorTextFocus",
        run: () => editor.getAction("editor." + id).run({
          selectionLines: editor.getSelections().map(s => commandLine(editor.getModel(), s.startLineNumber)),
        }),
      });
    }
    const contextMenu = editor.getContribution("editor.contrib.contextmenu");
    // The public API has no submenu, so the items go to the menu registry of the pinned Monaco.
    require(["vs/platform/actions/common/actions", "vs/platform/contextkey/common/contextkey"],
      ({ MenuRegistry, MenuId }, { ContextKeyExpr }) => {
        const submenu = new MenuId("OneCFolding");
        MenuRegistry.appendMenuItem(MenuId.EditorContext, {
          submenu, title: tr("Сворачивание"), group: "2_folding",
          // Only modules of this editor, the menu registry is common to all editors of the page.
          when: ContextKeyExpr.and(ContextKeyExpr.equals("editorId", editor.getId()),
            ContextKeyExpr.equals("editorLangId", "bsl")),
        });
        const items = [
          [editor.getAction("one-c.fold").id, tr("Свернуть"), "fold", "1_block"],
          [editor.getAction("one-c.unfold").id, tr("Развернуть"), "unfold", "1_block"],
          ["editor.foldAll", tr("Свернуть всё"), "foldAll", "2_all"],
          ["editor.unfoldAll", tr("Развернуть всё"), "unfoldAll", "2_all"],
        ];
        items.forEach(([id, title, , group], order) =>
          MenuRegistry.appendMenuItem(submenu, { command: { id, title }, group, order }));
        const settings = new Map(items.map(([id, , setting]) => [id, setting]));
        settings.set(editor.getAction("one-c.usages").id, "findUsages");
        settings.set("editor.action.revealDefinition", "definition");
        for (const id of ["formatBlock", "togglePipe"]) settings.set(editor.getAction("one-c." + id).id, id);
        const monacoKey = contextMenu._keybindingFor.bind(contextMenu);
        // The keys of the IDE settings are handled by the page, the menu of Monaco does not know them.
        contextMenu._keybindingFor = action => {
          if (!settings.has(action.id)) return monacoKey(action);
          if (["findUsages", "definition"].includes(settings.get(action.id))) {
            const hint = ideSettings.hint(settings.get(action.id));
            return hint && { getLabel: () => hint };
          }
          // The Russian texts of Monaco write the modifiers in capitals, the IDE does not.
          const label = ideSettings.hint(settings.get(action.id)) ||
            monacoKey(action)?.getLabel().replace(/CTRL|SHIFT|ALT/g, name => name[0] + name.slice(1).toLowerCase());
          return label && { getLabel: () => label };
        };
      });
    // Monaco opens no menu on the line numbers.
    editor.onContextMenu(({ target, event }) => {
      const { GUTTER_LINE_NUMBERS, GUTTER_LINE_DECORATIONS } = monaco.editor.MouseTargetType;
      if (![GUTTER_LINE_NUMBERS, GUTTER_LINE_DECORATIONS].includes(target.type) ||
          editor.getModel()?.getLanguageId() !== "bsl") return;
      if (!editor.getSelections().some(s => s.containsPosition(target.position))) editor.setPosition(target.position);
      editor.focus();
      contextMenu.showContextMenu(event);
    });
  }

  function indentLevels(lines, formatting) {
    const levels = [];
    find(lines, levels, formatting);
    return levels;
  }
  return { install, ranges, scan, headerEnd, indentLevels, keyword: word => keywords.get(word.toLowerCase()) };
})();
