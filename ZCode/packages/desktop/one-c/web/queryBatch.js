// The diagram of a query batch: its queries, temporary tables and the links between them.
// The idea of the rows and the search for fewer crossings come from query-diagram-model.js of BslEdit (MIT),
// commit 8e1558cf, see licenses/README.md.
window.queryBatch = (() => {
  const core = window.BslQueryBuilderCore;
  const low = (text) => text.toLowerCase();
  const branches = (query) => [query, ...(query.unions || []).map((u) => u.statement)];
  const isSelect = (node) => node?.type === "Select";
  // Константы is the only table of the configuration that has no dot in its name.
  const temporary = (name) => !/[.&]/.test(name) && !/^(константы|constants)$/i.test(name);
  function unique(list, name = (x) => x) {
    const seen = new Set();
    return list.filter((x) => !seen.has(low(name(x))) && seen.add(low(name(x))));
  }

  // --- Tables of one query ---
  // The core has no tree for a text with substitutions or mistakes, so its words are read one by one.
  function skim(text) {
    const found = { kind: "select", name: "", tables: [] };
    const tokens = core.tokenizeSdbl(text, { includeComments: false }), lists = [false], word = /[^\s,;(){}]+/y;
    let wait = "";
    tokens.forEach((t, i) => {
      const sign = t.type === "Keyword" ? t.value : t.raw;
      if (/^[({]$/.test(sign)) lists.push(wait === "table");
      else if (/^[)}]$/.test(sign)) lists.pop();
      else if (sign === "SELECT") {
        wait = "";
        lists.splice(-1, 1, false);
      } else if (wait === "table" && ["LEFT", "RIGHT", "INNER", "FULL"].includes(sign)) {
        // A comma can stand before a join.
        wait = "";
      } else if (wait) {
        // A name made by the code of a module, like Товары%1, is one word.
        word.lastIndex = t.offset;
        const name = word.exec(text)?.[0] || t.raw;
        if (wait === "table") found.tables.push(name);
        else Object.assign(found, { kind: wait, name });
        wait = "";
      } else if (sign === "FROM" || sign === "JOIN" || (sign === "," && lists.at(-1))) {
        wait = "table";
        if (sign === "FROM") lists.splice(-1, 1, true);
      } else if (sign === "INTO" || sign === "DROP") wait = low(sign);
      else if (lists.length === 1 && window.queryModel.appends(tokens, i)) wait = "append";
      else if (["WHERE", "GROUP", "HAVING", "ORDER", "TOTALS", "INDEX", "UNION", "FOR UPDATE"].includes(sign))
        lists.splice(-1, 1, false);
    });
    return found;
  }
  function scan({ tree, text }) {
    if (!tree) return { ...skim(text), unions: 0, nested: 0 };
    if (tree.type === "DropTable") return { kind: "drop", name: tree.tableName, tables: [], unions: 0, nested: 0 };
    const append = tree.extensions?.find((x) => x.raw.startsWith("ДОБАВИТЬ "))?.raw.split(" ")[1];
    const found = {
      kind: append ? "append" : tree.into ? "into" : "select",
      name: append || tree.into || "",
      tables: [],
      unions: tree.unions?.length || 0,
      nested: 0,
    };
    const visit = (node) => {
      if (!node || typeof node !== "object") return;
      if (node.type === "Table") found.tables.push(node.name);
      if (isSelect(node.query) || isSelect(node.values)) found.nested++;
      // The core keeps {…} as text.
      for (const raw of [node.raw, node.annotation])
        if (/^\{[^]*(ВЫБРАТЬ|SELECT)\s/i.test(raw)) found.tables.push(...skim(raw).tables);
      Object.values(node).forEach(visit);
    };
    visit(tree);
    return found;
  }

  // --- Batch ---
  // statements: [{ tree, text }], without a tree the text is used. A temporary table is the one made before the query
  // and not destroyed yet. Numbers after the last query are tables from outside of the batch.
  function model(statements) {
    const live = new Map(), gone = new Map(), outside = [], links = [], order = [];
    const blocks = statements.map((statement, index) => {
      const block = { index, notes: [], creators: new Map(), ...scan(statement) };
      block.tables = unique(block.tables);
      const use = (name, kind) => {
        const key = low(name);
        let table = live.get(key);
        if (!table && gone.has(key)) {
          block.notes.push("Таблица " + name + " уже уничтожена в запросе " + (gone.get(key) + 1) + ".");
          order.push([gone.get(key), index]);
          return null;
        }
        // Only the code of the module knows what a name with a substitution means.
        if (!table && /[#%]/.test(name)) return null;
        if (!table) {
          live.set(key, (table = { writer: statements.length + outside.length, users: [] }));
          outside.push(name);
        }
        links.push({ from: table.writer, to: index, table: name, kind });
        table.users.push(index);
        return table;
      };
      // What changes a table stands below everything that has used it.
      const follow = (table) => order.push(...(table?.users || []).filter((i) => i !== index).map((i) => [i, index]));
      for (const name of block.tables.filter(temporary)) block.creators.set(low(name), use(name, "read")?.creator);
      const key = low(block.name);
      if (block.kind === "append") {
        const table = use(block.name, "append");
        follow(table);
        if (table) table.writer = index;
      }
      if (block.kind === "drop") {
        const table = use(block.name, "drop");
        follow(table);
        live.delete(key);
        if (table) gone.set(key, index);
      }
      if (block.kind === "into") {
        const old = live.get(key);
        if (old?.creator !== undefined)
          block.notes.push("Таблица уже создана в запросе " + (old.creator + 1) + " и не уничтожена.");
        follow(old);
        if (gone.has(key)) order.push([gone.get(key), index]);
        gone.delete(key);
        live.set(key, { writer: index, creator: index, users: [index] });
      }
      return block;
    });
    return { blocks, outside, links, order };
  }

  // --- Fields ---
  const labelOf = ({ alias, expression: e }, i) =>
    alias || (e.type === "CompoundIdentifier" ? e.parts.at(-1) : e.type === "Identifier" ? e.name : "Поле" + (i + 1));
  function sources(select) {
    const list = [];
    const add = ({ source, alias, joins }) => {
      if (source.type === "JoinedTable") source.clauses.forEach(add);
      else list.push({ source, alias: low(alias || source.name?.split(".").at(-1).replace(/^&/, "") || "") });
      joins?.forEach(add);
    };
    select.from?.forEach(add);
    return list;
  }
  // Tables and fields an expression reads. Nested queries are opened.
  function origins(expression, select) {
    const from = sources(select), found = [];
    const visit = (node) => {
      if (!node || typeof node !== "object" || isSelect(node)) return;
      const parts = node.type === "CompoundIdentifier" ? node.parts : node.type === "Identifier" ? [node.name] : null;
      if (parts) {
        const named = parts.length > 1 && from.find((s) => s.alias === low(parts[0]));
        const { source } = named || (from.length === 1 && from[0]) || {};
        const path = named ? parts.slice(1) : parts;
        if (source?.type === "Subquery") found.push(...column(source.query, path[0]).flatMap((c) => c.from));
        else if (source) found.push({ table: source.name, field: path.join(".") });
      }
      Object.values(node).forEach(visit);
    };
    visit(expression);
    return unique(found, (x) => x.table + "." + x.field);
  }
  // A column of a union has an expression in every branch.
  const parts = (select, i) =>
    branches(select).filter((b) => b.fields[i]).map((b) => ({ expression: b.fields[i].expression, from: origins(b.fields[i].expression, b) }));
  function column(select, name) {
    const i = select.fields.findIndex((f, n) => low(labelOf(f, n)) === low(name));
    return i < 0 ? [] : parts(select, i);
  }
  const fields = (tree) => (tree?.fields || []).map((f, i) => ({ name: labelOf(f, i), parts: parts(tree, i) }));

  // --- Layout ---
  // All sizes are in rem. A link goes only down and only between neighbouring rows: in the rows it passes
  // it has a free place of its own, so no line runs under a block. Links of one table share these places.
  const size = { card: 15, height: 7.4, pass: 1, gap: 1.4, row: 3.2, wide: 5 };
  // Places nearest to the wanted ones that keep the order and the distance.
  function settle(row, wanted, width) {
    const groups = [];
    let shift = 0;
    const shifts = row.map((key, i) => (i ? (shift += (width(row[i - 1]) + width(key)) / 2 + size.gap) : 0));
    wanted.forEach((x, i) => {
      groups.push({ sum: x - shifts[i], count: 1 });
      while (groups.length > 1 && groups.at(-2).sum / groups.at(-2).count > groups.at(-1).sum / groups.at(-1).count) {
        const last = groups.pop();
        groups.at(-1).sum += last.sum;
        groups.at(-1).count += last.count;
      }
    });
    return groups.flatMap((g) => Array(g.count).fill(g.sum / g.count)).map((x, i) => x + shifts[i]);
  }
  function layout({ blocks, outside, links, order }) {
    const all = [...outside.map((_, i) => blocks.length + i), ...blocks.keys()];
    const next = all.map(() => []), depth = all.map(() => 0);
    for (const [a, b] of [...links.map((l) => [l.from, l.to]), ...order]) next[a].push(b);
    for (const a of all) for (const b of next[a]) depth[b] = Math.max(depth[b], depth[a] + 1);
    // A table stands right above its first reader.
    for (const a of [...all].reverse()) if (next[a].length) depth[a] = Math.min(...next[a].map((b) => depth[b])) - 1;
    const rows = [], place = [];
    for (let d = 0; d <= Math.max(...depth); d++) {
      const level = all.filter((a) => depth[a] === d);
      for (let i = 0; i < level.length; i += size.wide) {
        for (const a of level.slice(i, i + size.wide)) place[a] = rows.length;
        rows.push(level.slice(i, i + size.wide).map(String));
      }
    }
    const lines = new Map(), near = new Map();
    const touch = (a, b) => near.set(a, [...(near.get(a) || []), b]);
    for (const link of links) {
      let last = String(link.from);
      for (let r = place[link.from] + 1; r <= place[link.to]; r++) {
        const key = r === place[link.to] ? String(link.to) : link.from + ":" + r, id = last + ">" + key;
        if (!rows[r].includes(key)) rows[r].push(key);
        if (!lines.has(id)) {
          lines.set(id, { from: last, to: key, links: [] });
          touch(last, key);
          touch(key, last);
        }
        lines.get(id).links.push(link);
        last = key;
      }
    }
    // Every item goes to the middle of its neighbours, then neighbours in a row are swapped while it removes crossings.
    const middle = (key, at) => {
      const around = near.get(key)?.filter((k) => at.has(k)) || [];
      return around.length ? around.reduce((sum, k) => sum + at.get(k), 0) / around.length : null;
    };
    const down = [...rows.keys()].slice(1), up = [...down].reverse().map((r) => r - 1);
    for (let round = 0; round < 3; round++)
      for (const [list, step] of [[down, -1], [up, 1]])
        for (const r of list) {
          const at = new Map(rows[r + step].map((key, i) => [key, i]));
          const weight = new Map(rows[r].map((key, i) => [key, middle(key, at) ?? i]));
          rows[r].sort((a, b) => weight.get(a) - weight.get(b));
        }
    for (let round = 0, better = true; better && round < 8; round++) {
      better = false;
      rows.forEach((row, r) => {
        const at = new Map([...(rows[r - 1] || []), ...(rows[r + 1] || [])].map((key, i) => [key, i]));
        const side = new Set(rows[r - 1]);
        const crossed = (a, b) => {
          let count = 0;
          for (const x of near.get(a) || []) for (const y of near.get(b) || []) if (side.has(x) === side.has(y) && at.get(x) > at.get(y)) count++;
          return count;
        };
        for (let i = 0; i + 1 < row.length; i++)
          if (crossed(row[i + 1], row[i]) < crossed(row[i], row[i + 1])) {
            [row[i], row[i + 1]] = [row[i + 1], row[i]];
            better = true;
          }
      });
    }
    const width = (key) => (key.includes(":") ? size.pass : size.card), x = new Map();
    rows.forEach((row) => settle(row, row.map(() => 0), width).forEach((v, i) => x.set(row[i], v)));
    for (let round = 0; round < 6; round++)
      for (const [list, step] of [[down, -1], [up, 1]])
        for (const r of list) {
          const at = new Map(rows[r + step].map((key) => [key, x.get(key)]));
          settle(rows[r], rows[r].map((key) => middle(key, at) ?? x.get(key)), width).forEach((v, i) => x.set(rows[r][i], v));
        }
    const left = Math.min(...rows.flat().map((key) => x.get(key) - width(key) / 2));
    const right = Math.max(...rows.flat().map((key) => x.get(key) + width(key) / 2));
    const spots = new Map(rows.flatMap((row, r) => row.map((key) => [key, { x: x.get(key) - left, y: r * (size.height + size.row), row: r }])));
    return { spots, lines: [...lines.values()], width: right - left, height: rows.length * (size.height + size.row) - size.row };
  }

  // --- View ---
  const limit = 200;
  const kinds = { select: "Выборка", into: "Создание таблицы", append: "Дополнение таблицы", drop: "Уничтожение таблицы" };
  const number = (i) => "запрос " + (i + 1);
  // open(index) shows the query of a block, current is the block to start from.
  function draw(host, statements, { el, button, empty }, { open, current = 0 }) {
    if (statements.length > limit)
      return host.replaceChildren(empty("Запросов в пакете: " + statements.length + ". Схема показывает не больше " + limit + "."));
    const scheme = model(statements), { blocks, outside, links } = scheme, plan = layout(scheme);
    const area = el("div", "qmap"), canvas = el("div", "qmapCanvas"), panel = el("aside", "qmapFields");
    const cards = [], paths = [];
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", [0, 0, plan.width, plan.height].join(" "));
    svg.setAttribute("aria-hidden", "true");
    const rem = (value) => value.toFixed(3) + "rem";
    for (const node of [canvas, svg]) Object.assign(node.style, { width: rem(plan.width), height: rem(plan.height) });
    for (const line of plan.lines) {
      const a = plan.spots.get(line.from), b = plan.spots.get(line.to), passes = line.to.includes(":");
      const y = a.y + size.height, bend = size.row / 2;
      const path = document.createElementNS(svg.namespaceURI, "path");
      path.setAttribute("d", `M${a.x},${y} C${a.x},${y + bend} ${b.x},${b.y - bend} ${b.x},${b.y}` +
        (passes ? `V${b.y + size.height}` : `m-.35,-.55 l.35,.55 l.35,-.55`));
      path.classList.toggle("drop", line.links.every((l) => l.kind === "drop"));
      svg.append(path);
      paths.push({ path, links: line.links });
    }
    canvas.append(svg);
    const put = (key, node) => {
      const spot = plan.spots.get(String(key));
      Object.assign(node.style, { left: rem(spot.x - size.card / 2), top: rem(spot.y), width: rem(size.card), height: rem(size.height) });
      canvas.append(node);
    };
    const light = (index) => {
      for (const { path, links } of paths) path.classList.toggle("near", links.some((l) => l.from === index || l.to === index));
    };
    // One block takes part in Tab, the arrows move between the blocks.
    const choose = (index) => {
      cards.forEach(({ main, more }, i) => (main.tabIndex = more.tabIndex = i === index ? 0 : -1));
      light(index);
    };
    function describe({ index, kind, name, tables, notes }) {
      const readers = unique(links.filter((l) => l.from === index && l.kind !== "drop").map((l) => String(l.to + 1)));
      const end = links.find((l) => l.from === index && l.kind === "drop");
      const from = tables.map((t) => {
        const link = links.find((l) => l.to === index && low(l.table) === low(t));
        return t + (!link ? "" : link.from < blocks.length ? " (" + number(link.from) + ")" : " (вне пакета)");
      });
      return [
        "Запрос " + (index + 1) + ". " + kinds[kind] + (name ? " " + name : ""),
        from.length && "Источники: " + from.join(", "),
        readers.length && "Использует" + (readers.length > 1 ? "ся в запросах " : "ся в запросе ") + readers.join(", "),
        end && "Таблица уничтожается в запросе " + (end.to + 1),
        !statements[index].tree && "Показан только текст",
        ...notes.map((note) => note.replace(/\.$/, "")),
      ].filter(Boolean).join(". ") + ".";
    }
    function showFields(index, chosen) {
      const { name, creators } = blocks[index], { tree } = statements[index];
      const head = el("div", "qbar");
      const title = "Поля: " + (name || number(index)), close = button("", () => {
        panel.hidden = true;
        cards[index].more.focus();
      }, "x", "Закрыть список полей");
      head.append(el("b", "", title), el("div", "fill"), close);
      panel.setAttribute("aria-label", title);
      let target;
      const rows = fields(tree).map((field) => {
        const row = el("div", "qmapField");
        row.append(el("b", "", field.name));
        for (const { expression, from } of field.parts) {
          if (!/Identifier$/.test(expression.type))
            row.append(el("code", "", core.formatExpression(expression, "").replace(/\s+/g, " ")));
          for (const { table, field: path } of from) {
            const creator = creators.get(low(table)), text = table + "." + path;
            if (creator === undefined) row.append(el("span", "", text));
            else row.append(button(text + " · " + number(creator), () => {
              choose(creator);
              cards[creator].card.scrollIntoView({ block: "nearest", inline: "nearest" });
              showFields(creator, path.split(".")[0]);
            }, "", "Показать, откуда поле в запросе " + (creator + 1)));
          }
        }
        if (chosen && low(field.name) === low(chosen)) {
          target = row;
          row.tabIndex = -1;
          row.classList.add("chosen");
        }
        return row;
      });
      panel.hidden = false;
      panel.replaceChildren(head, ...(rows.length ? rows : [empty("Поля не прочитаны: у этого запроса доступен только текст.")]));
      if (chosen) (target || close).focus();
    }
    for (const block of blocks) {
      const { index, kind, name, tables, unions, nested, notes } = block, { tree } = statements[index];
      const card = el("div", "qblock"), main = button("", () => open(index), "", describe(block)), foot = el("div");
      card.dataset.kind = kind;
      card.classList.toggle("chosen", index === current);
      card.classList.toggle("wrong", !!notes.length);
      main.setAttribute("aria-label", main.title);
      main.append(
        el("small", "", index + 1 + " · " + kinds[kind]),
        el("b", "", name || "Запрос " + (index + 1)),
        el("span", "", tables.join(", ")),
      );
      const facts = [notes.length && "Ошибка", !tree && "Только текст", unions && "объединение: " + (unions + 1), nested && "вложенных: " + nested];
      foot.append(el("small", "", facts.filter(Boolean).join(" · ")));
      const more = button("Поля", () => showFields(index), "", "Поля и их источники, " + number(index));
      more.setAttribute("aria-label", more.title);
      more.hidden = !tree || kind === "drop";
      foot.append(more);
      card.append(main, foot);
      card.onmouseenter = () => light(index);
      card.addEventListener("focusin", () => choose(index));
      card.onmouseleave = () => light(cards.findIndex((c) => c.main.tabIndex === 0));
      cards.push({ card, main, more });
      put(index, card);
    }
    outside.forEach((name, i) => {
      const card = el("div", "qblock outside");
      card.title = name + ". Временная таблица создана вне этого пакета.";
      card.append(el("small", "", "Вне пакета"), el("b", "", name));
      card.onmouseenter = () => light(blocks.length + i);
      put(blocks.length + i, card);
    });
    canvas.onkeydown = (e) => {
      const index = cards.findIndex((c) => c.main === e.target);
      if (index < 0 || e.ctrlKey || e.altKey || e.metaKey) return;
      const spot = (i) => plan.spots.get(String(i)), here = spot(index);
      const step = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] }[e.key];
      let next = { Home: 0, End: blocks.length - 1 }[e.key];
      if (step) {
        const far = (i) => (step[1] ? Math.abs(spot(i).row - here.row) * 1000 : 0) + Math.abs(spot(i).x - here.x);
        next = [...blocks.keys()]
          .filter((i) => (step[1] ? (spot(i).row - here.row) * step[1] > 0 : spot(i).row === here.row && (spot(i).x - here.x) * step[0] > 0))
          .sort((a, b) => far(a) - far(b))[0];
      }
      if (next === undefined && !step) return;
      e.preventDefault();
      if (next !== undefined) cards[next].main.focus();
    };
    canvas.setAttribute("role", "group");
    canvas.setAttribute("aria-label", "Схема пакета. Стрелки переходят между запросами, Enter открывает запрос");
    panel.hidden = true;
    area.append(canvas);
    host.replaceChildren(area, panel);
    choose(current);
    cards[current].card.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  // The builder could not open this text, so every query is read alone.
  function read(text) {
    return window.queryModel.chunks(text).list.map(({ start, source }) => {
      let tree = null;
      try {
        [tree] = window.queryModel.parse(source).queries;
      } catch {
        // The block is made from the words of the text.
      }
      return { tree, text: source, start };
    });
  }
  return { model, fields, layout, draw, read, limit };
})();
