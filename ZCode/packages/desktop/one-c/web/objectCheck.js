// Saved metadata has its own reports. A form can be checked separately or as part of its owner.
window.createObjectCheck = function createObjectCheck(showProblems, refresh) {
  const results = new Map();
  const progress = $("objectProgress"), stop = $("stopObjectCheck");
  const title = "Проверить объект";
  let job;

  function available(n) {
    return n?.kind === "Configuration" || (n?.path?.endsWith(".xml") &&
      (n.top || isForm(n) && pathOf(n).some(p => p.top)));
  }
  function ownerPath(path) {
    const project = projects.forPath(path);
    if (!project) return;
    const {prefix} = project.project;
    const [folder, file] = path.slice(prefix.length).split("/");
    return file && prefix + folder + "/" + file.replace(/\.xml$/, "") + ".xml";
  }
  function formPath(path) {
    const match = /^(.+\/Forms\/[^/]+)\/Ext\//.exec(path);
    return match ? match[1] + ".xml" : path;
  }
  function item(row, owner) {
    const severity = {error: 1, warning: 2, stale: 3}[row.severity];
    const kind = ["", "Ошибка", "Предупреждение", "Изменено"][severity];
    const prefix = owner && owner.kind + "." + owner.label;
    const place = row.element?.startsWith(prefix) ? row.element.slice(prefix.length).replace(/^[.:] ?/, "") : row.element;
    const message = [kind, place, row.message].filter(Boolean).join(" · ");
    return {...row, severity, message, ...problemRules.classify(row.code, severity),
      search: (message + " " + row.code + " " + row.path).toLowerCase(), metadata: true};
  }
  function replace(n, project, rows) {
    const object = ownerPath(n.path);
    const previous = results.get(object);
    const owner = n.top ? n : pathOf(n).find(p => p.top);
    const objectName = (project.schema.kinds[owner.kind] || owner.kind) + "." + owner.label;
    const report = {project, object, kind: owner.kind, objectName, path: object,
      moduleName: "Проверка объекта", metadata: true, items: []};
    if (!n.top && previous)
      report.items = previous.items.filter(r => formPath(r.path) !== n.path);
    for (const row of rows) report.items.push(item({...row, path: project.project.prefix + row.path}, owner));
    results.set(object, report);
  }
  function changed(path, draft = false) {
    const object = ownerPath(path);
    if (!object) return;
    if (job?.object === object && !draft) job.changed = true;
    const report = results.get(object);
    if (!report) return;
    const target = formPath(path);
    const scope = target.includes("/Forms/") ? target : object;
    if (!draft) report.items = scope === object ? [] : report.items.filter(r => formPath(r.path) !== scope);
    if (report.items.some(r => r.code === "stale" && r.path === scope)) return;
    report.items.push(item({path: scope, code: "stale", severity: "stale", message: "После изменения не проверено"}));
    refresh();
  }
  function forget(id) {
    if (job?.project.workspaceId === id) job.controller.abort();
    for (const [key, report] of results)
      if (report.project.workspaceId === id) results.delete(key);
    refresh();
  }

  async function read(n, signal) {
    const fqn = pathOf(n).filter(p => p.top || isForm(p)).map(p => p.kind + "." + p.label).join(".");
    const rows = [];
    let offset = 0;
    do {
      const page = await projects.post({path: n.path, fqn, ide: true, offset, limit: 1000}, "check-object", signal);
      rows.push(...page.findings);
      offset = page.nextOffset;
    } while (offset != null);
    return rows;
  }
  stop.onclick = () => job?.controller.abort();
  async function run(n) {
    if (job) return status("Уже идёт проверка объекта");
    const project = projects.forPath(n.path);
    projects.focus(n);
    const all = n === project.cfg;
    const list = [];
    if (all) walkTree(project.children, p => {
      if (p.top && available(p)) list.push(p);
    });
    else list.push(n);
    const controller = new AbortController();
    job = {project, controller};
    const {signal} = controller;
    let count = 0, done = 0, failed = 0, failure, drafts = false;
    progress.parentNode.hidden = false;
    stop.hidden = !all;
    showProblems(true);
    try {
      for (const target of list) {
        progress.textContent = "Проверено " + done + " из " + list.length + " · " + target.label;
        job.object = ownerPath(target.path);
        job.changed = false;
        try {
          const rows = await read(target, signal);
          if (signal.aborted) break;
          replace(target, project, rows);
          count += rows.length;
          const draft = tabs.find(t => t.dirty && ownerPath(t.path) === job.object &&
            (target.top || formPath(t.path) === target.path || t.path === job.object));
          drafts ||= !!draft;
          if (job.changed) changed(target.path);
          else if (draft) changed(draft.path, true);
        } catch (error) {
          if (signal.aborted) break;
          failed++;
          failure ??= target.label + " · " + error.message;
        }
        done++;
      }
    } finally {
      job = null;
      stop.hidden = true;
      const result = count ? "Замечаний " + count : "Замечаний нет";
      progress.textContent = n.label + " · " + (signal.aborted ? "Остановлено" : failed ? "Не проверено " + failed : result) +
        (all ? " · Проверено " + (done - failed) + " из " + list.length : "") +
        (drafts ? " · Несохранённые изменения не проверены" : "") + (failure ? " · " + failure : "");
      status(progress.textContent, !!failed, false);
      refresh();
    }
  }
  async function navigate(row) {
    const path = row.path;
    const project = projects.forPath(path);
    const file = row.module ? project.project.prefix + row.module : path;
    const node = await resolveFileNode(file);
    if (row.code === "missing-file" && !row.ref || row.code === "unread") {
      const owner = await resolveFileNode(ownerPath(path));
      if (owner) locate(owner);
      return status(row.message, true, false);
    }
    const form = node?.kind === "xml" && isForm(node.parent);
    if (row.module || row.code === "xml" || row.code === "structure" || !node ||
        (!form && !available(node) && node.kind !== "Template")) {
      const source = node || {path: file, label: file.split("/").at(-1), workspaceId: project.workspaceId};
      const t = await show(source, row.module ? "bsl" : "xml");
      if (t?.ready && t === active) jumpLine(row.moduleLine || row.line || 1);
      return;
    }
    locate(form ? node.parent : node);
    const t = await show(form ? node.parent : node, form ? "form" : "object");
    if (!t?.ready || t !== active || !row.ref) return;
    let ref = row.ref;
    while (ref && !t.byId.has(ref)) ref = ref.slice(0, Math.max(0, ref.lastIndexOf(".")));
    if (!ref) return;
    selectItem(t, ref);
    const field = t.byId.get(ref).props.find(p => row.ref === p.id || row.ref.startsWith(p.id + "."));
    const el = field && $("palette").querySelector('[data-property="' + CSS.escape(field.id) + '"]');
    if (el) {
      el.closest("details").open = true;
      el.scrollIntoView({block: "nearest"});
      el.querySelector("input,select,textarea,button")?.focus();
    }
  }
  return {available, run, title, results, navigate, changed, forget};
};
