const projectCommand = command => ["update", "extension", "compare", "full"].includes(command);

window.listedBaseRow = (base, kind, address, bind, menu) => {
  const row = document.createElement("button");
  row.dataset.base = base.listedId;
  row.innerHTML = icon(base.kind === "file" ? "database" : "server") +
    "<span>" + esc(base.name) + "</span><small>" + kind + "</small>";
  row.title = address + (bind ? tr(" · Двойной щелчок для привязки") : "");
  row.ondblclick = bind;
  row.oncontextmenu = menu;
  row.onkeydown = e => {
    if (e.key === "Enter") bind?.();
    if (e.key === "ContextMenu" || (e.shiftKey && e.key === "F10")) {
      e.preventDefault();
      const rect = row.getBoundingClientRect();
      menu(new MouseEvent("contextmenu", { clientX: rect.left, clientY: rect.bottom }));
    }
  };
  return row;
};

window.platformMenu = (e, app, helpers, listed) => {
  const { operation, busy, menuAt, launch, change, appFor, modal, note, owner, bind, projectNode, data, linkedExtension, details } = helpers;
  function configure() {
    const options = data.projects.filter((p) => p.id === app.owner || linkedExtension(p, app.owner));
    modal(
      tr("Обновляемые проекты"),
      note(app.base.name + " · " + details(app.base)) +
        options
          .map(
            (p) =>
              '<label class="wsCheck"><input type="checkbox" value="' +
              esc(p.id) +
              '" ' +
              (app.updates.includes(p.id) ? "checked" : "") +
              ">" +
              esc(p.label) +
              (p.owner ? tr(" · расширение") : tr(" · конфигурация")) +
              "</label>",
          )
          .join("") +
        note(
          tr("Сначала обновляется конфигурация, затем выбранные расширения. При ошибке следующие шаги не выполняются."),
        ),
      tr("Сохранить"),
      () =>
        change({
          op: "updates",
          id: app.id,
          updates: [...$("wsFields").querySelectorAll("input:checked")].map((i) => i.value),
        }),
    );
  }

  const key = owner?.workspaceId;
  function cmd(title, glyph, command, disabled = false) {
    const project = projectCommand(command);
    const run = target => operation(target, command, title.replace("…", ""));
    function start() {
      if (!project || app.owner) return run(app);
      modal(tr("Привязать базу к проекту и продолжить?"),
        note(tr("База \"{name}\" · проект \"{label}\"", { name: (app.base.name) + "", label: (owner.label) + "" })),
        tr("Привязать и продолжить"), () => helpers.bindListed(listed, run));
    }
    const reason = project && !key ? tr("Выберите конфигурацию") : "";
    const update = command === "update";
    return [title, glyph, start, disabled || !!reason || busy(project && app.owner ? app : null),
      reason || (update && appFor(key) === app ? ideSettings.hint("update") : ""), update ? "wsUpdateIcon" : ""];
  }
  const management = listed ? [
    [tr("Привязать к {value}", { value: (owner?.label || tr("проекту")) + "" }), "plug", () => helpers.bindListed(listed), !owner || !!app.owner],
    [tr("Параметры подключения…"), "settings", () => app.owner ? bind(app) : bind(null, listed), !owner],
  ] : [
    cmd(tr("Отладка…"), "bug", "debug"),
    [tr("Назначить по умолчанию"), "star", () => change({ op: "default", id: app.id }), appFor(key) === app],
    [
      tr("Удалить привязку…"),
      "unlink",
      () =>
        modal(
          tr("Удалить привязку"),
          note(
            tr(
              "Отвязать «{name}» от проекта «{label}»? Сама база и запись в списке запуска сохранятся.",
              { name: (app.base.name) + "",
                label: (owner.label) + "" }
            ),
          ),
          tr("Отвязать"),
          () => change({ op: "unbind", id: app.id }),
        ),
    ],
    [tr("Открыть свойства…"), "settings", () => bind(app)],
  ];
  menuAt(e, [
    [tr("Запустить", {}, "start"), "play", () => launch(app), busy()],
    ...management,
    null,
    [tr("Запустить Конфигуратор"), "panels-top-left", () => launch(app, "designer"), busy()],
    null,
    cmd(tr("Обновить", {}, "update"), "database", "update"),
    cmd(tr("Полное сравнение с базой"), "git-compare", "compare"),
    cmd(tr("Полное обновление из проекта"), "database", "full"),
    cmd(tr("Обновить расширение…"), projectNode("extension"), "extension", !data.projects.some((p) => linkedExtension(p, key))),
    ...(listed ? [] : [[tr("Настроить обновляемые проекты…"), "list-checks", configure]]),
    null,
    cmd(tr("Выгрузить конфигурацию/расширение в XML…"), "folder-output", "exportXml"),
    cmd(tr("Импортировать конфигурацию/расширение в проект…"), "folder-input", "importProject"),
    null,
    cmd(tr("Сохранить конфигурацию в файл…"), "file-down", "cf"),
    cmd(tr("Выгрузить информационную базу…"), "archive", "backup"),
    cmd(tr("Загрузить информационную базу…"), "archive-restore", "restore"),
    null,
    [
      tr("Администрирование…"),
      "shield-check",
      () =>
        menuAt(e, [
          cmd(tr("Проверка модулей…"), "list-checks", "checkModules"),
          cmd(tr("Проверка конфигурации…"), "list-checks", "check"),
          cmd(tr("Проверка целостности базы…"), "database", "integrity"),
        ]),
    ],
    ...(listed ? [] : [[tr("Изменить размещение приложения…"), "map-pin", () => bind(app)]]),
  ]);
};

