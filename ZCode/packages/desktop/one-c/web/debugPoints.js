// Breakpoints follow their code. The editor owns "line", the line in the current text.
// "base" is the line in the module of the base: 1C keeps it until the base is updated.
// A "lost" point keeps the line and the code it had until a replaced text has this code again.
// "ahead" is the place of a point in a saved text that this page has not read yet.
window.createDebugPoints = ({ changed, save }) => {
  const key = "debugBaseTexts",
    points = [],
    modules = new Map(),
    texts = new Map(), // The saved texts of the modules. Without one a point is stored, but not sent.
    missing = new Set(), // The modules that could not be read.
    closed = new Map(), // The saved texts in the form that the parser of methods reads.
    dropped = new WeakSet(),
    synced = new Map(), // The points of the server by ID. The difference from them goes to the server.
    fields = ["line", "condition", "enabled", "code", "base"];
  let base, // The texts of the modules in the base during a session.
    session;

  const split = (text) => text.split(/\r\n|\r|\n/);
  const live = (path) => points.filter((p) => p.path === path && !p.lost);
  const version = (m) => m.model.getAlternativeVersionId();
  const available = (p) => texts.has(p.path) && !(p.lost && missing.has(p.path));
  const hasUnread = () => points.some((p) => !texts.has(p.path) && !missing.has(p.path));
  const idOf = (p) => (p.id ??= crypto.randomUUID());
  const differs = (a, b, name) => (a?.[name] ?? null) !== (b?.[name] ?? null);
  const free = (p, line) => !live(p.path).some((other) => other !== p && other.line === line);

  function nearest(lines, line, code, from = 0, to = lines.length, common = () => 0) {
    let best = 0,
      rank = -Infinity;
    if (!code) return best;
    for (let i = from; i < to; i++) {
      if (lines[i].trim() !== code) continue;
      const value = common(i) * lines.length - Math.abs(i + 1 - line);
      if (value > rank) [best, rank] = [i + 1, value];
    }
    return best;
  }

  /** The same code in another text of the module, or 0. */
  function locate(from, to, line) {
    if (!(line <= from.length)) return 0;
    let start = 0,
      end = 0;
    const size = Math.min(from.length, to.length);
    while (start < size && from[start] === to[start]) start++;
    if (line <= start) return line;
    while (end < size - start && from.at(-1 - end) === to.at(-1 - end)) end++;
    if (line > from.length - end) return line + to.length - from.length;
    // Of several equal lines the one with the most equal lines around it.
    const run = (i, step) => {
      let n = 0;
      while (i + n in to && to[i + n] === from[line - 1 + n]) n += step;
      return Math.abs(n);
    };
    return nearest(to, line, from[line - 1].trim(), start, to.length - end, (i) => run(i, 1) + run(i, -1));
  }

  /** Put the points on their lines and remember them for undo. */
  function track(m) {
    const { model } = m;
    m.marked = live(m.path);
    m.ids = model.deltaDecorations(m.ids, m.marked.map((p) => {
      p.code = model.getLineContent(p.line).trim();
      return {
        // The range covers the code only, so that text inserted before it moves the point.
        range: new monaco.Range(p.line, model.getLineFirstNonWhitespaceColumn(p.line) || 1,
          p.line, model.getLineMaxColumn(p.line)),
        options: {
          stickiness: monaco.editor.TrackedRangeStickiness.NeverGrowsWhenTypingAtEdges,
          glyphMarginClassName: (p.condition ? "dbgConditional" : "dbgPlain") + (p.enabled ? "" : " dbgOff"),
          glyphMarginHoverMessage: { value: p.condition || tr("Точка останова") },
        },
      };
    }));
    if (m.marked.length || m.history.size) m.history.set(version(m), m.marked.map((p) => [p, p.line]));
  }

  /** The new line of a point after an edit, or 0 if its line was deleted. */
  function follow(p, range, changes) {
    if (!range.isEmpty()) return range.startLineNumber;
    const height = (c) => c.range.endLineNumber - c.range.startLineNumber;
    const top = (c) => changes.filter((other) => other.rangeOffset < c.rangeOffset)
      .reduce((line, other) => line + split(other.text).length - 1 - height(other), c.range.startLineNumber);
    // Another line moved over this one replaces it: the code is in the text of any change.
    const found = changes.map((c) => {
      const row = nearest(split(c.text), p.line - c.range.startLineNumber + 1, p.code);
      return row && top(c) + row - 1;
    }).filter(Boolean);
    if (found.length) return found.sort((a, b) => Math.abs(a - p.line) - Math.abs(b - p.line))[0];
    const edit = changes.find((c) => height(c) && c.range.startLineNumber <= p.line && p.line <= c.range.endLineNumber);
    if (!edit) return range.startLineNumber;
    return split(edit.text).length - 1 === height(edit) ? top(edit) + p.line - edit.range.startLineNumber : 0;
  }

  function edited(m, event) {
    const before = m.marked;
    const old = new Map(before.map((p) => [p, p.line]));
    if (event.isFlush) {
      settle(m.path, m.model.getValue());
      Object.assign(m, { ids: [], savedId: version(m), history: new Map() });
      track(m);
      report(m.path, old);
      return persist();
    }
    if (!before.length && !m.history.size) {
      if (!revive(m)) return;
      track(m);
      return changed();
    }
    const rows = event.isUndoing || event.isRedoing ? m.history.get(version(m)) || [] : [];
    const next = new Map(rows.filter(([p]) => !dropped.has(p)));
    const formatted = window.bslIndents?.formattedLines?.get(m.model);
    before
      .map((p, i) => ({ p, range: m.model.getDecorationRange(m.ids[i]) }))
      .filter(({ p, range }) => range && !next.has(p))
      // Of two points on one line the first in the text stays.
      .sort((a, b) => a.range.startLineNumber - b.range.startLineNumber || a.range.startColumn - b.range.startColumn)
      .forEach(({ p, range }) => next.set(p, formatted?.get(p.line) ?? follow(p, range, event.changes)));
    const taken = new Set();
    for (const [p, line] of next) {
      if (!line || taken.has(line)) next.delete(p);
      taken.add(line);
    }
    apply(m.path, next);
    revive(m);
    track(m);
    report(m.path, old);
  }

  /** The draft had deleted the line of a point that came later. Now the draft is undone. */
  function revive(m) {
    if (version(m) !== m.savedId) return false;
    const { model } = m;
    const back = points.filter((p) => p.path === m.path && p.lost && !p.ahead && p.code && p.line <= model.getLineCount() &&
      model.getLineContent(p.line).trim() === p.code && free(p, p.line));
    for (const p of back) p.lost = false;
    return back.length > 0;
  }

  function apply(path, next) {
    for (const p of live(path)) if (!next.has(p)) points.splice(points.indexOf(p), 1);
    for (const [p, line] of next) {
      p.line = line;
      if (!points.includes(p)) points.push(p);
    }
  }

  function report(path, old) {
    const now = live(path);
    if (now.length !== old.size || now.some((p) => p.line !== old.get(p))) changed();
  }

  /** The saved text of a module is read or replaced. */
  function settle(path, text) {
    const lines = split(text),
      old = texts.has(path) && split(texts.get(path)),
      taken = new Set();
    for (const p of [...live(path), ...points.filter((p) => p.path === path && p.lost)]) {
      const { ahead } = p;
      if (ahead) Object.assign(p, ahead);
      delete p.ahead;
      const same = (!old || ahead) && lines[p.line - 1]?.trim() === p.code;
      const line = same ? p.line : old && !p.lost && !ahead ? locate(old, lines, p.line) : nearest(lines, p.line, p.code);
      p.lost = !line || taken.has(line);
      if (!p.lost) p.line = line;
      taken.add(line);
    }
    known(path, text);
  }

  function known(path, text) {
    texts.set(path, text);
    missing.delete(path);
    if (base && !base.has(path)) base.set(path, text);
    remember();
  }

  /** The points of the saved text: an unsaved edit neither moves nor deletes them. */
  function stored(m) {
    if (version(m) === m.savedId) return live(m.path).map((p) => [p, p.line]);
    const rows = new Map((m.history.get(m.savedId) || []).filter(([p]) => !dropped.has(p)));
    for (const p of live(m.path)) {
      if (rows.has(p)) continue;
      const line = locate(m.model.getLinesContent(), split(texts.get(m.path)), p.line);
      // An unsaved edit does not remove a point that the server has.
      const last = p.ahead || synced.get(p.id);
      if (line && ![...rows.values()].includes(line)) rows.set(p, line);
      else if (last) rows.set(p, last.line);
    }
    return [...rows];
  }

  const storedAll = () => [
    ...points.filter((p) => p.lost || !modules.has(p.path)).map((p) => [p, p.line]),
    ...[...modules.values()].flatMap(stored),
  ];

  // Include new points in drafts and saved points whose lines a draft has deleted.
  const all = () => [...new Set([...points, ...storedAll().map(([p]) => p)])];

  function rows() {
    const saved = new Map([...modules.keys()].map((path) => [path, split(texts.get(path))]));
    return new Map(storedAll().map(([p, line]) => [idOf(p), { id: p.id, path: p.path, line: p.ahead?.line ?? line,
      condition: p.condition, enabled: p.enabled, base: p.base,
      code: p.ahead?.code ?? (p.lost ? p.code : saved.get(p.path)?.[line - 1]?.trim() ?? p.code) }]));
  }

  /** What the server does not have yet: new points, changed fields and removed points. */
  function changes() {
    const next = rows(), result = [];
    for (const id of synced.keys()) if (!next.has(id)) result.push({ id, remove: true });
    for (const [id, row] of next) {
      const old = synced.get(id);
      const own = fields.filter((name) => differs(row, old, name));
      if (!own.length) continue;
      const change = old ? { id, ...Object.fromEntries(own.map((name) => [name, row[name] ?? null])) } : row;
      // By the number of lines another page sees that it has an older text.
      if (own.includes("line") && texts.has(row.path)) change.size = split(texts.get(row.path)).length;
      result.push(change);
    }
    return result;
  }

  /** The name of the method around the point, or "" for the code of the module. */
  function method({ path, line }) {
    let source = modules.get(path)?.model;
    if (!source) {
      const text = texts.get(path);
      source = closed.get(path);
      if (source?.text !== text) {
        const lines = split(text);
        source = { text, getVersionId: () => 1, getLineCount: () => lines.length, getLineContent: (n) => lines[n - 1] };
        closed.set(path, source);
      }
    }
    const { routines, methods } = bslOutline(source);
    const start = routines.findLast((r) => r.line <= line && line <= r.end)?.line;
    return start ? methods.find((m) => m.line === start && m.kind !== "Область").name + "()" : "";
  }

  /** The user types in the header of a method: its points stay, but their list shows the name. */
  function renamed(m) {
    if (modules.get(m.path) !== m) return;
    const names = live(m.path).map(method).join();
    if (names === m.names) return;
    m.names = names;
    changed();
  }

  function persist() {
    if (changes().length) save();
  }

  function attach({ path, model }, absent) {
    const m = { path, model, savedId: model.getAlternativeVersionId(), ids: [], history: new Map() };
    settle(path, model.getValue());
    // An empty editor for a missing module cannot navigate to points from its former file.
    if (absent) missing.add(path);
    modules.set(path, m);
    model.onDidChangeContent((event) => {
      edited(m, event);
      clearTimeout(m.timer);
      m.timer = setTimeout(renamed, 300, m);
    });
    model.onWillDispose(() => detach(m));
    track(m);
    if (!m.marked.length) return;
    changed();
    persist();
  }

  function detach(m) {
    if (modules.get(m.path) !== m) return;
    const old = new Map(live(m.path).map((p) => [p, p.line]));
    for (const p of live(m.path)) if (p.ahead) Object.assign(p, p.ahead, { lost: true });
    if (version(m) !== m.savedId) {
      const lines = split(texts.get(m.path));
      apply(m.path, new Map(stored(m)));
      for (const p of live(m.path)) p.code = lines[p.line - 1]?.trim() ?? p.code;
    }
    modules.delete(m.path);
    if (!base && !points.some((p) => p.path === m.path)) texts.delete(m.path);
    report(m.path, old);
    persist();
  }

  function saved(t, text, savedId) {
    const m = modules.get(t.path);
    if (m?.model !== t.model) return;
    m.savedId = savedId;
    for (const p of points) if (p.path === m.path) delete p.ahead;
    const created = missing.has(m.path);
    known(m.path, text);
    if (created) changed();
    persist();
  }

  /** Points were added, removed or changed by the user. */
  function update() {
    for (const m of modules.values()) track(m);
    if (base) points.filter(available).forEach(baseLine);
    persist();
  }

  function remove(p) {
    dropped.add(p);
    if (points.includes(p)) points.splice(points.indexOf(p), 1);
  }

  /** The user has changed a point that an agent has removed meanwhile. */
  function restore(p) {
    if (points.includes(p)) return;
    dropped.delete(p);
    const lines = modules.get(p.path)?.model.getLinesContent() || split(texts.get(p.path) ?? "");
    const line = nearest(lines, p.line, p.code);
    p.lost = !line || !free(p, line);
    if (!p.lost) p.line = line;
    points.push(p);
  }

  // A replacement never inserts or removes lines. Keep points on the edited lines,
  // even when none of the old code remains for the file watcher to recognise.
  function replaced(path, text) {
    if (modules.has(path) || !points.some(p => p.path === path)) return;
    const lines = split(text);
    for (const p of live(path)) p.code = lines[p.line - 1]?.trim() ?? p.code;
    known(path, text);
    changed();
    persist();
  }

  /** Files changed outside the editor. Open modules are reloaded by their tabs. */
  async function sourcesChanged(affected) {
    const paths = [...new Set(points.map((p) => p.path))].filter((path) => !modules.has(path) && affected(path));
    if (!paths.length) return;
    await Promise.all(paths.map(async (path) => {
      const doc = await api("document", path).catch(() => undefined);
      if (modules.has(path)) return;
      if (doc && !doc.missing) settle(path, doc.text);
      else {
        texts.delete(path); // The module is deleted or its project is offline.
        missing.add(path);
      }
    }));
    changed();
    persist();
  }

  /** Put a point of the saved text on its line in the editor. The page may still have the text before the last save. */
  function place(p, { line, code }, size) {
    const text = texts.get(p.path);
    Object.assign(p, { line, code, lost: false, ahead: { line, code } });
    if (text === undefined) return;
    const lines = split(text), model = modules.get(p.path)?.model;
    const same = lines[line - 1]?.trim() === code && (size ?? lines.length) === lines.length;
    if (same) delete p.ahead;
    if (same && base?.has(p.path)) p.base ??= locate(lines, split(base.get(p.path)), line);
    let at = same ? line : nearest(lines, line, code);
    if (at && model) at = locate(lines, model.getLinesContent(), at);
    p.lost = !at || !free(p, at);
    if (!p.lost) p.line = at;
  }

  /** Replay the changes of all windows and agents in the order of the server.
   * A field that this page has changed meanwhile stays: it goes to the server next and wins. */
  function merge(edits, page) {
    const own = rows(), found = new Map(storedAll().map(([p]) => [p.id, p])), unread = new Set();
    for (const { id, by, point, size } of edits) {
      const old = synced.get(id), row = own.get(id), p = found.get(id);
      const kept = (name) => differs(row, old, name);
      if (point) synced.set(id, point);
      else synced.delete(id);
      if (by === page) continue;
      if (!p) {
        if (!point || old) continue;
        const added = { ...point };
        place(added, point, size);
        points.push(added);
        found.set(id, added);
        own.set(id, { ...point });
        unread.add(point.path);
      } else if (!point) {
        if (kept("condition") || kept("enabled")) continue;
        remove(p);
        found.delete(id);
        own.delete(id);
      } else if (old) {
        for (const name of ["condition", "enabled", "base"]) if (!kept(name)) p[name] = row[name] = point[name];
        if (kept("line") || kept("code") || (row.line === point.line && row.code === point.code)) continue;
        Object.assign(row, { line: point.line, code: point.code });
        if (points.includes(p)) place(p, point, size);
        unread.add(point.path);
      }
    }
    if (edits.every(({ by }) => by === page)) {
      persist(); // The user may have changed the points back while the answer was on its way.
      return Promise.resolve();
    }
    update();
    changed();
    return sourcesChanged((path) => unread.has(path));
  }

  function load(rows) {
    points.push(...rows);
    for (const row of rows) synced.set(row.id, { ...row });
    return sourcesChanged(() => true);
  }

  /** The base has these texts: of all modules when a session starts, of some projects after their update. */
  function begin(updated, affected = () => true) {
    if (!updated) {
      base = new Map();
      for (const p of points) delete p.base;
    }
    const lines = new Map(storedAll());
    for (const [path, text] of updated || texts) {
      if (!affected(path)) continue;
      base.set(path, text);
      const from = split(texts.get(path) ?? text),
        to = split(text);
      for (const p of points) if (p.path === path) p.base = p.lost ? 0 : locate(from, to, lines.get(p));
    }
    remember();
    persist();
  }

  /** The texts that differ from the files outlive a reload of the page, but not the session. */
  function remember() {
    if (!session) return;
    const rows = [...base].filter(([path, text]) => texts.get(path) !== text);
    try {
      sessionStorage.setItem(key, JSON.stringify({ session, rows }));
    } catch {
      status(tr("Модули велики для запоминания. До конца отладки не обновляйте страницу: номера точек могут сбиться."), true);
    }
  }

  function resume(id) {
    if (!base) {
      const last = JSON.parse(sessionStorage.getItem(key));
      base = new Map([...texts, ...(last?.session === id ? last.rows : [])]);
    }
    session = id;
    remember();
  }

  function end() {
    base = session = undefined;
    sessionStorage.removeItem(key);
    if (points.every((p) => p.base === undefined)) return;
    for (const p of points) delete p.base;
    persist();
  }

  /** The line in the base, or 0 for code that the base does not have yet. */
  function baseLine(p) {
    const lines = () => modules.get(p.path)?.model.getLinesContent() || split(texts.get(p.path));
    return p.lost ? p.base || 0 : (p.base ??= locate(lines(), split(base.get(p.path)), p.line));
  }

  /** What 1C receives. */
  const wire = () => points.filter((p) => available(p) && baseLine(p))
    .map((p) => ({ id: idOf(p), path: p.path, line: p.base, condition: p.condition, enabled: p.enabled }));

  /** The editor line for a line reported by 1C. */
  function shown({ path, line }) {
    const model = modules.get(path)?.model,
      text = base?.get(path);
    if (!model || text === undefined) return line;
    return locate(split(text), model.getLinesContent(), line) || Math.min(line, model.getLineCount());
  }

  return { points, all, available, missing: (p) => missing.has(p.path), method, attach, saved, replaced, update, remove, restore, sourcesChanged, changes, merge, load, begin, resume, end, baseLine, wire,
    shown, hasUnread, texts: () => new Map(texts) };
};
