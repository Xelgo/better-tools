window.usageSearch = (() => {
  const list = $("usageList"), message = $("usageStatus"), stop = $("usageStop"), repeat = $("usageRepeat");
  let pending, last, summary, stale, git = {};
  const scope = new Set(), groups = new Map();

  function target(node) {
    if (!node) return;
    if (node.module) {
      const {project} = projects.forPath(node.module.path);
      return {projectId:project.id, modulePath:node.module.path.slice(project.prefix.length), method:node.method};
    }
    const owner = pathOf(node).find(n => n.top);
    if (!owner?.path) return;
    const body = {projectId:owner.workspaceId, fqn:owner.kind + "." + owner.label};
    if (node === owner) return body;
    if (node.kind === "Form") return {...body, member:node.label};
    if (node.ref && ["Attribute", "TabularSection"].includes(node.kind))
      return {...body, member:node.label, ref:node.ref};
  }

  function included(path) {
    return /\.(bsl|xml)$/i.test(path) && scope.has(projects.forPath(path));
  }
  function drafts() {
    if (!summary) return;
    message.textContent = [stale && "Результаты устарели", tabs.some(t => t.dirty && included(t.path)) &&
      "Несохранённые правки не учтены", summary].filter(Boolean).join(" · ");
  }
  function changed(path) {
    if (path && !included(path)) return;
    stale = true;
    drafts();
  }
  function sync(changes) {
    const before = git;
    git = changes.git;
    if (!last || stale) return;
    if (changes.reset || changes.paths.some(included)) return changed();
    for (const p of scope) {
      const root = p.project.gitRoot;
      if (changes.roots.includes(p.workspaceId) || (root && before[root] && git[root] &&
          before[root].split(" ")[0] !== git[root].split(" ")[0])) return changed();
    }
  }

  function render(report, searchId, offset) {
    for (const name of ["Код", "Запросы", "Формы", "Метаданные", "Права", "Возможно"]) {
      if (!report.groups[name] || groups.has(name)) continue;
      const group = document.createElement("details");
      group.open = true;
      const title = document.createElement("summary");
      title.textContent = name + " · " + report.groups[name];
      group.append(title);
      groups.set(name, group);
      list.append(group);
    }
    for (const row of report.results) {
      const item = document.createElement("button");
      const path = projects.displayPath(row.path);
      const kind = (row.note || row.kind) + (row.mentions ? " × " + row.mentions : "");
      for (const value of [path, row.method || row.element || "", row.line, kind, row.text]) {
        const cell = document.createElement("span");
        cell.textContent = value;
        item.append(cell);
      }
      item.title = [path, row.note, row.text].filter(Boolean).join("\n");
      item.onclick = () => {
        list.querySelector(".current")?.classList.remove("current");
        item.classList.add("current");
        return attributeRemoval.visit(row);
      };
      groups.get(row.group).append(item);
    }
    if (report.hasMore) {
      const more = document.createElement("button");
      more.textContent = "Показать ещё";
      more.onclick = () => {
        more.remove();
        return search(last, searchId, report.nextOffset);
      };
      list.append(more);
    }
    const count = report.hasMore ? "Показаны первые " + (offset + report.results.length) + " из " + report.total :
      report.total ? "Найдено мест — " + report.total : "";
    const method = report.declared === false ? "Метода нет в сохранённом файле" :
      report.platformEvent ? "Метод вызывает платформа" : "";
    summary = [method, count || (!method && "Использований не найдено"),
      "Проверено сохранённых файлов BSL и XML — " + report.files,
      report.unreadTotal && "Не удалось прочитать — " + report.unreadTotal, !report.total && report.excluded]
      .filter(Boolean).join(" · ");
    drafts();
    message.title = (report.unread || []).join("\n");
  }

  function stopSearch(searchId) {
    projects.post({searchId, stop:true}, "usages").catch(err => status(err.message, true));
  }
  function cancel() {
    if (!pending) return;
    const searchId = pending;
    pending = null;
    summary = "";
    stop.hidden = true;
    repeat.disabled = false;
    message.textContent = "Поиск остановлен";
    stopSearch(searchId);
  }
  async function search(body, searchId = crypto.randomUUID(), offset = 0) {
    cancel();
    pending = searchId;
    last = body;
    summary = "";
    if (!offset) {
      stale = false;
      groups.clear();
      list.replaceChildren();
      scope.clear();
      const owner = projects.nodes.find(p => p.workspaceId === body.projectId)?.project.owner || body.projectId;
      for (const p of projects.nodes) if ((p.project.owner || p.workspaceId) === owner) scope.add(p);
    }
    $("usageTarget").textContent = body.method || [body.fqn, body.member].filter(Boolean).join(".");
    message.textContent = "Поиск в сохранённых файлах…";
    message.title = "";
    stop.hidden = false;
    repeat.disabled = true;
    panelDock.show("usages");
    try {
      let request = offset ? {searchId, offset} : {...body, searchId, wait:0};
      while (pending === searchId) {
        const report = await projects.post({...request, limit:1000}, "usages");
        if (pending !== searchId) {
          // Stop may have reached the reader before the initial request was registered.
          if (request.wait === 0 && report.state === "running") stopSearch(searchId);
          return;
        }
        if (report.state === "done") return render(report, searchId, offset);
        message.textContent = report.files ? "Проверено файлов — " + report.scanned + " из " + report.files :
          "Составляем список файлов…";
        request = {searchId, wait:1};
      }
    } catch (err) {
      if (pending === searchId) message.textContent = err.message;
    } finally {
      if (pending === searchId) {
        pending = null;
        stop.hidden = true;
        repeat.disabled = false;
      }
    }
  }
  async function start(node) {
    node ||= await bslContext.usageTarget();
    const body = target(node);
    if (body) return search(body);
    status(node ? "Для этого элемента поиска нет." : "Поставьте курсор на имя метода или объекта.", true);
  }
  stop.onclick = cancel;
  repeat.onclick = () => search(last);
  $("usageClose").onclick = () => {
    cancel();
    panelDock.show("usages", false);
  };
  return {start, target, drafts, changed, sync};
})();
