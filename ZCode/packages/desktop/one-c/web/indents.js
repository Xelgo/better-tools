// Use Monaco's detected indentation, with a tab for a new module.
window.bslIndents = (() => {
  const leading = line => line.match(/^[ \t]*/)[0];
  const writable = model => model?.getLanguageId() === "bsl" && !editor.getOption(monaco.editor.EditorOption.readOnly);
  function unit(model) {
    const { insertSpaces, tabSize } = model.getOptions();
    return insertSpaces ? " ".repeat(tabSize) : "\t";
  }

  // Count Then and Do instead of If and While: the condition can span several lines.
  function continuation(text, step) {
    if (text.startsWith("#")) {
      const directive = codeFolding.preprocessor(text);
      return directive && directive.role !== "close" ? step : "";
    }
    let extra = 0;
    const string = codeFolding.scan(text, (word, keyword) => {
      if (keyword?.role === "close") extra = Math.max(0, extra - 1);
      else if (["тогда", "then", "цикл", "do"].includes(word) ||
          keyword?.kind === "method" || keyword?.kind === "try" || word === "иначе" || word === "else") {
        if (keyword?.role === "mid") extra = Math.max(1, extra);
        else extra++;
      }
    });
    return string ? "|" : step.repeat(extra);
  }

  function enter() {
    const model = editor.getModel();
    if (!writable(model) || editor.getSelections().length !== 1) return;
    const { lineNumber: line, column } = editor.getPosition();
    if (line < 2) return;
    const previous = model.getLineContent(line - 1);
    const extra = continuation(previous.trimStart(), unit(model));
    if (!extra) return;
    const text = leading(previous) + extra;
    editor.executeEdits("bsl.enter", [{ range: new monaco.Range(line, 1, line, column), text }],
      [new monaco.Selection(line, text.length + 1, line, text.length + 1)]);
  }

  // Only a complete branch or closing word needs a backward search. Stop at the nearest matching opener.
  function opener(model, line, kind) {
    let depth = 1;
    const directive = kind.startsWith("#");
    for (let i = line - 1; i > 0; i--) {
      const source = model.getLineContent(i), text = source.trimStart();
      if (text.startsWith("#") !== directive) continue;
      let method = false, opens = 0, closes = 0;
      function count(keyword) {
        if (keyword?.kind === "method") method = true;
        if (keyword?.kind !== kind) return;
        if (keyword.role === "open") opens++;
        if (keyword.role === "close") {
          if (opens) opens--;
          else closes++;
        }
      }
      if (directive) count(codeFolding.preprocessor(text));
      else codeFolding.scan(text, (_, keyword) => count(keyword));
      if (opens >= depth) return leading(source);
      depth += closes - opens;
      if (method) break;
    }
  }

  function align(event) {
    if (event.isFlush || event.isUndoing || event.isRedoing || event.changes.length !== 1) return;
    const { text, range } = event.changes[0];
    if (!/[\p{L}];?$/u.test(text) || range.startLineNumber !== range.endLineNumber) return;
    const model = editor.getModel(), line = range.startLineNumber;
    if (!writable(model)) return;
    const source = model.getLineContent(line), end = range.startColumn - 1 + text.length;
    if (/[\p{L}\d_]/u.test(source[end] || "")) return;
    const word = source.slice(0, end).trimStart().replace(/;$/, "").replace(/^#\s+/, "#");
    const keyword = codeFolding.keyword(word);
    if (!keyword || keyword.role === "open") return;
    const indent = opener(model, line, keyword.kind);
    if (indent === undefined || indent === leading(source)) return;
    // Monaco finishes moving the cursor after the content event.
    queueMicrotask(() => {
      if (model === editor.getModel() && writable(model) && model.getLineContent(line) === source)
        editor.executeEdits("bsl.align", [{ range: new monaco.Range(line, 1, line, leading(source).length + 1), text: indent }]);
    });
  }

  function apply(edits) {
    if (!edits.length) return;
    editor.pushUndoStop();
    editor.executeEdits("bsl.block", edits);
    editor.pushUndoStop();
  }

  function lastLine(selection) {
    return selection.endColumn === 1 && !selection.isEmpty() ? selection.endLineNumber - 1 : selection.endLineNumber;
  }

  async function formatBlock() {
    const model = editor.getModel();
    if (!writable(model)) return;
    const selection = editor.getSelection();
    let first = selection.startLineNumber, last = lastLine(selection);
    if (selection.isEmpty()) {
      const { routines } = bslOutline(model);
      const method = routines.findLast(m => m.line <= first && first <= m.end);
      const version = model.getVersionId();
      const answer = await ask(method ? "Где выровнять отступы?" : "Выровнять отступы во всём модуле?", {
        title: "Форматирование", yes: "Форматировать",
        choice: method && { label: "Код", options: ["Текущий метод (" + method.name + ")", "Весь модуль"] },
      });
      if (!answer || model !== editor.getModel() || version !== model.getVersionId() || !writable(model)) return;
      first = 1;
      last = model.getLineCount();
      if (answer === "0") {
        first = method.line;
        // The outline closes an unfinished method on the next declaration.
        const next = routines[routines.indexOf(method) + 1];
        last = Math.min(last, method.end, next ? next.line - 1 : last);
      }
    }
    const lines = model.getLinesContent(), levels = codeFolding.indentLevels(lines);
    const step = unit(model), edits = [];
    for (let line = first; line <= last; line++) {
      if (levels[line] === undefined) continue;
      const old = leading(lines[line - 1]), text = step.repeat(levels[line]);
      if (old !== text) edits.push({ range: new monaco.Range(line, 1, line, old.length + 1), text });
    }
    apply(edits);
  }

  function togglePipe() {
    const model = editor.getModel();
    if (!writable(model)) return;
    const selection = editor.getSelection(), rows = [];
    for (let line = selection.startLineNumber; line <= lastLine(selection); line++) {
      const source = model.getLineContent(line), column = leading(source).length + 1;
      rows.push({ line, column, pipe: source[column - 1] === "|" });
    }
    const remove = rows.every(row => row.pipe);
    apply(rows.filter(row => row.pipe === remove).map(({ line, column }) => ({
      range: new monaco.Range(line, column, line, column + Number(remove)), text: remove ? "" : "|",
    })));
  }

  function install(instance) {
    instance.onDidType(text => { if (text === "\n") enter(); });
    instance.onDidChangeModelContent(align);
    for (const [id, label, run] of [["formatBlock", "Форматировать", formatBlock],
      ["togglePipe", "Добавить/убрать перенос строки", togglePipe]]) {
      instance.addAction({
        id: "one-c." + id, label, run, precondition: "editorLangId == bsl && !editorReadonly",
        contextMenuGroupId: "1_modification", contextMenuOrder: 5,
      });
    }
  }
  return { install };
})();