window.platformCommand = (command) => {
  const modes = {
    backup: "backup",
    restore: "restore",
  };
  const mode = modes[command];
  const info = {
    restore:
      tr("Файл DT → база. Конфигурация и данные базы будут полностью заменены. Убедитесь, что есть резервная копия."),
    backup: tr("База → новый файл DT вместе с данными."),
    checkModules: tr("Конфигуратор проверит модули основной конфигурации в базе. Файлы проекта, черновики и внешние обработки в проверку не входят."),
    check: tr("Проверить логическую целостность конфигурации."),
    integrity:
      tr("Только тестирование без исправлений. Может потребоваться монопольный доступ."),
  };
  return { mode, description: info[command] };
};

function syncOperation(app, command, title, helpers) {
  const { projects, current, details, linkedExtension, modal, note, select, val, run } = helpers;
  const mode = command === "compare" || command === "full" ? command : "auto";
  const compare = mode === "compare";
  const finish = compare ? tr("Сохранить и сравнить") : tr("Сохранить и обновить");
  const saveAndStart = async (ids, target) => {
    await saveTabs(unsavedTabs(ids));
    return start(target);
  };
  /** Without a choice of the target its own window lists what is not saved. */
  function direct(target) {
    const ids = target ? [target] : app.updates, list = unsavedTabs(ids);
    if (!list.length) return start(target);
    modal(title, note(app.base.name + " · " + details(app.base)) + unsavedList(list, ids), finish,
      () => saveAndStart(ids, target));
  }
  function start(target) {
    const extension = target && target !== app.owner ? target : undefined;
    return run(app, extension ? "extension" : "update", {
      syncMode: mode,
      extension,
      fullTarget: mode === "full" && !extension ? app.owner : undefined,
      confirm: mode === "compare" ? undefined : app.id,
    });
  }

  if (command === "update") return direct();
  const extensions = projects.filter((p) => linkedExtension(p, app.owner));
  if (compare && !extensions.length) return direct(app.owner);
  const targets = extensions.map((p) => [p.id, tr("Расширение · {label}", { label: (p.label) + "" })]);
  if (command !== "extension") {
    const owner = projects.find((p) => p.id === app.owner);
    targets.unshift([owner.id, tr("Конфигурация · {label}", { label: (owner.label) + "" })]);
  }
  const content = note(mode === "full"
    ? tr("В базе \"{name}\" будет заменена конфигурация или выбранное расширение. {value}", { name: (app.base.name) + "", value: (details(app.base)) + "" })
    : app.base.name + " · " + details(app.base)) +
    select(compare ? tr("Что сравнить") : tr("Что обновить"), "SyncTarget", targets, current.workspaceId) +
    '<div id="wsDrafts"></div>';
  const action = compare ? tr("Сравнить") : mode === "full" ? tr("Обновить полностью") : tr("Обновить", {}, "update");
  modal(title, content, action, () => saveAndStart([val("SyncTarget")], val("SyncTarget")));
  // The same window lists what is not saved in the chosen project.
  function listUnsaved() {
    const ids = [val("SyncTarget")], list = unsavedTabs(ids);
    $("wsDrafts").innerHTML = unsavedList(list, ids);
    $("wsApply").textContent = list.length ? finish : action;
  }
  $("wsSyncTarget").onchange = listUnsaved;
  listUnsaved();
}

