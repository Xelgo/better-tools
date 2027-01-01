// SDBL model shared by visual pages and the text editor. The CDT 41 core parses and writes the text.
// The model also runs on its own, without the IDE page and its dictionary.
window.tr ??= (text, values) => values ? text.replace(/\{(\w+)\}/g, (_, key) => values[key]) : text;
window.queryModel = (() => {
  const core = window.BslQueryBuilderCore;
  const types = {
    Catalog: "Справочник",
    Document: "Документ",
    Enum: "Перечисление",
    InformationRegister: "РегистрСведений",
    AccumulationRegister: "РегистрНакопления",
    AccountingRegister: "РегистрБухгалтерии",
    CalculationRegister: "РегистрРасчета",
    ChartOfAccounts: "ПланСчетов",
    ChartOfCharacteristicTypes: "ПланВидовХарактеристик",
    BusinessProcess: "БизнесПроцесс",
    Task: "Задача",
    DocumentJournal: "ЖурналДокументов",
    ChartOfCalculationTypes: "ПланВидовРасчета",
    ExchangePlan: "ПланОбмена",
    Constant: "Константа",
  };
  const joinTypes = [
    "ЛЕВОЕ СОЕДИНЕНИЕ",
    "ВНУТРЕННЕЕ СОЕДИНЕНИЕ",
    "ПРАВОЕ СОЕДИНЕНИЕ",
    "ПОЛНОЕ СОЕДИНЕНИЕ",
  ];
  const aggregates = ["СУММА", "КОЛИЧЕСТВО", "СРЕДНЕЕ", "МИНИМУМ", "МАКСИМУМ"];
  const blank = () => ({
    tables: [],
    fields: [],
    where: "",
    having: "",
    top: "",
    distinct: false,
    sort: [],
    mode: "",
    temp: "",
    allowed: false,
    lock: false,
    locks: [],
    indexes: [],
    sets: [],
    auto: false,
    totals: "",
    builder: {},
    unionAll: true,
  });
  const ident = /^[\p{L}_][\p{L}\d_]*$/u;
  // A comment typed at the end of an expression must not hide the text after it.
  const closed = (text) => (/\/\/[^\n]*$/.test(text.replace(/"[^"]*"/g, "")) ? text + "\n" : text);
  const expr = (f) => (f.fn ? f.fn + "(" + closed(f.expr) + ")" : closed(f.expr));
  const ref = (f) => f.alias || expr(f);
  const output = (f) => f.alias || f.expr.split(".").at(-1);
  const names = (f) => [expr(f), ref(f), output(f)].map((name) => name.toLowerCase());
  // The order keeps the name from the text while the field has it.
  const sorted = (s) => (s.text && names(s.field).includes(s.text.toLowerCase()) ? s.text : ref(s.field));
  const shortName = (name) => name.split(".").at(-1).replace(/^&/, "");
  const temporary = (q) => q.mode === "ПОМЕСТИТЬ" || q.mode === "ДОБАВИТЬ";
  // The group keeps its name as well, but only while the expression is the same.
  const grouping = (f) =>
    f.groupText && f.groupOf === f.expr && names(f).includes(f.groupText.toLowerCase()) ? f.groupText : expr(f);
  // The clauses of the model as plain text. The core parses it and writes the final layout.
  function format(q, branches = []) {
    if (q.mode === "УНИЧТОЖИТЬ") return q.mode + " " + q.temp;
    const extension = (key) =>
      q.builder[key]?.length ? "{" + key + "\n    " + q.builder[key].join(",\n    ") + "}" : "";
    const lines = [
      "ВЫБРАТЬ" +
        (q.allowed ? " РАЗРЕШЕННЫЕ" : "") +
        (q.distinct ? " РАЗЛИЧНЫЕ" : "") +
        (q.top ? " ПЕРВЫЕ " + q.top : ""),
    ];
    lines.push(
      "    " +
        (q.fields.length
          ? q.fields.map((f) => expr(f) + (f.alias ? " КАК " + f.alias : "")).join(",\n    ")
          : "*"),
    );
    if (temporary(q)) lines.push(q.mode + " " + q.temp);
    if (extension("ВЫБРАТЬ")) lines.push(extension("ВЫБРАТЬ"));
    if (q.tables.length) lines.push("ИЗ");
    q.tables.forEach((t, i) => {
      const name = t.name + (t.params != null ? "(" + closed(t.params) + ")" : "");
      if (i && !t.join) lines[lines.length - 1] += ",";
      const join = i && t.join;
      const implicit = t.implicit === t.name && t.alias === shortName(t.name);
      let line = (join ? t.join + " " : "") + name + (implicit ? "" : " КАК " + t.alias);
      if (join) line += "\n        ПО " + closed(t.on);
      lines.push("    " + (t.optional ? "{" + line + "}" : line));
    });
    if (q.where.trim()) lines.push("ГДЕ", "    " + q.where.trim());
    if (extension("ГДЕ")) lines.push(extension("ГДЕ"));
    const grouped = q.fields.filter((f) => f.group && !f.fn).map(grouping);
    if (q.sets.length)
      lines.push(
        "СГРУППИРОВАТЬ ПО ГРУППИРУЮЩИМ НАБОРАМ (\n    " +
          q.sets.map((set) => "(" + set.map(grouping).join(", ") + ")").join(",\n    ") +
          "\n)",
      );
    else if (grouped.length) lines.push("СГРУППИРОВАТЬ ПО", "    " + grouped.join(",\n    "));
    if (q.having.trim()) lines.push("ИМЕЮЩИЕ", "    " + q.having.trim());
    // The sections follow the 1C developer guide: 8.4.7 describes one query, 8.4.6 the whole text.
    if (q.lock) lines.push("ДЛЯ ИЗМЕНЕНИЯ" + (q.locks.length ? " " + q.locks.join(", ") : ""));
    branches.forEach((branch, i) => {
      const previous = i ? branches[i - 1] : q;
      lines.push("", previous.unionAll ? "ОБЪЕДИНИТЬ ВСЕ" : "ОБЪЕДИНИТЬ", "", format(branch));
    });
    if (q.sort.length)
      lines.push(
        "УПОРЯДОЧИТЬ ПО",
        "    " + q.sort.map((s) => sorted(s) + (s.hierarchy ? " ИЕРАРХИЯ" : "") + (s.desc ? " УБЫВ" : s.asc ? " ВОЗР" : "")).join(",\n    "),
      );
    if (extension("УПОРЯДОЧИТЬ ПО")) lines.push(extension("УПОРЯДОЧИТЬ ПО"));
    if (q.auto) lines.push("АВТОУПОРЯДОЧИВАНИЕ");
    if (q.totals) lines.push("ИТОГИ " + q.totals);
    if (extension("ИТОГИ ПО")) lines.push(extension("ИТОГИ ПО"));
    if (q.mode === "ПОМЕСТИТЬ") {
      const indexes = q.indexes.filter((idx) => idx.fields.length);
      if (indexes.length)
        lines.push(
          "ИНДЕКСИРОВАТЬ ПО" +
            (indexes.length > 1 ? " НАБОРАМ (" : "") +
            "\n    " +
            indexes
              .map((idx) => {
                const names = idx.fields.map(output).join(", ");
                return (
                  (indexes.length > 1 ? "(" + names + ")" : names) +
                  (idx.unique ? " УНИКАЛЬНО" : "")
                );
              })
              .join(",\n    ") +
            (indexes.length > 1 ? "\n)" : ""),
        );
    }
    return lines.join("\n");
  }
  // Split only outside strings and parentheses. Return null when they are not closed.
  function split(text, separators) {
    let depth = 0,
      quoted = false,
      start = 0,
      key = "";
    const parts = [];
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (c === '"') {
        quoted = !quoted;
        continue;
      }
      if (quoted) continue;
      if ((c === ";" && !separators.includes(";")) || text.startsWith("//", i)) return null;
      if (c === "(" || c === "{") ++depth;
      if (c === ")" || c === "}") --depth;
      if (depth < 0) return null;
      if (depth || (!/[\s,;]/.test(c) && i && !/\s/.test(text[i - 1]))) continue;
      for (const s of separators) {
        if (text.slice(i, i + s.length).toUpperCase() !== s) continue;
        if (
          s !== "," &&
          s !== ";" &&
          ((i && !/\s/.test(text[i - 1])) || !/\s/.test(text[i + s.length] || " "))
        )
          continue;
        parts.push([key, text.slice(start, i).trim()]);
        key = s;
        start = i + s.length;
        i = start - 1;
        break;
      }
    }
    parts.push([key, text.slice(start).trim()]);
    return depth || quoted ? null : parts;
  }
  const style = { indent: "    " };
  const code = (text) => core.tokenizeSdbl(text, { includeComments: false });
  const branches = (query) => [query, ...(query.unions || []).map((u) => u.statement)];
  const setsName = "ГРУППИРУЮЩИМ НАБОРАМ";
  // Names the platform can give a field without an alias: all its parts together or only the last ones.
  const autoNames = (parts) => parts.map((_, i) => parts.slice(i).join(""));
  // ДОБАВИТЬ is a clause only between the fields and the rest of the query, elsewhere it is a name.
  const appends = (tokens, i) =>
    /^(ДОБАВИТЬ|ADD)$/i.test(tokens[i].raw) && tokens[i + 1]?.type === "Identifier" && i > 0 &&
    ![".", ",", "SELECT", "AS", "DISTINCT", "ALLOWED"].includes(tokens[i - 1].value) &&
    (!tokens[i + 2] || tokens[i + 2].type === "Keyword" || tokens[i + 2].raw === "{");
  // The core does not know ДОБАВИТЬ, УНИКАЛЬНО and ГРУППИРУЮЩИМ НАБОРАМ. Hide them behind text
  // of the same length, so errors keep their place, and return them to the parsed tree.
  // mark can add the places of the words to the tokens before they are parsed.
  function parse(text, mark = (hidden) => hidden) {
    const tokens = code(text);
    let hidden = text, append, index;
    const hide = (from, to, value = "") => {
      const start = from.offset, end = to.offset + to.raw.length;
      hidden = hidden.slice(0, start) + value.padEnd(end - start) + hidden.slice(end);
    };
    const word = (t) => t?.raw.toUpperCase();
    const near = (t, next) => !text.slice(t.offset + t.raw.length, next.offset).trim();
    let depth = 0;
    tokens.forEach((t, i) => {
      const previous = tokens[i - 1], next = tokens[i + 1];
      if (t.raw === "(" && next?.raw === ")" && ["(", ","].includes(previous?.raw) && near(t, next)) hide(t, next, "_");
      if (/^[({]$/.test(t.raw)) depth++;
      if (/^[)}]$/.test(t.raw)) depth--;
      if (word(t) === "ГРУППИРУЮЩИМ" && word(next) === "НАБОРАМ" && near(t, next))
        hide(t, next, setsName.replace(" ", "_"));
      if (depth) return;
      if (appends(tokens, i)) {
        append = next.raw;
        hide(t, t);
        hide(next, next);
      }
      if (t.type === "Keyword" && t.value === "INDEX") {
        const clause = tokens.slice(i);
        if (!clause.some((x) => word(x) === "УНИКАЛЬНО")) return;
        for (const x of clause) hide(x, x);
        index = clause.slice(2).map((x) => x.raw).join(" ")
          .replace(/([(.]) /g, "$1").replace(/ ([),.])/g, "$1");
      }
    });
    const tree = core.parseSdbl(mark(hidden));
    if (tree._runtimeTemplate) throw Error(tr("Подстановки %1, #Имя и &Текст можно править только в тексте."));
    const [query] = tree.queries;
    const last = branches(query).at(-1);
    if (append) query.extensions = [{ after: "afterFields", raw: "ДОБАВИТЬ " + append }, ...(query.extensions || [])];
    if (index) last.indexBy = [index.replace(/^НАБОРАМ \(\(([^()]*)\)( УНИКАЛЬНО)?\)$/iu, "$1$2")];
    if (last.indexSets?.length === 1) {
      last.indexBy = last.indexSets[0];
      delete last.indexSets;
    }
    const restore = (node) => {
      if (!node || typeof node !== "object") return;
      // The core keeps {…} as text, a comment there has no place in the tree.
      for (const text of [node.raw, node.annotation])
        if (text?.includes("//") && core.tokenizeSdbl(text).some((t) => t.type === "Comment"))
          throw Error(tr("Комментарий внутри {…} можно править только в тексте."));
      if (node.type === "FunctionCall" && node.name === setsName.replace(" ", "_")) {
        node.name = setsName;
        node.args = node.args.map((x) =>
          x.name === "_" ? { ...x, name: "()" } : x.type === "Tuple" ? x : { type: "Tuple", items: [x] });
      }
      Object.values(node).forEach(restore);
    };
    restore(tree.queries);
    return tree;
  }
  // Case does not matter, except in a literal: it is compared character by character.
  const key = (t) => t.type + ":" + (t.type === "StringLiteral" ? t.raw : t.value.toUpperCase());
  const exact = (text) => (/^[\p{L}\d_.]*$/u.test(text) ? text.toUpperCase() : code(text).map(key).join(" "));
  // Compare meaning only: the order and repeats of groups, ВОЗР, the place and the layout of builder clauses do not matter.
  function meaning(tree) {
    // The value of a literal in the core has other line ends than the text.
    const source = JSON.parse(JSON.stringify(tree.queries), (_, x) =>
      x?.type === "Literal" && ["string", "date"].includes(x.valueType) ? { ...x, value: x.raw } : x);
    const queries = JSON.parse(JSON.stringify(core.semanticAst(source)), (_, x) => (typeof x === "string" ? exact(x) : x));
    for (const q of queries.flatMap(branches)) {
      const groups = q.groupBy?.map((x) => JSON.stringify(x));
      if (groups) q.groupBy = [...new Set(groups)].sort((a, b) => a.localeCompare(b));
      for (const item of q.orderBy || []) if (item.direction === "ASC") delete item.direction;
      for (const item of q.extensions || []) delete item.after;
    }
    return JSON.stringify(queries);
  }
  // The core indents every line it writes. Text of several lines is hidden from it and returned as it was.
  function lay(tree, writer) {
    const kept = [];
    const hide = (node) => {
      if (!node || typeof node !== "object") return;
      for (const name of ["raw", "annotation"])
        if (/[\r\n]/.test(node[name])) node[name] = `"\uE000${kept.push([node, name, node[name]]) - 1}\uE000"`;
      Object.values(node).forEach(hide);
    };
    hide(tree);
    try {
      return writer(tree).replace(/"\uE000(\d+)\uE000"/g, (_, i) => kept[i][2]);
    } finally {
      for (const [node, name, text] of kept) node[name] = text;
    }
  }
  const write = (e) => lay(e, (x) => core.formatExpression(x, style.indent));
  const writeQuery = (q) => lay(q, (x) => core.formatSdbl({ queries: [x] }, style));
  const clause = (part) =>
    writeQuery({ type: "Select", fields: [], ...part }).replace(/^ВЫБРАТЬ\s+\*\s+\S+\s+/, "");
  const fieldName = (f) => f.alias || write(f.expression).split(".").at(-1);
  function table({ source, alias }, inventory) {
    if (source.type === "JoinedTable") throw Error(tr("Соединения внутри соединений можно править только в тексте."));
    if (source.type === "Subquery") {
      if (!alias) throw Error(tr("У вложенного запроса нет псевдонима."));
      const fields = source.query.fields.map((f) => ({ name: fieldName(f) }));
      return { name: "(" + writeQuery(source.query) + ")", alias, fields };
    }
    const { name, params } = source;
    const pieces = name.split(".");
    const parent = pieces.slice(0, 2).join(".").toLowerCase();
    const found = inventory.find((s) => s.name.toLowerCase() === parent);
    if (!found && pieces.length > 1) throw Error(tr("Таблица не найдена: {name}.", { name: (name) + "" }));
    return {
      ...(found || { fields: [] }),
      name,
      alias: alias || shortName(name),
      implicit: alias ? undefined : name,
      params: params?.map(write).join(", "),
    };
  }
  function builder(q, result, raw) {
    const [, key, value] = /^\{(ВЫБРАТЬ|ГДЕ|УПОРЯДОЧИТЬ\s+ПО|ИТОГИ\s+ПО)\s+([\s\S]+)\}$/iu.exec(raw) || [];
    const name = key?.toUpperCase().replace(/\s+/g, " ");
    const owner = /^(ИТОГИ|УПОРЯДОЧИТЬ)/u.test(name) ? result : q;
    const list = value && split(value, [","]);
    if (!list || owner.builder[name]) throw Error(tr("Раздел построителя можно править только в тексте: {raw}", { raw: (raw) + "" }));
    owner.builder[name] = list.map((x) => x[1]);
  }
  function indexes(select, result) {
    const text = select.indexSets
      ? "НАБОРАМ (" + select.indexSets.map((set) => "(" + set.join(", ") + ")").join(", ") + ")"
      : select.indexBy.join(", ");
    const multi = /^НАБОРАМ \((.*)\)$/iu.exec(text);
    for (const [, part] of multi ? split(multi[1], [","]) : [["", text]]) {
      let names = part.replace(/\s+УНИКАЛЬНО$/iu, "");
      if (multi) names = names.slice(1, -1);
      const fields = names.split(/\s*,\s*/).map((name) => {
        const field = result.fields.find((f) => output(f).toLowerCase() === name.toLowerCase());
        if (!field) throw Error(tr("Поля индекса нет среди выбранных: {name}.", { name: (name) + "" }));
        return field;
      });
      result.indexes.push({ fields, unique: /\s+УНИКАЛЬНО$/iu.test(part) });
    }
  }
  function visual(select, inventory, first) {
    const q = blank(),
      result = first || q;
    const find = (owner, expression, grouping) => {
      const name = write(expression).toLowerCase();
      const field = owner.fields.find((f) => names(f).includes(name));
      if (!field) throw Error(grouping
        ? tr("Поля группировки нет среди выбранных: {field}.", { field: write(expression) })
        : tr("Поля порядка нет среди выбранных: {field}.", { field: write(expression) }));
      return field;
    };
    q.allowed = !!select.allowed;
    q.distinct = !!select.distinct;
    q.top = String(select.top ?? "");
    if (/\D/.test(q.top)) throw Error(tr("Количество записей задано параметром, его можно править только в тексте."));
    for (const { expression: e, alias = "" } of select.fields) {
      if (select.fields.length === 1 && e.name === "*") break;
      const fn = e.type === "Aggregate" ? write(e).split("(")[0] : "";
      const value = fn ? (e.distinct ? "РАЗЛИЧНЫЕ " : "") + write(e.expression) : write(e);
      q.fields.push({ expr: value, alias, fn, group: false });
    }
    for (const source of select.from || []) {
      q.tables.push({ ...table(source, inventory), join: "", on: "", optional: false });
      for (const j of source.joins || []) {
        if (!j.optional !== !j.optionalEnd) throw Error(tr("Несколько соединений в одних скобках {…} можно править только в тексте."));
        const join = joinTypes[["Left", "Inner", "Right", "Full"].indexOf(j.joinType)];
        q.tables.push({ ...table(j, inventory), join, on: write(j.on), optional: !!j.optional });
      }
    }
    if (select.where) q.where = clause({ where: select.where });
    if (select.having) q.having = clause({ having: select.having });
    if (select.into) {
      q.mode = "ПОМЕСТИТЬ";
      q.temp = select.into;
    }
    for (const { raw } of select.extensions || []) {
      if (raw.startsWith("ДОБАВИТЬ ")) [q.mode, q.temp] = raw.split(" ");
      else builder(q, result, raw);
    }
    if (first && q.mode) throw Error(tr("Временную таблицу задаёт первый запрос объединения."));
    const groups = select.groupBy || [];
    const group = (e) => {
      const f = find(q, e, true);
      f.group = true;
      f.groupText ||= write(e);
      f.groupOf = f.expr;
      return f;
    };
    if (groups[0]?.name === setsName) q.sets = groups[0].args.map((set) => (set.items || []).map(group));
    else groups.forEach(group);
    for (const item of select.orderBy || [])
      result.sort.push({ field: find(result, item.expression, false), text: write(item.expression), desc: item.direction === "Desc", asc: item.direction === "Asc", hierarchy: item.hierarchy });
    if (select.autoOrder) result.auto = true;
    if (select.totals) result.totals = clause({ totals: select.totals });
    if (select.forUpdate) {
      q.lock = true;
      q.locks = select.forUpdateTables || [];
    }
    if (select.indexBy || select.indexSets) indexes(select, result);
    return q;
  }
  // A model that loses anything of the source is refused.
  function convert(tree, inventory) {
    const [query] = tree.queries;
    if (query.type === "DropTable") return [{ ...blank(), mode: "УНИЧТОЖИТЬ", temp: query.tableName }];
    // The core pads unions while writing, so the meaning is taken first.
    const sense = meaning(tree), stmt = [];
    for (const select of branches(query)) stmt.push(visual(select, inventory, stmt[0]));
    (query.unions || []).forEach((u, i) => (stmt[i].unionAll = u.unionType === "UnionAll"));
    let same = false;
    try {
      same = meaning(parse(format(stmt[0], stmt.slice(1)))) === sense;
    } catch {
      // The reason below is clearer than an error in the rebuilt text.
    }
    if (!same) throw Error(tr("Конструктор не может показать этот запрос без потерь."));
    return stmt;
  }

  // Errors of the core and the builder explain the reason, any other one comes from the browser.
  const known = (err) => (err.name === "Error" ? err : Error(tr("Конструктор не смог обработать запрос. Его можно править только в тексте.")));

  function sources(batch, active, inventory) {
    const temps = new Map();
    for (const statement of batch) {
      if (statement === active) break;
      const q = statement[0];
      if (q.mode === "УНИЧТОЖИТЬ") temps.delete(q.temp);
      if (q.mode === "ПОМЕСТИТЬ")
        temps.set(q.temp, { name: q.temp, fields: q.fields.map((f) => ({ name: output(f) })) });
    }
    return [...temps.values(), ...inventory];
  }
  // Queries with the text around them. Comments before a query stay with it.
  function chunks(text) {
    const list = [];
    let from = 0,
      first;
    const add = (end) => {
      const source = text.slice(first, end).trimEnd();
      list.push({ start: first, lead: text.slice(from, first), source, tail: text.slice(first + source.length, end) });
      from = end + 1;
      first = undefined;
    };
    for (const t of code(text)) {
      if (t.raw !== ";") first ??= t.offset;
      else if (first !== undefined) add(t.offset);
    }
    if (first === undefined) return { list, rest: text.slice(from - 1) };
    add(text.length);
    return { list, rest: "" };
  }
  // Throws an error with the reason when the text cannot be shown.
  function read(text, inventory) {
    try {
      return open(text, inventory);
    } catch (err) {
      throw known(err);
    }
  }
  function open(text, inventory) {
    const batch = [];
    if (!text.trim()) {
      batch.push([blank()]);
      return batch;
    }
    const { list, rest } = chunks(text);
    if (!list.length) throw Error(tr("В тексте нет запроса."));
    for (const { start, ...part } of list) {
      // Blank text before the query keeps the line and column of an error.
      const tree = parse(text.slice(0, start).replace(/[^\r\n]/g, " ") + part.source);
      const stmt = convert(tree, sources(batch, null, inventory));
      // tree and text follow the edits, opened and origin stay as read. An edit with a mistake has no tree.
      batch.push(Object.assign(stmt, part, { head: !batch.length, origin: part.source, tree, opened: tree, initial: format(stmt[0], stmt.slice(1)) }));
    }
    batch.rest = rest;
    return batch;
  }
  function subquery(text, inventory) {
    if (!text.trim()) return null;
    const batch = decode(text, inventory);
    if (!batch || batch.length !== 1 || batch[0][0].mode || batch.rest?.includes(";")) return null;
    return batch[0][0];
  }
  function decode(text, inventory) {
    try {
      return read(text, inventory);
    } catch {
      return null;
    }
  }
  const sign = (t) => (t?.type === "Keyword" ? t.value : t?.raw);
  // A comment belongs to the code before it on the same line, otherwise to the code after it.
  // Commas and brackets come and go with an edit, so the owner is a word or a value next to them.
  function comments(text) {
    const words = code(text), list = [];
    let at = 0;
    for (const t of core.tokenizeSdbl(text)) {
      if (t.type !== "Comment") {
        at++;
        continue;
      }
      const same = at > 0 && !/[\r\n]/.test(text.slice(words[at - 1].offset + words[at - 1].raw.length, t.offset));
      const owner = (after) => {
        const step = after ? -1 : 1, skip = after ? [",", ")", "ASC", "DESC"] : [",", "("], stop = after ? "(" : ")";
        let i = after ? at - 1 : at, passed = 0;
        for (; skip.includes(sign(words[i])); i += step) if (words[i].raw !== ",") passed++;
        return words[i] && words[i].raw !== stop && { i, after, passed };
      };
      list.push({ text: t.raw, same, ...(owner(same) || owner(!same) || { i: same ? at - 1 : at, after: same, passed: 0 }) });
    }
    return list;
  }
  // The shortest edit of a into b (Myers): for every item of a its place in b or -1.
  function align(a, b) {
    const map = new Array(a.length).fill(-1), steps = [], best = { 1: 0 };
    const limit = Math.min(a.length + b.length, 2000);
    let k, d = 0;
    search: for (; d <= limit; d++) {
      steps.push({});
      for (k = -d; k <= d; k += 2) {
        let x = k === -d || (k !== d && best[k - 1] < best[k + 1]) ? best[k + 1] : best[k - 1] + 1;
        while (x < a.length && x - k < b.length && a[x] === b[x - k]) x++;
        best[k] = steps[d][k] = x;
        if (x >= a.length && x - k >= b.length) break search;
      }
    }
    // Texts with too little in common are not compared.
    if (d > limit) return map;
    for (let x = a.length; d >= 0; d--) {
      const last = steps[d - 1] || {};
      const down = k === -d || (k !== d && last[k - 1] < last[k + 1]);
      const from = d ? (down ? last[k + 1] : last[k - 1] + 1) : 0;
      while (x > from) map[--x] = x - k;
      k += down ? 1 : -1;
      x = last[k];
    }
    return map;
  }
  // Where each word of the old text is now. sure is false when equal words leave a choice.
  function follow(from, to) {
    const a = from.map(key), b = to.map(key);
    const first = align(a, b);
    const last = align([...a].reverse(), [...b].reverse()).reverse().map((i) => (i < 0 ? i : b.length - 1 - i));
    // Between two places the one with more of the same words on both sides is right.
    const run = (i, j, step) => {
      let n = 0;
      while (n < 64 && a[i += step] !== undefined && a[i] === b[j += step]) n++;
      return n;
    };
    const better = (i, x, y) => x >= 0 && y >= 0 && [-1, 1].every((step) => run(i, x, step) >= run(i, y, step));
    const places = a.map((_, i) => {
      const x = first[i], y = last[i];
      if (x === y) return { at: x, sure: true };
      return better(i, y, x) ? { at: y, sure: !better(i, x, y) } : { at: x, sure: better(i, x, y) };
    });
    const kept = new Set(first.filter((i) => i >= 0)), count = new Map();
    for (const word of a) count.set(word, (count.get(word) || 0) + 1);
    for (const word of b) count.set(word, (count.get(word) || 0) - 1);
    for (let i = 0; i < a.length; i++) {
      if (first[i] >= 0) continue;
      let end = i;
      while (end < a.length && first[end] < 0) end++;
      const start = i ? first[i - 1] + 1 : 0, stop = end < a.length ? first[end] : b.length;
      for (let j = i; j < end; j++) {
        // As many words as before are the same place with other words in it. It is a rename when the code
        // before it is the same and the old word is gone, otherwise it can be another field.
        if (stop - start === end - i)
          places[j] = { at: start + j - i, sure: count.get(a[j]) > 0 && run(i, start, -1) >= Math.min(i, 3) };
        else places[j] = { at: -1, sure: false, start, stop };
      }
      i = end;
    }
    return { places, kept };
  }
  // Put comments of the old texts into the new one. moved lists those that need a look.
  function place(text, sources) {
    const words = code(text), gaps = words.map(() => [[], []]), top = [], moved = [];
    gaps.push([[], []]);
    for (const source of sources) {
      const list = comments(source);
      if (!list.length) continue;
      const { places, kept } = follow(code(source), words);
      for (const c of list) {
        let { at, sure, start, stop } = places[c.i];
        if (!sure) moved.push(c.text);
        if (at < 0) {
          const rest = words.slice(start, stop);
          if (rest.every((t) => /^[(),]$/.test(t.raw))) {
            top.push(c.text);
            continue;
          }
          at = c.after ? stop - 1 : start;
        }
        const pass = (i, ...signs) => signs.includes(sign(words[i])) && (!kept.has(i) || c.passed-- > 0);
        if (c.after) {
          at++;
          while (pass(at, ")", "ASC", "DESC")) at++;
          if (words[at]?.raw === ",") at++;
        } else while (pass(at - 1, "(")) at--;
        gaps[at][c.after ? 0 : 1].push(c);
      }
    }
    let result = "", end = 0;
    gaps.forEach(([after, before], i) => {
      const next = words[i]?.offset ?? text.length;
      let blank = text.slice(end, next);
      if (after.length || before.length) {
        const indent = /[\r\n]/.test(blank) ? /[^\r\n]*$/.exec(blank)[0] : /[^\n]*$/.exec(result)[0].match(/^\s*/)[0];
        const line = "\n" + (words[i] ? indent : "");
        const tail = after.map((c, n) => (n || !c.same ? line : " ") + c.text).join("");
        if (i && words[i] && !/[\r\n]/.test(blank)) blank = line;
        blank = tail + blank + before.map((c) => c.text + line).join("");
      }
      end = words[i] ? next + words[i].raw.length : next;
      result += blank + text.slice(next, end);
    });
    result = top.map((c) => c + "\n").join("") + result;
    const same = (x, y) => x.length === y.length && x.every((item, i) => item === y[i]);
    const all = (texts) => texts.flatMap((x) => comments(x).map((c) => c.text)).sort((x, y) => x.localeCompare(y));
    if (!same(code(result).map(key), words.map(key)) || !same(all([result]), all(sources)))
      throw Error(tr("Не удалось сохранить комментарии запроса."));
    return { result, moved };
  }
  // Write a changed query. stmt.notice explains what the user should check.
  function rewrite(stmt, sql) {
    const origin = stmt.origin || "";
    // The place of an error is counted from this query, not from the shown text.
    const explain = (err) => (stmt.notice ||= known(err).message.replace(/, строка \d+, колонка \d+/, ""));
    let text = sql;
    stmt.tree = null;
    try {
      // The text of the model without its comments is kept when the core cannot lay it out exactly.
      const typed = core.tokenizeSdbl(sql).filter((t) => t.type === "Comment");
      for (const t of typed.reverse()) text = text.slice(0, t.offset).trimEnd() + text.slice(t.offset + t.raw.length);
      const tree = parse(sql), sense = meaning(tree);
      stmt.tree = tree;
      // The core adds missing columns to a union, so such a query keeps the plain text.
      if (stmt.every((q) => q.fields.length === stmt[0].fields.length)) {
        const laid = writeQuery(tree.queries[0]);
        if (meaning(parse(laid)) === sense) text = laid;
      }
    } catch (err) {
      explain(err);
    }
    try {
      const { result, moved } = place(text, [origin, sql]);
      if (moved.length) {
        const more = moved.length > 3 ? tr(" и ещё {value}", { value: (moved.length - 3) + "" }) : "";
        stmt.notice ||= tr("Проверьте место комментариев: {value}{more}", { value: (moved.slice(0, 3).join("; ")) + "", more: (more) + "" });
      }
      return result;
    } catch (err) {
      explain(err);
      // An unfinished expression has no words to follow yet.
      return comments(origin).map((c) => c.text + "\n").join("") + sql;
    }
  }
  function encode(batch) {
    let result = "";
    // A separator on the line of a comment would become a part of it.
    const add = (text) => (result += (text && /\/\/[^\n]*$/.test(result) ? "\n" : "") + text);
    batch.forEach((stmt, i) => {
      const sql = format(stmt[0], stmt.slice(1));
      const { lead = "", tail = "" } = stmt;
      stmt.notice = "";
      const changed = !stmt.source || stmt.initial !== sql;
      if (!changed) stmt.tree = stmt.opened;
      const text = changed ? rewrite(stmt, sql).trimEnd() : stmt.source;
      stmt.text = text;
      // A new query and the former first one had no separator before them.
      if (i) add(";" + (stmt.lead === undefined || stmt.head ? "\n\n" : ""));
      result += (!i === !!stmt.head ? lead : lead.trimStart()) + text + tail;
    });
    add(batch.rest || "");
    return result;
  }
  // Metadata nodes contain parent pointers. Only duplicate query-owned state.
  function copy(q) {
    const { tables, ...owned } = q;
    return { ...structuredClone(owned), tables: tables.map((t) => ({ ...t })) };
  }
  return {
    types,
    joinTypes,
    aggregates,
    blank,
    ident,
    expr,
    ref,
    output,
    temporary,
    split,
    sources,
    read,
    decode,
    subquery,
    encode,
    copy,
    parse,
    write,
    chunks,
    appends,
    autoNames,
  };
})();
