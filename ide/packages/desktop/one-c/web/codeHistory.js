// The places in the code that the user left, for the commands "back" and "forward".
window.codeHistory = (() => {
  const limit = 50, near = 10;
  // A project and its extensions share a list: F12 goes from one to the other.
  const lists = new Map(), watched = new WeakSet();
  let landing, // The place where a tab has just opened. The jump to a line that follows replaces it.
    travel, // The place that "back" or "forward" is opening.
    typed = 0, // Counts the input in all fields.
    turn = 0, // A new number drops the presses that still wait in the queue.
    queue = Promise.resolve();

  function listOf(path) {
    const project = projects.forPath(path)?.project, id = project?.owner || project?.id;
    if (!lists.has(id)) lists.set(id, { items: [], index: -1 });
    return lists.get(id);
  }
  const belongs = (place, t) => !!t && place?.path === t.path && place.mode === t.mode;

  function forget({ model, id }) {
    if (model && !model.isDisposed()) model.deltaDecorations([id], []);
  }
  /** While the module is open its model moves the place together with the code. */
  function put(place, model, line, column) {
    const old = place.model === model ? [place.id] : [];
    if (!old.length) forget(place);
    line = Math.min(line, model.getLineCount());
    const [id] = model.deltaDecorations(old, [{
      range: new monaco.Range(line, column, line, column),
      options: { stickiness: monaco.editor.TrackedRangeStickiness.NeverGrowsWhenTypingAtEdges },
    }]);
    Object.assign(place, { model, id, line, column, text: model.getLineContent(line) });
  }
  /** Another text came without edits: a line that has moved is found when no other line is the same. */
  function restore(places, model) {
    if (!places.length) return;
    const lines = model.getLinesContent();
    for (const place of places) {
      const { text, column } = place, found = lines.indexOf(text);
      const moved = text.trim() && lines[place.line - 1] !== text && found >= 0 && found === lines.lastIndexOf(text);
      put(place, model, moved ? found + 1 : place.line, column);
    }
  }
  function watch(list, model) {
    if (watched.has(model)) return;
    watched.add(model);
    model.onWillDispose(() => {
      for (const place of list.items) if (place.model === model) {
        delete place.model;
        delete place.id;
      }
    });
    model.onDidChangeContent(e => {
      const places = list.items.filter(place => place.model === model);
      if (e.isFlush) return restore(places, model);
      for (const place of places) {
        const { startLineNumber: line, startColumn: column } = model.getDecorationRange(place.id);
        Object.assign(place, { line, column, text: model.getLineContent(line) });
      }
    });
  }
  function add(list, t, { lineNumber, column }) {
    const place = { path: t.path, mode: t.mode, n: t.n };
    put(place, t.model, lineNumber, column);
    list.items.splice(list.index + 1).forEach(forget);
    list.items.push(place);
    if (list.items.length > limit) forget(list.items.shift());
    list.index = list.items.length - 1;
    return place;
  }

  /** A tab with a text has opened in the editor. */
  function opened(t) {
    const list = listOf(t.path);
    restore(list.items.filter(place => belongs(place, t) && place.model !== t.model), t.model);
    watch(list, t.model);
    landing = undefined;
    if (belongs(travel, t)) return;
    const place = list.items[list.index], at = editor.getPosition();
    if (belongs(place, t) && Math.abs(place.line - at.lineNumber) <= near) return put(place, t.model, at.lineNumber, at.column);
    const added = landing = add(list, t, at);
    setTimeout(() => { if (landing === added) landing = undefined; });
  }

  function moved({ position: at, source, reason }) {
    const { ContentFlush, Undo, Redo } = monaco.editor.CursorChangeReason;
    if (travel || !active || source === "restoreState" || reason === ContentFlush) return;
    const model = editor.getModel(), list = listOf(active.path), place = list.items[list.index];
    if (place?.model !== model) return;
    // Typing and the keys of the cursor move the current place. A click, a command or an undo far away makes a new one.
    const jump = (["api", "mouse"].includes(source) || [Undo, Redo].includes(reason)) && Math.abs(at.lineNumber - place.line) > near;
    if (jump && place !== landing) add(list, active, at);
    else put(place, model, at.lineNumber, at.column);
    landing = undefined;
  }

  const covered = () => !!document.querySelector("dialog[open], .tabPopup:not([hidden])");
  /** Returns a check that the user is still where he was and has done nothing. */
  function watchUser() {
    const state = () => [treeRequest, typed, $("gitDiff").hidden, editor.getModel()?.id,
      editor.getModel()?.getVersionId(), editor.getSelection()].join();
    const before = state();
    return () => state() === before && !covered();
  }

  /** Returns true when the place is shown, false when its module is deleted, nothing when the user stays or leaves. */
  async function visit(place) {
    travel = undefined;
    const waiting = watchUser(), before = typed;
    let tab = tabs.find(t => belongs(place, t));
    if (!tab) {
      // The tree can still have a module whose file is already deleted.
      const data = await api(place.mode === "xml" ? "text" : "document", place.path).catch(() => null);
      if (!waiting()) return;
      if (data === null || data.missing) return false;
      const node = await resolveFileNode(place.path) || place.n;
      if (!waiting()) return;
      travel = place;
      tab = await show(node, place.mode);
    } else {
      travel = place;
      if (tab !== active || !$("gitDiff").hidden) await activate(tab, true);
    }
    if (!tab || active !== tab) return;
    if (!tab.ready) return false;
    const { line, column } = place, focused = document.activeElement;
    jumpLine(Math.min(line, tab.model.getLineCount()), column);
    // The module is already on the screen, but the user has gone on to another field.
    if (typed !== before || covered() || !$("gitDiff").hidden) focused.focus();
    put(place, tab.model, line, column);
    return true;
  }
  async function step(delta) {
    const path = active?.path || configuration?.path;
    if (!path) return;
    const list = listOf(path), { items, index } = list;
    // From a card or a form "back" returns to the last place in the code.
    const inCode = belongs(items[index], active) && $("gitDiff").hidden;
    for (let i = delta < 0 && !inCode ? index : index + delta; items[i]; i += delta) {
      const shown = await visit(items[i]);
      if (shown) list.index = i;
      if (shown === undefined) ++turn;
      if (shown !== false) return;
    }
  }
  function go(delta) {
    tabBar.dismiss();
    const current = turn;
    queue = queue.then(() => current === turn && step(delta)).catch(e => status(e.message, true)).finally(() => { travel = undefined; });
  }

  /** The window and the documents of the frames in it. */
  function listen(target) {
    target.addEventListener("input", () => { ++typed; }, true);
    // The side buttons of the mouse. The browser would leave the page.
    target.addEventListener("mouseup", e => {
      if (e.button !== 3 && e.button !== 4) return;
      e.preventDefault();
      if (!document.querySelector("dialog[open]")) go(e.button === 3 ? -1 : 1);
    }, true);
  }
  listen(window);

  return { opened, moved, go, listen };
})();