/** The configuration or an extension goes straight from the base into a CF or CFE. */
function saveConfiguration(app, title, helpers) {
  const { projects: list, details, linkedExtension, modal, note, select, field, val, run, post } = helpers;
  const engines = [["designer", tr("Конфигуратор")], ["ibcmd", tr("Автономный сервер (ibcmd)")]];
  const known = list.filter(p => app.owner && linkedExtension(p, app.owner))
    .map(p => projects.nodes.find(n => n.workspaceId === p.id)?.data?.name).filter(Boolean);
  modal(title, note(app.base.name + " · " + details(app.base)) +
    select(tr("Что сохранить"), "Source", [], "") +
    `<div class="wsSelectionBar"><button type="button" id="wsReadExtensions">${esc(tr("Получить список расширений базы"))}</button></div>` +
    (app.base.kind === "file" ? select(tr("Выполнить через"), "Engine", engines, app.base.useStandalone ? "ibcmd" : "designer") : "") +
    field(tr("Файл"), "Target", "", "cf") +
    `<label class="wsCheck warning" hidden><input id="wsReplace" type="checkbox">${esc(tr("Заменить существующий файл"))}</label>`,
  tr("Начать"), async () => {
    const path = val("Target"), extension = source.value;
    if (!path) throw Error(tr("Укажите путь к файлу."));
    const { exists } = await post({ op: "dumpFile", id: app.id, extension, path });
    if (exists && !replace.checked) {
      replace.closest("label").hidden = false;
      throw Error(tr("Файл уже существует. Подтвердите замену или укажите другой путь."));
    }
    await run(app, "cf", { path, extension, engine: engine(), replace: exists });
  });
  const source = $("wsSource"), target = $("wsTarget"), replace = $("wsReplace"), read = $("wsReadExtensions");
  const engine = () => $("wsEngine")?.value;
  let proposed = "", reading;
  function offer(names) {
    const chosen = source.value;
    source.replaceChildren(new Option(tr("Конфигурация"), ""),
      ...names.map(name => new Option(tr("Расширение · {label}", { label: name }), name)));
    source.value = names.includes(chosen) ? chosen : "";
  }
  function ask() {
    replace.checked = false;
    replace.closest("label").hidden = true;
  }
  function showPath(path) {
    target.title = target.value = path;
    target.scrollLeft = target.scrollWidth;
  }
  async function propose() {
    const extension = source.value;
    ask();
    target.nextElementSibling.dataset.browse = extension ? "cfe" : "cf";
    const own = target.value !== proposed;
    if (own) showPath(target.value.replace(/\.cfe?$/i, extension ? ".cfe" : ".cf"));
    try {
      const { path } = await post({ op: "dumpFile", id: app.id, extension });
      if (!target.isConnected || source.value !== extension || own || target.value !== proposed) return;
      proposed = path;
      showPath(path);
    } catch (error) {
      if (target.isConnected) $("wsError").textContent = error.message;
    }
  }
  source.onchange = propose;
  target.oninput = () => {
    target.title = target.value;
    ask();
  };
  function stop() {
    if (!reading) return;
    const requestId = reading;
    reading = null;
    post({ op: "cancelExtensionList", requestId }).catch(error => status(error.message, true));
  }
  $("wsDialog").addEventListener("close", stop, { once: true });
  read.onclick = async () => {
    const requestId = reading = crypto.randomUUID();
    read.disabled = $("wsApply").disabled = true;
    read.textContent = tr("Получение списка расширений…");
    $("wsError").textContent = "";
    try {
      const { extensions } = await post({ op: "listExtensions", requestId, id: app.id, engine: engine() });
      if (reading !== requestId || !source.isConnected) return;
      offer(extensions);
      read.textContent = extensions.length ? tr("Расширений в базе: {count}", { count: extensions.length }) : tr("Расширений нет");
      await propose();
    } catch (error) {
      if (reading !== requestId || !source.isConnected) return;
      read.textContent = tr("Получить список расширений базы");
      $("wsError").textContent = error.message;
    } finally {
      if (reading === requestId) {
        reading = null;
        if (source.isConnected) read.disabled = $("wsApply").disabled = false;
      }
    }
  };
  offer(known);
  void propose();
}

