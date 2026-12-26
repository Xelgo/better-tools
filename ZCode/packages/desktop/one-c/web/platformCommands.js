const projectCommand = command => ["update", "extension", "compare", "full"].includes(command);

window.listedBaseRow = (base, kind, address, bind, menu) => {
  const row = document.createElement("button");
  row.dataset.base = base.listedId;
  row.innerHTML = icon(base.kind === "file" ? "database" : "server") +
    "<span>" + esc(base.name) + "</span><small>" + kind + "</small>";
  row.title = address + (bind ? " · Двойной щелчок для привязки" : "");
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
      "Обновляемые проекты",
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
              (p.owner ? " · расширение" : " · конфигурация") +
              "</label>",
          )
          .join("") +
        note(
          "Сначала обновляется конфигурация, затем выбранные расширения. При ошибке следующие шаги не выполняются.",
        ),
      "Сохранить",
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
      modal("Привязать базу к проекту и продолжить?",
        note('База "' + app.base.name + '" · проект "' + owner.label + '"'),
        "Привязать и продолжить", () => helpers.bindListed(listed, run));
    }
    const reason = project && !key ? "Выберите конфигурацию" : "";
    const update = command === "update";
    return [title, glyph, start, disabled || !!reason || busy(project && app.owner ? app : null),
      reason || (update && appFor(key) === app ? ideSettings.hint("update") : ""), update ? "wsUpdateIcon" : ""];
  }
  const management = listed ? [
    ["Привязать к " + (owner?.label || "проекту"), "plug", () => helpers.bindListed(listed), !owner || !!app.owner],
    ["Параметры подключения…", "settings", () => app.owner ? bind(app) : bind(null, listed), !owner],
  ] : [
    cmd("Отладка…", "bug", "debug"),
    ["Назначить по умолчанию", "star", () => change({ op: "default", id: app.id }), appFor(key) === app],
    [
      "Удалить привязку…",
      "unlink",
      () =>
        modal(
          "Удалить привязку",
          note(
            "Отвязать «" +
              app.base.name +
              "» от проекта «" +
              owner.label +
              "»? Сама база и запись в списке запуска сохранятся.",
          ),
          "Отвязать",
          () => change({ op: "unbind", id: app.id }),
        ),
    ],
    ["Открыть свойства…", "settings", () => bind(app)],
  ];
  menuAt(e, [
    ["Запустить", "play", () => launch(app), busy()],
    ...management,
    null,
    ["Запустить Конфигуратор", "panels-top-left", () => launch(app, "designer"), busy()],
    null,
    cmd("Обновить", "database", "update"),
    cmd("Полное сравнение с базой", "git-compare", "compare"),
    cmd("Полное обновление из проекта", "database", "full"),
    cmd("Обновить расширение…", projectNode("extension"), "extension", !data.projects.some((p) => linkedExtension(p, key))),
    ...(listed ? [] : [["Настроить обновляемые проекты…", "list-checks", configure]]),
    null,
    cmd("Выгрузить конфигурацию/расширение в XML…", "folder-output", "exportXml"),
    cmd("Импортировать конфигурацию/расширение в проект…", "folder-input", "importProject"),
    null,
    cmd("Сохранить конфигурацию в файл…", "file-down", "cf"),
    cmd("Выгрузить информационную базу…", "archive", "backup"),
    cmd("Загрузить информационную базу…", "archive-restore", "restore"),
    null,
    [
      "Администрирование…",
      "shield-check",
      () =>
        menuAt(e, [
          cmd("Проверка конфигурации…", "list-checks", "check"),
          cmd("Проверка целостности базы…", "database", "integrity"),
        ]),
    ],
    ...(listed ? [] : [["Изменить размещение приложения…", "map-pin", () => bind(app)]]),
  ]);
};

window.platformCommand = (command) => {
  const modes = {
    cf: "cf",
    backup: "backup",
    restore: "restore",
  };
  const mode = modes[command];
  const info = {
    restore:
      "Файл DT → база. Конфигурация и данные базы будут полностью заменены. Убедитесь, что есть резервная копия.",
    backup: "База → новый файл DT вместе с данными.",
    cf: "Конфигурация базы → новый файл CF.",
    check: "Проверить логическую целостность конфигурации.",
    integrity:
      "Только тестирование без исправлений. Может потребоваться монопольный доступ.",
  };
  return { mode, description: info[command] };
};

