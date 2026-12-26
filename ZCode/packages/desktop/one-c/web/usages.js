window.usageSearch = (() => {
  const list = $("usageList"), message = $("usageStatus"), stop = $("usageStop"), repeat = $("usageRepeat");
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
    if (node.kind === "Form") return {...body, member:node.label, form:node.label};
    if (node.ref && ["Attribute", "TabularSection"].includes(node.kind))
      return {...body, member:node.label, ref:node.ref};
  }

  function category(row) {
    if (row.kind === "запрос") return "Запросы";
    if (row.path.endsWith("/Ext/Rights.xml")) return "Права";
    if (row.path.endsWith("/Ext/Form.xml")) return "Формы";
    return row.method ? "Код" : "Метаданные";
  }
  function render(report) {
    const groups = new Map(["Код", "Запросы", "Формы", "Метаданные", "Права"].map(name => [name, []]));
    for (const row of report.results) {
      groups.get(category(row)).push(row);
    }
    for (const [name, rows] of groups) {
      if (!rows.length) continue;
      const group = document.createElement("details");
      group.open = true;
      const title = document.createElement("summary");
      title.textContent = name + " · " + rows.length;
      group.append(title);
      for (const row of rows) {
        const item = document.createElement("button");
        const path = projects.displayPath(row.path);
        const kind = row.kind + (row.mentions ? " × " + row.mentions : "");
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
        group.append(item);
      }
      list.append(group);
    }
    const count = report.hasMore ? "Показаны первые " + report.results.length + " из " + report.total :
      report.total ? "Найдено мест — " + report.total : "Использований не найдено";
    message.textContent = count + " · Проверено файлов — " + report.files +
      (report.unreadTotal ? " · Не удалось прочитать — " + report.unreadTotal : "");
    message.title = (report.unread || []).join("\n");
  }

  function cancel() {
    if (!pending) return;
    const searchId = pending;
    pending = null;
    stop.hidden = true;
    repeat.disabled = false;
    message.textContent = "Поиск остановлен";
    projects.post({searchId, stop:true}, "usages").catch(err => status(err.message, true));
  }
  async function search(body) {
    cancel();
    const searchId = crypto.randomUUID();
    pending = searchId;
    last = body;
    list.replaceChildren();
    $("usageTarget").textContent = body.method || [body.fqn, body.member].filter(Boolean).join(".");
    message.textContent = "Поиск в сохранённых файлах…";
    message.title = "";
    stop.hidden = false;
    repeat.disabled = true;
    panelDock.show("usages");
    try {
      let request = {...body, searchId, wait:0};
      while (pending === searchId) {
        const report = await projects.post({...request, limit:1000}, "usages");
        if (pending !== searchId) return;
        if (report.state === "done") return render(report);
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
    const body = target(node || await bslContext.usageTarget());
    if (body) return search(body);
    status("Поставьте курсор на имя метода или объекта.", true);
  }
  stop.onclick = cancel;
  repeat.onclick = () => search(last);
  $("usageClose").onclick = () => {
    cancel();
    panelDock.show("usages", false);
  };
  return {start, target};
})();
