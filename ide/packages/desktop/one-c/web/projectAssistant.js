// Dialog drafts live here. Only the reader can create sources or register projects.
window.createProjectAssistant = ({ state, post, change, modal, field, select, note, val, projectNode, loginFields, loginControls, bindBrowse, browse, details }) => {
  const templates = {
    configuration: [tr("Создать новую конфигурацию"), tr("Новая конфигурация"), "Конфигурация"],
    extension: [tr("Создать новое расширение конфигурации"), tr("Новое расширение"), "Расширение"],
    externalFolder: [tr("Создать внешние обработки/отчёты"), tr("Внешние обработки и отчёты"), "Внешние"],
  };
  const actions = [
    [tr("Получить из Git"), "git-branch", git],
    [tr("Найти в папке"), "folder-search", () => scan("folder")],
  ];
  function button(title, glyph, action) {
    const el = document.createElement("button");
    el.type = "button";
    el.innerHTML = icon(glyph) + esc(title);
    el.onclick = action;
    return el;
  }
  function buttons() {
    const box = document.createElement("div");
    box.className = "wsShortcuts";
    const launch = button(tr("Помощник проектов"), "folder-plus", open);
    launch.id = "wsAssistant";
    box.append(launch);
    for (const args of actions) box.append(button(...args));
    return box;
  }
  const commands = [
    ...Object.entries(templates).map(([key, [title]]) => ({
      create: key,
      action: [title, projectNode(key), () => create(key)],
    })),
    { action: [tr("Создать проект…"), "plus", open], homeOnly: true },
    null,
    {
      action: [tr("Импорт конфигурации и расширений из информационной базы"), "database", () => database()],
      id: "wsDatabaseImport",
    },
    {
      action: [tr("Импорт обработок и отчётов из EPF, ERF и XML"), "files", () => scan("external")],
      id: "wsExternalImport",
    },
    { action: [tr("Импорт проектов из Git"), "git-branch", git] },
    { action: [tr("Импорт проекта из папки…"), "folder-search", () => scan("folder")] },
  ];
  function choices(box, home) {
    box.className = "wsChoices";
    box.innerHTML = home ? `<p>${esc(tr("В рабочей области ещё нет проектов."))}</p>` : "";
    for (const command of commands) {
      if (!command) {
        box.append(document.createElement("hr"));
        continue;
      }
      if (!home && command.homeOnly) continue;
      const el = button(...command.action);
      if (command.create) el.dataset.create = command.create;
      if (!home && command.id) el.id = command.id;
      box.append(el);
    }
  }
  function open() {
    modal(tr("Помощник проектов"), '<div id="wsChoices"></div>', "", () => {});
    choices($("wsChoices"), false);
  }
  function versions(value = state().versions[0]) {
    const items = state().versions.map((v) => [v, v]);
    return select(
      tr("Платформа 1С"),
      "Version",
      items.length ? items : [["", tr("Не установлена")]],
      value,
    );
  }
  const owners = () =>
    state()
      .projects.filter((p) => p.kind === "configuration")
      .map((p) => [p.id, p.label + " · " + p.path]);
  const check = (key, text, checked = true) =>
    '<label class="wsCheck"><input type="checkbox" id="ws' +
    key +
    '" ' +
    (checked ? "checked" : "") +
    ">" +
    esc(text) +
    "</label>";
  function pathPreview() {
    const path = val("Path");
    $("wsDestination").textContent = path
      ? path.replace(/[\\/]+$/, "") + (path.includes("\\") ? "\\" : "/") + val("Label")
      : "";
  }
  function syncName(source, target, transform = (s) => s) {
    let edited = false;
    target.addEventListener("input", () => {
      edited = true;
    });
    source.addEventListener("input", () => {
      if (!edited) target.value = transform(source.value.trim());
    });
  }
  async function progress(message, fn) {
    const apply = $("wsApply"),
      original = apply.textContent;
    apply.textContent = message;
    try {
      await fn();
    } finally {
      if (apply.textContent === message) apply.textContent = original;
    }
  }
  function create(kind) {
    const [, title, name] = templates[kind];
    const extension = kind === "extension";
    const external = kind === "externalFolder";
    const defaultPath = (extension ? state().extensionParentPath : null) ?? state().workspacePath;
    const synonym = (s) => s.replace(/([а-яёa-z])([А-ЯЁA-Z])/g, "$1 $2");
    const type = extension ? tr("Пустое расширение") : tr("Пустая конфигурация");
    modal(
      title,
      '<div class="wsWizard">' +
        (external ? "" : note(type) + field(tr("Имя"), "Name", name) +
          field(tr("Синоним"), "Synonym", synonym(name)) + field(tr("Комментарий"), "Comment")) +
        (extension ? field(tr("Префикс"), "Prefix", "Расш1_") + select(tr("Назначение", {}, "extension"), "Purpose", [
          ["", tr("По умолчанию")], ["Patch", tr("Исправление")], ["Customization", tr("Адаптация")], ["AddOn", tr("Дополнение")],
        ], "") : "") +
        (external ? "" : "<hr>") +
        field(tr("Имя проекта"), "Label", name) +
        check("DefaultPath", tr("Расположение по умолчанию"), Boolean(defaultPath)) +
        field(tr("Расположение"), "Path", defaultPath, "folder") +
        '<p id="wsDestination"></p>' +
        (kind === "configuration"
          ? ""
          : select(tr("Базовый проект"), "Parent", [["", tr("Без конфигурации")], ...owners()], "")) +
        versions() +
        "</div>",
      tr("Готово"),
      () =>
        progress(tr("Создание…"), () =>
          change({
            op: "newProject",
            kind,
            ...(external ? {} : { name: val("Name"), synonym: val("Synonym"), comment: val("Comment") }),
            prefix: extension ? val("Prefix") : "",
            ...(extension && val("Purpose") ? { purpose: val("Purpose") } : {}),
            label: val("Label"),
            path: val("Path"),
            owner: kind === "configuration" ? "" : val("Parent"),
            version: val("Version"),
          }),
        ),
      open,
    );
    if (!external) {
      syncName($("wsName"), $("wsSynonym"), synonym);
      syncName($("wsName"), $("wsLabel"));
      $("wsName").addEventListener("input", pathPreview);
    }
    for (const key of ["wsLabel", "wsPath"]) $(key).oninput = pathPreview;
    const defaultLocation = $("wsDefaultPath");
    defaultLocation.disabled = !defaultPath;
    defaultLocation.onchange = () => {
      const checked = defaultLocation.checked;
      if (checked) $("wsPath").value = defaultPath;
      $("wsPath").closest("label").hidden = checked;
      pathPreview();
    };
    defaultLocation.onchange();
    $(external ? "wsLabel" : "wsName").select();
  }

  function externalMember(project, importing = false) {
    modal(
      importing ? tr("Подключить обработку или отчёт") : tr("Создать обработку или отчёт"),
      importing
        ? field(tr("Файл"), "Path", "", "processor", tr("Файл .xml, .epf или .erf"))
        : select(tr("Вид"), "Kind", [["processor", tr("Внешняя обработка")], ["report", tr("Внешний отчёт")]], "processor") +
          field(tr("Имя"), "Name"),
      importing ? tr("Подключить") : tr("Создать"),
      () => progress(importing ? tr("Подключение…") : tr("Создание…"), () => change(importing
        ? { op: "importExternalMember", id: project.id, path: val("Path") }
        : { op: "newExternalMember", id: project.id, kind: val("Kind"), name: val("Name") })),
    );
    $(importing ? "wsPath" : "wsName").focus();
  }

  function git() {
    let mode;
    modal(
      tr("Импорт проектов из Git"),
      `<div class="wsWizard"><strong>${esc(tr("Выберите репозиторий"))}</strong>` +
        field(tr("Фильтр"), "Filter", "", "", tr("Введите текст фильтра")) +
        '<div class="wsChoices" id="wsGitChoices"></div></div>',
      tr("Далее"),
      () => scan(mode, state().workspacePath, git),
      open,
    );
    $("wsApply").disabled = true;
    const list = $("wsGitChoices");
    for (const [key, title, glyph] of [
      ["folder", tr("Существующий локальный репозиторий"), "folder-git-2"],
      ["git", tr("Клонировать URI"), "git-branch"],
    ]) {
      const el = button(title, glyph, () => {
        mode = key;
        for (const b of list.children) b.setAttribute("aria-pressed", String(b === el));
        $("wsApply").disabled = false;
      });
      el.ondblclick = () => $("wsApply").click();
      list.append(el);
    }
    $("wsFilter").oninput = () => {
      for (const el of list.children) {
        el.hidden = !el.textContent.toLowerCase().includes(val("Filter").toLowerCase());
        if (el.getAttribute("aria-pressed") === "true") $("wsApply").disabled = el.hidden;
      }
    };
  }
  function scan(mode, path = state().workspacePath, back = open) {
    const clone = mode === "git",
      external = mode === "external";
    const title = clone
      ? tr("Клонировать репозиторий")
      : external
        ? tr("Импорт внешних объектов")
        : tr("Поиск проектов 1С");
    modal(
      title,
      '<div class="wsWizard">' +
        (clone
          ? field(
              tr("URI или путь"),
              "Repository",
              "",
              "folder",
              tr("HTTPS, SSH или локальный репозиторий"),
            )
          : "") +
        field(clone ? tr("Куда клонировать") : tr("Из каталога"), "Path", path, "folder") +
        (clone
          ? field(tr("Новая папка"), "Folder") +
            note(
              tr("Используются настройки Git. Укажите адрес без пароля и токена. После отмены выбора проектов копия останется на диске."),
            )
          : check("Recursive", tr("Искать во вложенных папках")) +
            note(
              external
                ? tr("Поддерживаются XML, EPF и ERF.")
                : tr("Поиск конфигураций, расширений, внешних обработок и отчётов по XML."),
            )) +
        "</div>",
      clone ? tr("Клонировать") : tr("Далее"),
      () =>
        progress(clone ? tr("Клонирование…") : tr("Поиск…"), async () => {
          const result = await post(
            {
              mode,
              path: val("Path"),
              recursive: clone || $("wsRecursive").checked,
              ...(clone ? { repository: val("Repository"), folder: val("Folder") } : {}),
            },
            "discover",
          );
          selection(result, external, back);
        }),
      back,
    );
    if (clone)
      syncName($("wsRepository"), $("wsFolder"), (s) =>
        s
          .replace(/[\\/]+$/, "")
          .split(/[\\/:]/)
          .pop()
          .replace(/\.git$/i, ""),
      );
  }

  function toggles() {
    return (
      '<div class="wsSelectionBar"><strong id="wsCount"></strong>' +
      `<button type="button" id="wsAll">${esc(tr("Выбрать все"))}</button><button type="button" id="wsNone">${esc(tr("Снять все"))}</button></div>`
    );
  }
  function bindToggles(list, refresh) {
    const boxes = () => [...list.querySelectorAll('input[type="checkbox"]:enabled')];
    const update = () => {
      const count = boxes().filter((b) => b.checked).length;
      $("wsCount").textContent = tr("Выбрано {count} из {length}", { count: (count) + "", length: (boxes().length) + "" });
      refresh(count);
    };
    for (const id of ["wsAll", "wsNone"])
      $(id).onclick = () => {
        for (const b of boxes()) b.checked = id === "wsAll";
        update();
      };
    list.onchange = update;
    update();
  }
  function selection(result, external, back) {
    const { root, projects, skipped, revision } = result;
    const rows = [];
    const selected = () => rows.filter((r) => r.box.checked);
    const path = (p) => (p.relative === "." ? root : p.relative);
    const skippedNote = skipped.length
      ? note(tr("Пропущено {length} · {value}", { length: (skipped.length) + "", value: (skipped.slice(0, 3).join(", ")) + "" }))
      : "";
    modal(
      tr("Выберите проекты"),
      '<div class="wsWizard">' +
        note(root) +
        skippedNote +
        (projects.length
          ? toggles()
          : note(tr("Подходящих проектов не найдено. Проверьте папку и формат выгрузки."))) +
        (projects.length
          ? `<div class="wsColumns"><span>${esc(tr("Исходники"))}</span><span>${esc(tr("Имя проекта"))}</span><span>${esc(tr("Базовый проект"))}</span></div>`
          : "") +
        '<div id="wsCandidates"></div>' +
        (external ? versions() : "") +
        note(tr("Базовый проект можно выбрать позже. Привязки сохраняются в этой рабочей области.")) +
        "</div>",
      tr("Готово"),
      () =>
        progress(tr("Подключение…"), () =>
          change({
            op: "import",
            root,
            revision,
            version: external ? val("Version") : "",
            items: selected().map(({ item, parent, label }) => ({
              ...item,
              label: label.value.trim(),
              owner: parent?.value || "",
            })),
          }),
        ),
      () => scan(external ? "external" : "folder", root, back),
    );
    const list = $("wsCandidates");
    $("wsApply").disabled = true;
    if (!projects.length) return;
    for (const item of projects) {
      const row = document.createElement("div");
      row.className = "wsCandidate";
      const type =
        item.kind === "configuration"
          ? tr("Конфигурация")
          : item.kind === "extension"
            ? tr("Расширение")
            : item.kind === "externalFolder"
              ? tr("Папка внешних объектов")
              : item.type === "ExternalReport" ? tr("Внешний отчёт") : tr("Внешняя обработка");
      row.innerHTML =
        '<label><input type="checkbox" ' +
        (item.registered ? "disabled" : "checked") +
        ">" +
        "<span><strong>" +
        esc(item.name) +
        "</strong> · " +
        esc(type) +
        "<small>" +
        esc(path(item)) +
        "</small></span></label>" +
        (item.registered
          ? `<small>${esc(tr("Уже подключён"))}</small>`
          : `<input aria-label="${esc(tr("Имя проекта"))}" title="${esc(tr("Имя проекта"))}" value="` +
            esc(item.name) +
            '">' +
            (item.kind !== "configuration" ? `<select aria-label="${esc(tr("Базовый проект"))}"></select>` : ""));
      row.title = item.uuid ? "UUID " + item.uuid : path(item);
      rows.push({
        item,
        box: row.querySelector("input"),
        label: row.querySelector(":scope > input"),
        parent: row.querySelector("select"),
      });
      list.append(row);
    }
    bindToggles(list, (count) => {
      $("wsApply").disabled = !count;
      const configs = [
        ...owners(),
        ...selected()
          .filter((r) => r.item.kind === "configuration")
          .map((r) => ["new:" + r.item.relative, r.label.value + " · " + path(r.item)]),
      ];
      for (const { parent, label, box } of rows) {
        if (label) label.disabled = !box.checked;
        if (!parent) continue;
        const before = parent.value;
        parent.replaceChildren(new Option(tr("Без конфигурации"), ""));
        for (const [id, text] of configs) parent.add(new Option(text, id, false, id === before));
        parent.disabled = !box.checked || !configs.length;
      }
    });
  }

  function chooseExtensionOwner(configs) {
    const dialog = document.createElement("dialog");
    dialog.id = "wsOwnerDialog";
    dialog.setAttribute("aria-labelledby", "wsOwnerTitle");
    dialog.innerHTML =
      `<div class="wsBar"><strong id="wsOwnerTitle">${esc(tr("Выберите основную конфигурацию"))}</strong></div>` +
      '<div class="wsOwnerList">' +
      configs.map((p, i) =>
        '<label><input type="radio" name="wsOwner" aria-label="' + esc(p.label) +
        '" aria-describedby="wsOwnerPath' + i + '" value="' + esc(p.id) + '">' +
        '<span><strong>' + esc(p.label) + '</strong><small id="wsOwnerPath' + i + '">' +
        esc(p.path) + '</small></span></label>',
      ).join("") +
      `</div><div class="wsFoot"><button type="button" disabled>${esc(tr("Импорт"))}</button>` +
      `<button type="button">${esc(tr("Отмена"))}</button></div>`;
    const [apply, cancel] = dialog.querySelectorAll("button");
    dialog.onchange = () => { apply.disabled = false; };
    apply.onclick = () => dialog.close(dialog.querySelector("input:checked").value);
    cancel.onclick = () => dialog.close();
    $("wsDialog").append(dialog);
    return new Promise((resolve) => {
      dialog.onclose = () => {
        dialog.remove();
        resolve(dialog.returnValue);
      };
      dialog.showModal();
    });
  }

  // A reopened dialog must read the last change even if the previous dialog closed during a save.
  let savingMode = Promise.resolve();
  function importMode(base, changes) {
    const address = base.kind === "server"
      ? { server: base.server, ref: base.ref, directRead: base.directRead } : { folder: base.folder };
    const request = () => post({ ...address, ...changes }, "import-mode");
    const result = savingMode.then(request, request);
    if (changes) savingMode = result;
    return result;
  }
  function database({ exportApp: app, importApp } = {}) {
    const same = (a, b) => a.name === b.name && a.folder === b.folder && a.ref === b.ref && a.server === b.server;
    const bases = importApp
      ? [importApp.base, ...state().bases.filter((b) => !same(b, importApp.base))]
      : [...state().bases];
    for (const { base } of state().apps)
      if (!bases.some((b) => same(b, base))) bases.push(base);
    let entry = app?.base, choose, reading;
    const base = () => {
      if (!entry) throw Error(tr("Выберите базу из списка или укажите её папку."));
      return { ...entry, version: val("Version"), useStandalone: entry.kind === "file" && $("wsEngine").checked,
        ...login.values(), ...db.values($("wsEngine").checked) };
    };
    const exportEngine = () => $("wsEngine")?.value;
    const engines = [["designer", tr("Конфигуратор, один поток")], ["ibcmd", tr("Автономный сервер (ibcmd), все потоки")]];
    const connection = app
      ? `<div class="wsField"><span>${esc(tr("Информационная база"))}</span><div class="wsExportBase"><strong>` +
        esc(app.base.name) + '</strong><small>' + esc(details(app.base)) + '</small></div></div>' +
        (app.base.kind === "file" ? select(tr("Выполнить через"), "Engine", engines,
          app.base.useStandalone ? "ibcmd" : "designer") : "") +
        note(tr("Для каждого объекта выберите новую или пустую папку. Проекты в рабочую область не добавятся."))
      : `<div class="wsField"><label for="wsBase">${esc(tr("Информационная база"))}</label><div class="wsInput"><div class="wsInput wsBasePicker">` +
        `<input id="wsBase" role="combobox" aria-expanded="false" aria-autocomplete="list" aria-controls="wsBaseOptions" autocomplete="off" placeholder="${esc(tr("Название, адрес или путь к папке базы"))}">` +
        `<button id="wsShowBases" type="button" aria-label="${esc(tr("Показать список баз"))}">` + icon("chevron-down") + '</button>' +
        `<div id="wsBaseOptions" role="listbox" aria-label="${esc(tr("Информационные базы"))}" hidden></div></div>` +
        `<button id="wsBaseFolder" type="button" title="${esc(tr("Выбрать папку файловой базы"))}">` + icon("folder-open") + '</button></div></div>' +
        field(tr("Папка для проектов"), "Path", state().workspacePath, "folder") +
        check("Engine", tr("Использовать автономный сервер"), false) +
        '<p id="wsEngineHint" role="status" hidden></p>' +
        `<details id="wsConnection"><summary>${esc(tr("Параметры подключения"))} <span id="wsConnectionInfo"></span></summary>` +
        '<div class="wsConnectionFields">' + versions() + loginFields() + '</div></details>';
    modal(
      app ? tr("Выгрузка конфигурации и расширений в XML") : tr("Импорт конфигурации и расширений"),
      '<div class="wsWizard wsDatabase' + (app ? ' wsExport' : ' wsImport') + '">' + connection + '<hr>' +
        check("ImportConfiguration", app ? tr("Выгрузить основную конфигурацию") : tr("Импортировать основную конфигурацию"), true) +
        (app ? field(tr("Папка XML"), "Target", "", "folder") : field(tr("Имя проекта"), "Label")) +
        '<div id="wsLabelError" class="warning" role="alert"></div>' +
        (app ? "" : check("Bind", tr("Начать разработку на этой информационной базе"), !importApp?.base.listedId) +
          '<div id="wsWork">' +
          check("WorkEngine", tr("После импорта взаимодействовать с базой, используя автономный сервер"), false) +
          '<label class="wsCheck"><input type="checkbox" id="wsKeepConnection"><span id="wsKeepLabel"></span></label>' +
          '</div>') + '<hr>' +
        `<div class="wsSelectionBar"><strong>${esc(tr("Расширения базы"))}</strong><span id="wsCount"></span>` +
        `<button id="wsReadExtensions" type="button">${esc(tr("Обновить список"))}</button></div>` +
        '<div id="wsExtensions" aria-live="polite"></div>' +
        '<p id="wsImportCount" aria-live="polite"></p></div>',
      app ? tr("Выгрузить") : tr("Импорт"),
      async () => {
        if (!validate()) return false;
        if (app) {
          const targets = table.items.filter(item => item.checked).map(({ name, label }) => ({ name, path: label.trim() }));
          if (main.checked) targets.unshift({ name: "", path: val("Target") });
          return change({ op: "databaseExport", id: app.id, engine: exportEngine(), targets });
        }
        // 文件库只允许一个设计器。先禁止新读取，再等待旧进程退出，失败时保留原表。
        let redirect;
        try {
          await reading.suspend();
          return await submitImport(folder => { redirect = folder; });
        } finally {
          reading.resume();
          if (redirect) {
            const label = val("Label");
            modes.redirect(choose, { name: entry.name, kind: "file", folder: redirect });
            $("wsLabel").value = label;
            validate();
          }
        }
      },
      app || importApp ? null : () => { db.forget(); reading.close(); open(); },
    );
    async function submitImport(chooseFolder) {
      const { revision, projects } = state();
      let owner = "";
      if (!main.checked) {
        const configs = projects.filter((p) => p.kind === "configuration");
        if (configs.length > 1) {
          owner = await chooseExtensionOwner(configs);
          if (!owner) return false;
        }
      }
      await modes.remember();
      return change({
        op: "databaseImport",
        revision,
        owner,
        base: base(),
        importConfiguration: main.checked,
        label: main.checked ? val("Label") : "",
        bind: binds(),
        application: binds()
          ? { useStandalone: work.checked, keepConnection: $("wsKeepConnection").checked }
          : undefined,
        path: val("Path"),
        extensions: table.items.filter(item => item.checked).map(({ name, label }) => ({ name, label: label.trim() })),
      }, chooseFolder);
    }
    const main = $("wsImportConfiguration"), box = $("wsExtensions"), read = $("wsReadExtensions");
    const configuration = { box: main, input: $(app ? "wsTarget" : "wsLabel"), error: $("wsLabelError") };
    configuration.input.setAttribute("aria-describedby", "wsLabelError");
    const work = $("wsWorkEngine");
    let modes;
    const binds = () => main.checked && $("wsBind").checked;
    function showWork() {
      const autonomous = binds() && work.checked;
      db.show($("wsEngine").checked || autonomous, autonomous && $("wsKeepConnection").checked);
      configuration.input.closest("label").hidden = $("wsBind").closest("label").hidden = !main.checked;
      $("wsWork").hidden = !binds();
      // 两种连接方式都支持保持连接，切换时只改标签，保留用户选择。
      $("wsKeepLabel").textContent = work.checked
        ? tr("Держать соединение с базой (держит ОЗУ)") : tr("Держать соединение с базой через агент Конфигуратора");
      login.show();
      $("wsLoginHint").textContent = binds()
        ? tr("Пароль будет зашифрован для текущего пользователя.") : tr("Пароль нужен только для импорта и не сохранится.");
      $("wsConnectionInfo").textContent = [
        val("Version"), login.values().windowsAuth ? "Windows" : val("User"),
      ].filter(Boolean).join(" · ");
    }
    const key = (s) => {
      const text = s.trim().toLowerCase();
      return app ? text.replaceAll("\\", "/").replace(/\/+$/, "") : text;
    };
    function projectEdited() {
      if (app) $("wsError").textContent = "";
      validate();
    }
    const table = window.createExtensionTable({
      app, box, bindBrowse, changed: projectEdited,
      address: () => app ? app.id : entry && window.extensionBaseKey(base()),
    });
    function validate() {
      const { rows } = table;
      const items = [{ checked: main.checked, label: configuration.input.value }, ...table.items];
      const fields = [configuration, ...rows];
      const chosen = items.filter(item => item.checked);
      const names = new Map();
      for (const { label } of chosen) {
        const id = key(label);
        names.set(id, (names.get(id) || 0) + 1);
      }
      let hidden = "";
      const taken = app ? null : new Set(state().projects.map((p) => key(p.label)));
      let valid = !!entry && (!!app || !!val("Path")) && chosen.length > 0
        && !reading.suspended && !(app && reading.busy) && !modes?.pending && !modes?.blocked;
      for (const [index, { checked, label }] of items.entries()) {
        const title = label.trim(), id = key(title);
        let message = "";
        if (checked && entry) {
          if (app) {
            if (title && names.get(id) > 1) message = tr("Выберите отдельную папку для каждого объекта.");
            if (!title) valid = false;
          } else if (!title) message = tr("Укажите имя проекта.");
          else if (taken.has(id))
            message = tr("Невозможно создать новый проект «{title}». Проект с таким именем уже есть в рабочей области.", { title: (title) + "" });
          else if (names.get(id) > 1) message = tr("Это имя указано для нескольких проектов.");
        }
        if (message) valid = false;
        if (!fields[index]) {
          // 读取失败时表格不可见，仍要说明为什么不能导入。
          hidden ||= message;
          continue;
        }
        const { input, error } = fields[index];
        input.disabled = !checked;
        input.required = checked;
        if (app) {
          const browse = input.nextElementSibling;
          browse.disabled = !checked || !!browse.dataset.picking;
        }
        error.textContent = message;
        input.setAttribute("aria-invalid", String(!!message));
      }
      const count = chosen.length - Number(main.checked);
      const all = $("wsAllExtensions");
      $("wsCount").textContent = rows.length
        ? tr("Выбрано {count} из {length}", { count: (count) + "", length: (rows.length) + "" }) : "";
      if (rows.length && all) {
        all.checked = count === rows.length;
        all.indeterminate = count > 0 && count < rows.length;
      }
      $("wsImportCount").textContent = !entry ? tr("Выберите базу из списка или укажите её папку.")
        : !app && !val("Path") ? tr("Укажите папку для проектов.")
        : !chosen.length ? tr("Выберите основную конфигурацию или хотя бы одно расширение.")
        : app && chosen.some((r) => !r.label.trim()) ? tr("Укажите папку XML для каждого выбранного объекта.")
        : hidden ? hidden
        : valid ? app ? tr("Объектов для выгрузки: {count}", { count: chosen.length }) : tr("Новых проектов: {count}", { count: chosen.length }) : "";
      read.disabled = reading.suspended || !entry || !!modes?.pending || !!modes?.blocked;
      $("wsApply").disabled = !valid;
      return valid;
    }
    function update() {
      showWork();
      validate();
    }
    const login = app ? null : loginControls(update, () => $("wsEngine").checked || (binds() && work.checked));
    const db = app ? null : window.mountServerDatabase($("wsEngine").closest("label"), {
      field, select, post, changed: () => {
        // 经集群读取的列表与数据库字段无关。
        if (entry && base().directRead) reading.invalidate();
      }, request: base, windowsSupported: state().windowsAuthSupported,
      suspend: () => reading.suspend(), resume: checked => reading.resume(checked),
    });
    function selectBase(value, defaults) {
      const matches = value ? state().apps.filter((a) => same(value, a.base)) : [];
      const saved = value === importApp?.base ? importApp : matches.length === 1 ? matches[0] : null;
      entry = saved?.base || value;
      const version = state().versions.find(
        (v) => !entry?.version || v === entry.version || v.startsWith(entry.version + "."),
      );
      $("wsVersion").value = version || state().versions[0] || "";
      db.reset(entry, saved?.id);
      const bound = saved && !entry.listedId ? entry : value?.applicationIds?.length === 1
        ? state().apps.find(a => a.id === value.applicationIds[0])?.base : null;
      login.reset(entry, saved?.id);
      modes.select(entry, bound, defaults);
      $("wsLabel").value = entry?.name || "";
      showWork();
      reading.invalidate();
      if (entry) reading.auto();
    }
    function changed() {
      if (app) return projectEdited();
      // 绑定及后续工作方式只有在改变实际 Windows 登录时才影响读取。
      const windows = $("wsWindowsAuth");
      const before = windows.checked && !windows.closest("label").hidden;
      update();
      if (before !== login.values().windowsAuth) {
        db.refresh();
        reading.invalidate();
        reading.auto();
      }
    }
    main.onchange = changed;
    configuration.input.oninput = projectEdited;
    const revisions = new Map();
    function account(params) {
      // 直接读取与经集群读取使用同一个 1C 用户，被拒绝的密码不能换一种方式再次发送。
      // 手输密码的修改次数不能覆盖保存密码的拒绝记录。
      return JSON.stringify([window.extensionBaseKey({ ...params, directRead: false }), !!params.windowsAuth, params.user,
        !!params.passwordFrom]);
    }
    function prepare(manual, checked) {
      if (app) return { source: { id: app.id, engine: exportEngine() } };
      if (!entry || modes.blocked || (!manual && !val("Version"))) return;
      if (modes.pending) return { pending: true };
      const params = base();
      if (!manual && params.directRead && !checked) return;
      if (checked && !params.directRead && table.items.length) return;
      const user = account(params);
      // 连接检查刚用同一组凭据登录成功，之前的失败不再有效。
      return { source: { base: params }, checked: checked && !!params.directRead,
        login: JSON.stringify([user, revisions.get(user) || 0]) };
    }
    reading = window.createExtensionReading({ button: read, box, post, prepare, table, changed: validate });
    if (!app) {
      modes = window.createImportModes(importMode, changed, update, login, reading.ready);
      const connectionInput = () => {
        db.refresh();
        reading.invalidate();
      };
      for (const field of [$("wsConnection"), $("wsEngine")]) {
        field.addEventListener("input", connectionInput);
        field.addEventListener("change", e => {
          // 取消使用保存的密码只是在准备输入，不能先用空密码登录。
          if (e.target === $("wsUser") || (e.target === $("wsKeepPassword") && !e.target.checked)) return;
          reading.auto();
        });
      }
      $("wsPassword").addEventListener("input", () => {
        if (!entry) return;
        const user = account(base());
        revisions.set(user, (revisions.get(user) || 0) + 1);
      });
      choose = window.createBasePicker(bases, selectBase, browse, post);
      if (importApp) choose(importApp.base);
      else selectBase(null);
      $("wsBind").onchange = changed;
      $("wsPath").oninput = validate;
    }
    if (app) {
      // XML 只有手动取过列表才随引擎切换重新读取。
      const engine = $("wsEngine");
      if (engine) read.addEventListener("click", () => { engine.onchange = reading.manual; }, { once: true });
      read.textContent = tr("Получить список");
      validate();
      configuration.input.focus();
    }
  }
  function detach(n) {
    const id = n.workspaceId;
    const inProject = (key) => key === id || state().projects.some(p => p.id === key && p.externalFolder === id);
    const scoped = n.project.kind === "externalFolder" || n.project.externalFolder;
    const linked = state().projects.filter((p) => p.owner === id);
    const revision = state().revision;
    modal(
      tr("Удалить проект «{label}»?", { label: (n.label) + "" }),
      '<div class="wsRemoval">' +
        note(n.project.path) +
        note(
          tr("Проект и его привязки будут удалены из рабочей области. Информационные базы сохранятся."),
        ) +
        (linked.length
          ? note(tr("Останутся без базовой конфигурации — {value}", { value: (linked.map((p) => p.label).join(", ")) + "" }))
          : "") +
        (tabs.some((t) => inProject(t.n.workspaceId)) ? note(tr("Вкладки проекта будут закрыты.")) : "") +
        (scoped ? "" : `<label class="wsCheck"><input id="wsDeleteSources" type="checkbox" role="switch">${esc(tr("Удалить исходники с диска навсегда"))}</label>`) +
        `<p id="wsSourceHint" aria-live="polite">${esc(tr("Файлы останутся на месте."))}</p></div>`,
      tr("Удалить из рабочей области"),
      async () => {
        const drafts = await allDrafts();
        if (drafts.some(path => inProject(projects.forPath(path)?.workspaceId)) ||
            tabs.some(t => inProject(t.n.workspaceId) && (t.dirty || t.saving || t.loading || t.replacedDraft)))
          throw Error(tr("Сначала сохраните изменения или закройте документы проекта."));
        const deleteSources = !!$("wsDeleteSources")?.checked;
        const failure = await change({ op: "detach", id, revision, deleteSources });
        if (failure) {
          status(tr("Удаление исходников не завершено"), true);
          modal(tr("Удаление исходников не завершено"), note(failure), tr("Закрыть"), () => {});
          return;
        }
        status(
          deleteSources ? tr("Проект отключён. Ход удаления исходников виден в панели процессов.") : tr("Проект удалён из рабочей области"),
        );
      },
    );
    const toggle = $("wsDeleteSources");
    if (toggle) toggle.onchange = () => {
      $("wsError").textContent = "";
      $("wsApply").textContent = toggle.checked ? tr("Удалить навсегда") : tr("Удалить из рабочей области");
      $("wsSourceHint").textContent = toggle.checked
        ? tr("Исходники будут удалены безвозвратно. Отменить это действие нельзя.")
        : tr("Файлы останутся на месте.");
    };
    $("wsCancel").focus();
  }
  return {
    buttons, detach, externalMember,
    exportXml: (app) => database({ exportApp: app }),
    importProject: (app) => database({ importApp: app }),
    menuItems: commands.map((command) => command?.action),
    navigator: () => choices($("projectAssistant"), true),
  };
};