function syncOperation(app, command, title, helpers) {
  const { projects, current, details, linkedExtension, modal, note, select, val, run } = helpers;
  const mode = command === "compare" || command === "full" ? command : "auto";
  const compare = mode === "compare";
  const finish = compare ? "Сохранить и сравнить" : "Сохранить и обновить";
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
  const targets = extensions.map((p) => [p.id, "Расширение · " + p.label]);
  if (command !== "extension") {
    const owner = projects.find((p) => p.id === app.owner);
    targets.unshift([owner.id, "Конфигурация · " + owner.label]);
  }
  const content = note(mode === "full"
    ? 'В базе "' + app.base.name + '" будет заменена конфигурация или выбранное расширение. ' + details(app.base)
    : app.base.name + " · " + details(app.base)) +
    select(compare ? "Что сравнить" : "Что обновить", "SyncTarget", targets, current.workspaceId) +
    '<div id="wsDrafts"></div>';
  const action = compare ? "Сравнить" : mode === "full" ? "Обновить полностью" : "Обновить";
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

window.platformOperation = (app, command, title, helpers) => {
  if (projectCommand(command))
    return syncOperation(app, command, title, helpers);

  if (command === "debug") return debugTools.launchDialog(app, helpers);
  const { details, modal, note, select, field, val, run } = helpers;
  const overwrite = command === "restore";
  const { mode, description } = window.platformCommand(command);
  let content = note(app.base.name + " · " + details(app.base)) + note(description);
  const chooseEngine = app.base.kind === "file" && mode;
  if (chooseEngine) content += select("Выполнить через", "Engine", [
    ["designer", "Конфигуратор"], ["ibcmd", "Автономный сервер (ibcmd)"],
  ], app.base.useStandalone ? "ibcmd" : "designer");
  if (mode) content += field("Файл", "Target", "", mode);
  if (overwrite)
    content +=
      '<label class="wsCheck warning"><input id="wsConfirm" required type="checkbox">Подтверждаю изменение базы "' +
      esc(app.base.name) +
      '"</label>';
  modal(title, content, overwrite ? "Выполнить" : "Начать", async () => {
    const target = mode ? val("Target") : "";
    await run(app, command, {
      path: target,
      engine: chooseEngine ? val("Engine") : undefined,
      confirm: overwrite && $("wsConfirm").checked ? app.id : null,
    });
  });
};

// Shared by application properties and the database import assistant.
window.createPlatformLogin = (field, val, dialog, supportsWindowsAuth, { note, post, progress }) => {
  function missingBase(body) {
    const prompt = document.createElement("dialog");
    prompt.id = "wsMissingBase";
    prompt.setAttribute("aria-labelledby", "wsMissingTitle");
    const standalone = (body.application || body.base).useStandalone;
    prompt.innerHTML = '<form method="dialog"><div class="wsBar"><strong id="wsMissingTitle">' +
      'В этой папке нет базы 1С</strong></div>' + note(body.base.folder) +
      note("Базу создаст " + (standalone ? "ibcmd." : "Конфигуратор.")) +
      note("В новой базе нет пользователей. IDE не сохранит имя пользователя и пароль для этой базы.") +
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
    (application ? '<label class="wsCheck"><input type="checkbox" id="wsUseStandalone">' +
      "Использовать автономный сервер</label>" +
      '<label class="wsCheck"><input type="checkbox" id="wsKeepConnection">' +
      "Держать соединение с базой</label>" : "") +
    '<label class="wsCheck"><input type="checkbox" id="wsWindowsAuth">Вход Windows (в том числе доменный)</label>' +
    field("Пользователь 1С", "User", "", "", "По умолчанию") +
    '<label class="wsField"><span>Пароль 1С</span><span class="wsInput">' +
    '<input id="wsPassword" type="password" autocomplete="new-password" maxlength="1024"></span></label>' +
    '<label class="wsCheck"><input type="checkbox" id="wsKeepPassword">Использовать сохранённый пароль</label>' +
    '<p id="wsLoginHint">Пароль будет зашифрован для текущего пользователя.</p>';

  // The import assistant has no application checkboxes and passes usesStandalone instead.
  function loginControls(changed, usesStandalone) {
    const engine = $("wsUseStandalone"), windows = $("wsWindowsAuth"), user = $("wsUser");
    const password = $("wsPassword"), keep = $("wsKeepPassword"), connection = $("wsKeepConnection");
    const standalone = usesStandalone || (() => !engine.closest("label").hidden && engine.checked);
    let savedId, selected;
    function show() {
      const active = standalone();
      windows.closest("label").hidden = !supportsWindowsAuth() || active || !selected;
      const explicit = selected && (active || !windows.checked);
      user.closest("label").hidden = !explicit;
      password.closest("label").hidden = $("wsLoginHint").hidden = !explicit;
      keep.closest("label").hidden = !explicit || !savedId;
      password.disabled = keep.checked;
      password.placeholder = keep.checked ? "Пароль сохранён" : "";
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
    if (engine) engine.onchange = windows.onchange;
    user.oninput = resetSecret;
    password.oninput = changed;
    return {
      reset(entry, id) {
        selected = !!entry;
        if (engine) {
          engine.closest("label").hidden = entry?.kind !== "file";
          engine.checked = entry?.useStandalone === true;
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
        if (engine) Object.assign(params, { useStandalone: standalone(), keepConnection: connection.checked });
        if (selected && !windowsAuth) {
          if (keep.checked) params.passwordFrom = savedId;
          else params.password = password.value;
        }
        return params;
      },
    };
  }
  dialog.onclose = () => {
    if (!dialog.open && $("wsPassword")) $("wsPassword").value = "";
  };
  return { loginFields, loginControls, browse, offerCreation };
};
