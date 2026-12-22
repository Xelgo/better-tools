// SDBL model shared by visual pages and the text editor.
window.queryModel = (() => {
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
  const temporary = (q) => q.mode === "ПОМЕСТИТЬ" || q.mode === "ДОБАВИТЬ";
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
      let line = (join ? t.join + " " : "") + name + " КАК " + t.alias;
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
        "    " + q.sort.map((s) => ref(s.field) + (s.desc ? " УБЫВ" : "")).join(",\n    "),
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
  // Split only outside strings and parentheses. Return null for unsupported clauses.
  function split(text, separators) {
    let depth = 0,
      quoted = false,
      start = 0,
      key = "";
    const parts = [];
    // 配置器会在分号和纯斜线分隔行之间插入空行。仅在顶层分号处匹配，保留原分隔符。
    const divider = /;(?:[ \t]*\r?\n)+[ \t]*\/{4,}[ \t]*\r?\n/y;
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
        if (s === ";") {
          divider.lastIndex = i;
          key = divider.exec(text)?.[0] || s;
        }
        start = i + key.length;
        i = start - 1;
        break;
      }
    }
    parts.push([key, text.slice(start).trim()]);
    return depth || quoted ? null : parts;
  }
  function parse(source, inventory, first) {
    if (!source.trim()) return blank();
    const destroy = /^\s*УНИЧТОЖИТЬ\s+([\p{L}\d_]+)\s*$/iu.exec(source);
    if (destroy) return { ...blank(), mode: "УНИЧТОЖИТЬ", temp: destroy[1] };
    const q = blank(),
      result = first || q;
    source = source.replace(
      /"(?:""|[^"])*"|\{(ВЫБРАТЬ|ГДЕ|УПОРЯДОЧИТЬ ПО|ИТОГИ ПО)\s+([^{}]+)\}/giu,
      (s, k, v) => {
        if (!k) return s;
        const list = split(v, [","]);
        if (!list || q.builder[k.toUpperCase()]) return s;
        const owner = /^(ИТОГИ|УПОРЯДОЧИТЬ)/iu.test(k) ? result : q;
        owner.builder[k.toUpperCase()] = list.map((x) => x[1]);
        return " ";
      },
    );
    const optionals = [];
    source = source.replace(
      /"(?:""|[^"])*"|\{((?:ЛЕВОЕ|ПРАВОЕ|ПОЛНОЕ|ВНУТРЕННЕЕ)\s+СОЕДИНЕНИЕ\s+[^{}]+)\}/giu,
      (s, v) => {
        if (!v) return s;
        optionals.push(v.trim());
        return " " + v + " ";
      },
    );
    const header =
      /^\s*ВЫБРАТЬ\s+(?:(РАЗРЕШЕННЫЕ)\s+)?(?:(РАЗЛИЧНЫЕ)\s+)?(?:ПЕРВЫЕ\s+(\d+)\s+)?/iu.exec(source);
    if (!header) return null;
    q.allowed = !!header[1];
    q.distinct = !!header[2];
    q.top = header[3] || "";
    const parts = split(source.slice(header[0].length), [
      "ИЗ",
      "ГДЕ",
      "СГРУППИРОВАТЬ ПО",
      "ИМЕЮЩИЕ",
      "УПОРЯДОЧИТЬ ПО",
      "ОБЪЕДИНИТЬ",
      "ИТОГИ",
      "ПОМЕСТИТЬ",
      "ДОБАВИТЬ",
      "ИНДЕКСИРОВАТЬ ПО НАБОРАМ",
      "ИНДЕКСИРОВАТЬ ПО",
      "АВТОУПОРЯДОЧИВАНИЕ",
      "ДЛЯ ИЗМЕНЕНИЯ",
    ]);
    if (
      !parts ||
      parts.some((p) => !p[1] && !["АВТОУПОРЯДОЧИВАНИЕ", "ДЛЯ ИЗМЕНЕНИЯ"].includes(p[0])) ||
      new Set(parts.map((p) => p[0])).size !== parts.length
    )
      return null;
    for (const [k, v] of parts) {
      if (!k) {
        if (v === "*") continue;
        const list = split(v, [","]);
        if (!list) return null;
        for (const [, term] of list) {
          const field = split(term, ["КАК"]);
          if (!field || !field[0][1] || field.length > 2 || (field[1] && !ident.test(field[1][1])))
            return null;
          let value = field[0][1],
            fn = "";
          const match = /^(СУММА|КОЛИЧЕСТВО|СРЕДНЕЕ|МИНИМУМ|МАКСИМУМ)\s*\(([\s\S]*)\)$/iu.exec(
            value,
          );
          if (match) {
            fn = match[1].toUpperCase();
            value = match[2];
          }
          q.fields.push({ expr: value, alias: field[1]?.[1] || "", fn, group: false });
        }
      } else if (k === "ИЗ") {
        const joins = split(v, [...joinTypes, ","]);
        if (!joins) return null;
        for (const [delimiter, clause] of joins) {
          const join = delimiter === "," ? "" : delimiter;
          const sides = split(clause, ["ПО"]);
          if (!sides || sides.length !== (join ? 2 : 1)) return null;
          const m =
            /^([&\p{L}\d_.]+|\([\s\S]+\))\s*(?:\(([\s\S]*)\))?(?:\s+(?:КАК\s+)?([\p{L}_][\p{L}\d_]*))?$/iu.exec(
              sides[0][1],
            );
          if (!m) return null;
          const pieces = m[1].split(".");
          const parent = pieces.slice(0, 2).join(".");
          const src = inventory.find((s) => s.name.toLowerCase() === parent.toLowerCase());
          if (!src && pieces.length > 1 && !m[1].startsWith("(")) return null;
          const alias = m[3] || pieces.at(-1).replace(/^&/, "");
          if (!ident.test(alias)) return null;
          const t = { ...src, name: m[1], alias, params: m[2], join, on: sides[1]?.[1] || "" };
          if (!src) {
            // 子查询也可包含联合查询，输出列名由首个分支决定。
            const nested = t.name.startsWith("(") && decode(t.name.slice(1, -1), inventory)?.[0][0];
            t.fields = nested ? nested.fields.map((f) => ({ name: output(f) })) : [];
          }
          t.optional = optionals.includes(join + " " + clause);
          q.tables.push(t);
        }
      } else if (k === "ГДЕ") q.where = v;
      else if (k === "ИМЕЮЩИЕ") q.having = v;
      else if (k === "ПОМЕСТИТЬ" || k === "ДОБАВИТЬ") {
        if (!ident.test(v)) return null;
        q.mode = k;
        q.temp = v;
      } else if (k === "АВТОУПОРЯДОЧИВАНИЕ") {
        if (v) return null;
        result.auto = true;
      } else if (k === "ДЛЯ ИЗМЕНЕНИЯ") {
        result.lock = true;
        result.locks = v ? v.split(/\s*,\s*/) : [];
      } else if (k === "ИТОГИ") result.totals = v;
      else if (k.startsWith("ИНДЕКСИРОВАТЬ")) {
        if (result.mode !== "ПОМЕСТИТЬ") return null;
        const multi = k.endsWith("НАБОРАМ");
        // 多索引语法在每个字段组之外还有一层括号。
        if (multi && (!v.startsWith("(") || !v.endsWith(")"))) return null;
        for (const [, part] of multi ? split(v.slice(1, -1), [","]) : [["", v]]) {
          const unique = /\s+УНИКАЛЬНО$/iu.test(part);
          let names = part.replace(/\s+УНИКАЛЬНО$/iu, "");
          if (multi) names = names.slice(1, -1);
          const fields = names
            .split(/\s*,\s*/)
            .map((name) =>
              result.fields.find((f) => output(f).toLowerCase() === name.toLowerCase()),
            );
          if (fields.some((f) => !f)) return null;
          result.indexes.push({ fields, unique });
        }
      } else if (k === "СГРУППИРОВАТЬ ПО" && /^ГРУППИРУЮЩИМ НАБОРАМ\s*\(/iu.test(v)) {
        for (const [, part] of split(v.slice(v.indexOf("(") + 1, -1), [","])) {
          const set = [];
          for (const [, value] of split(part.slice(1, -1), [","])) {
            if (!value) continue;
            const f = q.fields.find((f) => f.expr === value);
            if (!f) return null;
            f.group = true;
            set.push(f);
          }
          q.sets.push(set);
        }
      } else if (k === "СГРУППИРОВАТЬ ПО" || k === "УПОРЯДОЧИТЬ ПО") {
        const values = split(v, [","]);
        if (!values) return null;
        for (const [, term] of values) {
          const name = term.replace(/\s+(УБЫВ|ВОЗР)$/iu, "").toLowerCase();
          const field = (k === "СГРУППИРОВАТЬ ПО" ? q : result).fields.find((f) =>
            [expr(f), ref(f), output(f)].some((e) => e.toLowerCase() === name),
          );
          if (!field) return null;
          if (k === "СГРУППИРОВАТЬ ПО") field.group = true;
          else result.sort.push({ field, desc: /\s+УБЫВ$/iu.test(term) });
        }
      } else return null;
    }
    if (q.tables.filter((t) => t.optional).length !== optionals.length) return null;
    return q;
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
  function decode(text, inventory) {
    try {
      const batch = [];
      const chunks = split(text, [";", "ОБЪЕДИНИТЬ ВСЕ", "ОБЪЕДИНИТЬ"]);
      if (!chunks) return null;
      if (chunks.at(-1)[0] === ";" && !chunks.at(-1)[1]) {
        batch.terminated = true;
        chunks.pop();
      }
      for (const [sep, source] of chunks) {
        if (!source && text.trim()) return null;
        if (!sep || sep.startsWith(";")) {
          const statement = [];
          if (sep.length > 1) statement.separator = sep;
          batch.push(statement);
        }
        const stmt = batch.at(-1);
        const q = parse(source, sources(batch, stmt, inventory), stmt[0]);
        if (!q || (stmt.length && q.mode)) return null;
        if (stmt.length) stmt.at(-1).unionAll = sep === "ОБЪЕДИНИТЬ ВСЕ";
        stmt.source = (stmt.source || "") + (stmt.length ? "\n\n" + sep + "\n\n" : "") + source;
        stmt.push(q);
      }
      for (const stmt of batch) stmt.initial = format(stmt[0], stmt.slice(1));
      return batch;
    } catch {
      return null;
    }
  }
  function encode(batch) {
    return (
      batch
        .map((stmt, i) => {
          const sql = format(stmt[0], stmt.slice(1));
          const source = stmt.source && stmt.initial === sql ? stmt.source : sql;
          return (i ? stmt.separator || ";\n\n" : "") + source;
        })
        .join("") + (batch.terminated ? ";" : "")
    );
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
    decode,
    encode,
    copy,
  };
})();
