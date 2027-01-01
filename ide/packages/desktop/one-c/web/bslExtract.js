// Only straight-line arithmetic is moved. No calls, property reads or control flow:
// evaluating them earlier or in another scope can change the program.
window.bslExtract = (() => {
  const identifier = /^[\p{L}_][\p{L}\d_]*$/u;
  const words = /[\p{L}_][\p{L}\d_]*/gu;
  const reserved = new Set((
    "и или не истина ложь неопределено null тогда для каждого по из цикл прервать продолжить возврат " +
    "вызватьисключение перейти новый выполнить добавитьобработчик удалитьобработчик " +
    "перем экспорт знач асинх ждать этотобъект этаформа " +
    "and or not true false undefined then for each to in do break continue return raise goto new execute " +
    "addhandler removehandler var export val async await thisobject thisform"
  ).split(" "));

  function operands(text) {
    const invalid = tr("Поддерживаются арифметические выражения с числами, параметрами и локальными переменными.");
    const token = /\s*([\p{L}_][\p{L}\d_]*|\d+(?:\.\d+)?|[()+*/%-])/uy;
    const inputs = [];
    let needValue = true, depth = 0;
    while (token.lastIndex < text.length) {
      const match = token.exec(text);
      if (!match) throw Error(invalid);
      const word = match[1];
      if (needValue) {
        if (word === "(") depth++;
        else if (word !== "-" && word !== "+") {
          if (identifier.test(word)) inputs.push(word);
          else if (!/^\d/.test(word)) throw Error(invalid);
          needValue = false;
        }
      } else if (word === ")" && depth) depth--;
      else if (/^[+*/%-]$/.test(word)) needValue = true;
      else throw Error(invalid);
    }
    if (needValue || depth) throw Error(invalid);
    return inputs;
  }

  function statements(model, selection, routine, method) {
    const start = selection.startLineNumber;
    const end = selection.endLineNumber - Number(selection.endColumn === 1);
    const lines = model.getLinesContent().slice(start - 1, end);
    const selected = model.getValueInRange(selection).trim();
    const elements = lines.map(line => {
      const match = /^(\s*)([\p{L}_][\p{L}\d_]*)\s*=\s*([^;]+);(\s*(?:\/\/.*)?)$/u.exec(line);
      if (!match) throw Error(tr("Выделите присваивания целиком. Переход через границу блока или выход из него не поддерживается."));
      const [, indent, name, expression, tail] = match;
      return { indent, name, rhs: expression.trim(), inputs: operands(expression.trim()), tail };
    });
    const first = elements[0];
    const whole = lines.join(model.getEOL()).trim();
    const rhsOnly = lines.length === 1 && selected === first.rhs &&
      lines[0].slice(0, selection.startColumn - 1).trimEnd().endsWith("=");
    if (!selected || (selected !== whole && !rhsOnly))
      throw Error(tr("Выделите правую часть присваивания или полные строки присваиваний."));
    if (!method && lines.length !== 1)
      throw Error(tr("Для переменной выберите одно выражение."));
    // Do not mistake a continuation of a boolean comparison for an assignment.
    for (let i = start - 1; i >= routine.line; i--) {
      const before = bslCodeLine(model.getLineContent(i)).trimEnd();
      if (!before) continue;
      if (!(i === routine.line && /\)\s*(?:Экспорт|Export)?$/iu.test(before)) && !/;\s*$/.test(before) &&
          !/(?:^|\s)(?:Тогда|Цикл|Иначе|Попытка|Исключение|Then|Do|Else|Try|Except)$/iu.test(before))
        throw Error(tr("Не удалось определить начало оператора."));
      break;
    }
    return { elements, start, end };
  }

  function parameters(elements, scope, start, outside) {
    const inputs = new Map(), assigned = new Set();
    const output = elements.at(-1).name.toLowerCase();
    const used = new Set(outside.toLowerCase().match(words));
    for (const element of elements) {
      for (const name of element.inputs) {
        const key = name.toLowerCase();
        if (assigned.has(key)) continue;
        const variable = scope.variables.get(key);
        if (!variable || variable.line >= start)
          throw Error(tr("Не удалось определить входной параметр «{name}».", {name}));
        inputs.set(key, variable.name);
      }
      const key = element.name.toLowerCase();
      if (key !== output && (scope.variables.get(key)?.line < start || used.has(key)))
        throw Error(tr("Нужно вернуть несколько значений. Сократите выделение до одного результата."));
      assigned.add(key);
    }
    return [...inputs.values()];
  }

  function annotation(model, routine) {
    for (let i = routine.line - 1; i > 0; i--) {
      const line = model.getLineContent(i).trim();
      if (!line || line.startsWith("//")) continue;
      if (!line.startsWith("&")) break;
      if (!bslDirective.test(line)) throw Error(tr("Аннотация метода не поддерживает извлечение."));
      return line + model.getEOL();
    }
    return "";
  }

  function plan(model, selection, method) {
    const outline = bslOutline(model);
    const routine = outline.routines.find(r => r.line < selection.startLineNumber &&
      selection.endLineNumber - Number(selection.endColumn === 1) < r.end);
    if (!routine || routine.end > model.getLineCount() ||
        !/^\s*(?:КонецПроцедуры|EndProcedure|КонецФункции|EndFunction)\s*;?\s*(?:\/\/.*)?$/iu.test(model.getLineContent(routine.end)))
      throw Error(tr("Выделите фрагмент внутри одной завершённой процедуры или функции."));
    const {elements, start, end} = statements(model, selection, routine, method);
    const lines = model.getLinesContent();
    // A later iteration can read an intermediate value above the selection.
    const outside = lines.slice(routine.line - 1, start - 1).concat(lines.slice(end, routine.end))
      .map(bslCodeLine).join("\n");
    if (method && elements.slice(0, -1).some(item => outline.moduleScope.variables.has(item.name.toLowerCase())))
      throw Error(tr("Нужно вернуть несколько значений. Сократите выделение до одного результата."));
    const args = parameters(elements, routine, start, outside);
    const occupied = new Set(model.getValue().toLowerCase().match(words));
    const context = method ? annotation(model, routine) : "";
    const eol = model.getEOL();
    const first = elements[0], last = elements.at(-1);
    const region = new monaco.Range(start, 1, end, model.getLineMaxColumn(end));
    const anchor = new monaco.Range(routine.end, model.getLineMaxColumn(routine.end),
      routine.end, model.getLineMaxColumn(routine.end));
    const original = lines.slice(start - 1, end);
    const { insertSpaces, tabSize } = model.getOptions();
    const unit = insertSpaces ? " ".repeat(tabSize) : "\t";
    function edits(name, exported) {
      const key = name.toLowerCase();
      if (!identifier.test(name) || reserved.has(key) || codeFolding.keyword(key))
        throw Error(tr("Укажите допустимое имя BSL."));
      if (occupied.has(key)) throw Error(tr("Имя «{name}» уже используется в модуле.", {name}));
      if (!method) return [{ range: region, text:
        first.indent + name + " = " + first.rhs + ";" + eol +
        first.indent + first.name + " = " + name + ";" + first.tail }];
      const body = elements.slice(0, -1).map(item =>
        unit + item.name + " = " + item.rhs + ";" + item.tail);
      const declaration = context + "Функция " + name + "(" + args.map(arg => "Знач " + arg).join(", ") + ")";
      const code = ["", "", declaration + (exported ? " Экспорт" : ""), ...body, unit + "Возврат " + last.rhs + ";", "КонецФункции"];
      const call = first.indent + last.name + " = " + name + "(" + args.join(", ") + ");" + last.tail;
      return [{ range: region, text: call }, { range: anchor, text: code.join(eol) }];
    }
    // The edit ranges already describe the exact diff, even when the method is very long.
    function preview(result) {
      const row = (sign, text) => '<span class="' + (sign === "+" ? "added" : "removed") + '">' +
        esc(sign + " " + text) + "</span>";
      const diff = ['<span class="hunk">@@ ' + start + ' @@</span>',
        ...original.map(line => row("-", line)),
        ...result[0].text.split(eol).map(line => row("+", line))];
      if (result[1]) {
        diff.push('<span class="hunk">@@ ' + routine.end + ' @@</span>', "  " + esc(lines[routine.end - 1]),
          ...result[1].text.split(eol).slice(1).map(line => row("+", line)));
      }
      return diff.join("\n");
    }
    return { edits, preview };
  }

  function open(instance, title, method) {
    const model = instance.getModel();
    const selection = instance.getSelection();
    if (model?.getLanguageId() !== "bsl" || active?.model !== model) return;
    if (instance.getSelections().length !== 1 || selection.isEmpty())
      throw Error(tr("Выделите правую часть присваивания или полные строки присваиваний."));
    const version = model.getVersionId();
    const result = plan(model, selection, method);
    projects.modal(title, '<label class="wsField"><span>' + esc(method ? tr("Имя метода") : tr("Имя переменной")) +
      '</span><input id="extractName" maxlength="80" autocomplete="off"></label>' +
      (method ? '<label class="wsCheck"><input id="extractExport" type="checkbox">' + esc(tr("Экспортировать метод")) + '</label>' : '') +
      '<pre id="extractDiff" class="gitPatch"></pre>',
      tr("Применить"), () => {
        if (active?.model !== model || instance.getModel() !== model || model.getVersionId() !== version ||
            active.saving || instance.getOption(monaco.editor.EditorOption.readOnly))
          throw Error(tr("Модуль изменился или недоступен для записи. Повторите извлечение."));
        const changes = edits();
        instance.pushUndoStop();
        if (!instance.executeEdits("bslExtract", changes)) throw Error(tr("Не удалось применить изменения."));
        instance.pushUndoStop();
      });
    const input = $("extractName");
    const edits = () => result.edits(input.value.trim(), method && $("extractExport").checked);
    const preview = $("extractDiff");
    $("wsDialog").addEventListener("close", () => {
      if (instance.getModel() === model) instance.focus();
    }, {once:true});
    input.oninput = () => {
      try {
        preview.innerHTML = result.preview(edits());
        $("wsError").textContent = "";
        $("wsApply").disabled = false;
      } catch (e) {
        preview.replaceChildren();
        $("wsError").textContent = e.message;
        $("wsApply").disabled = true;
      }
    };
    if (method) $("extractExport").onchange = input.oninput;
    input.value = method ? "НовыйМетод" : "НовоеЗначение";
    input.oninput();
    input.select();
  }

  function install(instance) {
    for (const [id, label] of [["method", tr("Извлечь метод…")], ["variable", tr("Извлечь локальную переменную…")]]) {
      instance.addAction({
        id: "one-c.extract." + id, label, alias: id === "method" ? "Extract method" : "Extract local variable",
        precondition: "editorLangId == bsl && !editorReadonly",
        keybindings: [monaco.KeyMod.CtrlCmd | monaco.KeyMod.Alt |
          (id === "method" ? monaco.KeyCode.KeyM : monaco.KeyCode.KeyL)],
        contextMenuGroupId: "1_modification", contextMenuOrder: 3,
        run() {
          try { open(instance, label, id === "method"); }
          catch (e) { status(e.message, true); }
        },
      });
    }
  }
  return { install };
})();
