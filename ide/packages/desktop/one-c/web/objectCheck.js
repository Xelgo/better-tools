// Saved metadata has its own reports. A form can be checked separately or as part of its owner.
window.createObjectCheck = function createObjectCheck(showProblems, refresh) {
  const results = new Map();
  const progress = $("objectProgress"), stop = $("stopObjectCheck");
  const title = tr("Проверить объект");
  let job;

  function available(n) {
    return n?.kind === "Configuration" || (n?.path?.endsWith(".xml") &&
      (n.top || isForm(n) && pathOf(n).some(p => p.top)));
  }
  function ownerPath(path) {
    const project = projects.forPath(path);
    if (!project) return;
    if (path === project.cfg?.path) return path;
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
    const kind = ["", tr("Ошибка"), tr("Предупреждение"), tr("Изменено")][severity];
    const prefix = owner && owner.kind + "." + owner.label;
    const place = row.element?.startsWith(prefix) ? row.element.slice(prefix.length).replace(/^[.:] ?/, "") : row.element;
    const message = [kind, place, row.message].filter(Boolean).join(" · ");
    return {...row, severity, message, ...problemRules.classify(row.code, severity),
      search: (message + " " + row.code + " " + row.path).toLowerCase(), metadata: true};
  }
  function replace(n, project, rows, schemaRevisions) {
    const object = ownerPath(n.path);
    const previous = results.get(object);
    const owner = n.top || n === project.cfg ? n : pathOf(n).find(p => p.top);
    const objectName = (tr(project.schema.kinds[owner.kind]) || owner.kind) + "." + owner.label;
    const report = {project, object, kind: owner.kind, objectName, path: object,
      moduleName: tr("Проверка объекта"), metadata: true, items: []};
    if (!n.top && n !== project.cfg && previous) {
      report.items = previous.items.filter(r => formPath(r.path) !== n.path);
      report.schemas = previous.schemas;
    } else if (schemaRevisions) {
      report.schemas = new Map(Object.entries(schemaRevisions).map(([rel, rev]) => [project.project.prefix + rel, rev]));
    }
    for (const row of rows) report.items.push(item({...row, path: project.project.prefix + row.path}, owner));
    results.set(object, report);
    return report;
  }
  function scopeOf(path) {
    return path.includes("/Forms/") ? formPath(path) : ownerPath(path);
  }
  function markStale(report, path, draft = false) {
    const existing = report.items.find(r => r.code === "stale" && r.path === path);
    if (existing) {
      if (!draft) existing.draft = false;
      return false;
    }
    report.items.push(item({path, draft, code: "stale", severity: "stale", message: tr("Проверено до изменения")}));
    return true;
  }
  function drafts(report) {
    report.items = report.items.filter(r => !r.draft);
    let found = false;
    for (const tab of tabs) {
      if (!tab.dirty || ownerPath(tab.path) !== report.object) continue;
      markStale(report, scopeOf(tab.path), true);
      found = true;
    }
    return found;
  }
  function draftChanged(path) {
    const report = results.get(ownerPath(path));
    if (!report) return;
    drafts(report);
    refresh();
  }
  // A file watcher may notify us of our own save after a new check has already read that version.
  function outdated(report, path, revision) {
    return !revision || report.schemas?.get(path) !== revision;
  }
  function changed(paths, reset = () => false, schemaRevisions) {
    let redraw = false;
    // 一批文件变化只重绘一次。配置树重建后，已删除对象的旧结果不能再用于跳转。
    for (const project of projects.nodes) {
      if (!project.cfg || !(reset(project) || paths.has(project.cfg.path))) continue;
      // The configuration has a report of its own, it is not among the objects of the tree.
      const owners = new Set([project.cfg.path]);
      walkTree(project.children, n => { if (n.top) owners.add(n.path); });
      if (job?.project === project) {
        job.owners = owners;
        job.reset ||= reset(project);
      }
      for (const [key, report] of results) {
        if (report.project !== project) continue;
        if (!owners.has(key)) {
          results.delete(key);
          redraw = true;
        } else if (reset(project) && markStale(report, key)) redraw = true;
      }
    }
    for (const path of paths) {
      const object = ownerPath(path);
      if (!object) continue;
      const revision = schemaRevisions?.get(path);
      if (job && projects.forPath(path) === job.project) {
        if (!revision) job.changed.add(object);
        else {
          if (!job.schemas.has(object)) job.schemas.set(object, new Map());
          job.schemas.get(object).set(path, revision);
        }
      }
      const report = results.get(object);
      if (report && outdated(report, path, revision) && markStale(report, scopeOf(path))) redraw = true;
    }
    if (redraw) refresh();
  }
  function forgetProject(id) {
    if (job?.project.workspaceId === id) job.controller.abort();
    for (const [key, report] of results)
      if (report.project.workspaceId === id) results.delete(key);
    refresh();
  }

  async function* read(path, list, signal) {
    const targets = list.map(n => n.kind === "Configuration" ? n.kind :
      pathOf(n).filter(p => p.top || isForm(p)).map(p => p.kind + "." + p.label).join("."));
    const response = await apiFetch("check-object", {
      method: "POST", signal,
      headers: {"Content-Type": "application/json", "X-1C-Editor": "1"},
      body: JSON.stringify({path, targets, ide: true}),
    });
    if (!response.ok) throw Error((await response.json()).error);
    let pending = "";
    for await (const chunk of response.body.pipeThrough(new TextDecoderStream())) {
      const lines = (pending + chunk).split("\n");
      pending = lines.pop();
      for (const line of lines) yield JSON.parse(line);
    }
  }
  stop.onclick = () => job?.controller.abort();
  async function run(n) {
    if (job) return status(tr("Уже идёт проверка объекта"));
    const project = projects.forPath(n.path);
    projects.focus(n);
    const all = n === project.cfg;
    const list = [];
    if (all) walkTree(project.children, p => {
      if (p.top && available(p)) list.push(p);
    });
    else list.push(n);
    // 扩展的语言检查属于项目本身，不应增加已检查的元数据对象数。
    const total = list.length;
    if (project.project.kind === "extension") list.unshift(project.cfg);
    const controller = new AbortController();
    job = {project, controller, changed: new Set(), schemas: new Map()};
    const {signal} = controller;
    let count = 0, done = 0, checked = 0, failed = 0, failure, skipped = false, timer;
    progress.parentNode.hidden = false;
    stop.hidden = !all;
    showProblems(true);
    function update() {
      progress.textContent = tr("Проверено {done} из {length} · {value}", { done: (checked) + "", length: (total) + "", value: (list[done]?.label || n.label) + "" });
    }
    update();
    try {
      for await (const result of read(n.path, list, signal)) {
        if (signal.aborted) break;
        const target = list[done];
        const object = ownerPath(target.path);
        if (result.error || job.owners && !job.owners.has(object)) {
          failed++;
          failure ??= target.label + " · " + (result.error || tr("Объект удалён"));
        } else {
          const report = replace(target, project, result.findings, result.schemaRevisions);
          if (target !== project.cfg) checked++;
          count += result.findings.length;
          if (drafts(report)) skipped = true;
          const events = job.schemas.get(object);
          if (job.reset || job.changed.has(object) || events && [...events].some(([path, rev]) => outdated(report, path, rev)))
            markStale(report, object);
        }
        done++;
        if (!timer) timer = setTimeout(() => {
          timer = null;
          update();
          refresh();
        }, 1000);
      }
      if (!signal.aborted && done < list.length) throw Error(tr("Проверка прервана"));
    } catch (error) {
      if (!signal.aborted) {
        failed += list.length - done;
        done = list.length;
        failure = error.message;
      }
    } finally {
      clearTimeout(timer);
      job = null;
      stop.hidden = true;
      const clean = all ? tr("Ошибок нет") : isForm(n) ? tr("Форма проверена, ошибок нет") : tr("Объект и его формы проверены, ошибок нет");
      const result = count ? tr("Замечаний {count}", { count: (count) + "" }) : clean;
      progress.textContent = n.label + " · " + (signal.aborted ? tr("Остановлено") : failed ? tr("Не проверено {failed}", { failed: (failed) + "" }) : result) +
        (all && total ? tr(" · Проверено {done} из {length}", { done: (checked) + "", length: (total) + "" }) : "") +
        (skipped ? tr(" · Несохранённые изменения не проверены") : "") + (failure ? " · " + failure : "");
      status(progress.textContent, !!failed, false);
      refresh();
    }
  }
  async function navigate(row) {
    const path = row.path;
    if (row.code === "language") return projects.offerLanguage(projects.forPath(path), row);
    const project = projects.forPath(path);
    const file = row.module ? project.project.prefix + row.module : path;
    const node = await resolveFileNode(file);
    if (row.code === "missing-file" && !row.ref || row.code === "unread") {
      const owner = await resolveFileNode(ownerPath(path));
      if (owner) await showInTree(owner);
      return status(row.message, true, false);
    }
    if (row.dcs && node?.kind === "dcs") {
      const t = await show(node, "dcs");
      if (t?.ready && t === active) dcsEditor.reveal(t, row.dcs);
      return;
    }
    const form = node?.kind === "xml" && isForm(node.parent);
    if (row.module || row.code === "xml" || row.code === "structure" || !node ||
        (!form && !available(node) && node.kind !== "Template")) {
      const source = node || {path: file, label: file.split("/").at(-1), workspaceId: project.workspaceId};
      const t = await show(source, row.module ? "bsl" : "xml");
      if (t?.ready && t === active) {
        await showInTree(node);
        if (t === active) jumpLine(row.moduleLine || row.line || 1);
      }
      return;
    }
    const t = await show(form ? node.parent : node, form ? "form" : "object");
    if (t?.ready && t === active) await showInTree(t.n);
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
  return {available, run, title, results, navigate, changed, draftChanged, forgetProject};
};
