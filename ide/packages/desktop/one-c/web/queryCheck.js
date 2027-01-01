// Layout and checks of the query text. The layout moves only blanks and line breaks.
window.queryCheck = (() => {
  const { types, parse, chunks, appends, autoNames } = window.queryModel;
  const core = window.BslQueryBuilderCore;
  const low = (text) => text.toLowerCase();
  const plain = (text) => text.replace(/[«»]/g, '"').replace(/,? строка \d+, колонка \d+/, "");

  // --- Layout ---
  const word = (t) => !/^[-,.;(){}+*/=<>!]/.test(t.raw) && t.type !== "StringLiteral";
  // Names made of substitutions, like Товары%1, stay together: a blank would change them.
  const glued = (text, p, t) => word(p) && word(t) && p.offset + p.raw.length === t.offset;
  const raw = (t) => (t.value === "FOR UPDATE" ? t.raw.replace(/\s+/g, " ") : t.raw);
  function stream(text) {
    let previous;
    return core.tokenizeSdbl(text).map((t) => {
      const joined = previous && t.type !== "Comment" && previous.type !== "Comment" && glued(text, previous, t);
      previous = t;
      return t.type + (joined ? "+" : ":") + raw(t);
    }).join("\u0000");
  }
  const joinWords = new Set(["LEFT", "RIGHT", "FULL", "INNER"]);
  // The blank line before a clause is the same as the builder writes.
  const clauses = {
    FROM: 0, WHERE: 0, GROUP: 1, HAVING: 1, ORDER: 1, TOTALS: 0, INDEX: 1, INTO: 0, DROP: 0, UNION: 1, AUTOORDER: 0, "FOR UPDATE": 0,
  };
  const lists = new Set(["SELECT", "FROM", "WHERE", "GROUP", "HAVING", "ORDER", "TOTALS", "INDEX"]);
  const calls = new Set(["SUM", "COUNT", "MAX", "MIN", "AVG", "CAST", "LEFT", "RIGHT"]);
  const operands = new Set(["NULL", "TRUE", "FALSE", "UNDEFINED", "END"]);
  const query = (base, more) => ({ kind: "query", base, clause: "", open: false, ...more });

  function print(text) {
    const words = [], notes = [[]];
    for (const t of core.tokenizeSdbl(text)) {
      const last = words.at(-1), list = notes.at(-1);
      if (t.type === "Comment") {
        const same = last && !list.length && !/[\r\n]/.test(text.slice(last.offset + last.raw.length, t.offset));
        list.push({ raw: t.raw, same });
        continue;
      }
      words.push(t);
      notes.push([]);
    }
    let out = "", line = 0, stack = [query(0)];
    // A keyword after a point or КАК is a name.
    const signs = words.map((t, i) => {
      const p = words[i - 1];
      if (t.type !== "Keyword") return appends(words, i) ? "INTO" : t.raw;
      if (p && (p.raw === "." || p.value === "AS")) return "";
      return joinWords.has(t.value) && words[i + 1]?.raw === "(" ? "" : t.value;
    });
    const operand = (i) => words[i] && (words[i].type === "Keyword" ? !signs[i] || operands.has(signs[i])
      : word(words[i]) || words[i].type === "StringLiteral" || [")", "}"].includes(words[i].raw) || star(i));
    const star = (i) => words[i].raw === "*" && !operand(i - 1);
    const unary = (i) => ["+", "-"].includes(words[i]?.raw) && !operand(i - 1);
    function space(i) {
      const p = words[i - 1]?.raw, t = words[i].raw;
      if (i === 0 || [",", ")", ".", ";", "}"].includes(t)) return p === "," ? " " : "";
      if ([".", "(", "{"].includes(p) || unary(i - 1)) return "";
      if (t !== "(") return " ";
      return words[i - 1].type === "Identifier" || (words[i - 1].type === "Keyword" && (!signs[i - 1] || calls.has(signs[i - 1]))) ? "" : " ";
    }
    // The start of a clause in the query: the level of its line, or undefined.
    function clause(top, i) {
      const sign = signs[i], p = signs[i - 1];
      if (sign === "SELECT" || Object.hasOwn(clauses, sign)) {
        const blank = sign === "SELECT" ? top.clause === "UNION" : clauses[sign] === 1;
        const next = p === "{" || (p === "(" && sign === "SELECT") ? "" : { level: top.base, blank: blank || top.next };
        Object.assign(top, { clause: sign, open: lists.has(sign), chain: undefined, next: false });
        return next;
      }
      if (sign === "ON" || sign === "BY") {
        if (["GROUP", "ORDER", "INDEX", "TOTALS"].includes(p)) return " ";
        if (top.clause === "TOTALS") {
          top.open = true;
          return { level: top.base };
        }
        return { level: top.base + 2 };
      }
      if (top.clause === "FROM" && (joinWords.has(sign) || (sign === "JOIN" && !joinWords.has(p) && p !== "OUTER")))
        return p === "{" ? "" : { level: top.base + 2 };
      if (!top.open) return undefined;
      if (top.clause === "SELECT" && (["DISTINCT", "ALLOWED", "TOP"].includes(sign) || p === "TOP")) return " ";
      top.open = false;
      return { level: top.base + 1 };
    }
    function logical(top, sign) {
      if (sign === "BETWEEN") top.between = (top.between || 0) + 1;
      if (sign !== "AND" && sign !== "OR") return undefined;
      if (sign === "AND" && top.between) {
        top.between--;
        return undefined;
      }
      if (top.kind === "query" && ["WHERE", "HAVING", "FROM"].includes(top.clause))
        return { level: top.base + (top.clause === "FROM" ? 3 : 1) };
      top.chain ??= (top.kind === "query" ? line : top.line) + 2;
      return { level: top.chain };
    }
    function cases(top, sign) {
      const level = { WHEN: 1, THEN: 2, ELSE: 1, END: 0 }[sign];
      if (top.kind !== "case" || level === undefined) return undefined;
      Object.assign(top, { line: top.base + level, chain: undefined });
      if (sign === "END") stack.pop();
      return { level: top.base + level };
    }
    const section = (i) => signs[i] === "{" && (["SELECT", "JOIN", "ХАРАКТЕРИСТИКИ"].includes((signs[i + 1] || "").toUpperCase()) ||
      joinWords.has(signs[i + 1]) || Object.hasOwn(clauses, signs[i + 1] || ""));
    function before(i) {
      const sign = signs[i], top = stack.at(-1);
      if (sign === ")" || sign === "}") {
        const opened = stack.findLastIndex((f) => f.close === sign);
        if (opened > 0) stack = stack.slice(0, opened);
        return "";
      }
      if (sign === ";") {
        stack = [query(0, { next: true })];
        return { level: 0 };
      }
      if (sign === "(" && signs[i + 1] === "SELECT" && ["IN", "HIERARCHY"].includes(signs[i - 1])) return { level: line + 2 };
      if (section(i) && top.kind === "query") {
        const join = signs[i + 1] === "JOIN" || joinWords.has(signs[i + 1]);
        return { level: top.base + (join ? 2 : 0) };
      }
      return (top.kind === "query" ? clause(top, i) : undefined) ?? cases(top, sign) ?? logical(top, sign);
    }
    function after(i) {
      const sign = signs[i], top = stack.at(-1);
      if (sign === "," && top.kind === "query" && lists.has(top.clause)) Object.assign(top, { open: true, chain: undefined });
      if (sign === ",") top.chain = undefined;
      if (sign === "(") stack.push(signs[i + 1] === "SELECT" ? query(line, { close: ")" }) : { kind: "(", close: ")", line });
      if (sign === "{") stack.push(section(i) && top.kind === "query" ? query(top.base, { close: "}", clause: "FROM" }) : { kind: "{", close: "}", line });
      if (sign === "CASE") stack.push({ kind: "case", base: line, line });
    }
    for (let i = 0; i <= words.length; i++) {
      const list = notes[i], next = words[i];
      let gap = next ? before(i) ?? space(i) : { level: 0 };
      if (next && i && glued(text, words[i - 1], next)) gap = "";
      if (list.length || typeof gap === "object") {
        const { level = line, blank } = typeof gap === "object" ? gap : {};
        line = level;
        const start = () => (out ? "\n" : "") + "    ".repeat(level);
        if (list[0]?.same) out += " " + list.shift().raw;
        if (blank && out) out += "\n";
        for (const { raw: note } of list) out += start() + note;
        gap = next ? start() : "";
      }
      if (!next) break;
      out += gap + raw(next);
      after(i);
    }
    return out;
  }
  // Returns the laid out text or throws an error with the reason.
  function layout(text) {
    const broken = syntax(text).find((x) => x.error);
    if (broken) throw Error(tr("Сначала исправьте ошибку. {message}", { message: (broken.error.message) + "" }));
    const result = print(text);
    if (stream(result) !== stream(text)) throw Error(tr("Не удалось расставить отступы, не изменив запрос."));
    return result;
  }

  // --- Syntax ---
  const place = (text, err) =>
    text.split(/\r\n|\r|\n/, err.sdblLine - 1).reduce((at, line) => at + line.length + (text.startsWith("\r\n", at + line.length) ? 2 : 1), 0) +
    err.sdblColumn - 1;
  // Errors in a text with substitutions say nothing: the code replaces them before the query runs.
  const substituted = (tokens) => tokens.some((t) => /^[%#@?[\]]$/.test(t.raw) || (t.raw === "{" && /^\{[\p{L}\d_]+\}/u.test(t.around)));
  // The platform reads numbers and expressions in ИНДЕКСИРОВАТЬ ПО and one more spelling of a join, the core does not.
  const unsure = (tokens, at) => {
    const i = tokens.findIndex((t) => t.offset === at), stop = tokens[i];
    return substituted(tokens) || (stop && (stop.type === "Parameter" || low(stop.raw) === "внутренее" ||
      tokens.slice(0, i).findLast((t) => t.type === "Keyword" && Object.hasOwn(clauses, t.value))?.value === "INDEX"));
  };
  function attempt(text) {
    try {
      return { tree: parse(text) };
    } catch (err) {
      return err.sdblParse ? { error: { at: err.sdblLine ? place(text, err) : text.length, length: err.sdblLength || 0, message: plain(err.message) } } : { refused: true };
    }
  }
  function syntax(text) {
    let list;
    try {
      ({ list } = chunks(text));
    } catch {
      return [{ start: 0, text, ...attempt(text) }];
    }
    // Places are counted from the start of the query, only the message names a line of the whole text.
    return list.map(({ start, source }) => {
      const tokens = core.tokenizeSdbl(source, { includeComments: false }).map((t) => ({ ...t, around: t.raw === "{" ? source.slice(t.offset) : "" }));
      const result = attempt(source), { error } = result;
      if (error) error.message = error.message.replace(/в строке (\d+), колонке (\d+)/, (_, line, column) => {
        const before = text.slice(0, start).split(/\r\n|\r|\n/);
        return `в строке ${before.length - 1 + +line}, колонке ${line === "1" ? before.at(-1).length + +column : column}`;
      });
      const template = result.refused || (error && unsure(tokens, error.at));
      return { start, text: source, tokens, ...(template ? { template: true } : result) };
    });
  }
  const edit = (text, fix) => text.slice(0, fix.start) + fix.text + text.slice(fix.end);
  // Letters that look the same in both alphabets are the most common mistake in a name.
  const alike = Object.fromEntries([..."aceopxykmtbh"].map((c, i) => [c, "асеорхукмтвн"[i]]));
  const letters = (name) => low(name).replace(/[a-zё]/g, (c) => (c === "ё" ? "е" : alike[c] || c));
  // One letter is changed, added or lost.
  function close(a, b) {
    let i = 0;
    while (i < a.length && a[i] === b[i]) i++;
    return [[1, 1], [0, 1], [1, 0]].some(([x, y]) => a.slice(i + x) === b.slice(i + y));
  }
  // The only name that differs by a letter.
  function nearest(name, names) {
    const own = letters(name), list = [...index(names).values()];
    let best = list.filter((x) => letters(x) === own);
    if (!best.length && own.length > 3) best = list.filter((x) => close(own, letters(x)));
    return best.length === 1 ? best[0] : undefined;
  }
  const keywords = ("ВЫБРАТЬ РАЗРЕШЕННЫЕ РАЗЛИЧНЫЕ ПЕРВЫЕ ПОМЕСТИТЬ ДОБАВИТЬ ЛЕВОЕ ПРАВОЕ ПОЛНОЕ ВНУТРЕННЕЕ ВНЕШНЕЕ СОЕДИНЕНИЕ " +
    "СГРУППИРОВАТЬ ИМЕЮЩИЕ УПОРЯДОЧИТЬ ИТОГИ ОБЪЕДИНИТЬ ИНДЕКСИРОВАТЬ УНИЧТОЖИТЬ АВТОУПОРЯДОЧИВАНИЕ ИЕРАРХИИ ИЕРАРХИЯ " +
    "ВЫБОР КОГДА ТОГДА ИНАЧЕ КОНЕЦ МЕЖДУ ПОДОБНО ССЫЛКА ЕСТЬ ВЫРАЗИТЬ ИЗ ГДЕ КАК ПО И ИЛИ НЕ").split(" ");
  // The correction that lets the parser go further than any other one.
  function correction({ text, tokens = [], error }) {
    const at = tokens.findIndex((t) => t.offset === error.at), t = tokens[at], p = tokens[at - 1];
    if (!t) return undefined;
    const end = t.offset + t.raw.length, fixes = [];
    const remove = (x) => fixes.push({ start: x.offset, end: x.offset + x.raw.length, text: "" });
    if (t.raw === "=" && p?.raw === "=") remove(t);
    if (p?.raw === "," && (t.type === "Keyword" || t.raw === ")")) remove(p);
    if (t.raw === "," || t.raw === ")") remove(t);
    if (["SELECT", "DROP"].includes(t.value) && t.type === "Keyword" && p) {
      const last = p.offset + p.raw.length;
      fixes.push({ start: last, end: last, text: ";" });
    }
    for (const x of [t, p, tokens[at - 2]]) {
      const name = x?.type === "Identifier" && nearest(x.raw, keywords);
      if (name) fixes.push({ start: x.offset, end: x.offset + x.raw.length, text: name });
    }
    let best, far = end;
    for (const fix of fixes) {
      const next = attempt(edit(text, fix));
      const reach = next.error ? next.error.at - fix.text.length + fix.end - fix.start : next.tree ? Infinity : 0;
      if (reach > far) [best, far] = [fix, reach];
    }
    return best;
  }

  // --- Names ---
  // Standard fields and tables are from query-check.mjs of BSLEdit, commit 8e1558cf, MIT. See licenses/README.md.
  const objectFields = ("Ссылка ПометкаУдаления Предопределенный ИмяПредопределенныхДанных ВерсияДанных Представление Код Наименование " +
    "Родитель Владелец ЭтоГруппа Номер Дата Проведен МоментВремени Стартован Завершен ВедущаяЗадача Выполнена БизнесПроцесс " +
    "ТочкаМаршрута ЭтотУзел НомерОтправленного НомерПринятого Вид ЗапретитьИспользованиеВНовыхЗаписях Порядок ТипЗначения " +
    "ПериодДействияБазовый ВидСубконто Забалансовый ВидыСубконто БазовыеВидыРасчета ВедущиеВидыРасчета ВытесняющиеВидыРасчета " +
    "ТочкиМаршрута").split(" ");
  const registerFields = "Период Регистратор НомерСтроки Активность ВидДвижения МоментВремени Представление".split(" ");
  const englishFields = ("Ref DeletionMark Predefined PredefinedDataName DataVersion Presentation Code Description Parent Owner IsFolder " +
    "Number Date Posted PointInTime Started Completed HeadTask Executed BusinessProcess RoutePoint ThisNode SentNo ReceivedNo Order " +
    "ValueType ActionPeriodIsBasic ExtDimensionType OffBalance Kind ExtDimensionTypes BaseCalculationTypes LeadingCalculationTypes " +
    "DisplacingCalculationTypes RoutePoints LineNumber Period Recorder Active RecordType Type Account Value Name").split(" ");
  const objectTables = new Set(("изменения представления видысубконто базовыевидырасчета ведущиевидырасчета вытесняющиевидырасчета " +
    "состав задачипоисполнителю").split(" "));
  const periods = "Секунда Минута Час День Неделя Декада Месяц Квартал Полугодие Год".split(" ");
  const suffixes = ["Остаток", "НачальныйОстаток", "КонечныйОстаток", "Приход", "Расход", "Оборот"];
  const periodWords = new Set([...periods.map(low), ..."second minute hour day week tendays month quarter halfyear year".split(" ")]);
  const objects = new Set(["Catalog", "Document", "ChartOfCharacteristicTypes", "ChartOfAccounts", "ChartOfCalculationTypes", "ExchangePlan", "BusinessProcess", "Task"]);
  const virtual = { InformationRegister: ["срезпоследних", "срезпервых"], AccumulationRegister: ["остатки", "обороты", "остаткииобороты"] };
  const kinds = new Map(Object.entries(types).flatMap(([kind, name]) => [[low(name), name], [low(kind), name]]));
  const index = (names) => new Map(names.map((name) => [low(name), name]));

  // The table of a query: its fields when all of them are known, or the part of the name that is missing.
  async function describe(name, { inventory, complete, linked, common }) {
    const [kind, object, part, more] = name.split(".");
    // The first word is always a kind of a table, so a kind with a wrong letter is a mistake in any project.
    if (object && !kinds.has(low(kind)) && nearest(kind, Object.values(types))) return { missing: 0, names: Object.values(types) };
    if ((!complete && !linked) || !object || more || !kinds.has(low(kind)) || /^[a-z]/i.test(kind)) return {};
    const same = low(kind + "." + object), own = low(kind) + ".";
    const table = inventory.find((t) => low(t.name) === same);
    const node = table?.node;
    if (!node && !complete) return {};
    if (!node) return { missing: 1, names: inventory.filter((t) => low(t.name).startsWith(own)).map((t) => t.name.slice(own.length)) };
    let members;
    try {
      members = (await window.queryMetadata.members(table)).fields;
    } catch {
      return {};
    }
    const sections = members.filter(n => n.columns);
    const known = (...names) => ({ fields: index([...englishFields, ...common, ...names.flat()]) });
    const sectionFields = s => known(["Ссылка", "НомерСтроки", "Представление"], [...s.columns.values()].map(f => f.name));
    const fields = members.map((n) => n.name);
    if (node.kind === "Enum" && !part) return { values: index(fields) };
    if (objects.has(node.kind)) {
      if (!part) return { ...known(objectFields, fields), sections: new Map(sections.map(s =>
        [low(s.name), sectionFields(s)])) };
      const section = sections.find((n) => low(n.name) === low(part));
      if (section) return sectionFields(section);
      // The documentation gives no list of the tables of a business process.
      return node.kind === "BusinessProcess" || objectTables.has(low(part)) || /^[a-z]/i.test(part) ? {} : { missing: 2, names: sections.map((n) => n.name) };
    }
    if (!virtual[node.kind] || (part && !virtual[node.kind].includes(low(part)))) return {};
    const resources = part && node.kind === "AccumulationRegister" ? members.filter((n) => n.kind === "Resource").map((n) => n.name) : [];
    return known(registerFields, fields, periods.map((p) => "Период" + p), resources.flatMap((r) => suffixes.map((s) => r + s)));
  }

  // The parser keeps no places, so every word carries its own one after this sign.
  const sign = "\uE000";
  const bare = new Set(["_", "ОБЩИЕ", "OVERALL", "ПЕРИОДАМИ", "PERIODS", "TABLE"]);
  const read = (text) => {
    const [name, at] = String(text).split(sign);
    return { name, at: at && +at };
  };
  const clean = (text) => text.replace(/\uE000\d+/g, "");
  function mark(text) {
    const tokens = core.tokenizeSdbl(text, { includeComments: false, includeEof: true });
    tokens.forEach((t, i) => {
      if (t.type === "Parameter") t.value += sign + t.offset;
      else if (t.type.endsWith("Literal") || (["Identifier", "Keyword"].includes(t.type) && tokens[i + 1].raw !== "(" && !bare.has(t.raw.toUpperCase())))
        t.raw += sign + t.offset;
    });
    return tokens;
  }
  function visit(node, action) {
    if (!node || typeof node !== "object") return;
    if (node.type) action(node);
    for (const value of Object.values(node)) visit(value, action);
  }
  // Every source known by its metadata, by the full name.
  async function load(trees, context) {
    const names = new Set(), tables = new Map();
    visit(trees, (node) => {
      if (node.type === "Table") names.add(low(clean(node.name)));
      if (node.type === "CompoundIdentifier" && kinds.has(low(read(node.parts[0]).name))) names.add(low(clean(node.parts.slice(0, 2).join("."))));
    });
    await Promise.all([...names].map(async (name) => tables.set(name, await describe(name, context))));
    return tables;
  }

  function names({ tokens, tree, report }, tables, temps) {
    const swap = ({ name, at }, value) => value && { start: at, end: at + name.length, text: value };
    const unknown = (what, item, list) =>
      item.at !== undefined && report(item.at, item.name.length, what + ' "' + item.name + '"', swap(item, nearest(item.name, list)));
    const first = (node) => Math.min(...JSON.stringify(node).split(sign).slice(1).map((x) => parseInt(x, 10)));
    const start = (select) => {
      const at = first(select.fields);
      return (at < Infinity && tokens.findLast((t) => t.value === "SELECT" && t.offset < at)) || tokens[0];
    };
    const stars = (f) => f.expression.name === "*" || f.expression.parts?.includes("*");

    function object(parts) {
      if (!kinds.has(low(parts[0].name)) || !parts[1]) return {};
      const info = tables.get(low(parts[0].name + "." + parts[1].name)) || {};
      if (info.missing) unknown(tr("Нет в метаданных:"), parts[1], info.names);
      return info;
    }
    function field(node, scope) {
      const [root, part] = (node.parts || [node.name]).map(read), key = low(root.name);
      if (root.at === undefined || root.name === "*" || kinds.has(key) || (!part && periodWords.has(key)) || key === "пустаятаблица") return;
      const aliases = [], fields = [];
      for (let s = scope; s; s = s.outer) {
        const source = part && s.sources.get(key), list = [...s.sources.values()];
        if (source) {
          const clash = list.some((x) => x !== source && x.fields?.has(key));
          if (source.fields && part.name !== "*" && !clash && !source.fields.has(low(part.name))) unknown(tr("Поле не найдено:"), part, source.fields.values());
          return;
        }
        const automatic = s.automatic?.some((x) => key.startsWith(x) && /^\d*$/.test(key.slice(x.length)));
        if (s.open || automatic || s.outputs?.has(key) || list.some((x) => !x.fields || x.fields.has(key))) return;
        aliases.push(...s.names);
        fields.push(...list.flatMap((x) => [...x.fields.values()]), ...(s.automatic ? s.outputs.values() : []));
      }
      if (part) unknown(tr("Нет таблицы с псевдонимом"), root, [...aliases, ...fields]);
      else unknown(tr("Поле не найдено:"), root, fields);
    }
    function walk(node, scope) {
      if (!node || typeof node !== "object") return;
      if (Array.isArray(node)) {
        for (const item of node) walk(item, scope);
        return;
      }
      const target = (x) => (x?.type === "CompoundIdentifier" ? object(x.parts.map(read)) : {});
      if (node.type === "Select") select(node, scope);
      else if (node.type === "Identifier" || node.type === "CompoundIdentifier") field(node, scope);
      else if (node.type === "TableProjection") {
        walk(node.expression, scope);
        const parts = node.expression.parts?.map(read);
        if (parts?.length !== 2) return;
        const [owner, section] = parts.map(p => low(p.name));
        const source = scope.sources.get(owner)?.sections?.get(section);
        if (!source) return;
        // A bare column belongs to the nested table, a qualified expression
        // may also refer to the outer query. Skip ambiguous computed paths.
        for (const { expression } of node.fields) {
          const path = expression.parts?.map(read);
          const column = expression.type === "Identifier" ? read(expression.name) :
            path?.length === 2 && low(path[0].name) === section ? path[1] : null;
          if (column && column.name !== "*" && !source.fields.has(low(column.name)))
            unknown(tr("Поле не найдено:"), column, source.fields.values());
        }
      }
      else if (node.type === "BinaryOp" && node.operator === "REFS") {
        walk(node.left, scope);
        target(node.right);
      } else if (node.type === "FunctionCall" && /^(значение|value|тип|type)$/i.test(node.name)) {
        const { values } = target(node.args[0]), value = read(node.args[0]?.parts?.[2] || "");
        if (values && value.name && !values.has(low(value.name)) && !/^(пустаяссылка|emptyref)$/i.test(value.name))
          unknown(tr("Нет в метаданных:"), value, values.values());
      } else if (node.type === "FunctionCall" && /^(выразить|cast)$/i.test(node.name)) {
        walk(node.args[0], scope);
        target(node.args[1]);
      } else for (const value of Object.values(node)) walk(value, scope);
    }
    function twice(list, what) {
      const seen = new Set();
      for (const { name, at } of list) {
        if (seen.has(low(name)) && at !== undefined) report(at, name.length, tr("{what} \"{name}\" повторяется", { what: (what) + "", name: (name) + "" }));
        seen.add(low(name));
      }
    }
    function source({ source: from, alias }, scope, conditions) {
      const known = alias && read(alias);
      if (from.type === "JoinedTable") {
        for (const item of from.clauses) sources(item, scope, conditions);
        return;
      }
      if (known) scope.aliases.push(known);
      let info = {};
      if (from.type === "Subquery") {
        info = { fields: select(from.query, scope.outer) };
      } else {
        const parts = from.name.split(".").map(read);
        // Names in the parameters belong to the virtual table, only whole queries in them are checked.
        walk(from.params, { sources: new Map(), names: [], open: true });
        if (parts.length === 1) {
          info = { fields: temps.get(low(parts[0].name)) };
          if (!known) scope.sources.set(low(parts[0].name), info);
        } else {
          info = tables.get(low(clean(from.name))) || {};
          if (info.missing !== undefined) unknown(tr("Таблица не найдена:"), parts[info.missing], info.names);
        }
      }
      if (known) {
        scope.sources.set(low(known.name), info);
        scope.names.push(known.name);
      } else scope.open = true;
    }
    function sources(item, scope, conditions) {
      source(item, scope, conditions);
      for (const join of item.joins || []) {
        source(join, scope, conditions);
        conditions.push(join.on);
      }
    }
    // Returns the columns when the names of all of them are known.
    function select(node, outer, head) {
      const scope = { sources: new Map(), aliases: [], names: [], outer, open: !node.from }, conditions = [];
      for (const item of node.from || []) sources(item, scope, conditions);
      twice(scope.aliases, tr("Псевдоним таблицы"));
      walk([node.fields.map((f) => f.expression), conditions, node.where], scope);
      twice(node.fields.filter((f) => f.alias).map((f) => read(f.alias)), tr("Псевдоним поля"));
      const outputs = node.fields.map(({ expression: e, alias }) =>
        alias ? read(alias).name : read(e.name && e.type === "Identifier" ? e.name : e.parts?.length === 2 ? e.parts[1] : "").name);
      const known = node.fields.some(stars) || outputs.includes("") || new Set(outputs.map(low)).size < outputs.length ? undefined : index(outputs);
      scope.outputs = new Map([...index(outputs), ...(head?.outputs || [])]);
      // Other names of the result: a member of an expression, a column of a tabular section, fields the code adds.
      // They are accepted, but never offered as a correction.
      for (const { expression: e, alias } of node.fields) {
        const inner = e.fields?.map((f) => f.alias || f.expression.name || f.expression.parts?.at(-1)) || [];
        for (const name of [e.member, e.parts?.at(-1), ...inner]) if (name && !scope.outputs.has(low(read(name).name))) scope.outputs.set(low(read(name).name), "");
        if (!alias && e.type === "Parameter") scope.open = true;
      }
      walk([node.groupBy, node.having], scope);
      // The platform names a field without an alias itself, like Наименование1, НоменклатураКод or Поле1.
      // Only the order and the totals can use the names of the result.
      scope.automatic = [...(head?.automatic || []), ...node.fields.filter((f) => !f.alias).flatMap(({ expression: e }) =>
        autoNames((e.parts || [e.type === "Identifier" ? e.name : "Поле"]).map((x) => low(read(x).name))))];
      walk([node.orderBy, node.totals], scope);
      const count = node.fields.length;
      for (const { statement } of node.unions || []) {
        select(statement, outer, scope);
        if (statement.fields.length === count || [...node.fields, ...statement.fields].some(stars)) continue;
        const word = start(statement);
        report(word.offset, word.raw.length, tr("Разное количество полей в объединении: в первом запросе {count}, в этом {length}", { count: (count) + "", length: (statement.fields.length) + "" }));
      }
      return known;
    }
    for (const node of tree.queries) {
      if (node.type === "DropTable") temps.delete(low(read(node.tableName).name));
      else {
        const columns = select(node);
        if (node.into) temps.set(low(read(node.into).name), columns);
      }
    }
  }

  // context: inventory of tables, complete is false when the project does not hold all metadata, common attributes.
  async function check(text, context) {
    const found = new Map();
    const parts = syntax(text);
    for (const part of parts) {
      const { start } = part;
      const report = part.report = (from, length, message, fix) => {
        const at = start + from;
        if (!found.has(at)) found.set(at, { at, length, message, fix: fix && { start: start + fix.start, end: start + fix.end, text: fix.text } });
      };
      for (const t of part.tokens || [])
        if (t.raw === "!=") report(t.offset, 2, tr('Вместо "!=" в запросе пишут "<>"'), { start: t.offset, end: t.offset + 2, text: "<>" });
      if (part.error) report(part.error.at, part.error.length, part.error.message, correction(part));
      else if (!part.template) part.tree = parse(part.text, mark);
    }
    const tables = await load(parts.map((part) => part.tree), context), temps = new Map();
    for (const part of parts) {
      if (part.tree) names(part, tables, temps);
      // A query that is not read can change any temporary table.
      else temps.clear();
    }
    return { findings: [...found.values()].sort((a, b) => a.at - b.at), partial: parts.some((part) => part.template) };
  }
  return { layout, check, edit };
})();
