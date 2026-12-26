// The project tree and the shared editor use the same scoped document addresses.
let configuration;
window.projects = (() => {
  const product = document.title;
  const kinds = {
    configuration: ["Конфигурация", "Workspace"],
    extension: ["Расширение", "Extension"],
    external: ["Внешняя обработка или отчёт", "ExternalDataProcessor"],
  };
  const projectNode = key => ({
    kind: key === "report" ? "ExternalReport" : kinds[key === "processor" ? "external" : key][1],
  });
  const nodes = [],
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
  const baseKind = (b) => (b.kind === "file" ? "Файловая" : "Серверная");
  const externalName = (n) => n.data?.kind === "ExternalReport" ? "Внешний отчёт" : "Внешняя обработка";
  const linkedExtension = (p, id) => p.kind === "extension" && p.owner === id;
  async function load(project) {
    const path = project.prefix + project.entry;
    const n = { kind: "group", workspaceId: project.id, project, children: [], open: true };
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
  async function render(next, refresh = []) {
    for (const id of refresh) forgetProject(id, true);
    const entries = await Promise.all(next.projects.map((p) => {
      const cached = byId.get(p.id);
      return cached?.project.path === p.path && !cached.error && !refresh.includes(p.id) ? cached : load(p);
    }));
    if (data && next.revision < data.revision) return;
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
        p.version && "Платформа 1С " + p.version,
        p.sourceUuid && "UUID " + p.sourceUuid,
        n.error,
        p.kind === "extension"
          ? "Расширение · " + (data.projects.find((x) => x.id === p.owner)?.label || "Без конфигурации")
          : p.kind === "external"
            ? externalName(n) + " · " + (appFor(p.owner)?.base.name || "без сборки")
            : appFor(p.id)?.base.name,
      ]
        .filter(Boolean)
        .join("\n");
    }
    nodes.length = 0;
    for (const n of entries.filter((e) => !e.project.owner)) {
      nodes.push(n, ...entries.filter((e) => e.project.owner === n.workspaceId));
    }
    const nextCurrent = byId.get(current?.workspaceId);
    const available = nextCurrent && !nextCurrent.error ? nextCurrent : nodes.find((n) => !n.error);
    for (const id of ["createObject", "config", "subsystems", "toggleProblems", "filter"])
      $(id).disabled = !available;
    $("projectAssistant").hidden = !!nodes.length;
    $("tree").hidden = !nodes.length;
    if (!available) {
      if (subsystemPaths) window.clearSubsystems();
      if (!$("problems").hidden) $("closeProblems").click();
      current = owner = configuration = null;
      apps();
      if (!nodes.length) assistant.navigator();
      $("total").textContent = nodes.length ? "Проекты недоступны" : "Нет проектов";
      document.title = product + " — " + data.workspacePath;
      status(nodes.length ? "Проверьте пути к исходникам" : "Пустая рабочая область");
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
    const external = p.project.kind === "external";
    $("createObject").disabled = $("subsystems").disabled = external;
    $("total").textContent = external ? externalName(p) : configuration.count.toLocaleString("ru") + " объектов метаданных";
    document.title = product + " — " + p.project.label;
    metadataTools.init(p.schema);
    supportEditor.init(p.data);
    if (external) $("config").title = "Свойства · " + externalName(p);
    apps();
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
    const r = await fetch("/api/" + route, {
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
    window.bslDiagnostics?.forgetProject(id);
    tabBar.forgetProject(id, reopening);
  }
  function missingBase(body) {
    const prompt = document.createElement("dialog");
    prompt.id = "wsMissingBase";
    prompt.setAttribute("aria-labelledby", "wsMissingTitle");
    const standalone = (body.application || body.base).useStandalone;
    prompt.innerHTML = '<form method="dialog"><div class="wsBar"><strong id="wsMissingTitle">' +
      'В этой папке нет базы 1С</strong></div>' + note(body.base.folder) +
      note("Для новой базы нужна пустая папка. Базу создаст " + (standalone ? "ibcmd." : "Конфигуратор.")) +
      '<div class="wsFoot"><button value="create">Создать пустую базу</button>' +
      '<button value="browse">Выбрать другую папку</button><button value="cancel" autofocus>Отмена</button></div></form>';
    document.body.append(prompt);
    return new Promise(resolve => {
      prompt.onclose = () => {
        prompt.remove();
        resolve(prompt.returnValue);
      };
      prompt.showModal();
    });
  }
  async function browse(mode) {
    return mode === "folder" && window.oneCChooseFolder
      ? window.oneCChooseFolder()
      : (await post({ mode }, "browse")).path;
  }
  async function change(body, chooseFolder) {
    const previousCount = data.projects.length;
    const revision = data.revision;
    const result = await post(body);
    if (result.missingBase) {
      const action = await missingBase(body);
      if (action === "create") {
        progress(await post({ revision, ...body, createBase: true }), true);
        return;
      }
      if (action === "browse") {
        const path = await browse("folder");
        if (path) chooseFolder(path);
      }
      return false;
    }
    if (body.op === "databaseImport" || body.op === "databaseExport") {
      processes.show(true);
      progress(result);
      return;
    }
    if (body.op === "detach") forgetProject(body.id);
    await render(result);
    if (body.op === "bind" && !body.id) return result.apps.at(-1);
    if (body.op === "detach") {
      selected = current;
      filter.value = "";
      treeSearch.update();
      if (!nodes.length) notice("");
      return result.removalError;
    }
    if (!previousCount && nodes.length) {
      notice("Выберите объект в навигаторе");
      status("Проект подключён");
    }
    if (["project", "import", "newProject"].includes(body.op)) {
      const root = byId.get(body.id || result.projects[previousCount].id);
      if (body.op === "import") status("Подключено проектов: " + body.items.length);
      filter.value = "";
      treeSearch.update();
      if (root) {
        focus(root);
        selected = root;
        root.open = true;
        if (owner) showPanel();
        paint();
        reveal();
      }
    }
  }
  function alertError(e) {
    status(e.message, true);
  }
  function menu(n, e) {
    ++treeRequest;
    const p = n.project;
    selected = n;
    paint();
    menuAt(e, [
      ["Открыть свойства", "settings-2", () => show(n.cfg, "object"), !!n.error],
      ["Создать объект…", "plus", () => $("createObject").click(), !!n.error || p.kind === "external"],
      ...(p.gitRoot ? [
        ["Открыть в Гит", "git-compare", () => gitTools.select(p.id)],
        ["Групповая разработка", "git-compare", async () => {
          const serial = ++treeRequest;
          const items = await gitTools.commands(p);
          if (serial === treeRequest && selected === n && popup.hidden) menuAt(e, items);
        }, !!n.error, "›"],
      ] : [
        ["Подключить к Git…", "git-compare", () => connectGit(n), !!n.error || busy()],
      ]),
      ...(p.kind === "external" ? [] : [
        ["Сравнить и объединить…", "git-compare", () => merge.choose(n), !!n.error || busy()],
        ...(p.kind === "configuration" ? [
          ["Сравнить с типовой…", "package-check", () => merge.choose(n, true), !!n.error || busy()],
        ] : []),
      ]),
      ...(p.id === "main" && p.kind === "configuration" ? [
        ...mainActions(n, data.versions, busy()),
      ] : []),
      null,
      ...(p.kind === "configuration" ? [] : [
        ["Настроить контекст…", "settings-2", () => contextSettings(p), !!n.error || busy()],
      ]),
      ["Настроить проект…", "settings", () => settings(n)],
      ["Удалить проект…", "trash-2", () => assistant.detach(n)],
    ]);
  }
  function modal(title, content, button, action, back, cancel) {
    $("wsCancel").textContent = "Отмена";
    $("wsBack").hidden = !back;
    $("wsBack").onclick = back || null;
    $("wsTitle").textContent = title;
    $("wsFields").innerHTML = content;
    $("wsApply").textContent = button;
    $("wsApply").hidden = !button;
    $("wsApply").disabled = false;
    $("wsError").textContent = "";
    if (!dialog.open) dialog.showModal();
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
          const path = await browse(mode);
          if (path && active()) {
            input.value = path;
            input.dispatchEvent(new Event("input", { bubbles: true }));
          }
        } catch (e) {
          if (active()) $("wsError").textContent = e.message;
        } finally {
          delete b.dataset.picking;
          b.disabled = input.disabled;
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
          '" title="Обзор…">' +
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
  const { loginFields, loginControls } = window.createPlatformLogin(field, val, dialog, () => data?.windowsAuthSupported);
  const mainActions = window.mainProjectActions({ modal, post, note, select, field, val, dialog, alertError });
  const baseStatus = window.createBaseStatus({ modal, projects: () => data.projects });
  const {menuAt, contextSettings, ...extensions} = window.workspaceActions({
    nodes, byId, currentRevision: () => data.revision, isConfiguration, linkedExtension, forPath, post, busy,
    appFor, externalName, popup, alertError, modal, note, select, val, change, objects, group, currentProject: () => current,
  });
  const merge = window.createMerge({
    post, modal, field, select, note, val, progress, refreshProjects: (ids) => render(data, ids),
    openCommand: (id, command) => operation(data.apps.find((app) => app.id === id), command),
  });
  const assistant = window.createProjectAssistant({
    state: () => data, post, change, modal, field, select, note, val, projectNode, loginFields, loginControls, bindBrowse, details,
  });
  const connectGit = window.createGitConnection({
    modal, field, select, val, post, nodes, busy,
    async connected(result, id) {
      await render(result, [id]);
      selected = byId.get(id);
      focus(selected);
      paint();
      gitTools.select(id);
    },
  });
  function settings(n) {
    const p = n?.project;
    const kind = p?.kind || "configuration";
    const owners = data.projects
      .filter((x) => x.kind === "configuration")
      .map((x) => [x.id, x.label + " · " + x.path]);
    modal(
      p ? "Настройки проекта" : "Подключить проект",
      select(
        "Вид",
        "Kind",
        Object.entries(kinds).map(([key, [name]]) => [key, name]),
        kind,
      ) +
        field("Папка", "Path", p?.path, p ? "" : "folder", "Папка с Configuration.xml") +
        field("Название", "Label", p?.label, "", "По имени папки") +
        select("Конфигурация", "Parent", [["", "Без конфигурации"], ...owners],
          p ? p.owner : owner?.workspaceId || owners[0]?.[0] || "") +
        '<p id="wsHint"></p>',
      p ? "Сохранить" : "Подключить",
      async () => {
        const importing = !p && val("Kind") === "external" && /\.e[pr]f$/i.test(val("Path"));
        if (importing) $("wsApply").textContent = "Импорт…";
        try {
          await change({
            op: "project",
            kind: val("Kind"),
            id: p?.id,
            path: val("Path"),
            label: val("Label"),
            owner: val("Kind") !== "configuration" ? val("Parent") : "",
          });
        } finally {
          if (importing) $("wsApply").textContent = "Подключить";
        }
      },
    );
    $("wsKind").disabled = !!p;
    if (!p) $("wsFields").append(assistant.buttons());
    $("wsPath").readOnly = !!p;
    $("wsParent").disabled = !owners.length;
    $("wsKind").onchange = () => {
      const external = val("Kind") === "external", extension = val("Kind") === "extension";
      $("wsPath").closest("label").firstElementChild.textContent = external ? "Объект" : "Папка";
      $("wsPath").placeholder = external ? "Файл .xml, .epf, .erf или папка выгрузки" : "Папка с Configuration.xml";
      $("wsLabel").placeholder = external ? "По имени файла" : "По имени папки";
      if (!p) $("wsPath").nextElementSibling.dataset.browse = external ? "processor" : "folder";
      $("wsParent").parentElement.hidden = !extension && !external;
      let hint = "Настройки сохраняются в .BetterTools рабочей области. Файлы проекта остаются на месте.";
      if (extension) hint = owners.length
        ? "Расширение использует базы выбранной конфигурации. Привязку можно изменить позже."
        : "Можно работать с исходниками сразу. Когда добавите конфигурацию, выберите её в настройках расширения.";
      if (external) {
        hint = p?.source ? "Открыта XML-копия из " + p.source + ". "
          : "Для .epf и .erf создаётся отдельная XML-копия в папке processors рабочей области. ";
        hint += "При сохранении приложение по умолчанию выбранной конфигурации собирает файл в рабочей области. Путь к сборке указан в панели «Процессы». Без привязки сохраняются только исходники.";
      }
      $("wsHint").textContent = n?.error || hint;
    };
    $("wsKind").onchange();
    if (!p) $("wsPath").focus();
    else if (kind !== "configuration" && owners.length) $("wsParent").focus();
  }
  function localPlatform(entry, editingApp) {
    const version = $("wsVersion"), info = $("wsPlatformHint");
    const original = version.value, apply = $("wsApply");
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
      detected = "";
      info.hidden = true;
      apply.disabled = false;
      const server = val("Server");
      if (val("Storage") !== "server" || !/^(localhost|127\.0\.0\.1)(:\d{1,5})?$/i.test(server)) return;
      info.hidden = false;
      apply.disabled = suggest && !manual;
      info.textContent = "Определяем версию локального сервера…";
      timer = setTimeout(async () => {
        if (!info.isConnected || !dialog.open) return;
        const result = await post({ server }, "local-platform").catch(() => null);
        if (token !== request || !info.isConnected || !dialog.open) return;
        apply.disabled = false;
        const build = result?.version;
        if (!build) {
          info.textContent = "Версию сервера определить не удалось. Проверьте выбор платформы.";
          return;
        }
        const installed = data.versions.includes(build);
        info.textContent = "Версия сервера " + build + (installed ? "" : " · клиент этой версии не установлен");
        if (installed && suggest && !manual) {
          detected = build;
          version.value = build;
        }
      }, 300);
    };
  }
  function bind(app, source) {
    const b = app?.base || source || {};
    const versions = [["", "Автоматически"], ...data.versions.map((v) => [v, v])];
    if (b.version && !data.versions.includes(b.version))
      versions.push([b.version, b.version + " · из списка баз"]);
    const key = owner.workspaceId;
    modal(
      app ? "Свойства приложения" : "Привязать базу",
      note("Конфигурация · " + owner.label) +
        field("Название", "BaseName", b.name) +
        select(
          "Размещение",
          "Storage",
          [
            ["file", "Файловая"],
            ["server", "На сервере"],
          ],
          b.kind,
        ) +
        field("Каталог базы", "Folder", b.folder, "folder", "Папка с 1Cv8.1CD") +
        field("Сервер", "Server", b.server, "", "Хост или хост:порт") +
        field("Имя базы", "Ref", b.ref) +
        select("Платформа", "Version", versions, b.version) +
        '<p id="wsPlatformHint" role="status" hidden></p>' +
        loginFields(true),
      app ? "Сохранить" : "Привязать",
      () =>
        change({
          op: "bind",
          id: app?.id,
          owner: key,
          base: {
            name: val("BaseName"),
            kind: val("Storage"),
            folder: val("Folder"),
            server: val("Server"),
            ref: val("Ref"),
            version: val("Version"),
            ...login.values(),
          },
        }, path => {
          $("wsFolder").value = path;
          login.resetSecret();
        }),
    );
    const login = loginControls(() => { $("wsError").textContent = ""; });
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
  }
  function listedApp(base) {
    return data.apps.find(a => a.owner === owner?.workspaceId && base.applicationIds.includes(a.id));
  }
  async function bindListed(base, after) {
    if (!owner || !data.bases.includes(base)) return;
    if (listedApp(base)) return status("База уже привязана к проекту.");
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
  function apps() {
    $("wsAdd").disabled = !owner;
    listedBases();
    const app = currentApp();
    $("wsUpdate").disabled = !app || busy(app);
    if (!owner) {
      $("wsLaunch").disabled = $("wsDebug").disabled = true;
      $("wsOwner").textContent = "";
      $("wsApps").innerHTML = note(current?.project.kind === "extension"
        ? "Для обновления базы привяжите расширение к конфигурации в настройках проекта."
        : current?.project.kind === "external"
          ? "Для автосборки выберите конфигурацию в настройках проекта."
          : "Чтобы привязать базу, выберите конфигурацию.");
      return;
    }
    const key = owner.workspaceId;
    $("wsOwner").textContent = owner.label;
    const currentApps = data.apps.filter((a) => a.owner === key);
    $("wsLaunch").disabled = !currentApps.length || busy();
    $("wsDebug").disabled = $("wsLaunch").disabled || debugTools.connected();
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
        'Перетащите сюда базу из панели "Информационные базы" или дважды щёлкните её. Для ручного ввода нажмите "＋".',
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
      bases.innerHTML = note(q ? "Базы не найдены" : "Нет файловых и серверных баз в списке запуска.");
  }
  function appMenu(e, app, listed) {
    window.platformMenu(e, app, {
      operation, busy, menuAt, launch, change, appFor, modal, note, owner, bind, bindListed, projectNode, data, linkedExtension, details,
    }, listed);
  }
  async function run(app, command, params = {}) {
    const result = await post({ op: "run", id: app.id, command, ...params });
    progress(result);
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
  });
  function defaultAction(action) {
    const app = currentApp();
    if (!app) {
      if (owner) showPanel(true, null);
      status("Выберите конфигурацию и привяжите приложение по умолчанию.", true);
      return;
    }
    if (busy(app)) return status("Дождитесь завершения операции с базой.", true);
    Promise.resolve().then(() => action(app)).catch(alertError);
  }
  const updateDefault = () => defaultAction(app => operation(app, "update", "Обновить"));
  const debugDefault = () => defaultAction(debugLaunch.start);
  const customDebug = () => defaultAction(app => operation(app, "debug", "Отладка"));
  let timer;
  let refreshingRevision;
  const processes = window.createProcesses({
    modal, post, progress, refreshProgress, openReview: (token) => merge.openReview(token).catch(alertError),
  });
  async function refreshImport({ workspaceRevision }) {
    // 后续构建可能在大型项目加载期间多次报告同一版本。
    if (refreshingRevision === workspaceRevision) return;
    refreshingRevision = workspaceRevision;
    try {
      const next = await api("workspace");
      if (next.revision <= data.revision) return;
      const first = !nodes.length;
      await render(next);
      if (first && nodes.length) notice("Выберите объект в навигаторе");
      treeSearch.update();
    } finally {
      if (refreshingRevision === workspaceRevision) refreshingRevision = undefined;
    }
  }
  function progress(value, showProcesses = false) {
    clearTimeout(timer);
    if (showProcesses) processes.show(true);
    job = value;
    if (Number.isInteger(value.lastLaunched)) ideSettings.launched(value.lastLaunched);
    const chains = job.chains || [job];
    for (const item of chains) {
      merge.refreshMerged(item.process).catch(alertError);
      if (item.workspaceRevision > data.revision) refreshImport(item).catch(alertError);
    }
    if (processes.update(job, chains.filter(running))) timer = setTimeout(refreshProgress, 800);
    debugTools.basesUpdated(chains.map(item => (
      { ...item, base: data.apps.find(app => app.id === item.applicationId)?.base.name })));
    debugLaunch.observe(chains);
    apps();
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
    await Promise.all([render(await api("workspace")), ideSettings.init({ field, select })]);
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
  }
  return {
    init, post,
    updateDefault, debugDefault, customDebug,
    get versions() { return data?.versions || []; },
    progress,
    updateBaseStatus: baseStatus.update,
    showProcesses: () => processes.show(true),
    processStarted() { if (job && !job.chains?.some(running)) void refreshProgress(); },
    // 新项目属于工作区，只有树的空白处显示创建和导入菜单。
    addMenu: (e) => menuAt(e, assistant.menuItems),
    nodes,
    menu,
    menuAt,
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
