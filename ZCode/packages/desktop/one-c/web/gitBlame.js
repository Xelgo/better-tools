// Only the active document owns a request. A background tab remembers just the switch.
window.gitBlame = (() => {
  let session;
  const draft = "Не зафиксировано";
  const date = new Intl.DateTimeFormat("ru", { dateStyle: "short" });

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
      label: "Кто менял строки",
      contextMenuGroupId: "navigation",
      precondition: "editorLangId == bsl || editorLangId == xml",
      run() {
        active.blame = !active.blame;
        changed();
      },
    });
    instance.onDidChangeModel(changed);
  }

  function annotate(tab) {
    const { model } = tab;
    const gutter = $("blame"), info = $("blameStatus");
    const { id: project, prefix } = projects.forPath(tab.path).project;
    const path = tab.path.slice(prefix.length);
    const tip = document.createElement("div");
    tip.id = "blameTip";
    tip.hidden = true;
    document.body.append(tip);
    let timer, request, stamp, lines, hiding;

    function current() {
      const line = lines?.[editor.getPosition()?.lineNumber];
      info.textContent = info.title = line?.hash
        ? [line.name, line.date, line.message.split("\n", 1)[0]].join(", ")
        : line ? draft : "";
    }

    function draw() {
      if (!lines) return;
      tip.hidden = true;
      const rows = document.createDocumentFragment();
      const height = editor.getOption(monaco.editor.EditorOption.lineHeight);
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
          if (previous !== line) row.textContent = line.hash ? line.date + "  " + line.name : draft;
          rows.append(row);
          previous = line;
        }
      }
      gutter.replaceChildren(rows);
    }

    function hover(event) {
      const row = event.target;
      const line = lines?.[row.dataset.line];
      if (!line) return;
      clearTimeout(hiding);
      tip.textContent = line.hash
        ? line.name + " <" + line.email + "> · " + line.date + "\n" + line.hash + "\n\n" + line.message
        : draft;
      if (line.hash) {
        const actions = document.createElement("div");
        const open = document.createElement("button"), copy = document.createElement("button");
        open.textContent = "Открыть коммит";
        open.onclick = () => gitTools.select(project, null, "show", line.hash);
        copy.textContent = "Скопировать хеш";
        copy.onclick = async () => {
          try {
            await navigator.clipboard.writeText(line.hash);
            copy.textContent = "Хеш скопирован";
          } catch {
            status("Не удалось скопировать хеш.", true);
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
      stamp = result.stamp;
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

    async function read(check = false) {
      request = new AbortController();
      const { signal } = request;
      try {
        const body = { project, path, op: check ? "blameHead" : "blame" };
        if (!check) {
          if (model.getLineCount() > 100001 || model.getValueLength() > 8388608)
            throw Error("Файл слишком большой для просмотра истории строк.");
          body.text = model.getValue();
        }
        const result = await projects.post(body, "git", signal);
        if (signal.aborted) return;
        if (check && stamp !== result.stamp) return refresh();
        if (!check) show(result);
        // External commits need not touch the file or generate a source change event.
        timer = setTimeout(() => read(true), 3000);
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
      lines = undefined;
      gutter.replaceChildren();
      tip.hidden = true;
      info.textContent = info.title = "Чтение истории…";
      timer = setTimeout(() => read(), 350);
    }

    const subscriptions = [
      editor.onDidChangeModelContent(refresh),
      editor.onDidChangeCursorPosition(current),
      editor.onDidScrollChange(draw),
      editor.onDidLayoutChange(draw),
      editor.onDidContentSizeChange(draw),
    ];
    gutter.onmouseover = hover;
    tip.onmouseenter = () => clearTimeout(hiding);
    gutter.onmouseleave = tip.onmouseleave = () => {
      hiding = setTimeout(() => { tip.hidden = true; }, 200);
    };
    gutter.onwheel = e => editor.setScrollTop(editor.getScrollTop() + e.deltaY);
    gutter.hidden = info.hidden = false;
    timer = setTimeout(() => read(), 0);
    return {
      tab, refresh,
      dispose() {
        request?.abort();
        clearTimeout(timer);
        clearTimeout(hiding);
        for (const listener of subscriptions) listener.dispose();
        gutter.onmouseover = gutter.onmouseleave = gutter.onwheel = null;
        gutter.hidden = info.hidden = true;
        gutter.replaceChildren();
        tip.remove();
      },
    };
  }

  return { install, changed, saved(tab) { if (session?.tab === tab) session.refresh(); } };
})();
