window.bslLiteral = (() => {
  // 续行之间的 BSL 注释不属于字符串，保留原文和后面一行的位置。
  function decode(raw) {
    const lines = [], comments = [];
    for (const line of raw.split(/\r?\n/)) {
      const part = line.trimStart();
      if (lines.length && (!part || part.startsWith("//")))
        comments.push({ before: lines.length, line });
      else lines.push(lines.length && part.startsWith("|") ? part.slice(1) : line);
    }
    return {
      source: lines.join("\n").replaceAll('""', '"'),
      indent: raw.match(/\n([ \t]*)\|/)?.[1] || "",
      comments,
    };
  }

  // Locate the enclosing BSL token. A doubled quote is part of the string.
  function capture(model, selection, strict = false) {
    const source = model.getValue();
    const a = model.getOffsetAt(selection.getStartPosition()),
      b = model.getOffsetAt(selection.getEndPosition());
    let start = -1;
    for (let i = 0; i < source.length && (i <= a || start >= 0); i++) {
      if (source.startsWith("//", i) &&
          (start < 0 || !source.slice(source.lastIndexOf("\n", i) + 1, i).trim())) {
        i = source.indexOf("\n", i);
        if (strict && (i < 0 || a < i)) return null;
        if (i < 0) break;
      } else if (source[i] === '"') {
        if (start < 0) start = i;
        else if (source[i + 1] === '"') i++;
        else {
          if (start <= a && b <= i + 1) {
            if (strict && (a === b && (a === start || a === i + 1))) return { mode: "new" };
            const raw = source.slice(start + 1, i);
            if (strict && raw.split(/\r?\n/).slice(1).some(line =>
              line.trim() && !/^\s*(?:\||\/\/)/.test(line))) return null;
            return {
              ...decode(raw),
              mode: "literal",
              range: monaco.Range.fromPositions(
                model.getPositionAt(start),
                model.getPositionAt(i + 1),
              ),
            };
          }
          start = -1;
        }
      }
    }
    if (strict && start >= 0) return null;
    if (a !== b) return { source: source.slice(a, b), mode: "selection", range: selection };
    const line = model
      .getLineContent(selection.startLineNumber)
      .slice(0, selection.startColumn - 1);
    return {
      source: "",
      mode: /=\s*$/u.test(line) ? "assignment" : "new",
      indent: line.match(/^\s*/)[0],
      range: selection,
    };
  }

  function quote(target, text) {
    const { indent = "", comments = [] } = target;
    const lines = text.replaceAll('"', '""').split(/\r?\n/);
    if (lines.length === 1 && comments.length)
      return "\n" + comments.map(c => c.line).join("\n") + "\n" + indent + '"' + lines[0] + '"';
    const result = lines.map((line, i) => (i ? indent + "|" : '"') + line);
    for (let i = comments.length - 1; i >= 0; i--) {
      const at = Math.min(comments[i].before, lines.length - 1);
      result[at] = comments[i].line + "\n" + result[at];
    }
    return result.join("\n") + '"';
  }
  function targetFor(model, selection, paste) {
    const target = capture(model, selection, true);
    if (!target) return null;
    if (!selection.isEmpty())
      return target.mode === "literal" && target.range.equalsRange(selection) ? target : null;
    if (!paste) return null;
    if (target.mode !== "literal") return {};
    // Never split an escape pair, a continuation marker or an intervening comment.
    const { startLineNumber: line, startColumn: column } = selection;
    const prefix = model.getLineContent(line).slice(0, column - 1);
    const content = line === target.range.startLineNumber
      ? prefix.slice(target.range.startColumn)
      : prefix.match(/^\s*\|(.*)$/u)?.[1];
    if (content == null || /"/.test(content.replaceAll('""', ""))) return null;
    return { inside: true, indent: target.indent };
  }

  async function transfer(instance, operation) {
    const model = instance.getModel();
    const writable = () => !active?.saving && !instance.getOption(monaco.editor.EditorOption.readOnly);
    if (model?.getLanguageId() !== "bsl" || (operation !== "copy" && !writable())) return;
    const version = model.getVersionId();
    const range = instance.getSelection();
    const paste = operation === "paste";
    const target = instance.getSelections().length === 1 && targetFor(model, range, paste);
    if (!target) return status(tr("Литерал BSL нужно выделить целиком, вместе с кавычками."), true);
    let text = "";
    try {
      if (paste) {
        const value = await navigator.clipboard.readText();
        if (value === "") return status(tr("В буфере обмена нет текста."), true);
        text = quote(target, value);
        if (target.inside) text = text.slice(1, -1);
      } else {
        await navigator.clipboard.writeText(target.source.replaceAll("\n", model.getEOL()));
        if (operation === "copy") return;
      }
    } catch {
      return status(paste ? tr("Не удалось прочитать буфер обмена.") : tr("Не удалось записать буфер обмена."), true);
    }
    if (instance.getModel() !== model || model.getVersionId() !== version || !writable() ||
        instance.getSelections().length !== 1 || !range.equalsRange(instance.getSelection()))
      return status(tr("Модуль или выделение изменились. Повторите команду."), true);
    instance.pushUndoStop();
    instance.executeEdits("bslLiteral", [{ range, text, forceMoveMarkers: true }]);
    instance.pushUndoStop();
  }

  function install(instance) {
    const commands = [
      ["copy", tr("Копировать значение строки (литерал BSL)"), monaco.KeyCode.KeyC],
      ["cut", tr("Вырезать значение строки (литерал BSL)"), monaco.KeyCode.KeyX],
      ["paste", tr("Специальная вставка строки BSL"), monaco.KeyCode.KeyV],
    ];
    commands.forEach(([operation, label, key], index) => instance.addAction({
      id: "one-c.literal." + operation, label,
      keybindings: [monaco.KeyMod.CtrlCmd | monaco.KeyMod.Shift | key],
      contextMenuGroupId: "9_cutcopypaste", contextMenuOrder: 10 + index,
      precondition: "editorLangId == bsl" + (operation === "copy" ? "" : " && !editorReadonly"),
      run: () => transfer(instance, operation),
    }));
  }
  return { capture, quote, install };
})();
