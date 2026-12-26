// The panel owns one snapshot. Stopping or superseding it also closes the reader's connection.
window.moduleSearch = (() => {
  const panel = $("searchPanel"), form = $("moduleSearch"), query = $("wsQuery");
  const scope = $("searchScope"), history = $("searchHistory"), list = $("wsHits");
  const progress = $("searchProgress"), stop = $("searchStop");
  const results = searchResults.create(panel, list, "search", includes);
  const replace = createModuleReplace(results.fileGroup);
  const recent = [];
  let request, snapshot;

  function open(project) {
    if (project) {
      projects.focus(project);
      scope.value = "project";
    } else if (editor?.hasTextFocus()) {
      const selection = editor.getSelection();
      if (!selection.isEmpty() && selection.startLineNumber === selection.endLineNumber &&
          selection.endColumn - selection.startColumn <= query.maxLength)
        query.value = editor.getModel().getValueInRange(selection);
    }
    panelDock.show(panel.id);
    query.focus();
    query.select();
  }

  function options() {
    const area = scope.value;
    let targets = projects.nodes.filter(p => p.cfg && !p.error);
    let folder = "", opened;
    if (area === "open") {
      opened = tabs.map(t => t.mode === "bsl" ? t.path : t.n.deferred?.module).filter(Boolean);
      if (!opened.length) throw Error(tr("Откройте модуль"));
      targets = targets.filter(p => opened.some(path => projects.forPath(path) === p));
    } else if (area !== "all") {
      targets = targets.filter(p => p.cfg.path === configuration?.path);
      if (area === "object") {
        const path = selected?.path || selected?.owner;
        const project = targets[0];
        if (!project || !path || projects.forPath(path) !== project) throw Error(tr("Выберите объект в навигаторе"));
        const object = moduleInfo.objectPath(path, project);
        if (project.project.kind !== "external")
          folder = object === project.cfg.path ? project.project.prefix + "Ext/" : object.slice(0, -4) + "/";
      }
    }
    if (!targets.length && (area !== "all" || !projects.nodes.length)) throw Error(tr("Нет доступных проектов"));
    return { query: query.value, caseSensitive: $("wsCase").checked, wholeWord: $("searchWord").checked,
      limit: 1000, projects: targets.map(p => p.cfg.path), folder, opened };
  }

  function includes(path) {
    return /\.bsl$/i.test(path) && path.startsWith(snapshot.folder) &&
      (!snapshot.opened || snapshot.opened.includes(path));
  }

  function remember(body) {
    const item = { query: body.query, area: scope.value, word: body.wholeWord, exact: body.caseSensitive };
    const index = recent.findIndex(r => r.query === item.query && r.area === item.area &&
      r.word === item.word && r.exact === item.exact);
    if (index >= 0) recent.splice(index, 1);
    recent.unshift(item);
    if (recent.length > 10) recent.pop();
    history.length = 1;
    for (const r of recent) {
      const label = scope.querySelector('[value="' + r.area + '"]').textContent;
      history.add(new Option([r.query, label, r.word && tr("Слово целиком"), r.exact && tr("Регистр")].filter(Boolean).join(" · ")));
    }
    history.disabled = false;
  }
  history.onchange = () => {
    const item = recent[history.selectedIndex - 1];
    if (!item) return;
    history.selectedIndex = 0;
    query.value = item.query;
    scope.value = item.area;
    $("wsCase").checked = item.exact;
    $("searchWord").checked = item.word;
    form.requestSubmit();
  };

  function append(hit) {
    const button = results.append(hit, "<span>" + esc(hit.before.trimStart()) + "<mark>" + esc(hit.match) +
      "</mark>" + esc(hit.after) + "</span>");
    if (button) replace.add(button, hit);
  }

  $("closeSearch").onclick = () => panelDock.show(panel.id, false);
  stop.onclick = () => request?.abort();

  async function read(body, signal, update) {
    const response = await apiFetch("search", {
      method: "POST", headers: { "Content-Type": "application/json", "X-1C-Editor": "1" },
      body: JSON.stringify(body), signal,
    });
    if (!response.ok) throw Error((await response.json()).error);
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let rest = "";
    while (!signal.aborted) {
      const { done, value } = await reader.read();
      if (done) throw Error(tr("Поиск прерван"));
      const lines = (rest + value).split("\n");
      rest = lines.pop();
      for (const line of lines) {
        if (signal.aborted) return;
        const batch = JSON.parse(line);
        if (batch.error) throw Error(batch.error);
        update(batch);
        if (batch.done) return;
        // Even buffered network packets must leave time for painting and the stop button.
        if (batch.results.length) await new Promise(resolve => setTimeout(resolve, 0));
      }
    }
  }

  form.onsubmit = async event => {
    event.preventDefault();
    const warning = $("searchError");
    try {
      snapshot = options();
    } catch (error) {
      warning.textContent = error.message;
      warning.hidden = false;
      return;
    }
    warning.hidden = true;
    request?.abort();
    const job = new AbortController();
    request = job;
    results.reset(snapshot.projects);
    progress.textContent = tr("Идёт поиск…");
    stop.hidden = false;
    let count = 0;
    let note = tr("Проверены не все модули. Замена затронет только найденные совпадения.\n");
    const failed = [];
    function incomplete(p) {
      if (!p) return;
      failed.push(p.label);
      results.projectGroup(p).firstElementChild.append(tr(" — Не удалось проверить полностью"));
    }
    try {
      remember(snapshot);
      const texts = replace.start(results.includes);
      drafts();
      if (scope.value === "all") for (const p of projects.nodes) if (p.error) incomplete(p);
      await read({ ...snapshot, drafts: texts }, job.signal, batch => {
        if (batch.failed) incomplete(projects.forPath(batch.failed));
        replace.unavailable(batch.binaries);
        for (const hit of batch.results) append(hit);
        count += batch.results.length;
        const found = batch.truncated ? tr("Показаны первые 1000 совпадений. Остальные не будут заменены") : tr("Совпадений — {count}", { count: (count) + "" });
        if (batch.truncated) note = found + ".\n";
        else if (batch.done && !failed.length && !batch.skipped) note = "";
        progress.textContent = [!batch.done && tr("Идёт поиск…"), found, tr("Проверено модулей — {checked}", { checked: (batch.checked) + "" }),
          batch.unavailable && tr("Без исходного текста — {unavailable}", { unavailable: (batch.unavailable) + "" }),
          batch.skipped && tr("Не удалось прочитать — {skipped}", { skipped: (batch.skipped) + "" }),
          failed.length && tr("Не удалось проверить полностью — {value}", { value: (failed.join(", ")) + "" })].filter(Boolean).join(" · ");
      });
    } catch (error) {
      if (job === request) progress.textContent = error.message;
    } finally {
      if (job === request) {
        if (job.signal.aborted) progress.textContent = tr("Поиск остановлен · Совпадений — {count}", { count: (count) + "" });
        stop.hidden = true;
        request = null;
        replace.finish(note);
      }
    }
  };
  function openReplace() {
    open();
    replace.show(true);
  }
  function drafts() {
    replace.drafts(results.includes);
  }
  const { changed, sync } = results;
  return { open, openReplace, changed, drafts, sync };
})();
