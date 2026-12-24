// Breakpoints follow their code. The editor owns "line", the line in the current text.
// "base" is the line in the module of the base: 1C keeps it until the base is updated.
window.createDebugPoints = ({ moved, changed, save }) => {
  const points = [],
    modules = new Map(),
    dropped = new WeakSet();
  // The saved modules at the start of a session, that is the text the base was updated from.
  let baseTexts,
    lastSaved = "[]";

  const split = (text) => text.split(/\r\n|\r|\n/);
  const own = (path) => points.filter((p) => p.path === path);
  const version = (m) => m.model.getAlternativeVersionId();

  function nearest(lines, line, code, from = 1, to = lines.length, context = () => 0) {
    let best = 0,
      rank = -Infinity;
    if (!code) return best;
    for (let i = from; i <= to; i++) {
      if (lines[i - 1].trim() !== code) continue;
      const value = context(i) * lines.length - Math.abs(i - line);
      if (value > rank) [best, rank] = [i, value];
    }
    return best;
  }

  /** The same code in another text of the module, or 0. */
  function locate(from, to, line) {
    if (line > from.length) return 0;
    let start = 0,
      end = 0;
    const size = Math.min(from.length, to.length);
    while (start < size && from[start] === to[start]) start++;
    if (line <= start) return line;
    while (end < size - start && from.at(-1 - end) === to.at(-1 - end)) end++;
    if (line > from.length - end) return line + to.length - from.length;
    const near = (lines, i) => lines[i - 1]?.trim();
    const context = (i) =>
      (near(to, i - 1) === near(from, line - 1)) + (near(to, i + 1) === near(from, line + 1));
    return nearest(to, line, from[line - 1].trim(), start + 1, to.length - end, context) ||
      (from.length === to.length ? line : 0);
  }

  function unique(path) {
    const lines = new Set();
    for (const p of own(path)) {
      if (lines.has(p.line)) points.splice(points.indexOf(p), 1);
      lines.add(p.line);
    }
  }

  /** Put the points on their lines and remember them for undo. */
  function track(m) {
    const { model } = m;
    m.marked = own(m.path);
    m.ids = model.deltaDecorations(m.ids, m.marked.map((p) => {
      p.line = Math.min(p.line, model.getLineCount());
      if (!p.lost) p.code = model.getLineContent(p.line).trim();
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
    const rows = m.marked.map((p) => [p, p.line]);
    const same = m.rows?.length === rows.length && m.rows.every(([p, line], i) => p === rows[i][0] && line === rows[i][1]);
    if (!same) m.rows = rows;
    if (rows.length || m.history.size) m.history.set(version(m), m.rows);
  }

  /** The new line of a point after an edit, or 0 if its line was deleted. */
  function follow(p, range, changes) {
    if (!range.isEmpty()) return range.startLineNumber;
    const height = (c) => c.range.endLineNumber - c.range.startLineNumber;
    const edit = changes.find((c) => height(c) && c.range.startLineNumber <= p.line && p.line <= c.range.endLineNumber);
    const top = edit ? edit.range.startLineNumber : p.line;
    const shift = changes.filter((c) => c !== edit && c.range.endLineNumber <= top && c.range.startLineNumber < p.line)
      .reduce((sum, c) => sum + split(c.text).length - 1 - height(c), 0);
    if (!edit) return p.line + shift;
    const rows = split(edit.text);
    const same = nearest(rows, p.line - top + 1, p.code);
    if (same) return top + shift + same - 1;
    return rows.length - 1 === height(edit) ? p.line + shift : 0;
  }

  function edited(m, event) {
    const before = own(m.path);
    if (event.isFlush) {
      settle(m.path, m.model.getLinesContent(), split(m.saved));
      Object.assign(m, { ids: [], saved: m.model.getValue(), savedId: version(m), history: new Map() });
      track(m);
      report(m.path, before);
      return persist();
    }
    if (!before.length && !m.history.size) return;
    const old = new Map(before.map((p) => [p, p.line]));
    const rows = event.isUndoing || event.isRedoing ? m.history.get(version(m)) || [] : [];
    const next = new Map(rows.filter(([p]) => !dropped.has(p)));
    m.marked
      .map((p, i) => ({ p, range: m.model.getDecorationRange(m.ids[i]) }))
      .filter(({ p, range }) => range && old.has(p) && !next.has(p))
      // Of two points on one line the first in the text stays.
      .sort((a, b) => a.range.startLineNumber - b.range.startLineNumber || a.range.startColumn - b.range.startColumn)
      .forEach(({ p, range }) => next.set(p, follow(p, range, event.changes)));
    const taken = new Set();
    for (const [p, line] of next) {
      if (!line || taken.has(line)) next.delete(p);
      taken.add(line);
    }
    apply(m.path, next);
    for (const p of next.keys()) p.lost = false;
    track(m);
    report(m.path, before, old);
  }

  function apply(path, next) {
    for (const p of own(path)) if (!next.has(p)) points.splice(points.indexOf(p), 1);
    for (const [p, line] of next) {
      p.line = line;
      if (!points.includes(p)) points.push(p);
    }
  }

  function report(path, before, old) {
    const now = own(path);
    if (now.length !== before.length || now.some((p) => !before.includes(p))) changed();
    else if (now.length && (!old || now.some((p) => p.line !== old.get(p)))) moved();
  }

  /** The whole text was replaced. A point whose code is gone keeps its line and the code to look for. */
  function settle(path, lines, old) {
    for (const p of own(path)) {
      if (!old && lines[p.line - 1]?.trim() === p.code) continue;
      const line = (old && !p.lost && locate(old, lines, p.line)) || nearest(lines, p.line, p.code);
      p.lost = !line;
      p.line = line || Math.min(p.line, lines.length);
    }
    unique(path);
  }

  /** The points of the saved text: an unsaved edit neither moves nor deletes them. */
  function stored(m) {
    if (version(m) === m.savedId) return own(m.path).map((p) => [p, p.line]);
    const rows = (m.history.get(m.savedId) || []).filter(([p]) => !dropped.has(p));
    const known = new Set(rows.map(([p]) => p));
    const added = own(m.path).filter((p) => !known.has(p));
    if (!added.length) return rows;
    const from = m.model.getLinesContent(),
      to = split(m.saved);
    return rows.concat(added.map((p) => [p, locate(from, to, p.line)]).filter(([, line]) => line));
  }

  const storedAll = () => [
    ...points.filter((p) => !modules.has(p.path)).map((p) => [p, p.line]),
    ...[...modules.values()].flatMap(stored),
  ];

  function persist() {
    const texts = new Map();
    const rows = storedAll().map(([p, line]) => {
      const m = modules.get(p.path);
      let { code } = p;
      if (m && !p.lost) {
        if (!texts.has(m)) texts.set(m, split(m.saved));
        code = texts.get(m)[line - 1]?.trim() ?? "";
      }
      return { path: p.path, line, condition: p.condition, enabled: p.enabled, code, base: p.base };
    });
    const text = JSON.stringify(rows);
    if (text === lastSaved) return;
    lastSaved = text;
    save(rows);
  }

  function attach(t) {
    const m = { path: t.path, model: t.model, saved: t.model.getValue(), savedId: t.model.getAlternativeVersionId(),
      ids: [], marked: [], history: new Map() };
    modules.set(m.path, m);
    if (baseTexts && !baseTexts.has(m.path)) baseTexts.set(m.path, m.saved);
    m.model.onDidChangeContent((event) => edited(m, event));
    m.model.onWillDispose(() => detach(m));
    if (!own(m.path).length) return;
    settle(m.path, m.model.getLinesContent());
    track(m);
    moved();
    persist();
  }

  function detach(m) {
    if (modules.get(m.path) !== m) return;
    const before = own(m.path);
    if (version(m) !== m.savedId) {
      const next = new Map(stored(m));
      const lines = split(m.saved);
      apply(m.path, next);
      for (const [p, line] of next) if (!p.lost) p.code = lines[line - 1]?.trim() ?? "";
      unique(m.path);
    }
    modules.delete(m.path);
    report(m.path, before);
    persist();
  }

  function saved(t, text) {
    const m = modules.get(t.path);
    if (m?.model !== t.model) return;
    Object.assign(m, { saved: text, savedId: version(m) });
    persist();
  }

  /** Points were added, removed or changed by the user. */
  function update() {
    for (const m of modules.values()) track(m);
    persist();
  }

  function remove(i) {
    dropped.add(points[i]);
    points.splice(i, 1);
  }

  /** Files changed outside the editor. Open modules are reloaded by their tabs. */
  async function sourcesChanged(affected) {
    const paths = new Set(points.map((p) => p.path).filter((path) => !modules.has(path) && affected(path)));
    for (const path of paths) {
      let doc;
      try {
        doc = await api("document", path);
      } catch {
        continue; // The module is deleted or its project is offline.
      }
      if (modules.has(path)) continue;
      const before = own(path);
      settle(path, split(doc.text));
      report(path, before);
    }
    if (paths.size) persist();
  }

  function load(rows) {
    points.push(...rows);
    lastSaved = JSON.stringify(rows);
    for (const m of modules.values()) {
      settle(m.path, m.model.getLinesContent());
      track(m);
    }
    return sourcesChanged(() => true);
  }

  const texts = () => new Map([...modules.values()].map((m) => [m.path, m.saved]));

  /** The base has the saved modules: a session starts, or the base was updated during it. */
  function begin() {
    baseTexts = texts();
    const lines = new Map(storedAll());
    for (const p of points) p.base = lines.get(p) || 0;
    persist();
  }

  function resume() {
    baseTexts ??= texts();
  }

  function end() {
    if (!baseTexts && points.every((p) => p.base === undefined)) return;
    baseTexts = undefined;
    for (const p of points) delete p.base;
    persist();
  }

  /** The line in the base, or 0 for code that the base does not have yet. */
  function baseLine(p) {
    if (p.base === undefined) {
      const m = modules.get(p.path),
        text = baseTexts?.get(p.path);
      p.base = m && text !== undefined ? locate(m.model.getLinesContent(), split(text), p.line) : p.line;
    }
    return p.base;
  }

  /** What 1C receives. */
  function wire() {
    const rows = new Map();
    for (const p of points) {
      const line = baseLine(p),
        key = p.path + ":" + line;
      if (line && !rows.has(key)) rows.set(key, { path: p.path, line, condition: p.condition, enabled: p.enabled });
    }
    return [...rows.values()];
  }

  /** The editor line for a line reported by 1C. */
  function shown({ path, line }) {
    const m = modules.get(path),
      text = baseTexts?.get(path);
    if (!m || text === undefined || text === m.model.getValue()) return line;
    return locate(split(text), m.model.getLinesContent(), line) || Math.min(line, m.model.getLineCount());
  }

  return { points, attach, saved, update, remove, sourcesChanged, load, begin, resume, end, baseLine, wire, shown };
};
