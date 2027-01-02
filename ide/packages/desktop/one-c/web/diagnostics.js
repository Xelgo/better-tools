// One accepted report per qualified path. The draft supersedes any disk result.
window.bslDiagnostics = (() => {
  const panel = $("problems");
  const progress = $("projectProgress");
  const run = $("checkProject");
  const live = new Map();
  const reports = new Map();
  const checked = new Map();
  const counts = [0, 0];
  const view = window.createProblemView(reports, navigate, refresh);
  const metadataCounts = [0, 0];
  window.objectCheck = createObjectCheck(showProblems, () => {
    metadataCounts.fill(0);
    for (const report of objectCheck.results.values())
      for (const item of report.items) if (item.severity <= 2) metadataCounts[item.severity - 1]++;
    updateCounts();
    render();
  });
  let scan, background, redraw, context, selection, generation = 1;
  let additions = [];
  const errors = {
    starting: tr("Запуск сервера BSL…"),
    cancelled: tr("Запуск BSL Analyzer отменён."),
    missing: tr("Сервер BSL не найден или отключён"),
    unsupported: tr("Сервер не поддерживает запрос диагностики"),
    failed: tr("Сервер BSL недоступен"),
    noProject: tr("Выберите объект в навигаторе"),
    blocked: tr("Проверка отключена правилами поддержки"),
    disabled: tr("Проверки выключены в настройках модулей BSL."),
  };

  function markerData(d) {
    const { start, end } = d.range;
    return {
      code: String(d.code ?? ""),
      message: d.message,
      tags: d.tags,
      startLineNumber: start.line + 1,
      startColumn: start.character + 1,
      endLineNumber: end.line + 1,
      endColumn: end.character + 1,
    };
  }

  function editorMarker(d) {
    const { Error: errorLevel, Warning, Info, Hint } = monaco.MarkerSeverity;
    return {
      ...markerData(d),
      source: bslContext.engineName,
      severity: [errorLevel, Warning, Info, Hint][d.severity - 1] ?? errorLevel,
    };
  }

  function replace(path, items = []) {
    const markers = [];
    const previous = reports.get(path);
    if (previous) {
      additions = null;
      for (const item of previous.items) if (item.severity <= 2) counts[item.severity - 1]--;
      reports.delete(path);
    }
    const model = live.get(path)?.model;
    if (items.length) {
      const report = view.describe(path);
      report.items = items.map((d) => {
        const severity = [1, 2, 3, 4].includes(d.severity) ? d.severity : 1;
        const marker = markerData(d), { code } = marker;
        if (model) markers.push(editorMarker(d));
        if (severity <= 2) counts[severity - 1]++;
        return {
          ...marker,
          severity,
          ...problemRules.classify(code, severity),
          quickFix: d.quickFix,
          search: (
            code +
            " " +
            d.message +
            " " +
            marker.startLineNumber +
            ":" +
            marker.startColumn
          ).toLowerCase(),
        };
      });
      report.items.sort(
        (a, b) => a.startLineNumber - b.startLineNumber || a.startColumn - b.startColumn,
      );
      reports.set(path, report);
      if (!panel.hidden) additions?.push(report);
    }
    if (model && !model.isDisposed())
      monaco.editor.setModelMarkers(model, "bsl-analyzer", markers);
    updateCounts();
    if (!panel.hidden && !redraw) redraw = requestAnimationFrame(() => render(additions));
  }

  function updateCounts() {
    $("problemErrors").textContent = counts[0] + metadataCounts[0];
    $("problemWarnings").textContent = counts[1] + metadataCounts[1];
  }

  async function navigate(path, row) {
    try {
      if (row.metadata) return await objectCheck.navigate(row);
      const node = await resolveFileNode(path);
      const tab = await show(
        node || { kind: "bsl", label: path, path, workspaceId: projects.forPath(path).workspaceId },
        "bsl",
      );
      if (tab?.ready && active === tab) jumpLine(row.startLineNumber, row.startColumn);
    } catch (e) {
      status(e.message, true);
    }
  }

  function targets(includeDisabled = false) {
    return projects.nodes.filter(
      (p) =>
        p.cfg &&
        !p.data.delivery.locked &&
        !p.data.delivery.error &&
        (includeDisabled || !p.project.bslChecksDisabled) &&
        (view.scope() === "all" || p.cfg.path === configuration?.path),
    );
  }
  function render(appended) {
    if (redraw) cancelAnimationFrame(redraw);
    redraw = null;
    if (panel.hidden) return;
    const current = [...live.values()].filter(
      (e) => view.scope() === "all" || projects.forPath(e.path)?.cfg === configuration,
    );
    const empty = indexing() || (scan?.running
      ? tr("Идёт проверка…")
      : errors[context?.state] ||
        (current.some((e) => e.failed)
          ? tr("Не удалось проверить модуль")
          : current.some((e) => e.pending)
            ? tr("Идёт проверка…")
            : reports.size
              ? tr("Нет замечаний по заданным условиям")
              : !current.length && !scan
                ? tr("Откройте модуль или запустите проверку проекта")
                : tr("Нет замечаний для отображения")));
    view.render(empty, appended);
    additions = [];
  }
  function tools() {
    const details = $("bslDetails");
    if (!context) return;
    details.hidden = scan?.running || !["missing", "failed", "cancelled"].includes(context.state);
    if (!details.hidden) {
      details.textContent = bslContext.actionLabel(context.path);
      details.onclick = () => bslContext.details(context.path);
    }
    if (scan?.running || background?.running) {
      run.textContent = tr("Остановить");
      run.disabled = !!(scan?.running && scan.stop);
      if (!scan?.running) progress.textContent = tr("Проверено {done} из {total}",
        { done: String(background.done), total: String(background.total) });
      return;
    }
    run.textContent = view.scope() === "all" ? tr("Проверить все проекты") : tr("Проверить проект");
    run.disabled = context.state !== "ready";
    progress.textContent =
      indexing() || errors[context.state] || (scan?.key === context.key && scan.summary) || tr("Открытые модули");
  }
  function refresh() {
    if (panel.hidden) return;
    selection = selectionKey();
    const roots = targets();
    const empty = !configuration && view.scope() !== "all" ? "noProject" :
      !roots.length && targets(true).length ? "disabled" : "blocked";
    const key = roots.length ? roots.map((p) => p.workspaceId).join("/") : empty;
    if (key !== context?.key) {
      const next = (context = { key, path: roots[0]?.cfg.path, state: roots.length ? "starting" : empty });
      if (roots.length)
        bslContext.ensureStarted(roots[0].cfg.path).then((state) => {
          if (next !== context) return;
          next.state = state;
          tools();
          render();
        });
    }
    tools();
    render();
  }
  function selectionKey() {
    return [configuration?.path, selected?.path, selected?.owner, projects.nodes.length].join("|");
  }
  function selectionChanged() {
    if (!panel.hidden && selection !== selectionKey()) refresh();
  }
  function showProblems(show) {
    panel.hidden = !show;
    panelDock.refresh?.(panel.id);
    refresh();
  }
  $("closeProblems").onclick = () => showProblems(false);
  $("toggleProblems").onclick = () => showProblems(!panelDock.isActive(panel));

  // The live and disk queues share a small concurrency limit. Never put interactive
  // typing, completion or navigation behind a sweep of a popular common module.
  const openQueue = new Set(), diskQueue = new Set(), diskRequests = new Map();
  const tracking = new Set(), changedSources = new Map(), rebuilds = new Map();
  const reloading = new Set();
  function indexing() {
    return reloading.size && targets().some(root => reloading.has(root.workspaceId))
      ? tr("Индексация модулей и метаданных") : "";
  }
  let workers = 0, drainTimer, sourceTimer, finding = false;

  function schedule(paths = []) {
    for (const path of paths) {
      if (live.has(path)) {
        const entry = live.get(path);
        entry.request = null;
        entry.force = true;
        openQueue.add(path);
      } else {
        diskRequests.delete(path);
        if (!diskQueue.has(path)) {
          if (!background?.running) {
            background = { running: true, started: Date.now() / 1000, done: 0, total: 0, active: 0 };
            projects.processStarted();
          }
          diskQueue.add(path);
          background.total++;
        }
      }
    }
    if (paths.length) {
      if (background?.running) tools();
      clearTimeout(drainTimer);
      drainTimer = setTimeout(drain, 180);
    }
  }

  function drain() {
    while (workers < 3 && (openQueue.size || diskQueue.size)) {
      const queue = openQueue.size ? openQueue : diskQueue;
      const path = queue.values().next().value;
      queue.delete(path);
      const project = projects.forPath(path);
      if (!project || !tracking.has(project.workspaceId) || project.project.bslChecksDisabled) continue;
      const entry = live.get(path);
      if (entry?.typing) continue; // Its pending check will use the latest draft.
      if (!entry && queue === openQueue && !checked.has(path)) continue;
      if (!entry && !checked.has(path)) checked.set(path, { failed: 0 });
      workers++;
      const job = queue === diskQueue ? background : null;
      if (job) job.active++;
      const work = entry ? check(entry, true) : checkDisk(checked.get(path), path, job);
      // 并发启动检查，不阻塞当前队列；无论结果如何都要归还名额。
      void work.finally(() => {
        if (job) job.active--;
        workers--;
        drain();
      });
    }
    if (background?.running) {
      background.done = background.total - background.active - diskQueue.size;
      if (!diskQueue.size && !background.active) {
        background.running = false;
        background.ended = Date.now() / 1000;
        projects.processStarted();
      }
      tools();
    }
  }

  function changedSource(path, before = generation) {
    changedSources.set(path, before);
    clearTimeout(sourceTimer);
    sourceTimer = setTimeout(findCallers, 200);
  }

  async function findCallers() {
    if (finding) return;
    finding = true;
    try {
      while (changedSources.size) {
        const [path, before] = changedSources.entries().next().value;
        changedSources.delete(path);
        const id = projects.forPath(path)?.workspaceId;
        if (!tracking.has(id)) continue;
        // A notification for the previous save can race the next save and its editor timer.
        const entry = live.get(path);
        if (entry?.pending) {
          entry.saved = Math.max(entry.saved || 0, before);
          continue;
        }
        const reply = await bslContext.rpc({ action: "dependents", path });
        if (before === generation && tracking.has(id)) schedule(reply.paths);
      }
    } finally {
      finding = false;
    }
  }

  function saved(path) {
    const entry = live.get(path);
    if (!entry) return;
    // Ctrl+S may precede the 450 ms timer. Synchronize the declaration before its callers.
    if (entry.pending) entry.saved = generation;
    else if (tracking.has(projects.forPath(path)?.workspaceId)) changedSource(path);
  }

  async function check(entry, force = false, retry = false) {
    const { path, model } = entry;
    openQueue.delete(path);
    const version = model.getVersionId();
    const request = Symbol();
    entry.request = request;
    if (projects.forPath(path)?.project.bslChecksDisabled) {
      // After a profile change the new server still provides completion and navigation.
      void bslContext.ensureStarted(path);
      entry.pending = entry.failed = false;
      replace(path);
      return;
    }
    const current = () =>
      live.get(path) === entry && entry.request === request && model.getVersionId() === version;
    entry.pending = true;
    const state = await bslContext.ensureStarted(path, retry);
    if (!current()) return;
    if (retry && state === "ready" && context?.state === "failed" && context.path === projects.forPath(path)?.cfg.path) {
      context.state = state;
      tools();
    }
    const text = model.getValue();
    const initial = entry.tab.savedText;
    const before = generation;
    force ||= !!entry.force;
    entry.force = false;
    const reply =
      state === "ready"
        ? await bslContext.rpc({ action: "diagnostic", path, text, track: true, initial, force })
        : { state };
    // A later edit can supersede the report without undoing its change to the index.
    if (live.get(path) === entry && reply.paths && projects.forPath(path)) {
      tracking.add(projects.forPath(path).workspaceId);
      if (before === generation) schedule(reply.paths);
    }
    // 同名模块可能已经关闭并重新打开，须同时校验模型身份与编辑版本。
    if (!current()) return;
    entry.pending = false;
    if (reply.reason === "metadataReload") {
      reload(projects.forPath(path));
      return;
    }
    if (entry.saved) {
      changedSource(path, entry.saved);
      entry.saved = false;
    }
    entry.failed = !reply.items;
    if (!entry.failed) replace(path, reply.items);
    else if (!retry && (state === "ready" || state === "failed") &&
             !["missing", "cancelled", "unsupported"].includes(reply.state)) {
      // Keep the last report. Force a fresh push even if the editor text has not changed.
      setTimeout(() => { if (current()) void check(entry, true, true); }, 1000);
    } else {
      // Nobody will refresh the old report now, its lines may belong to another text.
      replace(path);
      if (active?.model === model && state === "ready") status(tr("Не удалось проверить модуль BSL"), true);
    }
  }

  function attach(tab) {
    const { path, model } = tab;
    const entry = { path, model, tab };
    diskRequests.delete(path);
    diskQueue.delete(path);
    live.set(path, entry);
    replace(path);
    void check(entry);
    let timer;
    const changes = model.onDidChangeContent(() => {
      // A burst of MCP writes must not erase the report or keep postponing its replacement.
      if (tab.applyingMcp && entry.typing) return;
      clearTimeout(timer);
      entry.pending = true;
      entry.failed = false;
      if (!tab.applyingMcp) replace(path);
      if (projects.forPath(path)?.project.bslChecksDisabled) entry.pending = false;
      else {
        entry.typing = true;
        timer = setTimeout(() => { entry.typing = false; void check(entry); }, 450);
      }
    });
    const dispose = model.onWillDispose(() => entry.detach());
    // 规则可能在模型仍打开时锁定模块。取消订阅并使在途诊断失效，解锁后只订阅一次。
    entry.detach = async () => {
      clearTimeout(timer);
      changes.dispose();
      dispose.dispose();
      replace(path);
      live.delete(path);
      const before = generation;
      const reply = await bslContext.rpc({ action: "close", path, track: true });
      if (before === generation) schedule(reply.paths);
      if (entry.saved) changedSource(path, entry.saved);
      if (checked.has(path) && !live.has(path)) await checkDisk(checked.get(path), path);
    };
  }
  function detach({ path, model }) {
    const entry = live.get(path);
    if (entry?.model === model) void entry.detach();
  }

  async function checkDisk(job, path, owner, scanId) {
    diskQueue.delete(path);
    const request = { owner };
    diskRequests.set(path, request);
    const reply = await bslContext.rpc({ action: "checkFile", path, scanId });
    if (diskRequests.get(path) !== request) return;
    diskRequests.delete(path);
    if (checked.get(path) !== job || live.has(path)) return;
    if (reply.reason === "metadataReload") {
      reload(projects.forPath(path));
      return;
    }
    if (!reply.items) job.failed++;
    replace(path, reply.items);
  }

  run.onclick = async target => {
    if (background?.running || scan?.running) {
      if (target !== scan) {
        // 停止检查后仍要让服务器更新索引，旧通知的响应不再安排检查。
        generation++;
        diskQueue.clear();
        for (const [path, request] of diskRequests) if (request.owner) diskRequests.delete(path);
        if (background?.running) {
          Object.assign(background, { running: false, stop: true, ended: Date.now() / 1000 });
          projects.processStarted();
          tools();
        }
      }
      if (!scan?.running || target === background) return;
      scan.stop = true;
      tools();
      progress.textContent = tr("Остановка…");
      return;
    }
    const roots = targets();
    const job = (scan = {
      key: context.key, projects: roots.map((root) => root.workspaceId),
      running: true, started: Date.now() / 1000, failed: 0, done: 0, total: 0,
    });
    tools();
    projects.processStarted();
    for (const root of roots) {
      if (job.stop) break;
      const path = root.cfg.path;
      progress.textContent = tr("Поиск модулей · {label}", { label: (root.label) + "" });
      const state = await bslContext.ensureStarted(path);
      if (job.stop) break;
      const { paths, scanId } = state === "ready" ? await scanFiles(root, job) : {};
      if (job.stop) break;
      if (!paths) {
        job.failed++;
        continue;
      }
      for (const file of checked.keys()) {
        if (projects.forPath(file) !== root) continue;
        checked.delete(file);
        if (!live.has(file)) replace(file);
      }
      tracking.add(root.workspaceId);
      job.total += paths.length;
      for (const file of paths) {
        if (job.stop) break;
        checked.set(file, job);
        const entry = live.get(file);
        if (entry) {
          await check(entry, true);
          if (entry.failed) job.failed++;
        } else await checkDisk(job, file, undefined, scanId);
        job.done++;
        if (!job.stop)
          progress.textContent = tr("{label} · Проверка {done} из {total}", { label: (root.label) + "", done: (job.done) + "", total: (job.total) + "" });
      }
    }
    job.running = false;
    job.ended = Date.now() / 1000;
    job.summary =
      (job.stop
        ? tr("Остановлено · {done}", { done: (job.done) + "" })
        : !job.total
          ? job.failed
            ? tr("Не удалось выполнить проверку")
            : tr("Нет доступных для проверки модулей")
          : tr("Проверено {done} из {total}", { done: (job.done) + "", total: (job.total) + "" })) +
      (job.failed ? tr(" · Сбоев {failed}", { failed: (job.failed) + "" }) : "");
    tools();
    render();
    projects.processStarted();
  };

  function scanProcess(disk = false) {
    const job = disk ? background : scan;
    if (!job) return;
    const {started, ended, done, total, failed, stop, running, summary} = job;
    const state = running ? "running" : stop ? "cancelled" : failed ? "error" : "done";
    const message = summary || (stop && !running ? tr("Остановлено · {done}", { done: String(done) }) :
      stop ? tr("Остановка…") : total ? tr("Проверено {done} из {total}", { done: (done) + "", total: (total) + "" }) : tr("Поиск модулей"));
    return {chainId:disk ? "bsl-callers" : "bsl-scan", bsl:true, state, message,
      cancel: running && !stop ? () => { if (job.running) void run.onclick(job); } : null, process:{
      title:disk ? tr("BSL · Проверка вызовов") : tr("BSL · Проверка проекта"), started, ended, done, total, modules:true,
      steps:[{title:message, started, ended, state}],
    }};
  }

  function forgetProject(id, keepLive = false) {
    tracking.delete(id);
    reloading.delete(id);
    clearTimeout(rebuilds.get(id));
    rebuilds.delete(id);
    for (const queue of [openQueue, diskQueue, changedSources, diskRequests])
      for (const path of queue.keys())
        if (projects.forPath(path)?.workspaceId === id) queue.delete(path);
    if (scan?.running && scan.projects.includes(id)) scan.stop = true;
    for (const path of checked.keys())
      if (projects.forPath(path)?.workspaceId === id) checked.delete(path);
    for (const path of reports.keys())
      if (projects.forPath(path)?.workspaceId === id && !(keepLive && live.has(path))) replace(path);
    if (keepLive) refresh();
  }
  async function scanFiles(root, job) {
    const files = () => bslContext.rpc({ action: "projectFiles", path: root.cfg.path });
    let reply = await files();
    while (!job.stop && (reply.reason === "metadataReload" || reply.state === "starting")) {
      markReload(root);
      progress.textContent = indexing();
      await new Promise(resolve => setTimeout(resolve, 500));
      if (!job.stop) reply = await files();
    }
    if (job.stop && reloading.has(root.workspaceId)) reload(root);
    else if (!rebuilds.has(root.workspaceId)) reloading.delete(root.workspaceId);
    return reply;
  }
  function markReload(root) {
    const id = root.workspaceId;
    if (reloading.has(id)) return;
    tracking.add(id);
    reloading.add(id);
    for (const [path, entry] of live) if (projects.forPath(path) === root) entry.request = null;
    for (const path of diskRequests.keys()) if (projects.forPath(path) === root) diskRequests.delete(path);
    for (const path of reports.keys()) if (projects.forPath(path) === root) replace(path);
    refresh();
  }
  function reload(root) {
    if (!root?.cfg) return;
    const id = root.workspaceId;
    markReload(root);
    clearTimeout(rebuilds.get(id));
    rebuilds.set(id, setTimeout(rebuild, 500, id, generation));
  }
  async function rebuild(id, before) {
    rebuilds.delete(id);
    const root = projects.nodes.find(node => node.workspaceId === id);
    if (!root?.cfg || !tracking.has(id)) return;
    const reply = await bslContext.rpc({ action: "projectFiles", path: root.cfg.path, rebuild: true });
    if (!tracking.has(id) || rebuilds.has(id)) return;
    if (reply.reason === "metadataReload" || reply.state === "starting") return reload(root);
    if (reloading.delete(id)) refresh();
    if (!reply.paths) return;
    const files = new Set(reply.paths);
    for (const path of checked.keys()) {
      if (projects.forPath(path) !== root || files.has(path)) continue;
      checked.delete(path);
      if (!live.has(path)) replace(path);
    }
    if (before === generation) schedule(reply.paths.filter(path => live.has(path) || checked.has(path)));
  }

  /** The rows of closed modules from the last check of the project follow their files. */
  function filesChanged(paths, reset) {
    const metadata = new Set();
    for (const path of paths) {
      const root = projects.forPath(path);
      if (root && /\.xml$/i.test(path) && !/^ConfigDumpInfo\.xml$/i.test(path.slice(root.project.prefix.length)))
        metadata.add(root.workspaceId);
    }
    if (metadata.size) for (const root of projects.nodes) {
      if (tracking.has(root.workspaceId) && (metadata.has(root.workspaceId) || metadata.has(root.project.owner) ||
          root.project.visibleExtensions?.some(id => metadata.has(id)))) reload(root);
    }
    if (reset) for (const root of projects.nodes) {
      const id = root.workspaceId;
      if (!root.cfg || !tracking.has(id) || !reset(root)) continue;
      clearTimeout(rebuilds.get(id));
      rebuilds.set(id, setTimeout(rebuild, 250, id, generation));
    }
    for (const path of paths) {
      const project = projects.forPath(path);
      if (!project || !tracking.has(project.workspaceId)) continue;
      const rel = path.slice(project.project.prefix.length);
      if (!/\.bsl$/i.test(rel)) continue;
      if (live.has(path)) saved(path);
      else {
        changedSource(path);
        if (checked.has(path)) schedule([path]);
      }
    }
  }
  function recheckProject(id) {
    forgetProject(id);
    for (const entry of live.values()) {
      if (projects.forPath(entry.path)?.workspaceId === id) void check(entry);
    }
    context = { key: null, state: "starting" };
    refresh();
  }
  function serverFailed(path) {
    if (context?.path !== path) return;
    context.state = "failed";
    tools();
  }
  return { editorMarker, scanProcess, attach, detach, saved, selectionChanged, forgetProject, recheckProject, filesChanged, serverFailed };
})();
