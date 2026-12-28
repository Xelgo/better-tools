// Formatting operates on whole lines. Keep quoted text, dates, comments and member names opaque.
window.bslFormatter = (() => {
  const canonical = new Map();
  for (const word of (
    "Если Тогда ИначеЕсли Иначе КонецЕсли Для Каждого Из По Цикл КонецЦикла Пока Прервать Продолжить " +
    "Процедура КонецПроцедуры Функция КонецФункции Знач Перем Экспорт Возврат Асинх Ждать " +
    "Попытка Исключение КонецПопытки ВызватьИсключение Выполнить ДобавитьОбработчик УдалитьОбработчик " +
    "Перейти И Или Не Новый Истина Ложь Неопределено Null " +
    "If Then ElsIf Else EndIf For Each In To Do EndDo While Break Continue " +
    "Procedure EndProcedure Function EndFunction Val Var Export Return Async Await " +
    "Try Except EndTry Raise Execute AddHandler RemoveHandler Goto And Or Not New True False Undefined"
  ).split(" ")) canonical.set(word.toLowerCase(), word);
  const lex = /\/\/.*|["|](?:[^"]|"")*"?|'[^']*'?|[\p{L}_][\p{L}\p{N}_]*|\d+(?:\.\d+)?|<>|<=|>=|\S/gu;
  const declaration = /^(?:(?:асинх|async)\s+)?(?:процедура|функция|procedure|function)\s/iu;
  const closing = /^(?:конец(?:если|цикла|попытки|процедуры|функции)|end(?:if|do|try|procedure|function)|иначе(?:если)?|else|elsif|исключение|except)(?![\p{L}\d_])/iu;
  const binary = /^(?:[+\-*/%]|<>|<=?|>=?|и|или|and|or)$/iu;
  const name = /^[\p{L}_][\p{L}\p{N}_]*$/u;

  function tokenize(source) {
    let end = 0;
    const tokens = [];
    for (const match of source.matchAll(lex)) {
      tokens.push({ gap: source.slice(end, match.index), text: match[0] });
      end = match.index + match[0].length;
    }
    return tokens;
  }

  function normalize(tokens, fmt, endOfStatement) {
    for (let i = 0; i < tokens.length; i++) {
      const token = tokens[i], before = tokens[i - 1]?.text, next = tokens[i + 1];
      const word = canonical.get(token.text.toLowerCase());
      if (word && before !== "." && before !== "~") {
        token.text = fmt.keywords === "mixed" ? word : fmt.keywords === "upper" ? word.toUpperCase() : word.toLowerCase();
        if ((word === "Новый" || word === "New") && next && name.test(next.text)) {
          const open = tokens[i + 2]?.text;
          // A constructor's argument list or chained access can begin on the next line.
          const complete = after => [";", ")", ",", "]"].includes(after) ||
            (endOfStatement && (!after || after.startsWith("//")));
          if (fmt.parentheses === "never" && open === "(" && tokens[i + 3]?.text === ")" &&
              complete(tokens[i + 4]?.text)) tokens.splice(i + 2, 2);
          if (fmt.parentheses === "always" && complete(open)) next.text += "()";
        }
      }
      if (token.text === ",") {
        if (before !== ",") token.gap = before === "(" && fmt.spaceEmpty ? " " : "";
        if (next && !next.text.startsWith("//")) {
          const empty = next.text === "," || next.text === ")";
          next.gap = (empty ? fmt.spaceEmpty : fmt.spaceAfterComma) ? " " : "";
        }
      }
      if (!fmt.relaxed && token.text === "=" && i && next && !next.text.startsWith("//")) {
        token.gap = next.gap = " ";
      }
    }
  }

  function terminate(tokens, source) {
    const last = tokens[tokens.length - (tokens.at(-1)?.text.startsWith("//") ? 2 : 1)];
    if (!last || declaration.test(source) || /^(?:конецпроцедуры|конецфункции|endprocedure|endfunction|иначе|else|попытка|try|исключение|except)(?![\p{L}\d_])/iu.test(source)) return;
    if (/^(?:тогда|then|цикл|do|экспорт|export)$/iu.test(last.text)) return;
    if (/[\p{L}\d_)"'\]]$/u.test(last.text) && !codeFolding.scan(source, () => {})) last.text += ";";
  }

  function continuation(head, kind, indent, unit, fmt) {
    if (fmt[kind] === "align") {
      const index = kind === "binary" ? head.indexOf("=") : head.indexOf("(");
      if (index >= 0) return indent + " ".repeat(index + 1 + (head[index + 1] === " " ? 1 : 0));
    }
    return indent + unit;
  }

  function wrap(tokens, head, indent, prefix, unit, fmt) {
    const result = [];
    const args = declaration.test(head) ? "parameters" : "calls";
    let line = "", split, previous;
    const widthOf = value => value.replaceAll("\t", " ".repeat(fmt.tabSize)).length;
    let width = widthOf(prefix);
    for (const { gap, text } of tokens) {
      if (line && !text.startsWith("//")) {
        const kind = previous === "," ? args : binary.test(previous) ? "binary" : null;
        if (kind && fmt[kind] !== "none") split = { at: line.length, kind };
      }
      line += gap + text;
      if (split && width + line.length > fmt.lineLength) {
        result.push(prefix + line.slice(0, split.at));
        prefix = continuation(head, split.kind, indent, unit, fmt);
        width = widthOf(prefix);
        line = line.slice(split.at).trimStart();
        split = null;
      }
      previous = text;
    }
    result.push(prefix + line);
    return result;
  }

  // Compute context once, even when many controlled methods split the edit into ranges.
  function prepare(lines, fmt) {
    const levels = codeFolding.indentLevels(lines, fmt);
    const unit = fmt.spaces ? " ".repeat(fmt.tabSize) : "\t";
    const ends = new Set();
    let boundary = true;
    for (let i = lines.length - 1; i >= 0; i--) {
      const text = lines[i].trimStart();
      if (!text || text.startsWith("//")) continue;
      if (boundary) ends.add(i);
      boundary = closing.test(text);
    }
    return { levels, ends, unit };
  }

  function format(lines, fmt, first = 1, last = lines.length, context) {
    if (fmt.mode !== "custom") return lines.slice(first - 1, last);
    const { levels, ends, unit } = context || prepare(lines, fmt);
    const output = [];
    let blank = 0, head = "", previous;
    for (let i = first - 1; i < last; i++) {
      const source = lines[i].trimStart();
      if (!source) {
        blank++;
        continue;
      }
      if (blank) {
        output.push(...Array(Math.min(fmt.maxBlank, Math.max(blank, fmt.minBlank))).fill(""));
        blank = 0;
      }
      if (context?.positions) context.positions.set(i + 1, first + context.shift + output.length);
      const { start, level } = levels[i + 1];
      const indent = unit.repeat(levels[start]?.level ?? level);
      if (source.startsWith("#") || source.startsWith("&") || source.startsWith("~")) {
        output.push(unit.repeat(level) + source);
        continue;
      }
      if (start < first) {
        output.push(lines[i]);
        continue;
      }
      if (source.startsWith("|")) {
        const tokens = tokenize(source);
        if (fmt.semicolon && ends.has(i)) terminate(tokens, source);
        output.push(indent + tokens.map(t => t.gap + t.text).join(""));
        previous = tokens.at(-1)?.text;
        continue;
      }
      if (source.startsWith("//")) {
        output.push(indent + source);
        continue;
      }
      const tokens = tokenize(source);
      normalize(tokens, fmt, ends.has(i));
      if (fmt.semicolon && ends.has(i) && !declaration.test(lines[start - 1].trimStart())) terminate(tokens, source);
      const continued = start !== i + 1;
      if (!continued) head = tokens.map(t => t.gap + t.text).join("");
      const kind = previous === "," ? (declaration.test(head) ? "parameters" : "calls") : "binary";
      const prefix = continued ? continuation(head, kind, indent, unit, fmt) : indent;
      output.push(...wrap(tokens, head, indent, prefix, unit, fmt));
      previous = tokens.at(-1)?.text;
    }
    // The last, empty Monaco line represents an EOL, not an extra blank line.
    const eol = blank && last === lines.length ? 1 : 0;
    output.push(...Array(Math.min(blank - eol, fmt.maxBlank) + eol).fill(""));
    return output;
  }
  return { format, prepare };
})();
