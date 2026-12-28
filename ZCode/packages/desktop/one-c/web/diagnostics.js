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
  let scan, redraw, context, selection;
  let additions = [];
  const errors = {
    starting: tr("Запуск сервера BSL…"),
    missing: tr("Сервер BSL не найден или отключён"),
    unsupported: tr("Сервер не поддерживает запрос диагностики"),
    failed: tr("Сервер BSL недоступен"),
    noProject: tr("Выберите объект в навигаторе"),
    blocked: tr("Проверка отключена правилами поддержки"),
    disabled: tr("Проверки выключены в настройках модулей BSL."),
  };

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
        const { start, end } = d.range;
        const severity = [1, 2, 3, 4].includes(d.severity) ? d.severity : 1;
        const code = String(d.code ?? "");
        const marker = {
          code,
          message: d.message,
          tags: d.tags,
          startLineNumber: start.line + 1,
          startColumn: start.character + 1,
          endLineNumber: end.line + 1,
          endColumn: end.character + 1,
        };
        if (model) {
          const { Error: errorLevel, Warning, Info, Hint } = monaco.MarkerSeverity;
          markers.push({
            ...marker,
            source: bslContext.engineName,
            severity: [errorLevel, Warning, Info, Hint][severity - 1],
          });
        }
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
    const empty = scan?.running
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
                : tr("Нет замечаний для отображения"));
    view.render(empty, appended);
    additions = [];
  }
  function tools() {
    const details = $("bslDetails");
    details.hidden = scan?.running || !["missing", "failed"].includes(context.state);
    if (!details.hidden) {
      details.textContent = bslContext.actionLabel(context.path);
      details.onclick = () => bslContext.details(context.path);
    }
    if (scan?.running) {
      run.textContent = tr("Остановить");
      run.disabled = !!scan.stop;
      return;
    }
    run.textContent = view.scope() === "all" ? tr("Проверить все проекты") : tr("Проверить проект");
    run.disabled = context.state !== "ready";
    progress.textContent =
      errors[context.state] || (scan?.key === context.key && scan.summary) || tr("Открытые модули");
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

  async function check(entry) {
    const { path, model } = entry;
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
    const state = await bslContext.ensureStarted(path);
    if (!current()) return;
    const reply =
      state === "ready"
        ? await bslContext.rpc({ action: "diagnostic", path, text: model.getValue() })
        : { state };
    // 同名模块可能已经关闭并重新打开，须同时校验模型身份与编辑版本。
    if (!current()) return;
    entry.pending = false;
    entry.failed = !reply.items;
    replace(path, reply.items);
    if (entry.failed && active?.model === model && state === "ready")
      status(tr("Не удалось проверить модуль BSL"), true);
  }

  function attach({ path, model }) {
    const entry = { path, model };
    live.set(path, entry);
    replace(path);
    void check(entry);
    let timer;
    const changes = model.onDidChangeContent(() => {
      clearTimeout(timer);
      entry.pending = true;
      entry.failed = false;
      replace(path);
      if (projects.forPath(path)?.project.bslChecksDisabled) entry.pending = false;
      else timer = setTimeout(() => check(entry), 450);
    });
    const dispose = model.onWillDispose(() => entry.detach());
    // 规则可能在模型仍打开时锁定模块。取消订阅并使在途诊断失效，解锁后只订阅一次。
    entry.detach = async () => {
      clearTimeout(timer);
      changes.dispose();
      dispose.dispose();
      replace(path);
      live.delete(path);
      await bslContext.rpc({ action: "close", path });
      if (checked.has(path) && !live.has(path)) await checkDisk(checked.get(path), path);
    };
  }
  function detach({ path, model }) {
    const entry = live.get(path);
    if (entry?.model === model) void entry.detach();
  }

  async function checkDisk(job, path) {
    const reply = await bslContext.rpc({ action: "checkFile", path });
    if (checked.get(path) !== job || live.has(path)) return;
    if (!reply.items) job.failed++;
    replace(path, reply.items);
  }

  run.onclick = async () => {
    if (scan?.running) {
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
      const { paths } =
        state === "ready" ? await bslContext.rpc({ action: "projectFiles", path }) : {};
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
      job.total += paths.length;
      for (const file of paths) {
        if (job.stop) break;
        checked.set(file, job);
        const entry = live.get(file);
        if (entry) {
          await check(entry);
          if (entry.failed) job.failed++;
        } else await checkDisk(job, file);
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

  function scanProcess() {
    if (!scan) return;
    const {started, ended, done, total, failed, stop, running, summary} = scan;
    const state = running ? "running" : stop ? "cancelled" : failed ? "error" : "done";
    const message = summary || (stop ? tr("Остановка…") : total ? tr("Проверено {done} из {total}", { done: (done) + "", total: (total) + "" }) : tr("Поиск модулей"));
    return {chainId:"bsl-scan", bsl:true, state, message, process:{
      title:tr("BSL · Проверка проекта"), started, ended, done, total, modules:true,
      steps:[{title:message, started, ended, state}],
    }};
  }

  function forgetProject(id, keepLive = false) {
    if (scan?.running && scan.projects.includes(id)) scan.stop = true;
    for (const path of checked.keys())
      if (projects.forPath(path)?.workspaceId === id) checked.delete(path);
    for (const path of reports.keys())
      if (projects.forPath(path)?.workspaceId === id && !(keepLive && live.has(path))) replace(path);
    if (keepLive) refresh();
  }
  /** The rows of closed modules from the last check of the project follow their files. */
  async function filesChanged(paths) {
    for (const path of paths)
      if (checked.has(path) && !live.has(path)) await checkDisk(checked.get(path), path);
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
  return { scanProcess, attach, detach, selectionChanged, forgetProject, recheckProject, filesChanged, serverFailed };
})();
