// The panel owns one snapshot. Stopping or superseding it also closes the reader's connection.
window.moduleSearch = (() => {
  const panel = $("searchPanel"), form = $("moduleSearch"), query = $("wsQuery");
  const scope = $("searchScope"), history = $("searchHistory"), list = $("wsHits");
  const progress = $("searchProgress"), stop = $("searchStop");
  const groups = new Map(), recent = [];
  const replace = createModuleReplace(moduleGroup);
  let request, snapshot, current, git = {};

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
      opened = tabs.filter(t => t.mode === "bsl").map(t => t.path);
      if (!opened.length) throw Error("Откройте модуль");
      targets = targets.filter(p => opened.some(path => projects.forPath(path) === p));
    } else if (area !== "all") {
      targets = targets.filter(p => p.cfg.path === configuration?.path);
      if (area === "object") {
        const path = selected?.path || selected?.owner;
        const project = targets[0];
        if (!project || !path || projects.forPath(path) !== project) throw Error("Выберите объект в навигаторе");
        const object = moduleInfo.objectPath(path, project);
        if (project.project.kind !== "external")
          folder = object === project.cfg.path ? project.project.prefix + "Ext/" : object.slice(0, -4) + "/";
      }
    }
    if (!targets.length && (area !== "all" || !projects.nodes.length)) throw Error("Нет доступных проектов");
    return { query: query.value, caseSensitive: $("wsCase").checked, wholeWord: $("searchWord").checked,
      limit: 1000, projects: targets.map(p => p.cfg.path), folder, opened };
  }

  function includes(path) {
    return snapshot && /\.bsl$/i.test(path) && path.startsWith(snapshot.folder) &&
      snapshot.projects.includes(projects.forPath(path)?.cfg?.path) &&
      (!snapshot.opened || snapshot.opened.includes(path));
  }

  function drafts() {
    replace.drafts(includes);
  }

  function changed(path) {
    if (includes(path)) $("searchStale").hidden = false;
  }

  function sync(changes) {
    const before = git;
    git = changes.git;
    if (!snapshot) return;
    for (const path of changes.paths) changed(path);
    for (const address of snapshot.projects) {
      const p = projects.forPath(address);
      const root = p?.project.gitRoot;
      // tree_stamps reports HEAD, index and logs/HEAD. Staging alone does not affect the search.
      const checkout = root && before[root] && git[root] && before[root].split(" ")[0] !== git[root].split(" ")[0];
      if (changes.reset || changes.roots.includes(p?.workspaceId) || checkout) $("searchStale").hidden = false;
    }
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
      history.add(new Option([r.query, label, r.word && "Слово целиком", r.exact && "Регистр"].filter(Boolean).join(" · ")));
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

  function group(parent, key, label, glyph) {
    if (!groups.has(key)) {
      const branch = document.createElement("details"), heading = document.createElement("summary");
      branch.open = true;
      branch.dataset.key = key;
      heading.innerHTML = glyph + esc(label);
      heading.title = key;
      branch.append(heading);
      const next = [...parent.children].find(child => child.dataset.key > key);
      parent.insertBefore(branch, next || null);
      groups.set(key, branch);
    }
    return groups.get(key);
  }

  function projectGroup(p) {
    return group(list, p.workspaceId, p.label, nodeIcon(p.type, "projectIcon"));
  }

  function moduleGroup(path) {
    if (!projects.forPath(path)?.cfg) return;
    let module = groups.get(path);
    if (!module) {
      const info = moduleInfo.describe(path), p = info.project;
      const project = projectGroup(p);
      const object = group(project, info.object, info.objectName, nodeIcon({ kind: info.kind || "Object" }));
      module = group(object, path, info.moduleName, nodeIcon("bsl"));
    }
    return module;
  }

  function append(hit) {
    const path = hit.modulePath;
    const module = moduleGroup(path);
    if (!module) return;
    const button = document.createElement("button");
    const pos = hit.line + ":" + hit.column;
    button.title = path + " · " + pos;
    button.innerHTML = "<small>" + pos + "</small><span>" + esc(hit.before.trimStart()) +
      "<mark>" + esc(hit.match) + "</mark>" + esc(hit.after) + "</span>";
    button.onclick = () => navigate(button, hit);
    module.append(button);
    replace.add(button, hit);
  }

  async function navigate(button, hit) {
    current?.removeAttribute("aria-current");
    current = button;
    current.setAttribute("aria-current", "true");
    for (let group = button.closest("details"); group !== list; group = group.parentElement) group.open = true;
    button.scrollIntoView({ block: "nearest" });
    const path = hit.modulePath;
    try {
      const node = await resolveFileNode(path);
      if (current !== button) return;
      const project = projects.forPath(path);
      if (!project?.cfg) return status("Проект отключён", true);
      const tab = await show(node || { kind: "bsl", label: path, path, workspaceId: project.workspaceId }, "bsl");
      if (current !== button || !tab || active !== tab) return;
      if (!tab.ready || tab.revision?.startsWith("missing:")) {
        changed(path);
        return status("Не удалось открыть файл модуля. Повторите поиск.", true);
      }
      jumpLine(hit.line, hit.column);
      const range = new monaco.Range(hit.line, hit.column, hit.line, hit.column + hit.match.length);
      if (tab.model.getValueInRange(range) === hit.match) {
        editor.setSelection(range);
        editor.revealRangeInCenter(range);
      } else if (!tab.dirty) changed(path);
    } catch (error) {
      status(error.message, true);
    }
  }
  function move(step) {
    const buttons = [...list.querySelectorAll("button")];
    const start = current ? buttons.indexOf(current) : step > 0 ? -1 : 0;
    buttons.at((start + step) % buttons.length)?.click();
  }
  $("searchNext").onclick = () => move(1);
  $("searchPrevious").onclick = () => move(-1);
  list.onkeydown = event => {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    const rows = [...list.querySelectorAll("summary, button")].filter(row => row.getClientRects().length);
    rows[rows.indexOf(event.target) + (event.key === "ArrowDown" ? 1 : -1)]?.focus();
  };
  $("closeSearch").onclick = () => panelDock.show(panel.id, false);
  stop.onclick = () => request?.abort();

  async function read(body, signal, update) {
    const response = await fetch("/api/search", {
      method: "POST", headers: { "Content-Type": "application/json", "X-1C-Editor": "1" },
      body: JSON.stringify(body), signal,
    });
    if (!response.ok) throw Error((await response.json()).error);
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let rest = "";
    while (!signal.aborted) {
      const { done, value } = await reader.read();
      if (done) throw Error("Поиск прерван");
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
    current = null;
    groups.clear();
    list.replaceChildren();
    list.scrollTop = 0;
    $("searchNext").disabled = $("searchPrevious").disabled = $("searchStale").hidden = true;
    progress.textContent = "Идёт поиск…";
    stop.hidden = false;
    let count = 0;
    let note = "Проверены не все модули. Замена затронет только найденные совпадения.\n";
    const failed = [];
    function incomplete(p) {
      if (!p) return;
      failed.push(p.label);
      projectGroup(p).firstElementChild.append(" — Не удалось проверить полностью");
    }
    try {
      remember(snapshot);
      const texts = replace.start(includes);
      drafts();
      if (scope.value === "all") for (const p of projects.nodes) if (p.error) incomplete(p);
      await read({ ...snapshot, drafts: texts }, job.signal, batch => {
        if (batch.failed) incomplete(projects.forPath(batch.failed));
        replace.unavailable(batch.binaries);
        for (const hit of batch.results) append(hit);
        count += batch.results.length;
        $("searchNext").disabled = $("searchPrevious").disabled = !count;
        const found = batch.truncated ? "Показаны первые 1000 совпадений. Остальные не будут заменены" : "Совпадений — " + count;
        if (batch.truncated) note = found + ".\n";
        else if (batch.done && !failed.length && !batch.skipped) note = "";
        progress.textContent = [!batch.done && "Идёт поиск…", found, "Проверено модулей — " + batch.checked,
          batch.unavailable && "Без исходного текста — " + batch.unavailable,
          batch.skipped && "Не удалось прочитать — " + batch.skipped,
          failed.length && "Не удалось проверить полностью — " + failed.join(", ")].filter(Boolean).join(" · ");
      });
    } catch (error) {
      if (job === request) progress.textContent = error.message;
    } finally {
      if (job === request) {
        if (job.signal.aborted) progress.textContent = "Поиск остановлен · Совпадений — " + count;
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
  return { open, openReplace, changed, drafts, sync };
})();
