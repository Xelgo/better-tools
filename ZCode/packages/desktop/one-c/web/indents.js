// Use Monaco's detected indentation, with a tab for a new module.
window.bslIndents = (() => {
  const leading = line => line.match(/^[ \t]*/)[0];
  const writable = model => model?.getLanguageId() === "bsl" && !editor.getOption(monaco.editor.EditorOption.readOnly);
  const options = path => projects.forPath(path)?.project.bslFormatting;
  function configure({ model, path }) {
    const prefs = options(path);
    if (prefs?.mode === "custom")
      model.updateOptions({ tabSize: prefs.tabSize, indentSize: prefs.tabSize, insertSpaces: prefs.spaces });
    else model.detectIndentation(false, 4);
  }
  function unit(model) {
    const { insertSpaces, tabSize } = model.getOptions();
    return insertSpaces ? " ".repeat(tabSize) : "\t";
  }

  // Count Then and Do instead of If and While: the condition can span several lines.
  function continuation(model, line) {
    const previous = model.getLineContent(line), text = previous.trimStart();
    if (text.startsWith("#")) return;
    const fmt = options(active?.path || "");
    const indentMethod = fmt?.mode !== "custom" || fmt.indentMethod;
    let extra = 0, start, wrapped;
    const string = codeFolding.scan(text, (word, keyword) => {
      const end = codeFolding.headerEnd(word);
      if (keyword && keyword.role !== "close") start = keyword.kind;
      if (end && start !== end) wrapped = end;
      if (keyword?.role === "close") extra = Math.max(0, extra - 1);
      else if (end || (indentMethod && keyword?.kind === "method") || keyword?.kind === "try" || word === "иначе" || word === "else") {
        if (keyword?.role === "mid") extra = Math.max(1, extra);
        else extra++;
      }
    });
    if (string) return leading(previous) + "|";
    if (!extra) return;
    // 多行条件的最后一行可能手动对齐，正文缩进以首行为准。
    const base = wrapped ? opener(model, line, wrapped) : undefined;
    return (base ?? leading(previous)) + unit(model).repeat(extra);
  }

  function enter() {
    const model = editor.getModel();
    if (!writable(model) || editor.getSelections().length !== 1) return;
    const { lineNumber: line, column } = editor.getPosition();
    if (line < 2) return;
    const text = continuation(model, line - 1);
    if (!text) return;
    editor.executeEdits("bsl.enter", [{ range: new monaco.Range(line, 1, line, column), text }],
      [new monaco.Selection(line, text.length + 1, line, text.length + 1)]);
  }

  // Stop at the nearest matching opener.
  function opener(model, line, kind) {
    let depth = 1;
    for (let i = line - 1; i > 0; i--) {
      const source = model.getLineContent(i), text = source.trimStart();
      if (text.startsWith("#")) continue;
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
      codeFolding.scan(text, (_, keyword) => count(keyword));
      if (opens >= depth) return leading(source);
      depth += closes - opens;
      if (method) break;
    }
  }

  let aligned;
  function align(event) {
    const last = aligned;
    aligned = undefined;
    if (event.isFlush || event.isUndoing || event.isRedoing || event.changes.length !== 1) return;
    const { text, range } = event.changes[0];
    if (!/^[\p{L}\d_]+;?$/u.test(text) || range.startLineNumber !== range.endLineNumber || !editor.hasTextFocus()) return;
    const model = editor.getModel(), line = range.startLineNumber;
    if (!writable(model)) return;
    const source = model.getLineContent(line), end = range.startColumn - 1 + text.length;
    if (source.trimStart().startsWith("#") || /[\p{L}\d_]/u.test(source[end] || "")) return;
    const word = source.slice(0, end).trimStart().replace(/;$/, "");
    const keyword = codeFolding.keyword(word), old = leading(source);
    // 关键字可能只是标识符的前缀，继续输入时撤销上一次自动对齐。
    let indent;
    if (keyword && keyword.role !== "open") indent = opener(model, line, keyword.kind);
    else if (last?.model === model && last.line === line && last.column === range.startColumn &&
        range.startColumn === range.endColumn) indent = last.old;
    if (indent === undefined || indent === old) return;
    // Monaco finishes moving the cursor after the content event.
    queueMicrotask(() => {
      if (model !== editor.getModel() || !writable(model) || model.getLineContent(line) !== source) return;
      editor.executeEdits("bsl.align", [{ range: new monaco.Range(line, 1, line, old.length + 1), text: indent }]);
      if (keyword) aligned = { model, line, column: indent.length + word.length + 1, old };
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

  function width(indent, tabSize) {
    let size = 0;
    for (const char of indent) size += char === "\t" ? tabSize - size % tabSize : 1;
    return size;
  }

  function shifted(old, base, target, tabSize) {
    if (base === target) return old;
    if (old.startsWith(base) && (!old.includes("\t") || width(base, tabSize) % tabSize === 0))
      return target + old.slice(base.length);
    const shift = width(target, tabSize) - width(base, tabSize);
    return " ".repeat(Math.max(0, width(old, tabSize) + shift));
  }

  // Intersect the selection with complete insertions only after scanning the whole
  // document. Otherwise a selection can hide the annotation or the closing marker.
  function formatRanges(lines, first, last) {
    const ranges = [];
    function include(from, to) {
      from = Math.max(first, from);
      to = Math.min(last, to);
      if (from <= to) ranges.push([from, to]);
    }
    let start = 1, controlled = false, method = false, insertion = 0, invalid = false;
    for (let line = 1; line <= lines.length; line++) {
      const text = lines[line - 1].trimStart();
      if (!controlled) {
        if (!/^&\s*(ИзменениеИКонтроль|ChangeAndValidate)(?=[\s(/]|$)/iu.test(text)) continue;
        let annotation = line;
        while (annotation > start && /^\s*(?:&|\/\/|$)/u.test(lines[annotation - 2])) annotation--;
        include(start, annotation - 1);
        controlled = true;
        continue;
      }
      if (/^(КонецПроцедуры|КонецФункции|EndProcedure|EndFunction)(?=[\s;/]|$)/iu.test(text)) {
        start = line + 1;
        controlled = method = invalid = false;
        insertion = 0;
      } else if (/^(?:(?:Асинх|Async)\s+)?(?:Процедура|Функция|Procedure|Function)\s/iu.test(text)) {
        method = true;
      } else if (method && /^#\s*(Вставка|Insert)\s*(?:\/\/.*)?$/iu.test(text)) {
        invalid ||= !!insertion;
        insertion = line;
      } else if (insertion && /^#\s*(КонецВставки|EndInsert)\s*(?:\/\/.*)?$/iu.test(text)) {
        if (!invalid) include(insertion + 1, line - 1);
        insertion = 0;
      }
    }
    if (!controlled) include(start, last);
    return ranges;
  }

  const formattedLines = new WeakMap();
  function formatBlock() {
    const model = editor.getModel();
    if (!writable(model) || active.support === 0) return;
    const fmt = options(active.path);
    if (fmt?.mode === "off") {
      status(tr("Форматирование выключено в настройках модулей BSL."));
      return;
    }
    const selection = editor.getSelection(), lines = model.getLinesContent();
    const ranges = selection.isEmpty() ? formatRanges(lines, 1, lines.length)
      : formatRanges(lines, selection.startLineNumber, lastLine(selection));
    if (!ranges.length) return;
    const edits = [];
    if (fmt?.mode === "custom") {
      const context = { ...bslFormatter.prepare(lines, fmt), positions: new Map(), shift: 0 };
      for (const [first, last] of ranges) {
        const range = new monaco.Range(first, 1, last, model.getLineMaxColumn(last));
        const output = bslFormatter.format(lines, fmt, first, last, context);
        context.shift += output.length - (last - first + 1);
        const text = output.join(model.getEOL());
        if (model.getValueInRange(range) !== text) edits.push({ range, text });
      }
      // Monaco maps offsets inside a block replacement, even when only indentation changed.
      formattedLines.set(model, context.positions);
      try {
        return apply(edits);
      } finally {
        formattedLines.delete(model);
      }
    } else {
      const levels = codeFolding.indentLevels(lines);
      const step = unit(model), { tabSize } = model.getOptions();
      for (const [first, last] of ranges) {
        for (let line = first; line <= last; line++) {
          const start = levels[line]?.start;
          if (!start || start < first) continue;
          const old = leading(lines[line - 1]), target = step.repeat(levels[start].level);
          const text = line === start ? target : shifted(old, leading(lines[start - 1]), target, tabSize);
          if (old !== text) edits.push({ range: new monaco.Range(line, 1, line, old.length + 1), text });
        }
      }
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
    for (const [id, label, run] of [["formatBlock", tr("Форматировать"), formatBlock],
      ["togglePipe", tr("Добавить/убрать перенос строки"), togglePipe]]) {
      instance.addAction({
        id: "one-c." + id, label, run, precondition: "editorLangId == bsl && !editorReadonly",
        contextMenuGroupId: "1_modification", contextMenuOrder: 5,
      });
    }
  }
  return { install, configure, formattedLines };
})();
