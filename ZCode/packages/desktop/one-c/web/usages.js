window.usageSearch = (() => {
  const list = $("usageList"), message = $("usageProgress"), stop = $("usageStop"), repeat = $("usageRepeat");
  const results = searchResults.create($("usages"), list, "usage", path => /\.(bsl|xml)$/i.test(path));
  const groups = new Map();
  let pending, last;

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

  function render(report, searchId, offset) {
    for (const name of ["Код", tr.mark("Запросы"), "Формы", "Метаданные", "Права", tr.mark("Возможно")]) {
      if (!report.groups[name] || groups.has(name)) continue;
      const group = document.createElement("details");
      group.open = name !== "Возможно";
      const title = document.createElement("summary");
      title.textContent = tr(name) + " · " + report.groups[name];
      group.append(title);
      groups.set(name, group);
      list.append(group);
    }
    for (const row of report.results) {
      const kind = (row.note || row.kind) + (row.mentions ? " × " + row.mentions : "");
      const context = [row.method || row.element, kind].filter(Boolean).join(" · ");
      results.append({ ...row, modulePath: row.path },
        "<span>" + esc(context) + "</span><span>" + esc(row.text) + "</span>", groups.get(row.group));
    }
    if (report.hasMore) {
      const more = document.createElement("button");
      more.textContent = tr("Показать ещё");
      more.onclick = () => search(last, searchId, report.nextOffset, more);
      list.append(more);
    }
    const count = report.hasMore ? tr("Показаны первые {offset} из {total}", { offset: (offset + report.results.length) + "", total: (report.total) + "" }) :
      report.total ? tr("Найдено мест — {total}", { total: (report.total) + "" }) : "";
    const method = report.declared === false ? tr("Метода нет в сохранённом файле") :
      report.platformEvent ? tr("Метод вызывает платформа") : "";
    message.textContent = [method, count || (!method && tr("Использований не найдено")),
      tr("Проверено сохранённых файлов BSL и XML — {files}", { files: (report.files) + "" }),
      report.unreadTotal && tr("Не удалось прочитать — {unreadTotal}", { unreadTotal: (report.unreadTotal) + "" }), !report.total && report.excluded]
      .filter(Boolean).join(" · ");
    message.title = (report.unread || []).join("\n");
  }

  function stopSearch(searchId) {
    projects.post({searchId, stop:true}, "usages").catch(err => status(err.message, true));
  }
  function cancel() {
    if (!pending) return;
    const {searchId, more} = pending;
    pending = null;
    stop.hidden = true;
    repeat.disabled = false;
    message.textContent = tr("Поиск остановлен");
    if (more) more.disabled = false;
    else stopSearch(searchId);
  }
  async function search(body, searchId = crypto.randomUUID(), offset = 0, more) {
    cancel();
    const run = {searchId, more};
    pending = run;
    if (more) more.disabled = true;
    last = body;
    if (!offset) {
      groups.clear();
      const owner = projects.nodes.find(p => p.workspaceId === body.projectId)?.project.owner || body.projectId;
      const scope = projects.nodes.filter(p => p.cfg && (p.project.owner || p.workspaceId) === owner);
      results.reset(scope.map(p => p.cfg.path));
    }
    $("usageTarget").textContent = body.method || [body.fqn, body.member].filter(Boolean).join(".");
    message.textContent = tr("Поиск в сохранённых файлах…");
    message.title = "";
    stop.hidden = false;
    repeat.disabled = true;
    panelDock.show("usages");
    try {
      let request = offset ? {searchId, offset} : {...body, searchId, wait:0};
      while (pending === run) {
        const report = await projects.post({...request, limit:1000}, "usages");
        if (pending !== run) {
          // Stop may have reached the reader before the initial request was registered.
          if (request.wait === 0 && report.state === "running") stopSearch(searchId);
          return;
        }
        if (report.state === "done") {
          more?.remove();
          return render(report, searchId, offset);
        }
        message.textContent = report.files ? tr("Проверено файлов — {scanned} из {files}", { scanned: (report.scanned) + "", files: (report.files) + "" }) :
          tr("Составляем список файлов…");
        request = {searchId, wait:1};
      }
    } catch (err) {
      if (pending === run) message.textContent = err.message;
    } finally {
      if (pending === run) {
        pending = null;
        if (more) more.disabled = false;
        stop.hidden = true;
        repeat.disabled = false;
      }
    }
  }
  async function start(node) {
    node ||= await bslContext.usageTarget();
    const body = target(node);
    if (body) return search(body);
    status(node ? tr("Для этого элемента поиска нет.") : tr("Поставьте курсор на имя метода или объекта."), true);
  }
  stop.onclick = cancel;
  repeat.onclick = () => search(last);
  $("usageClose").onclick = () => {
    cancel();
    panelDock.show("usages", false);
  };
  const { changed, drafts, sync } = results;
  return { start, target, drafts, changed, sync };
})();
