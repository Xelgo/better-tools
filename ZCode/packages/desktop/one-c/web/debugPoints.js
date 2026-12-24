// Breakpoints follow their code. The editor owns "line", the line in the current text.
// "base" is the line in the module of the base: 1C keeps it until the base is updated.
// A "lost" point keeps the line and the code it had until a replaced text has this code again.
window.createDebugPoints = ({ changed, save }) => {
  const key = "debugBaseTexts",
    points = [],
    modules = new Map(),
    texts = new Map(), // The saved texts of the modules. Without one a point is stored, but neither shown nor sent.
    dropped = new WeakSet();
  let base, // The texts of the modules in the base during a session.
    session,
    lastSaved;

  const split = (text) => text.split(/\r\n|\r|\n/);
  const live = (path) => points.filter((p) => p.path === path && !p.lost);
  const version = (m) => m.model.getAlternativeVersionId();
  const available = (p) => texts.has(p.path);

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
          glyphMarginHoverMessage: { value: p.condition || "Точка останова" },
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
    if (!before.length && !m.history.size) return;
    const rows = event.isUndoing || event.isRedoing ? m.history.get(version(m)) || [] : [];
    const next = new Map(rows.filter(([p]) => !dropped.has(p)));
    before
      .map((p, i) => ({ p, range: m.model.getDecorationRange(m.ids[i]) }))
      .filter(({ p, range }) => range && !next.has(p))
      // Of two points on one line the first in the text stays.
      .sort((a, b) => a.range.startLineNumber - b.range.startLineNumber || a.range.startColumn - b.range.startColumn)
      .forEach(({ p, range }) => next.set(p, follow(p, range, event.changes)));
    const taken = new Set();
    for (const [p, line] of next) {
      if (!line || taken.has(line)) next.delete(p);
      taken.add(line);
    }
    apply(m.path, next);
    track(m);
    report(m.path, old);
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
      const same = !old && lines[p.line - 1]?.trim() === p.code;
      const line = same ? p.line : old && !p.lost ? locate(old, lines, p.line) : nearest(lines, p.line, p.code);
      p.lost = !line || taken.has(line);
      if (!p.lost) p.line = line;
      taken.add(line);
    }
    known(path, text);
  }

  function known(path, text) {
    texts.set(path, text);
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
      if (line && ![...rows.values()].includes(line)) rows.set(p, line);
    }
    return [...rows];
  }

  const storedAll = () => [
    ...points.filter((p) => p.lost || !modules.has(p.path)).map((p) => [p, p.line]),
    ...[...modules.values()].flatMap(stored),
  ];

  function persist() {
    const saved = new Map([...modules.keys()].map((path) => [path, split(texts.get(path))]));
    const rows = storedAll().map(([p, line]) => ({ path: p.path, line, condition: p.condition, enabled: p.enabled,
      code: p.lost ? p.code : saved.get(p.path)?.[line - 1].trim() ?? p.code, base: p.base }));
    const text = JSON.stringify(rows);
    if (text === lastSaved) return;
    lastSaved = text;
    save(rows);
  }

  function attach({ path, model }) {
    const m = { path, model, savedId: model.getAlternativeVersionId(), ids: [], history: new Map() };
    settle(path, model.getValue());
    modules.set(path, m);
    model.onDidChangeContent((event) => edited(m, event));
    model.onWillDispose(() => detach(m));
    track(m);
    if (!m.marked.length) return;
    changed();
    persist();
  }

  function detach(m) {
    if (modules.get(m.path) !== m) return;
    const old = new Map(live(m.path).map((p) => [p, p.line]));
    if (version(m) !== m.savedId) {
      const lines = split(texts.get(m.path));
      apply(m.path, new Map(stored(m)));
      for (const p of live(m.path)) p.code = lines[p.line - 1].trim();
    }
    modules.delete(m.path);
    if (!base && !points.some((p) => p.path === m.path)) texts.delete(m.path);
    report(m.path, old);
    persist();
  }

  function saved(t, text) {
    const m = modules.get(t.path);
    if (m?.model !== t.model) return;
    m.savedId = version(m);
    known(m.path, text);
    persist();
  }

  /** Points were added, removed or changed by the user. */
  function update() {
    for (const m of modules.values()) track(m);
    if (base) points.filter(available).forEach(baseLine);
    persist();
  }

  function remove(i) {
    dropped.add(points[i]);
    points.splice(i, 1);
  }

  /** Files changed outside the editor. Open modules are reloaded by their tabs. */
  async function sourcesChanged(affected) {
    const paths = [...new Set(points.map((p) => p.path))].filter((path) => !modules.has(path) && affected(path));
    if (!paths.length) return;
    await Promise.all(paths.map(async (path) => {
      const doc = await api("document", path).catch(() => undefined);
      if (modules.has(path)) return;
      if (doc && !doc.missing) settle(path, doc.text);
      else texts.delete(path); // The module is deleted or its project is offline.
    }));
    changed();
    persist();
  }

  /** Put a point of the saved text on its line in the editor. The page may still have the text before the last save. */
  function place(p) {
    const text = texts.get(p.path);
    if (text === undefined) return p;
    const lines = split(text), model = modules.get(p.path)?.model;
    let line = lines[p.line - 1]?.trim() === p.code ? p.line : nearest(lines, p.line, p.code);
    if (line && model) line = locate(lines, model.getLinesContent(), line);
    p.lost = !line || live(p.path).some((other) => other.line === line);
    if (!p.lost) p.line = line;
    return p;
  }

  /** An agent has changed points by the lines of the saved texts. */
  async function merge(edits) {
    const added = new Set();
    for (const { path, line, code, condition, enabled, remove: removed } of edits) {
      const found = storedAll().filter(([p, at]) => p.path === path && at === line).map(([p]) => p);
      const same = found.filter((p) => !p.lost);
      if (removed) for (const p of found) remove(points.indexOf(p));
      else if (same.length) for (const p of same) Object.assign(p, { condition, enabled });
      else {
        points.push(place({ path, line, code, condition, enabled }));
        added.add(path);
      }
    }
    await sourcesChanged((path) => added.has(path));
    update();
    changed();
  }

  function load(rows) {
    points.push(...rows);
    lastSaved = JSON.stringify(rows);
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
      status("Модули велики для запоминания. До конца отладки не обновляйте страницу: номера точек могут сбиться.", true);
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
    .map(({ path, base: line, condition, enabled }) => ({ path, line, condition, enabled }));

  /** The editor line for a line reported by 1C. */
  function shown({ path, line }) {
    const model = modules.get(path)?.model,
      text = base?.get(path);
    if (!model || text === undefined) return line;
    return locate(split(text), model.getLinesContent(), line) || Math.min(line, model.getLineCount());
  }

  return { points, available, attach, saved, update, remove, sourcesChanged, merge, load, begin, resume, end, baseLine, wire,
    shown, texts: () => new Map(texts) };
};
