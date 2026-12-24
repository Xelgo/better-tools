// SDBL model shared by visual pages and the text editor. The CDT 41 core parses and writes the text.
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
  const expr = (f) => (f.fn ? f.fn + "(" + f.expr + ")" : f.expr);
  const ref = (f) => f.alias || expr(f);
  const output = (f) => f.alias || f.expr.split(".").at(-1);
  const shortName = (name) => name.split(".").at(-1).replace(/^&/, "");
  const temporary = (q) => q.mode === "ПОМЕСТИТЬ" || q.mode === "ДОБАВИТЬ";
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
    if (extension("ВЫБРАТЬ")) lines.push(extension("ВЫБРАТЬ"));
    if (temporary(q)) lines.push(q.mode + " " + q.temp);
    if (q.tables.length) lines.push("ИЗ");
    q.tables.forEach((t, i) => {
      const name = t.name + (t.params != null ? "(" + t.params + ")" : "");
      if (i && !t.join) lines[lines.length - 1] += ",";
      const join = i && t.join;
      const implicit = t.implicit === t.name && t.alias === shortName(t.name);
      let line = (join ? t.join + " " : "") + name + (implicit ? "" : " КАК " + t.alias);
      if (join) line += "\n        ПО " + t.on;
      lines.push("    " + (t.optional ? "{" + line + "}" : line));
    });
    if (q.where.trim()) lines.push("ГДЕ", "    " + q.where.trim());
    if (extension("ГДЕ")) lines.push(extension("ГДЕ"));
    const grouped = q.fields.filter((f) => f.group && !f.fn).map(expr);
    if (q.sets.length)
      lines.push(
        "СГРУППИРОВАТЬ ПО ГРУППИРУЮЩИМ НАБОРАМ (\n    " +
          q.sets.map((set) => "(" + set.map(expr).join(", ") + ")").join(",\n    ") +
          "\n)",
      );
    else if (grouped.length) lines.push("СГРУППИРОВАТЬ ПО", "    " + grouped.join(",\n    "));
    if (q.having.trim()) lines.push("ИМЕЮЩИЕ", "    " + q.having.trim());
    branches.forEach((branch, i) => {
      const previous = i ? branches[i - 1] : q;
      lines.push("", previous.unionAll ? "ОБЪЕДИНИТЬ ВСЕ" : "ОБЪЕДИНИТЬ", "", format(branch));
    });
    if (q.sort.length)
      lines.push(
        "УПОРЯДОЧИТЬ ПО",
        "    " + q.sort.map((s) => ref(s.field) + (s.hierarchy ? " ИЕРАРХИЯ" : "") + (s.desc ? " УБЫВ" : "")).join(",\n    "),
      );
    if (extension("УПОРЯДОЧИТЬ ПО")) lines.push(extension("УПОРЯДОЧИТЬ ПО"));
    if (q.totals) lines.push("ИТОГИ " + q.totals);
    if (extension("ИТОГИ ПО")) lines.push(extension("ИТОГИ ПО"));
    if (q.auto) lines.push("АВТОУПОРЯДОЧИВАНИЕ");
    if (q.lock) lines.push("ДЛЯ ИЗМЕНЕНИЯ" + (q.locks.length ? " " + q.locks.join(", ") : ""));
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
  // The core does not know ДОБАВИТЬ, УНИКАЛЬНО and ГРУППИРУЮЩИМ НАБОРАМ. Hide them behind text
  // of the same length, so errors keep their place, and return them to the parsed tree.
  function parse(text) {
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
      if (word(t) === "ДОБАВИТЬ" && next?.type === "Identifier" && previous &&
          ![".", ",", "SELECT", "AS", "DISTINCT", "ALLOWED"].includes(previous.value) &&
          (!tokens[i + 2] || tokens[i + 2].type === "Keyword")) {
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
    const tree = core.parseSdbl(hidden);
    if (tree._runtimeTemplate) throw Error("Подстановки %1, #Имя и &Текст можно править только в тексте.");
    const [query] = tree.queries;
    const last = branches(query).at(-1);
    if (append) (query.extensions ||= []).push({ after: "afterFields", raw: "ДОБАВИТЬ " + append });
    if (index) last.indexBy = [index.replace(/^НАБОРАМ \(\(([^()]*)\)( УНИКАЛЬНО)?\)$/iu, "$1$2")];
    if (last.indexSets?.length === 1) {
      last.indexBy = last.indexSets[0];
      delete last.indexSets;
    }
    const restore = (node) => {
      if (!node || typeof node !== "object") return;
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
  // Compare meaning only: the order of groups, ВОЗР and the layout of builder clauses do not matter.
  function meaning(tree) {
    const queries = core.semanticAst(tree.queries);
    for (const q of queries.flatMap(branches)) {
      const groups = q.groupBy?.map((x) => JSON.stringify(x));
      if (groups) q.groupBy = groups.sort((a, b) => a.localeCompare(b));
      for (const item of q.orderBy || []) if (item.direction === "Asc") delete item.direction;
    }
    return JSON.stringify(queries).replace(/\\[nrt]|\s/g, "").toUpperCase();
  }
  const write = (e) => core.formatExpression(e, style.indent);
  const writeQuery = (q) => core.formatSdbl({ queries: [q] }, style);
  const clause = (part) =>
    writeQuery({ type: "Select", fields: [], ...part }).replace(/^ВЫБРАТЬ\s+\*\s+\S+\s+/, "");
  const fieldName = (f) => f.alias || write(f.expression).split(".").at(-1);
  function table({ source, alias }, inventory) {
    if (source.type === "JoinedTable") throw Error("Соединения внутри соединений можно править только в тексте.");
    if (source.type === "Subquery") {
      if (!alias) throw Error("У вложенного запроса нет псевдонима.");
      const fields = source.query.fields.map((f) => ({ name: fieldName(f) }));
      return { name: "(" + writeQuery(source.query) + ")", alias, fields };
    }
    const { name, params } = source;
    const pieces = name.split(".");
    const parent = pieces.slice(0, 2).join(".").toLowerCase();
    const found = inventory.find((s) => s.name.toLowerCase() === parent);
    if (!found && pieces.length > 1) throw Error("Таблица не найдена: " + name + ".");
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
    if (!list || owner.builder[name]) throw Error("Раздел построителя можно править только в тексте: " + raw);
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
        if (!field) throw Error("Поля индекса нет среди выбранных: " + name + ".");
        return field;
      });
      result.indexes.push({ fields, unique: /\s+УНИКАЛЬНО$/iu.test(part) });
    }
  }
  function visual(select, inventory, first) {
    const q = blank(),
      result = first || q;
    const find = (owner, expression, place) => {
      const name = write(expression).toLowerCase();
      const field = owner.fields.find((f) => [expr(f), ref(f), output(f)].some((e) => e.toLowerCase() === name));
      if (!field) throw Error("Поля " + place + " нет среди выбранных: " + write(expression) + ".");
      return field;
    };
    q.allowed = !!select.allowed;
    q.distinct = !!select.distinct;
    q.top = String(select.top ?? "");
    if (/\D/.test(q.top)) throw Error("Количество записей задано параметром, его можно править только в тексте.");
    for (const { expression: e, alias = "" } of select.fields) {
      if (select.fields.length === 1 && e.name === "*") break;
      const fn = e.type === "Aggregate" ? write(e).split("(")[0] : "";
      const value = fn ? (e.distinct ? "РАЗЛИЧНЫЕ " : "") + write(e.expression) : write(e);
      q.fields.push({ expr: value, alias, fn, group: false });
    }
    for (const source of select.from || []) {
      q.tables.push({ ...table(source, inventory), join: "", on: "", optional: false });
      for (const j of source.joins || []) {
        const join = joinTypes[["Left", "Inner", "Right", "Full"].indexOf(j.joinType)];
        q.tables.push({ ...table(j, inventory), join, on: write(j.on), optional: !!(j.optional && j.optionalEnd) });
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
    if (first && q.mode) throw Error("Временную таблицу задаёт первый запрос объединения.");
    const groups = select.groupBy || [];
    if (groups[0]?.name === setsName)
      q.sets = groups[0].args.map((set) => (set.items || []).map((e) => find(q, e, "группировки")));
    for (const f of q.sets.length ? q.sets.flat() : groups.map((e) => find(q, e, "группировки"))) f.group = true;
    for (const item of select.orderBy || [])
      result.sort.push({ field: find(result, item.expression, "порядка"), desc: item.direction === "Desc", hierarchy: item.hierarchy });
    if (select.autoOrder) result.auto = true;
    if (select.totals) result.totals = clause({ totals: select.totals });
    if (select.forUpdate) {
      result.lock = true;
      result.locks = select.forUpdateTables || [];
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
    if (!same) throw Error("Конструктор не может показать этот запрос без потерь.");
    return stmt;
  }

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
    const batch = [];
    if (!text.trim()) {
      batch.push([blank()]);
      return batch;
    }
    const { list, rest } = chunks(text);
    if (!list.length) throw Error("В тексте нет запроса.");
    for (const { start, ...part } of list) {
      // Blank text before the query keeps the line and column of an error.
      const tree = parse(text.slice(0, start).replace(/[^\r\n]/g, " ") + part.source);
      const stmt = convert(tree, sources(batch, null, inventory));
      // tree follows the edits, opened keeps the comments of the source.
      batch.push(Object.assign(stmt, part, { head: !batch.length, tree, opened: tree, initial: format(stmt[0], stmt.slice(1)) }));
    }
    batch.rest = rest;
    return batch;
  }
  function decode(text, inventory) {
    try {
      return read(text, inventory);
    } catch {
      return null;
    }
  }
  // Write a changed query. stmt.notice explains what the user should check.
  function rewrite(stmt, sql) {
    const comments = stmt.opened?._comments || [];
    let tree, sense;
    try {
      tree = parse(sql);
      sense = meaning(tree);
      stmt.tree = tree;
    } catch (err) {
      // The place is counted from this query, not from the shown text.
      stmt.notice = err.message.replace(/, строка \d+, колонка \d+/, "");
    }
    // The core adds missing columns to a union, so such a query keeps the plain text.
    if (tree && stmt.some((q) => q.fields.length !== stmt[0].fields.length)) tree = null;
    const compose = (list) => {
      const text = tree && core.formatSdbl({ ...tree, _comments: list }, style);
      return text && meaning(parse(text)) === sense ? text : core.restoreComments(sql, { _comments: list });
    };
    try {
      return compose(comments);
    } catch {
      const placed = [], lost = [];
      for (const comment of comments) {
        try {
          compose([...placed, comment]);
          placed.push(comment);
        } catch {
          lost.push(comment.text + "\n");
        }
      }
      stmt.notice ||= "Место комментария изменилось, он перенесён в начало запроса.";
      return lost.join("") + compose(placed);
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
      // A new query and the former first one had no separator before them.
      if (i) add(";" + (stmt.lead === undefined || stmt.head ? "\n\n" : ""));
      result += (i && !stmt.head ? lead : lead.trimStart()) + text + tail;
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
    encode,
    copy,
  };
})();