window.platformOperation = (app, command, title, helpers) => {
  if (projectCommand(command))
    return syncOperation(app, command, title, helpers);

  if (command === "debug") return debugTools.launchDialog(app, helpers);
  if (command === "cf") return saveConfiguration(app, title, helpers);
  const { details, modal, note, select, field, val, run } = helpers;
  const overwrite = command === "restore";
  const { mode, description } = window.platformCommand(command);
  let content = note(app.base.name + " · " + details(app.base)) + note(description);
  const chooseEngine = app.base.kind === "file" && mode;
  if (chooseEngine) content += select(tr("Выполнить через"), "Engine", [
    ["designer", tr("Конфигуратор")], ["ibcmd", tr("Автономный сервер (ibcmd)")],
  ], app.base.useStandalone ? "ibcmd" : "designer");
  if (mode) content += field(tr("Файл"), "Target", "", mode);
  if (overwrite)
    content +=
      `<label class="wsCheck warning"><input id="wsConfirm" required type="checkbox">${esc(tr('Подтверждаю изменение базы "{name}"', { name: app.base.name }))}</label>`;
  modal(title, content, overwrite ? tr("Выполнить") : tr("Начать"), async () => {
    const target = mode ? val("Target") : "";
    await run(app, command, {
      path: target,
      engine: chooseEngine ? val("Engine") : undefined,
      confirm: overwrite && $("wsConfirm").checked ? app.id : null,
    });
  });
  if (mode === "backup" && window.oneCChooseFile)
    $("wsTarget").dataset.suggest = app.base.name.replace(/[\\/:*?"<>|]/g, "_") + ".dt";
};

// Shared by application properties and the database import assistant.
window.createPlatformLogin = (field, val, dialog, supportsWindowsAuth, { note, post, progress }) => {
  function missingBase(body) {
    const prompt = document.createElement("dialog");
    prompt.id = "wsMissingBase";
    prompt.setAttribute("aria-labelledby", "wsMissingTitle");
    const standalone = (body.application || body.base).useStandalone;
    prompt.innerHTML = '<form method="dialog"><div class="wsBar"><strong id="wsMissingTitle">' +
      `${esc(tr("В этой папке нет базы 1С"))}</strong></div>` + note(body.base.folder) +
      note(standalone ? tr("Базу создаст ibcmd.") : tr("Базу создаст Конфигуратор.")) +
      note(tr("В новой базе нет пользователей. IDE не сохранит имя пользователя и пароль для этой базы.")) +
      `<div class="wsFoot"><button value="create">${esc(tr("Создать пустую базу"))}</button>` +
      `<button value="browse">${esc(tr("Выбрать другую папку"))}</button><button value="cancel" autofocus>${esc(tr("Отмена"))}</button></div></form>`;
    document.body.append(prompt);
    return new Promise(resolve => {
      prompt.onclose = () => {
        prompt.remove();
        resolve(prompt.returnValue);
      };
      prompt.showModal();
    });
  }
  async function browse(mode, name = "") {
    if (mode === "folder" && window.oneCChooseFolder) return window.oneCChooseFolder(name);
    if (mode !== "folder" && window.oneCChooseFile) return window.oneCChooseFile(mode, name);
    return (await post({ mode }, "browse")).path;
  }
  async function offerCreation(body, chooseFolder) {
    const action = await missingBase(body);
    if (action === "create") {
      progress(await post({ ...body, createBase: true }), true);
      return;
    }
    if (action === "browse") {
      const path = await browse("folder");
      if (path) chooseFolder(path);
    }
    return false;
  }

  const loginFields = (application) =>
    (application ? '<label class="wsCheck"><input type="checkbox" id="wsUseStandalone" aria-describedby="wsWorkHint">' +
      `${esc(tr("Использовать автономный сервер"))}</label>` +
      `<p id="wsWorkHint" hidden>${esc(tr("В выбранной версии платформы нет ibcmd. Для дальнейшей работы выберите Конфигуратор."))}</p>` +
      '<label class="wsCheck"><input type="checkbox" id="wsKeepConnection">' +
      `${esc(tr("Держать соединение с базой"))}</label>` : "") +
    `<label class="wsCheck" hidden title="${esc(tr("По умолчанию быстрая выгрузка выключена. IDE запомнит ваш выбор для этой базы."))}">` +
    '<input type="checkbox" id="wsFastExport" aria-describedby="wsFastHint">' +
      `${esc(tr("Быстрая выгрузка конфигурации (ibcmd-rs)"))}</label>` +
    `<p id="wsFastHint" role="status" hidden>${esc(tr("Доступна только для платформы {version}", { version: document.documentElement.dataset.fastFamilies }))}</p>` +
    `<label class="wsCheck"><input type="checkbox" id="wsWindowsAuth">${esc(tr("Вход Windows (в том числе доменный)"))}</label>` +
    (application ? "" : '<div class="wsCredentials">') +
    field(tr("Пользователь 1С"), "User", "", "", tr("По умолчанию")) +
    `<label class="wsField"><span>${esc(tr("Пароль 1С"))}</span><span class="wsInput">` +
    '<input id="wsPassword" type="password" autocomplete="new-password" maxlength="1024"></span></label>' +
    (application ? "" : '<button type="button" id="wsPasswordHelp" aria-describedby="wsLoginHint" ' +
      `aria-label="${esc(tr("Сохранение пароля 1С"))}">!</button><span role="tooltip" id="wsLoginHint"></span></div>`) +
    `<label class="wsCheck"><input type="checkbox" id="wsKeepPassword">${esc(tr("Использовать сохранённый пароль"))}</label>` +
    (application ? `<p id="wsLoginHint">${esc(tr("Пароль будет зашифрован для текущего пользователя."))}</p>` : "");

  // The import assistant has no application checkboxes and passes usesStandalone instead.
  function loginControls(changed, usesStandalone, installed) {
    const engine = $("wsUseStandalone"), windows = $("wsWindowsAuth"), user = $("wsUser");
    const fast = $("wsFastExport");
    const password = $("wsPassword"), keep = $("wsKeepPassword"), connection = $("wsKeepConnection");
    const standalone = usesStandalone || (() => !engine.closest("label").hidden && engine.checked);
    let savedId, selected, work, preferFast;
    const supported = new Set(document.documentElement.dataset.ibcmdVersions?.split(" "));
    const fastBuilds = new Set(document.documentElement.dataset.fastBuilds?.split(" ").filter(Boolean));
    function selectedBuild() {
      const version = val("Version");
      return installed ? installed.find(v => !version || v === version || v.startsWith(version + ".")) : version;
    }
    function show() {
      const build = selectedBuild();
      if (engine) {
        engine.disabled = !!build && !supported.has(build);
        engine.checked = work && (!engine.disabled || val("Storage") === "server");
        $("wsWorkHint").hidden = !engine.disabled;
      }
      const active = standalone();
      const visible = selected && (active || $("wsReadServer")?.checked);
      fast.closest("label").hidden = !visible;
      fast.disabled = !fastBuilds.has(build);
      fast.checked = !fast.disabled && preferFast;
      $("wsFastHint").hidden = !visible || !fast.disabled;
      windows.closest("label").hidden = !supportsWindowsAuth() || active || !selected;
      const explicit = selected && (active || !windows.checked);
      user.closest("label").hidden = !explicit;
      password.closest("label").hidden = $("wsLoginHint").hidden = !explicit;
      if (usesStandalone) password.closest(".wsCredentials").hidden = !explicit;
      keep.closest("label").hidden = !explicit || !savedId;
      password.disabled = keep.checked;
      password.placeholder = keep.checked ? tr("Пароль сохранён") : "";
    }
    function resetSecret() {
      password.value = "";
      keep.checked = false;
      savedId = undefined;
      show();
      changed();
    }
    windows.onchange = keep.onchange = () => {
      password.value = "";
      show();
      changed();
    };
    if (engine) engine.onchange = () => {
      work = engine.checked;
      windows.onchange();
    };
    fast.onchange = () => {
      preferFast = fast.checked;
      changed();
    };
    user.oninput = resetSecret;
    password.oninput = changed;
    return {
      get fastSupported() {
        return fastBuilds.has(selectedBuild());
      },
      get fastPreference() {
        return preferFast;
      },
      set fastPreference(value) {
        preferFast = value;
      },
      reset(entry, id) {
        selected = !!entry;
        preferFast = entry?.fastExport === true;
        if (engine) {
          engine.closest("label").hidden = !selected;
          work = entry?.useStandalone === true;
          connection.checked = entry?.keepConnection === true;
        }
        windows.checked = supportsWindowsAuth() && entry?.windowsAuth === true;
        user.value = entry?.user || "";
        password.value = "";
        savedId = entry?.hasPassword && id;
        keep.checked = !!savedId;
        show();
      },
      resetSecret,
      show,
      values() {
        const windowsAuth = !standalone() && windows.checked;
        const params = { windowsAuth, user: windowsAuth ? "" : val("User") };
        // Keep the preference when a different platform temporarily disables the checkbox.
        params.fastExport = preferFast;
        if (engine) Object.assign(params, { useStandalone: standalone(), keepConnection: connection.checked });
        if (selected && !windowsAuth) {
          if (keep.checked) params.passwordFrom = savedId;
          else params.password = password.value;
        }
        return params;
      },
    };
  }
  // Keep only the submitted wizard's DOM identity. Credentials stay in its fields.
  let importing;
  dialog.onclose = () => {
    if (!dialog.open && $("wsPassword") && !importing?.connection?.isConnected) $("wsPassword").value = "";
  };
  function watchImport(chain) {
    importing = { chain, connection: $("wsConnection") };
  }
  function checkImport(chains) {
    if (!importing) return;
    const job = chains.find(item => item.chainId === importing.chain);
    if (!job || job.state === "running") return;
    const request = importing;
    const { connection } = request;
    if (!connection?.isConnected || !job.loginError) {
      importing = null;
      if (connection?.isConnected) $("wsPassword").value = "";
      return;
    }
    // An immediate failure can arrive before the submit handler closes the wizard.
    setTimeout(() => {
      if (importing !== request) return;
      importing = null;
      if (!connection.isConnected || dialog.open) return;
      connection.open = true;
      $("wsError").textContent = job.message;
      dialog.showModal();
      const password = $("wsPassword");
      (password.disabled ? $("wsKeepPassword") : password).focus();
    }, 0);
  }
  return { loginFields, loginControls, browse, offerCreation, watchImport, checkImport };
};
