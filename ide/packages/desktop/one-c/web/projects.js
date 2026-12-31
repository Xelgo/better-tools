// The project tree and the shared editor use the same scoped document addresses.
let configuration;
window.projects = (() => {
  const product = document.title;
  const kinds = {
    configuration: [tr("Конфигурация"), "Workspace"],
    extension: [tr("Расширение"), "Extension"],
    external: [tr("Внешняя обработка или отчёт"), "ExternalDataProcessor"],
    externalFolder: [tr("Папка внешних объектов"), "Workspace"],
  };
  const projectNode = key => ({
    kind: key === "report" ? "ExternalReport" : kinds[key === "processor" ? "external" : key][1],
  });
  const nodes = [], roots = [], gitNodes = [],
    byId = new Map();
  const popup = $("wsMenu"),
    dialog = $("wsDialog"),
    form = $("wsForm");
  let showPanel,
    data,
    current,
    owner,
    job,
    editing = false;
  const appFor = (p) => data.apps.find((a) => a.id === data.defaults[p]);
  const forPath = (path) => byId.get(path.startsWith("@") ? path.slice(1, path.indexOf("/")) : "main");
  const displayPath = (path) => {
    const p = forPath(path)?.project;
    return p ? p.label + " / " + path.slice(p.prefix.length) : path;
  };
  const isConfiguration = (n) => byId.get(n.workspaceId)?.project.kind === "configuration";
  const running = (item) => item?.state === "running" || item?.state === "question";
  const busy = (app) => (job?.chains || [job]).some((item) => !item?.cache && (running(item) || (app && item?.review)) &&
    (!app || !item.applicationId || item.applicationId === app.id));
  const details = (b) => (b.kind === "file" ? b.folder : b.server + "\\" + b.ref);
  const baseKind = (b) => (b.kind === "file" ? tr("Файловая") : tr("Серверная"));
  const externalName = (n) => n.data?.kind === "ExternalReport" ? tr("Внешний отчёт") : tr("Внешняя обработка");
  const linkedExtension = (p, id) => p.kind === "extension" && p.owner === id;
  async function load(project) {
    const path = project.prefix + project.entry;
    const n = { kind: "group", workspaceId: project.id, project, children: [], open: true };
    if (project.kind === "externalFolder") return n;
    try {
      const [treeData, schema] = await Promise.all([api("tree", path), api("metadata", path)]);
      n.data = treeData;
      n.schema = schema;
      n.cfg = {
        path,
        label: treeData.name,
        kind: "Configuration",
        support: treeData.support,
        supportId: treeData.supportId,
        count: treeData.count,
        parent: n,
        workspaceId: project.id,
      };
      if (project.kind === "external") {
        Object.assign(n.cfg, { kind: treeData.kind, open: true, children: treeData.children });
        n.children = link([n.cfg], n);
        return n;
      }
      window.linkProjectTree(n, treeData);
    } catch (e) {
      n.error = e.message;
    }
    return n;
  }
  function firstForBsl() {
    const available = nodes.filter(n => n.cfg && !n.error && !n.data.delivery.error);
    return available.find(n => !n.data.delivery.locked) || available[0];
  }
  async function render(next, refresh = []) {
    for (const id of refresh) forgetProject(id, true);
    const entries = await Promise.all(next.projects.map((p) => {
      const cached = byId.get(p.id);
      return cached?.project.path === p.path && !cached.error && !refresh.includes(p.id) ? cached : load(p);
    }));
    if (data && next.revision < data.revision) return;
    const previousBslProject = firstForBsl();
    const remaining = new Set(next.projects.map(p => p.id));
    for (const p of data?.projects || []) if (!remaining.has(p.id)) forgetProject(p.id);
    const restored = new Set(entries.filter(n => !n.error && byId.get(n.workspaceId)?.error).map(n => n.workspaceId));
    const rebound = new Set(next.projects.filter(p => {
      const old = byId.get(p.id)?.project;
      return old && p.kind !== "configuration" && (old.owner !== p.owner || refresh.includes(p.owner) ||
        old.visibleExtensions?.join() !== p.visibleExtensions?.join() ||
        p.visibleExtensions?.some(id => refresh.includes(id) || restored.has(id)));
    }).map(p => p.id));
    data = next;
    byId.clear();
    for (const [i, p] of data.projects.entries()) {
      const n = entries[i];
      byId.set(p.id, n);
      n.project = p;
      n.label = p.label;
      n.type = p.kind === "external" && n.data ? n.data.kind : kinds[p.kind][1];
      n.tip = [
        p.path,
        p.source,
        p.version && tr("Платформа 1С {version}", { version: (p.version) + "" }),
        p.sourceUuid && "UUID " + p.sourceUuid,
        n.error,
        p.kind === "extension"
          ? tr("Расширение · {value}", { value: (data.projects.find((x) => x.id === p.owner)?.label || tr("Без конфигурации")) + "" })
          : p.kind === "external"
            ? externalName(n) + " · " + externalBuild(p)
            : p.buildApplicationId ? externalBuild(p) : appFor(p.id)?.base.name,
      ]
        .filter(Boolean)
        .join("\n");
    }
    nodes.length = roots.length = 0;
    for (const n of entries) {
      if (n.project.kind === "externalFolder") n.children = [];
      n.collection = byId.get(n.project.externalFolder);
    }
    for (const n of entries) if (n.collection) n.collection.children.push(n);
    for (const n of entries.filter((e) => !e.collection && (!e.project.owner || e.project.kind === "externalFolder"))) {
      roots.push(n, ...entries.filter((e) => !e.collection && e.project.kind !== "externalFolder" &&
        e.project.owner === n.workspaceId));
    }
    nodes.push(...roots.flatMap(n => n.project.kind === "externalFolder" ? n.children : [n]));
    gitNodes.splice(0, gitNodes.length, ...roots.flatMap(n => n.project.kind === "externalFolder" ? [n, ...n.children] : [n]));
    const nextCurrent = byId.get(current?.workspaceId);
    const available = nextCurrent && !nextCurrent.error ? nextCurrent : roots.find((n) => !n.error);
    for (const id of ["createObject", "config", "subsystems", "toggleProblems", "filter"])
      $(id).disabled = !available;
    $("projectAssistant").hidden = !!roots.length;
    $("tree").hidden = !roots.length;
    if (!available) {
      if (subsystemPaths) window.clearSubsystems();
      if (!$("problems").hidden) $("closeProblems").click();
      current = owner = configuration = null;
      apps();
      if (!roots.length) assistant.navigator();
      $("total").textContent = roots.length ? tr("Проекты недоступны") : tr("Нет проектов");
      document.title = product + " — " + data.workspacePath;
      status(roots.length ? tr("Проверьте пути к исходникам") : tr("Пустая рабочая область"));
    }
    focus(available, true);
    // 切换主配置后，同一路径对应新的分析上下文，必须重新检查未保存的模块。
    for (const id of rebound) {
      const path = byId.get(id)?.cfg?.path;
      if (!path) continue;
      bslContext.resetProject(path, true);
      window.bslDiagnostics?.recheckProject(id);
    }
    if (refresh.includes(selected?.workspaceId)) selected = byId.get(selected.workspaceId);
    if (refresh.length) treeSearch.update();
    for (const t of tabs) {
      if (t.mode === "form" && rebound.has(t.n.workspaceId)) t.pendingMetadata = true;
    }
    paint();
    if (tabs.length || !$("tabList").hidden) drawTabs();
    gitTools.projectsChanged();
    // 空工作区启动时还没有项目。只在已提交的列表首次出现可用项目时预热，和模块共用同一个启动请求。
    const first = !previousBslProject && firstForBsl();
    if (first) void bslContext.ensureStarted(first.cfg.path);
    // The Git commands depend on the repositories. The first time initPanels does it.
    if (panelDock.refresh) buttonBar.refresh();
  }
  function focus(n, force = false) {
    const p = byId.get(n?.workspaceId);
    if (!p || p.error || (current === p && !force)) return;
    if (current !== p && subsystemPaths) window.clearSubsystems();
    current = p;
    owner = p.project.kind === "configuration" ? p : byId.get(p.project.owner);
    configuration = p.cfg;
    const folder = p.project.kind === "externalFolder";
    const external = p.project.kind === "external";
    $("config").disabled = $("toggleProblems").disabled = folder;
    $("createObject").disabled = $("subsystems").disabled = external || folder;
    $("total").textContent = folder ? tr("Внешних объектов · {count}", { count: p.children.length })
      : external ? externalName(p) : tr("{value} объектов метаданных", { value: configuration.count.toLocaleString(document.documentElement.lang) });
    document.title = product + " — " + p.project.label;
    if (!folder) {
      metadataTools.init(p.schema);
      supportEditor.init(p.data);
    }
    if (external) $("config").title = tr("Свойства · {value}", { value: externalName(p) });
    apps();
  }
  function buildApp(p) {
    const folder = p.externalFolder ? data.projects.find((item) => item.id === p.externalFolder) : p;
    const selected = folder?.buildApplicationId;
    return selected ? data.apps.find((a) => a.id === selected && a.owner === folder.owner) : appFor(p.owner);
  }
  function externalBuild(p) {
    const folder = p.externalFolder ? data.projects.find((item) => item.id === p.externalFolder) : p;
    const selected = folder?.buildApplicationId;
    const app = buildApp(p);
    if (app) return tr("база сборки «{value}»", { value: app.base.name });
    if (selected) return tr("приложение сборки недоступно");
    return p.externalFolder ? (p.owner ? tr("назначьте приложение") : tr("без ИБ")) : tr("без сборки");
  }
  function folder(type, project = current) {
    const parent = type === "DocumentNumerator" || type === "Sequence" ? "Document" : "General";
    return (
      project?.children.find((n) => n.type === type) ||
      project?.children.find((n) => n.type === parent)?.children.find((n) => n.type === type)
    );
  }
  function objects(type, project = current) {
    const items = folder(type, project)?.children || [];
    return type === "Document" ? items.filter((n) => n.kind === "Document") : items;
  }
  function group(type, source = active?.n) {
    const project = byId.get(source?.workspaceId) || current;
    const own = objects(type, project);
    if (!project?.project.owner) return own;
    const inherited = objects(type, byId.get(project.project.owner));
    const names = new Set(own.map((n) => n.label.toLowerCase()));
    return [...own, ...inherited.filter((n) => !names.has(n.label.toLowerCase()))];
  }
  async function post(body, route = "workspace", signal) {
    const r = await apiFetch(route, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-1C-Editor": "1" },
      body: JSON.stringify({ revision: data.revision, ...body }),
      signal,
    });
    const result = await r.json();
    if (!r.ok) throw Error(result.error);
    return result;
  }
  function forgetProject(id, reopening = false) {
    ++treeRequest;
    for (const check of [window.bslDiagnostics, window.objectCheck]) check?.forgetProject(id);
    tabBar.forgetProject(id, reopening);
  }
  function revealProject(root) {
    filter.value = "";
    treeSearch.update();
    if (!root) return;
    focus(root);
    selected = root;
    root.open = true;
    if (root.collection) root.collection.open = true;
    if (owner) showPanel();
    paint();
    reveal();
  }

  let updating = Promise.resolve();
  function syncWorkspace(command) {
    const run = () => applyWorkspace(command);
    updating = updating.then(run, run);
    return updating;
  }
  async function applyWorkspace({ revision, refresh, projectId }) {
    if (refresh || revision > data.revision) {
      const next = await api("workspace");
      const first = !roots.length;
      await render(next);
      if (first && roots.length) notice(tr("Выберите объект в навигаторе"));
      if (selected && !byId.has(selected.workspaceId)) selected = current;
      if (!roots.length) notice("");
      treeSearch.update();
    }
    if (projectId && revision === data.revision) revealProject(byId.get(projectId));
  }

  async function change(body, chooseFolder) {
    const previousCount = data.projects.length;
    const revision = data.revision;
    const result = await post(body);
    if (result.missingBase) return offerCreation({ revision, ...body }, chooseFolder);
    if (body.op === "databaseImport" || body.op === "databaseExport") {
      if (body.op === "databaseImport") watchImport(result.selectedChain);
      processes.show(true);
      progress(result);
      return;
    }
    await render(result);
    if (result.git?.error) status(result.git.error, true);
    if (body.op === "bind" && !body.id) return result.apps.at(-1);
    if (body.op === "detach") {
      selected = current;
      filter.value = "";
      treeSearch.update();
      if (!roots.length) notice("");
      if (body.deleteSources && !result.removalError) { processes.show(true); void refreshProgress(); }
      return result.removalError;
    }
    if (!previousCount && roots.length) {
      notice(tr("Выберите объект в навигаторе"));
      status(tr("Проект подключён"));
    }
    if (["project", "import", "newProject", "newExternalMember", "importExternalMember"].includes(body.op)) {
      const root = byId.get(result.projects[previousCount]?.id || body.id);
      if (body.op === "import") status(tr("Подключено проектов: {length}", { length: body.items.length }));
      revealProject(root);
    }
  }
  function alertError(e) {
    status(e.message, true);
  }
  function openConfigurationModule(n) {
    const modules = n.data.rootModules.map(({path, label}) => [path, label]);
    modal(tr("Открыть модуль…"), select(tr("Модуль"), "ConfigurationModule", modules, modules[0][0]),
      tr("Открыть"), async () => {
        const module = await resolveFileNode(val("ConfigurationModule"));
        if (!module) throw Error(tr("Файл не найден."));
        await show(module, "bsl");
      });
  }
  function menu(n, e) {
    ++treeRequest;
    const p = n.project;
    selected = n;
    paint();
    if (p.kind === "externalFolder") {
      menuAt(e, [
        [tr("Создать обработку или отчёт…"), "plus", () => assistant.externalMember(p), busy()],
        [tr("Подключить XML, EPF или ERF…"), "files", () => assistant.externalMember(p, true), busy()],
        ...gitActions(n, e),
        null,
        [tr("Настроить контекст…"), "settings-2", () => contextSettings(p), !!n.error || busy()],
        [tr("Настроить папку…"), "settings", () => settings(n)],
        [tr("Удалить проект…"), "trash-2", () => assistant.detach(n)],
      ]);
      return;
    }
    menuAt(e, [
      [tr("Открыть свойства"), "settings-2", () => show(n.cfg, "object"), !!n.error],
      ...(n.data?.rootModules?.length
        ? [[tr("Открыть модуль…"), "file-code", () => openConfigurationModule(n), !!n.error]]
        : []),
      ...(p.kind === "external" ? [[tr("Собрать и запустить с отладкой"), "bug", () => {
        focus(n);
        debugLaunch.external(buildApp(p), p.id).catch(alertError);
      }, !!n.error || busy() || debugTools.connected()]] : []),
      ...(!window.objectCheck || p.kind === "external" ? [] : [[objectCheck.title, "list-checks", () => objectCheck.run(n.cfg), !!n.error]]),
      [tr("Создать объект…"), "plus", () => $("createObject").click(), !!n.error || p.kind === "external"],
      ...objectClipboard.actions(n),
      ...gitActions(n, e),
      ...(p.kind === "external" ? [] : [
        [tr("Сравнить и объединить…"), "git-compare", () => merge.choose(n), !!n.error || busy()],
        ...(p.kind === "configuration" ? [
          [tr("Сравнить с типовой…"), "package-check", () => merge.choose(n, true), !!n.error || busy()],
        ] : []),
      ]),
      [tr("Найти в модулях…"), "search", () => moduleSearch.open(n), !!n.error],
      ...(p.id === "main" && p.kind === "configuration" ? mainActions(n, data.versions, busy()) : []),
      null,
      ...(p.kind === "configuration" ? [] : [
        [tr("Настроить контекст…"), "settings-2", () => contextSettings(p), !!n.error || busy()],
      ]),
      ...(p.externalFolder ? [] : [[tr("Настроить проект…"), "settings", () => settings(n)]]),
      [tr("Удалить проект…"), "trash-2", () => assistant.detach(n)],
    ]);
  }
  function modal(title, content, button, action, back, cancel) {
    $("wsCancel").textContent = tr("Отмена");
    $("wsBack").hidden = !back;
    $("wsBack").onclick = back || null;
    $("wsTitle").textContent = title;
    $("wsFields").innerHTML = content;
    $("wsApply").textContent = button;
    $("wsApply").hidden = !button;
    $("wsApply").disabled = false;
    $("wsError").textContent = "";
    if (!dialog.open) {
      if (popup.ownerDocument !== document) window.focus();
      dialog.showModal();
    }
    $("wsFields").scrollTop = 0;
    const submit = async (e) => {
      e.preventDefault();
      if (editing) return;
      editing = true;
      if (cancel) {
        $("wsFields").inert = $("wsApply").disabled = true;
        $("wsCancel").onclick = cancel;
      } else form.inert = true;
      $("wsError").textContent = "";
      try {
        const result = await action();
        if (form.onsubmit === submit && result !== false) dialog.close();
      } catch (err) {
        $("wsError").textContent = err.message;
      } finally {
        editing = false;
        form.inert = false;
        if (cancel) {
          $("wsFields").inert = $("wsApply").disabled = $("wsCancel").disabled = false;
          $("wsCancel").onclick = () => dialog.close();
        }
      }
    };
    form.onsubmit = submit;
    bindBrowse(form);
  }
  function bindBrowse(root) {
    for (const b of root.querySelectorAll("[data-browse]"))
      b.onclick = async () => {
        b.dataset.picking = "true";
        b.disabled = true;
        const mode = b.dataset.browse;
        const input = b.previousElementSibling;
        const active = () => dialog.open && b.isConnected && b.dataset.browse === mode;
        try {
          const path = await browse(mode, input.value || input.dataset.suggest);
          if (path && active()) {
            input.value = path;
            input.dispatchEvent(new Event("input", { bubbles: true }));
          }
        } catch (e) {
          if (active()) $("wsError").textContent = e.message;
        } finally {
          delete b.dataset.picking;
          b.disabled = input.disabled;
          if (active() && (mode === "folder" ? window.oneCChooseFolder : window.oneCChooseFile)) input.focus();
        }
      };
  }
  const val = (key) => $("ws" + key).value.trim();
  function field(label, key, value = "", browse = "", placeholder = "") {
    return (
      '<label class="wsField"><span>' +
      esc(label) +
      '</span><span class="wsInput"><input id="ws' +
      key +
      '" value="' +
      esc(value) +
      '" placeholder="' +
      esc(placeholder) +
      '" autocomplete="off">' +
      (browse
        ? '<button type="button" data-browse="' +
          browse +
          `" title="${esc(tr("Обзор…"))}">` +
          icon("folder-open") +
          "</button>"
        : "") +
      "</span></label>"
    );
  }
  function select(label, key, items, value) {
    return (
      '<label class="wsField"><span>' +
      esc(label) +
      '</span><select id="ws' +
      key +
      '">' +
      items
        .map(
          ([id, name]) =>
            '<option value="' +
            esc(id) +
            '" ' +
            (id === value ? "selected" : "") +
            ">" +
            esc(name) +
            "</option>",
        )
        .join("") +
      "</select></label>"
    );
  }
  const note = (s) => "<p>" + esc(s) + "</p>";
  const { loginFields, loginControls, browse, offerCreation, watchImport, checkImport } = window.createPlatformLogin(
    field, val, dialog, () => data?.windowsAuthSupported, { note, post, progress });
  const mainActions = window.mainProjectActions({ modal, post, note, select, val });
  const baseStatus = window.createBaseStatus({ modal, projects: () => data.projects });
  const {menuAt, gitActions, contextSettings, projectSettings, ...extensions} = window.workspaceActions({
    nodes, byId, currentRevision: () => data.revision, isConfiguration, linkedExtension, forPath, post, busy,
    appFor, externalName, externalBuild, popup, alertError, modal, field, note, select, val, kinds,
    change, objects, group, currentProject: () => current,
  });
  const merge = window.createMerge({
    post, modal, field, select, note, val, progress, refreshProjects: (ids) => render(data, ids),
    openCommand: (id, command) => operation(data.apps.find((app) => app.id === id), command),
  });
  const assistant = window.createProjectAssistant({
    state: () => data, post, change, modal, field, select, note, val, projectNode, loginFields, loginControls, bindBrowse, browse, details,
  });
  const connectGit = window.createGitConnection({
    modal, field, select, val, post, nodes: gitNodes, busy,
    async connected(result, id) {
      const moved = result.projects.filter(p => p.id === id || p.externalFolder === id);
      await render(result, moved.map(p => p.id));
      selected = byId.get(id);
      focus(selected);
      paint();
      gitTools.select(id);
    },
  });
  const settings = (n) => projectSettings(n, data, owner, assistant.buttons);
  function localPlatform(entry, editingApp) {
    const version = $("wsVersion"), info = $("wsPlatformHint"), apply = $("wsApply"), original = version.value;
    const suggest = !editingApp && !/^\d+\.\d+\.\d+\.\d+$/.test(entry.version || "");
    let timer, request = 0, manual = false, detected = "";
    version.onchange = () => {
      manual = true;
      detected = "";
      apply.disabled = false;
    };
    return () => {
      clearTimeout(timer);
      const token = ++request;
      if (detected) version.value = original;
      version.dispatchEvent(new Event("input"));
      detected = "";
      info.hidden = true;
      apply.disabled = false;
      const server = val("Server");
      if (val("Storage") !== "server" || !/^(localhost|127\.0\.0\.1)(:\d{1,5})?$/i.test(server)) return;
      info.hidden = false;
      apply.disabled = suggest && !manual;
      info.textContent = tr("Определяем версию локального сервера…");
      timer = setTimeout(async () => {
        if (!info.isConnected || !dialog.open) return;
        const result = await post({ server }, "local-platform").catch(() => null);
        if (token !== request || !info.isConnected || !dialog.open) return;
        apply.disabled = false;
        const build = result?.version;
        if (!build) {
          info.textContent = tr("Версию сервера определить не удалось. Проверьте выбор платформы.");
          return;
        }
        const installed = data.versions.includes(build);
        info.textContent = tr("Версия сервера {build}{value}", { build: (build) + "", value: (installed ? "" : tr(" · клиент этой версии не установлен")) + "" });
        if (installed && suggest && !manual) {
          version.value = detected = build;
          version.dispatchEvent(new Event("input"));
        }
      }, 300);
    };
  }
  function bind(app, source) {
    const b = app?.base || source || {};
    const versions = [["", tr("Автоматически")], ...data.versions.map((v) => [v, v])];
    if (b.version && !data.versions.includes(b.version))
      versions.push([b.version, tr("{version} · из списка баз", { version: (b.version) + "" })]);
    const key = owner.workspaceId;
    modal(
      app ? tr("Свойства приложения") : tr("Привязать базу"),
      note(tr("Конфигурация · {label}", { label: (owner.label) + "" })) +
        field(tr("Название"), "BaseName", b.name) +
        select(
          tr("Размещение"),
          "Storage",
          [
            ["file", tr("Файловая")],
            ["server", tr("На сервере")],
          ],
          b.kind,
        ) +
        field(tr("Каталог базы"), "Folder", b.folder, "folder", tr("Папка с 1Cv8.1CD")) +
        field(tr("Сервер"), "Server", b.server, "", tr("Хост или хост:порт")) +
        field(tr("Имя базы"), "Ref", b.ref) +
        select(tr("Платформа"), "Version", versions, b.version) +
        '<p id="wsPlatformHint" role="status" hidden></p>' +
        loginFields(true),
      app ? tr("Сохранить") : tr("Привязать"),
      () =>
        change({
          op: "bind",
          id: app?.id,
          owner: key,
          base: applicationBase(),
        }, path => {
          $("wsFolder").value = path;
          login.resetSecret();
        }),
    );
    const login = loginControls(() => { $("wsError").textContent = ""; }, null, data.versions);
    const detect = localPlatform(b, !!app);
    $("wsFolder").oninput = $("wsRef").oninput = login.resetSecret;
    $("wsServer").oninput = () => {
      login.resetSecret();
      detect();
    };
    $("wsStorage").onchange = () => {
      const file = val("Storage") === "file";
      $("wsFolder").closest("label").hidden = !file;
      login.reset({ kind: val("Storage") });
      for (const k of ["Server", "Ref"]) $("ws" + k).closest("label").hidden = file;
      detect();
    };
    $("wsStorage").onchange();
    login.reset({ ...b, kind: val("Storage") }, app?.id);
    const applicationBase = window.serverApplication({
      field, select, post, val, login, windowsSupported: data.windowsAuthSupported, entry: b, id: app?.id,
    });
  }
  function listedApp(base) {
    return data.apps.find(a => a.owner === owner?.workspaceId && base.applicationIds.includes(a.id));
  }
  async function bindListed(base, after) {
    if (!owner || !data.bases.includes(base)) return;
    if (listedApp(base)) return status(tr("База уже привязана к проекту."));
    const project = owner;
    const match = data.versions.some(
      (v) => !base.version || v === base.version || v.startsWith(base.version + "."),
    );
    if (base.kind === "server" || !match) return bind(null, base);
    let bound;
    try {
      bound = await change({ op: "bind", owner: project.workspaceId, base }, folder => {
        if (project === owner) bind(null, { ...base, folder });
      });
    } catch (e) {
      if (project !== owner) return alertError(e);
      bind(null, base);
      $("wsError").textContent = e.message;
      return;
    }
    if (owner === project && bound?.owner === project.workspaceId) return after?.(bound);
  }
  function appButtons() {
    const app = currentApp();
    $("wsUpdate").disabled = !app || busy(app);
    $("wsLaunch").disabled = !owner || !data.apps.some(a => a.owner === owner.workspaceId) || busy();
    $("wsDebug").disabled = $("wsLaunch").disabled || debugTools.connected();
  }
  function apps() {
    $("wsAdd").disabled = !owner;
    listedBases();
    appButtons();
    if (!owner) {
      $("wsOwner").textContent = "";
      $("wsApps").innerHTML = note(current?.project.kind === "extension"
        ? tr("Для обновления базы привяжите расширение к конфигурации в настройках проекта.")
        : current?.project.kind === "external"
          ? tr("Для автосборки выберите конфигурацию в настройках проекта.")
          : tr("Чтобы привязать базу, выберите конфигурацию."));
      return;
    }
    const key = owner.workspaceId;
    $("wsOwner").textContent = owner.label;
    const currentApps = data.apps.filter((a) => a.owner === key);
    const host = $("wsApps");
    const focused = host.contains(document.activeElement) && document.activeElement;
    const position = focused && [focused.parentElement.dataset.app, focused.className];
    host.replaceChildren();
    for (const app of currentApps) {
      const b = app.base,
        main = appFor(key) === app;
      const line = document.createElement("div");
      line.className = "wsApp";
      line.dataset.app = app.id;
      const row = document.createElement("button");
      row.innerHTML =
        "<strong>" +
        esc(b.name) +
        "</strong>" +
        (main ? icon("star", "wsStar") : "") +
        "<small>" +
        esc(details(b)) +
        "</small>" +
        icon("ellipsis");
      row.title = baseKind(b) + " · " + details(b);
      row.onclick = (e) => (e.target.closest("svg:last-child") ? appMenu(e, app) : row.focus());
      line.oncontextmenu = (e) => appMenu(e, app);
      row.ondblclick = () => launch(app);
      row.onkeydown = (e) => {
        if (e.key === "Enter") appMenu(e, app);
      };
      line.append(baseStatus.button(app), row);
      host.append(line);
      if (position?.[0] === app.id)
        [...line.children].find((button) => button.className === position[1]).focus({ preventScroll: true });
    }
    if (!currentApps.length)
      host.innerHTML = note(
        tr('Перетащите сюда базу из панели "Информационные базы" или дважды щёлкните её. Для ручного ввода нажмите "＋".'),
      );
  }
  function listedBases() {
    const q = normalized($("wsSearch").value);
    const bases = $("wsBases");
    bases.replaceChildren();
    for (const b of data.bases) {
      if (!normalized([b.name, details(b), baseKind(b)].join(" ")).includes(q)) continue;
      const menu = e => appMenu(e, listedApp(b) || { id: b.listedId, base: b }, b);
      bases.append(window.listedBaseRow(b, baseKind(b), details(b), owner && (() => bindListed(b)), menu));
    }
    if (!bases.children.length)
      bases.innerHTML = note(q ? tr("Базы не найдены") : tr("Нет файловых и серверных баз в списке запуска."));
  }
  function appMenu(e, app, listed) {
    window.platformMenu(e, app, {
      operation, busy, menuAt, launch, change, appFor, modal, note, owner, bind, bindListed, projectNode, data, linkedExtension, details,
    }, listed);
  }
  async function run(app, command, params = {}) {
    return processes.run({ op: "run", id: app.id, command, ...params });
  }
  function launch(app, cmd = "launch") {
    run(app, cmd).catch((e) => {
      if (!app.owner) return alertError(e);
      bind(app);
      $("wsError").textContent = e.message;
    });
  }
  function operation(app, command, title) {
    if (command === "exportXml") return assistant.exportXml(app);
    if (command === "importProject") return assistant.importProject(app);
    return window.platformOperation(app, command, title, {
      projects: data.projects, current, details, linkedExtension, modal, note, select, field, val, run, post,
    });
  }
  const currentApp = () => owner && appFor(owner.workspaceId);
  const debugLaunch = window.createDebugLaunch({
    post, progress, currentApp, revision: () => data.revision, modal, note, busy, alertError,
    selectedExternal: () => current?.project.kind === "external" && current.project.id,
  });
  function defaultAction(action) {
    const app = currentApp();
    if (!app) {
      if (owner) showPanel(true, null);
      status(tr("Выберите конфигурацию и привяжите приложение по умолчанию."), true);
      return;
    }
    if (busy(app)) return status(tr("Дождитесь завершения операции с базой."), true);
    Promise.resolve().then(() => action(app)).catch(alertError);
  }
  const updateDefault = () => defaultAction(app => operation(app, "update", tr("Обновить", {}, "update")));
  const debugDefault = () => defaultAction(debugLaunch.start);
  const customDebug = () => defaultAction(app => operation(app, "debug", tr("Отладка")));
  let timer;
  const processes = window.createProcesses({
    modal, post, progress, refreshProgress, openReview: (token) => merge.openReview(token).catch(alertError),
  });
  function progress(value, showProcesses = false) {
    clearTimeout(timer);
    if (showProcesses) processes.show(true);
    job = value;
    if (Number.isInteger(value.lastLaunched)) ideSettings.launched(value.lastLaunched);
    const chains = job.chains || [job];
    checkImport(chains);
    for (const item of chains) {
      merge.refreshMerged(item.process).catch(alertError);
      if (item.workspaceRevision > data.revision) syncWorkspace({ revision: item.workspaceRevision }).catch(alertError);
    }
    if (processes.update(job, chains.filter(running))) timer = setTimeout(refreshProgress, 800);
    debugTools.basesUpdated(chains.map(item => (
      { ...item, base: data.apps.find(app => app.id === item.applicationId)?.base.name })));
    debugTools.externalUpdated(job.externalBuilds);
    debugLaunch.observe(chains, job.externalBuilds);
    // Если заменить кнопку между нажатием и отпусканием пробела, браузер потеряет щелчок.
    appButtons();
  }
  async function refreshProgress() {
    const previous = job;
    try {
      const next = await api("progress");
      if (job === previous) progress(next);
      // Пока идёт операция, опрос исходников приостановлен.
      await baseStatus.update();
    } catch (error) {
      alertError(error);
    }
  }
  async function init() {
    showPanel = panelDock.bindApplications(apps);
    await api("workspace").then(next => Promise.all([render(next), ideSettings.init({ field, select })])).finally(treeSearch.started);
    $("addProject").onclick = () => settings();
    $("wsAdd").onclick = () => bind();
    $("wsSearch").oninput = apps;
    $("wsRefresh").onclick = () => api("workspace").then(render).catch(alertError);
    $("wsCancel").onclick = () => dialog.close();
    dialog.oncancel = (e) => {
      if (editing) e.preventDefault();
    };
    $("wsLaunch").onclick = () => launch(appFor(owner.workspaceId));
    $("wsDebug").onclick = debugDefault;
    $("wsUpdate").onclick = updateDefault;
    document.addEventListener("pointerdown", (e) => {
      if (!popup.contains(e.target)) popup.hidden = true;
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") popup.hidden = true;
    });
    if (owner && (nodes.length > 1 || data.apps.length)) {
      if (data.apps.length) $("processes").hidden = false;
      showPanel(true, null);
    }
    progress(await api("progress"));
    await baseStatus.update();
    void offerUnfinished().catch(alertError);
  }
  return {
    init, post, syncWorkspace,
    get revision() { return data.revision; },
    updateDefault, debugDefault, customDebug,
    get versions() { return data?.versions || []; },
    progress,
    updateBaseStatus: baseStatus.update,
    showProcesses: () => processes.show(true),
    processStarted() { if (job && !job.chains?.some(running)) void refreshProgress(); },
    // 新项目属于工作区，只有树的空白处显示创建和导入菜单。
    addMenu: (e) => menuAt(e, assistant.menuItems),
    nodes, roots, gitNodes,
    menu, menuAt,
    connectGit,
    detach: assistant.detach,
    folder,
    objects,
    group,
    focus,
    forPath,
    displayPath,
    projectTitle: n => (n.project.kind === "external" ? externalName(n) : kinds[n.project.kind][0]) + " " + n.label,
    ownerLabel: n => byId.get(n.project.owner)?.label,
    isConfiguration,
    ...extensions,
    compareSupplier: () => merge.choose(current, true),
    settings,
    modal,
    replacing: (id) => merge.refreshing(id),
    busy,
  };
})();
