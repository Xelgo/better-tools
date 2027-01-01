// У preview-core общее состояние выделения, поэтому каждой вкладке нужен свой документ.
window.dcsEditor = (() => {
  const source = (t) => t.changes.schema ?? t.schema;
  function prepare(t, data) {
    if (typeof data.schema !== "string") throw Error(tr("Макет не содержит схему компоновки данных"));
    const { schema, support, supportId, revision } = data;
    Object.assign(t, { schema, support, supportId, revision, changes: {} });
  }

  function setSource(t, value) {
    t.changes = value === t.schema ? {} : { schema: value };
    mark(t);
  }

  function commit(t, edit) {
    if (!edit || edit.error) return edit;
    if (t.saving || !t.support || !tabs.includes(t)) return null;
    const before = source(t);
    const { start, end, text, id } = edit;
    if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end < start ||
        end > before.length || typeof text !== "string") return { error: tr("Неверная правка СКД") };
    const after = before.slice(0, start) + text + before.slice(end);
    if (before !== after) {
      if (!t.grouping) {
        t.history.push(before);
        const limit = Math.max(2, Math.min(60, Math.floor(16_000_000 / before.length)));
        if (t.history.length > limit) t.history.splice(0, t.history.length - limit);
      }
      t.redo.length = 0;
      setSource(t, after);
    }
    return { source: after, id };
  }

  function query(t, area, value, options) {
    const input = area.ownerDocument.createElement("textarea");
    input.className = "dcs-host-query";
    input.setAttribute("aria-label", tr("Запрос набора данных"));
    input.spellcheck = false;
    input.readOnly = options.readOnly;
    input.value = value || "";
    area.append(input);
    if (options.readOnly) return {};
    // Разбор всей схемы выполняется при выходе из поля или сохранении, не на каждой клавише.
    let previous = input.value;
    function settle() {
      if (previous === input.value) return true;
      const before = source(t);
      const result = options.onChange(input.value);
      if (result?.source == null) {
        status(result?.error || tr("Не удалось изменить запрос"), true);
        return false;
      }
      previous = input.value;
      t.pendingQuery = null;
      // Автозаполнение и изменение текста должны отменяться одним действием.
      t.grouping = source(t) !== before;
      try {
        options.onSettle?.();
      } finally {
        t.grouping = false;
        mark(t);
      }
      return true;
    }
    input.oninput = () => {
      t.pendingQuery = previous !== input.value ? settle : null;
      mark(t);
    };
    input.onblur = settle;
    return {
      async openBuilder() {
        if (!settle()) return;
        const base = source(t);
        await window.editorReady;
        if (!input.isConnected || active !== t) return;
        queryEditor.openSchema(input.value, (built) => {
          if (active !== t || t.saving || !input.isConnected || source(t) !== base) return false;
          input.value = built;
          return settle();
        });
      },
    };
  }

  function draw(t) {
    const frame = t.dcsFrame;
    const core = frame.contentWindow.DcsPreview;
    const host = frame.contentDocument.getElementById("form-preview");
    const result = core?.parse(source(t));
    if (!result?.model) {
      host.textContent = result?.error || tr("Не удалось загрузить редактор СКД");
      return;
    }
    dcsVariants.install(t, source, edit => {
      const result = commit(t, edit);
      if (result?.error) throw Error(result.error);
      if (result) draw(t);
    });
    function apply(compute) {
      const { model } = core.parse(source(t));
      return model ? commit(t, compute(model)) : null;
    }
    core.render(result.model, host, {
      windowTitle: t.title,
      queryEditor: (area, value, options) => query(t, area, value, options),
      onSchemaEdit: t.support ? apply : null,
      onPropertyEdit: t.support ? (id, prop, value) =>
        apply(model => core.schemaEdit(model, { op: "set", id, prop, value })) : null,
    });
  }

  function flush(t) {
    t.dcsFrame?.contentDocument?.activeElement?.blur();
    return !t.pendingQuery || t.pendingQuery();
  }

  function history(t, redo) {
    if (!flush(t)) return;
    const stack = redo ? t.redo : t.history;
    if (!stack.length) return;
    (redo ? t.history : t.redo).push(source(t));
    setSource(t, stack.pop());
    draw(t);
  }

  function render(t) {
    const pane = $("dcs");
    for (const frame of pane.children) frame.hidden = frame !== t.dcsFrame;
    if (t.dcsFrame) return;
    const frame = document.createElement("iframe");
    t.dcsFrame = frame;
    frame.title = tr("Схема компоновки данных");
    frame.style.cssText = "width:100%;height:100%;border:0";
    frame.onload = () => {
      if (!frame.isConnected) return;
      keyLayout.frame(frame.contentWindow, { textHistory: true });
      frame.contentDocument.addEventListener("keydown", (e) => {
        if (active !== t) return;
        ideSettings.dispatch(e);
        if (e.defaultPrevented || !(e.ctrlKey || e.metaKey)) return;
        if (["KeyZ", "KeyY"].includes(e.code) && !e.target.matches("input,textarea,[contenteditable]")) {
          e.preventDefault();
          window.historyStep(e.shiftKey || e.code === "KeyY");
        }
      }, true);
      frame.contentDocument.addEventListener("keyup", ideSettings.released, true);
      codeHistory.listen(frame.contentDocument);
      draw(t);
    };
    // Содержимое макета передаётся парсеру как строка и никогда не вставляется в HTML.
    frame.srcdoc = frameSource();
    pane.append(frame);
  }
  function frameSource() {
    return `<!doctype html><html lang="${document.documentElement.lang}"><head>
      <meta charset="utf-8">
      <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'self' 'unsafe-inline'; script-src 'self'">
      <link rel="stylesheet" href="/dcs/core.min.css">
      </head><body><div id="form-preview" style="height:100%"></div>
      <script src="/dcs/core.min.js"></script></body></html>`;
  }
  function refreshSupport(t) {
    if (t.dcsFrame?.contentWindow.DcsPreview && !t.pendingQuery) draw(t);
  }
  return { prepare, render, history, flush, refreshSupport, frameSource };
})();
