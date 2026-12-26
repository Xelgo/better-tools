// Only the active document owns a request. A background tab remembers just the switch.
window.gitBlame = (() => {
  let session, stamps = {};
  const draft = tr("Не зафиксировано");
  const date = new Intl.DateTimeFormat(document.documentElement.lang, { dateStyle: "short" });

  function changed() {
    session?.dispose();
    session = undefined;
    if (active?.blame && active.model === editor?.getModel() && $("gitDiff").hidden) {
      session = annotate(active);
    }
  }

  function install(instance) {
    instance.addAction({
      id: "one-c.blame",
      label: tr("Кто менял строки"),
      contextMenuGroupId: "navigation",
      precondition: "editorLangId == bsl || editorLangId == xml",
      run() {
        const { project } = projects.forPath(active.path);
        if (!project.gitRoot) return status(tr("Проект \"{label}\" не подключён к Git.", { label: (project.label) + "" }), true, false);
        active.blame = !active.blame;
        changed();
      },
    });
    instance.onDidChangeModel(changed);
  }

  // A commit or a checkout need not touch the open file.
  function sync(next) {
    const root = session?.root, before = stamps[root];
    stamps = next;
    if (session && stamps[root] !== before) session.refresh();
  }

  function annotate(tab) {
    const { model } = tab;
    const gutter = $("blame"), info = $("blameStatus");
    const { id: project, prefix, gitRoot: root } = projects.forPath(tab.path).project;
    const path = tab.path.slice(prefix.length);
    const tip = document.createElement("div");
    tip.id = "blameTip";
    tip.hidden = true;
    document.body.append(tip);
    let timer, request, lines, hoverTimer;

    function current() {
      const line = lines?.[editor.getPosition()?.lineNumber];
      info.textContent = info.title = line?.hash
        ? [line.name, line.date, line.message.split("\n", 1)[0]].join(", ")
        : line ? draft : "";
    }

    function draw() {
      if (!lines) return;
      clearTimeout(hoverTimer);
      tip.hidden = true;
      const rows = document.createDocumentFragment();
      const height = editor.getOption(monaco.editor.EditorOption.lineHeight);
      const narrow = gutter.clientWidth < 130;
      let previous;
      for (const range of editor.getVisibleRanges()) {
        for (let i = range.startLineNumber; i <= range.endLineNumber; i++) {
          const line = lines[i];
          if (!line) continue;
          const row = document.createElement("div");
          row.dataset.line = i;
          row.style.top = editor.getTopForLineNumber(i) - editor.getScrollTop() + "px";
          row.style.height = row.style.lineHeight = height + "px";
          row.style.setProperty("--shade", line.shade);
          if (previous !== line) {
            const label = narrow ? line.date?.slice(0, 5) : line.date;
            row.textContent = line.hash ? label + "  " + line.name : draft;
          }
          rows.append(row);
          previous = line;
        }
      }
      gutter.replaceChildren(rows);
    }

    function hover(row) {
      const line = lines?.[row.dataset.line];
      if (!line) return;
      tip.textContent = line.hash
        ? line.name + " <" + line.email + "> · " + line.date + "\n" + line.hash + "\n\n" + line.message
        : draft;
      if (line.hash) {
        const actions = document.createElement("div");
        const open = document.createElement("button"), copy = document.createElement("button");
        open.textContent = tr("Открыть коммит");
        open.onclick = () => gitTools.showCommit(project, line.hash);
        copy.textContent = tr("Скопировать хеш");
        copy.onclick = async () => {
          try {
            await navigator.clipboard.writeText(line.hash);
            copy.textContent = tr("Хеш скопирован");
          } catch {
            status(tr("Не удалось скопировать хеш."), true);
          }
        };
        actions.append(open, copy);
        tip.append(actions);
      }
      tip.hidden = false;
      const box = row.getBoundingClientRect();
      tip.style.left = Math.min(box.right, innerWidth - tip.offsetWidth - 8) + "px";
      tip.style.top = Math.min(Math.max(8, box.top), innerHeight - tip.offsetHeight - 8) + "px";
    }

    function show(result) {
      lines = new Array(model.getLineCount() + 1);
      const uncommitted = { shade: "0%" };
      for (const [start, count, hash] of result.ranges) {
        const line = result.commits[hash] || uncommitted;
        if (hash && !line.hash) {
          line.hash = hash;
          line.date = date.format(line.time * 1000);
          const days = Math.max(0, (Date.now() / 1000 - line.time) / 86400);
          line.shade = 3 + 10 / (1 + days / 60) + "%";
        }
        lines.fill(line, start, start + count);
      }
      draw();
      current();
    }

    async function read() {
      request = new AbortController();
      const { signal } = request;
      try {
        if (model.getLineCount() > 100001 || model.getValueLength() > 8388608)
          throw Error(tr("Файл слишком большой для просмотра истории строк."));
        const result = await projects.post({ project, path, op: "blame", text: model.getValue() }, "git", signal);
        if (!signal.aborted) show(result);
      } catch (error) {
        if (signal.aborted) return;
        tab.blame = false;
        changed();
        status(error.message, true, false);
      }
    }

    function refresh() {
      request?.abort();
      clearTimeout(timer);
      timer = setTimeout(read, 350);
    }

    function edited() {
      lines = undefined;
      gutter.replaceChildren();
      tip.hidden = true;
      info.textContent = info.title = tr("Чтение истории…");
      refresh();
    }

    const subscriptions = [
      editor.onDidChangeModelContent(edited),
      editor.onDidChangeCursorPosition(current),
      editor.onDidScrollChange(draw),
      editor.onDidLayoutChange(draw),
      editor.onDidContentSizeChange(draw),
    ];
    // Cross neighbouring lines on the way to a button without changing its commit.
    gutter.onmouseover = ({ target }) => {
      clearTimeout(hoverTimer);
      if (tip.hidden) hover(target);
      else hoverTimer = setTimeout(() => hover(target), 180);
    };
    tip.onmouseenter = () => clearTimeout(hoverTimer);
    gutter.onmouseleave = tip.onmouseleave = () => {
      clearTimeout(hoverTimer);
      hoverTimer = setTimeout(() => { tip.hidden = true; }, 200);
    };
    gutter.onwheel = e => editor.setScrollTop(editor.getScrollTop() + e.deltaY);
    gutter.hidden = info.hidden = false;
    info.textContent = info.title = tr("Чтение истории…");
    timer = setTimeout(read, 0);
    return {
      root, refresh,
      dispose() {
        request?.abort();
        clearTimeout(timer);
        clearTimeout(hoverTimer);
        for (const listener of subscriptions) listener.dispose();
        gutter.onmouseover = gutter.onmouseleave = gutter.onwheel = null;
        gutter.hidden = info.hidden = true;
        gutter.replaceChildren();
        tip.remove();
      },
    };
  }

  return { install, changed, sync };
})();
