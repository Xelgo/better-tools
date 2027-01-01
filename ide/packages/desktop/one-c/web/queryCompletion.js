// Read the unfinished branch without committing a parse to the visual editor.
window.queryCompletion = (() => {
  const { decode, sources } = window.queryModel;
  const { words, expressions, clauses, periods, signatures } = window.querySyntax;
  const same = (a, b) => normalized(a) === normalized(b);
  const name = /[\p{L}\d_]/u;
  function scan(text, caret) {
    const stack = [],
      tokens = [],
      parameters = new Set();
    const pattern = /"(?:""|[^"])*(?:"|$)|\/\/[^\n]*|&?[\p{L}\d_]+|[(),;]/gu;
    let call;
    for (const m of text.matchAll(pattern)) {
      const word = m[0].toUpperCase(),
        at = m.index;
      if (word.startsWith('"') || word.startsWith("//")) {
        const end = at + word.length;
        if (
          caret > at &&
          (caret < end ||
            (caret === end && (word.startsWith("/") || word.split('"').length % 2 === 0)))
        )
          return null;
        continue;
      }
      if (word.startsWith("&")) parameters.add(m[0]);
      const token = { word, at, parent: stack.at(-1) };
      if (word === "(") {
        token.fn = tokens.at(-1)?.word;
        token.arg = 0;
        stack.push(token);
      } else if (word === ")") {
        const open = stack.pop();
        if (open) open.end = at;
      } else if (word === "," && at < caret && token.parent) token.parent.arg++;
      if (at < caret) call = stack.at(-1);
      tokens.push(token);
    }
    return { tokens, call, parameters };
  }

  function textScope(text, caret, scan, inventory) {
    let parent = scan.call;
    while (parent) {
      if (scan.tokens.find((t) => t.parent === parent)?.word === "ВЫБРАТЬ") break;
      parent = parent.parent;
    }
    const top = scan.tokens.filter((t) => t.parent === parent);
    let catalog = inventory;
    const lastEnd = scan.tokens.findLast((t) => !t.parent && t.word === ";" && t.at < caret);
    if (lastEnd) {
      const previous = decode(text.slice(0, lastEnd.at), inventory);
      if (previous) catalog = sources(previous, null, inventory);
    }
    const boundary = (t) => t.word === ";" || t.word === "ОБЪЕДИНИТЬ";
    const start = top.findLastIndex((t) => t.at < caret && boundary(t)) + 1;
    const end = top.find((t) => t.at >= caret && boundary(t))?.at ?? parent?.end ?? text.length;
    const branch = top.slice(start).filter((t) => t.at < end);
    const tables = [];
    let kind = "field",
      from = false,
      source,
      visible;
    const finish = (at) => {
      if (source == null) return;
      const value = text.slice(source, at).trim();
      // Use the same table, alias and nested column rules as visual import.
      const table = decode("ВЫБРАТЬ * ИЗ " + value, catalog)?.[0][0].tables[0];
      if (table) tables.push(table);
      source = null;
    };
    for (const { word, at } of branch) {
      let next;
      if (word === "ИЗ" || (from && [",", "СОЕДИНЕНИЕ"].includes(word))) {
        finish(at);
        from = true;
        source = at + word.length;
        next = "source";
      } else if (from && ["ЛЕВОЕ", "ПРАВОЕ", "ПОЛНОЕ", "ВНУТРЕННЕЕ"].includes(word)) {
        finish(at);
      } else if (from && word === "ПО") {
        finish(at);
        if (at < caret) visible = tables.length;
        next = "join";
      } else if (
        [
          "ГДЕ",
          "ИМЕЮЩИЕ",
          "СГРУППИРОВАТЬ",
          "УПОРЯДОЧИТЬ",
          "ИТОГИ",
          "ИНДЕКСИРОВАТЬ",
          "ДЛЯ",
        ].includes(word)
      ) {
        finish(at);
        from = false;
        next = ["ГДЕ", "ИМЕЮЩИЕ"].includes(word) ? "condition" : "field";
      }
      if (next && at < caret) kind = next;
    }
    finish(end);
    return { kind, tables: kind === "join" ? tables.slice(0, visible) : tables, catalog };
  }

  async function fields(table, fetchTable) {
    if (table.fields) return table.fields;
    if (!table.node) return [];
    const copy = { ...table };
    await fetchTable(copy);
    return copy.fields;
  }
  const scalar = (f) => !f.sub && !f.virtual;
  const fieldItem = (f, prefix = "") => ({ label: prefix + f.name, metadataKind: f.kind || "Attribute", detail: f.tip || f.type });
  function suggestions(list, kind, prefix = "") {
    return list.filter(f => scalar(f) || (kind === "field" && f.sub)).map(f => {
      const item = fieldItem(f, prefix);
      if (f.sub) item.template = item.label + ".(|)";
      return item;
    });
  }
  async function members(path, scope, fetchTable, value) {
    const { tables, catalog, kind } = scope;
    let table = tables.find((t) => same(t.alias, path[0]));
    if (!table || kind === "source" || value) {
      if (path.length === 1) {
        const matches = catalog.filter((t) => same(t.name.split(".")[0], path[0]) && t.node);
        return [{
          title: path[0],
          items: matches.map(t => ({ label: t.node.label, metadataKind: t.node.kind })),
        }];
      }
      table = catalog.find((t) => same(t.name, path.slice(0, 2).join(".")));
      if (!table?.node) return [];
      if (value) {
        const { fields } = await window.queryMetadata.members(table);
        const values = fields.filter(n => n.kind === "EnumValue").map(n => ({ label: n.name, metadataKind: n.kind }));
        if (!values.length) values.push({ label: "ПустаяСсылка", metadataKind: table.node.kind });
        return [{ title: table.name, items: values }];
      }
      if (kind === "source") {
        const items = (await fields(table, fetchTable))
          .filter((f) => !scalar(f))
          .map((f) => ({ ...fieldItem(f), template: f.virtual ? f.name + "(|)" : f.name }));
        return [{ title: table.name, items }];
      }
      path = path.slice(1);
    }
    for (const part of path.slice(1)) {
      const member = (await fields(table, fetchTable)).find((f) => same(f.name, part));
      if (member && same(part, "Ссылка") && !member.type && table.node) continue;
      if (member?.sub) table = member.sub;
      else {
        const refs = member && window.queryMetadata.references(member, catalog);
        if (!refs?.length) return [];
        table = refs.length === 1 ? refs[0] : { name: part, fields: await window.queryMetadata.referenceFields(refs) };
      }
    }
    return [
      {
        title: table.alias || table.name,
        items: suggestions(await fields(table, fetchTable), kind),
      },
    ];
  }

  async function complete(node, options, ctx, fetchTable) {
    const text = node.value;
    let start = node.selectionStart,
      end = node.selectionEnd;
    const state = scan(text, start);
    if (!state) return null;
    const selected = text.slice(start, end);
    if (!selected) {
      while (start && name.test(text[start - 1])) start--;
      while (end < text.length && name.test(text[end])) end++;
      if (text[start - 1] === "&") start--;
    }
    const prefix = normalized(text.slice(start, node.selectionStart));
    const before = text.slice(0, start);
    const full = options.kind === "text";
    const scope = full
      ? textScope(text, start, state, node.id === "queryText" ? ctx.inventory : ctx.catalog)
      : { ...options, tables: options.tables || ctx.draft.tables, catalog: ctx.catalog };
    const { kind, tables, catalog } = scope;
    const reference = options.operator?.value === "ССЫЛКА" || /ССЫЛКА\s+$/iu.test(before);
    const { fn, arg } = state.call || {};
    const type = fn === "ТИП" || (fn === "ВЫРАЗИТЬ" && /КАК\s+$/iu.test(before));
    const path = /([\p{L}\d_]+(?:\s*\.\s*[\p{L}\d_]+)*)\s*\.\s*$/u.exec(before);
    let groups = [];
    // Inside Д.Товары.(...) a bare name belongs to the section, even
    // inside a function. Do not leak it into a nested SELECT or past ')'.
    let projection;
    for (let call = state.call; call; call = call.parent) {
      if (state.tokens.find(t => t.parent === call)?.word === "ВЫБРАТЬ") break;
      const match = /([\p{L}\d_]+)\s*\.\s*([\p{L}\d_]+)\s*\.\s*$/u.exec(text.slice(0, call.at));
      if (!match) continue;
      const table = tables.find(t => same(t.alias, match[1]));
      if (table) projection = (await fields(table, fetchTable)).find(f => same(f.name, match[2]))?.sub;
      break;
    }
    if (projection && !type && !reference && fn !== "ЗНАЧЕНИЕ") {
      const parts = path ? path[1].split(/\s*\.\s*/) : [];
      const section = projection.name.split(".").at(-1);
      if (same(parts[0], section)) parts.shift();
      groups = await members([section, ...parts], { ...scope, tables: [{ ...projection, alias: section }] }, fetchTable);
      if (!path) groups.push(...expressions(kind));
    } else if (path) {
      groups = await members(path[1].split(/\s*\.\s*/), scope, fetchTable, fn === "ЗНАЧЕНИЕ");
    } else if (kind === "source" || type || fn === "ЗНАЧЕНИЕ" || reference) {
      const roots = new Map();
      for (const t of catalog)
        if (t.node || kind === "source") roots.set(t.name.split(".")[0], t.node?.kind || "Temporary");
      groups.push({
        title: tr("Метаданные"),
        items: Array.from(roots, ([label, metadataKind]) => ({ label, metadataKind })),
      });
      if (type) groups.push({
        title: tr("Типы"),
        items: Object.entries({ string: "Строка", decimal: "Число", dateTime: "Дата", boolean: "Булево" })
          .map(([metadataKind, label]) => ({ label, metadataKind })),
      });
      if (prefix) groups.push({
        title: tr("Таблицы"),
        items: catalog
          .filter(t => t.node && normalized(t.node.label).startsWith(prefix))
          .map(t => ({ label: t.name, metadataKind: t.node.kind })),
      });
      if (full && kind === "source") groups.push(clauses);
    } else if (
      (arg === 1 && ["НАЧАЛОПЕРИОДА", "КОНЕЦПЕРИОДА", "ДОБАВИТЬКДАТЕ"].includes(fn)) ||
      (arg === 2 && fn === "РАЗНОСТЬДАТ")
    ) {
      groups.push(periods);
    } else {
      if (full && !before.trim()) groups.push(clauses);
      if (options.outputs) groups.push(words(tr("Поля результата"), options.outputs));
      const items = await Promise.allSettled(
        tables.map(async (t) => ({
          title: t.alias,
          items: suggestions(await fields(t, fetchTable), kind, options.unqualified ? "" : t.alias + "."),
        })),
      );
      for (const item of items) if (item.status === "fulfilled") groups.push(item.value);
      groups.push(...expressions(kind));
      if (/ВЫБОР/iu.test(before)) groups.push(words("ВЫБОР", ["КОГДА", "ТОГДА", "ИНАЧЕ", "КОНЕЦ"]));
      if (full && before.trim()) groups.push(clauses);
    }
    if (prefix.startsWith("&") && !full) {
      for (const p of scan(ctx.text, 0).parameters) state.parameters.add(p);
    }
    if (!path && state.parameters.size)
      groups.push(
        words(
          tr("Параметры", {}, "parameters"),
          [...state.parameters].filter((p) => !same(p, prefix)),
        ),
      );
    const filtered = groups
      .map((g) => ({
        ...g,
        items: g.items.filter(
          (item) =>
            normalized(item.label).startsWith(prefix) ||
            normalized(item.label.split(".").at(-1)).startsWith(prefix),
        ),
      }))
      .filter((g) => g.items.length);
    return {
      groups: filtered,
      start,
      end,
      selected,
      kind,
      prefix,
      signature: signatures.get(fn),
      arg,
    };
  }
  return { complete };
})();
