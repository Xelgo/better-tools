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
    let entry = app?.base, rows = [], choose, reading;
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
        // A file base allows one Designer: the reading is cancelled and awaited, what is marked stays.
        await reading.stop();
        if (app) {
          const targets = rows.filter((r) => r.box.checked).map(({ box, input }) => ({
            name: box.value, path: input.value.trim(),
          }));
          if (main.checked) targets.unshift({ name: "", path: val("Target") });
          return change({ op: "databaseExport", id: app.id, engine: exportEngine(), targets });
        }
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
          extensions: rows.filter((r) => r.box.checked).map(({ box, input }) => ({
            name: box.value, label: input.value.trim(),
          })),
        }, folder => {
          const label = val("Label");
          modes.redirect(choose, { name: entry.name, kind: "file", folder });
          $("wsLabel").value = label;
          validate();
        });
      },
      app || importApp ? null : () => { void reading.stop(); open(); },
    );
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
    function validate() {
      const items = [configuration, ...rows];
      const chosen = items.filter((r) => r.box.checked);
      const names = new Map();
      for (const { input } of chosen) {
        const id = key(input.value);
        names.set(id, (names.get(id) || 0) + 1);
      }
      const taken = app ? null : new Set(state().projects.map((p) => key(p.label)));
      let valid = !!entry && (!!app || !!val("Path")) && chosen.length > 0
        && !(app && reading?.busy) && !modes?.pending && !modes?.blocked;
      for (const { box: pick, input, error } of items) {
        input.disabled = !pick.checked;
        input.required = pick.checked;
        if (app) {
          const browse = input.nextElementSibling;
          browse.disabled = !pick.checked || !!browse.dataset.picking;
        }
        const title = input.value.trim(), id = key(title);
        let message = "";
        if (pick.checked && entry) {
          if (app) {
            if (title && names.get(id) > 1) message = tr("Выберите отдельную папку для каждого объекта.");
            if (!title) valid = false;
          } else if (!title) message = tr("Укажите имя проекта.");
          else if (taken.has(id))
            message = tr("Невозможно создать новый проект «{title}». Проект с таким именем уже есть в рабочей области.", { title: (title) + "" });
          else if (names.get(id) > 1) message = tr("Это имя указано для нескольких проектов.");
        }
        if (message) valid = false;
        error.textContent = message;
        input.setAttribute("aria-invalid", String(!!message));
      }
      const count = chosen.length - Number(main.checked);
      const all = $("wsAllExtensions");
      // The progress of a new attempt hides the table: the count of its marks is not shown meanwhile.
      $("wsCount").textContent = rows.length && !reading?.busy
        ? tr("Выбрано {count} из {length}", { count: (count) + "", length: (rows.length) + "" }) : "";
      // The table is absent while a new attempt runs: its marks are waiting in `previous`.
      if (rows.length && all) {
        all.checked = count === rows.length;
        all.indeterminate = count > 0 && count < rows.length;
      }
      if (!app) showWork();
      $("wsImportCount").textContent = !entry ? tr("Выберите базу из списка или укажите её папку.")
        : !app && !val("Path") ? tr("Укажите папку для проектов.")
        : !chosen.length ? tr("Выберите основную конфигурацию или хотя бы одно расширение.")
        : app && chosen.some((r) => !r.input.value.trim()) ? tr("Укажите папку XML для каждого выбранного объекта.")
        : valid ? app ? tr("Объектов для выгрузки: {count}", { count: chosen.length }) : tr("Новых проектов: {count}", { count: chosen.length }) : "";
      read.disabled = !entry || !!modes?.pending || !!modes?.blocked;
      $("wsApply").disabled = !valid;
      return valid;
    }
    const previous = new Map();
    let kept = [];
    // The marks wait in `previous` while the table is replaced by the progress of a new attempt.
    function begin() {
      kept = rows.map((row) => row.box.value);
      for (const row of rows)
        previous.set(row.box.value, { checked: row.box.checked, label: row.input.value });
      box.replaceChildren();
      $("wsError").textContent = "";
    }
    function clear() {
      void reading?.stop();
      begin();
      rows = [];
      validate();
    }
    const login = app ? null : loginControls(clear, () => $("wsEngine").checked || (binds() && work.checked));
    const db = app ? null : window.mountServerDatabase($("wsEngine").closest("label"), {
      field, select, post, changed: clear, request: base, windowsSupported: state().windowsAuthSupported,
      pause: () => reading.stop(), resume: () => reading.restart(prepare),
    });
    function selectBase(value) {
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
      modes.select(entry, bound);
      login.reset(entry, saved?.id);
      $("wsLabel").value = entry?.name || "";
      clear();
      previous.clear();
      // The chosen base is read at once, without waiting for the button.
      reading.forget();
      reading.auto(prepare);
    }
    const changed = () => {
      $("wsError").textContent = "";
      validate();
    };
    main.onchange = configuration.input.oninput = box.oninput = changed;
    // The password is not part of the key: typing starts nothing, a finished change of it starts one attempt.
    let secrets = 0, secret;
    // What the window sends for the current connection, and the key that tells one connection from another.
    function prepare() {
      if (app) return { key: "export:" + exportEngine(), ready: false, request: { id: app.id, engine: exportEngine() } };
      if (!entry || !val("Version") || modes?.pending || modes?.blocked) return null;
      const params = base();
      // The password, the saved connection and the export preference do not change the extension list.
      const { password, keepConnection, fastExport, database, ...rest } = params;
      if (password !== secret) {
        secret = password;
        ++secrets;
      }
      const direct = database && { ...database };
      // An automatic reading needs a connection that is filled in completely.
      let ready = !(direct && (!direct.server || !direct.name));
      if (!params.windowsAuth && params.user && password === "" && !params.passwordFrom) ready = false;
      if (direct) delete direct.password;
      return { key: JSON.stringify({ ...rest, database: direct, secrets }), ready, request: { base: params } };
    }
    function renderExtensions(result) {
      if (!result.extensions.length) {
        // The base has no extensions now: nothing to import, the marks of an older list do not count.
        rows = [];
        box.textContent = tr("Расширений нет");
        return;
      }
      box.innerHTML =
        '<table><thead><tr><th scope="col"><label><input type="checkbox" id="wsAllExtensions" ' +
        `aria-label="${esc(tr("Выбрать все расширения"))}">${esc(tr("Имя расширения"))}</label></th>` +
        '<th scope="col">' + (app ? tr("Папка XML") : tr("Имя проекта")) + '</th></tr></thead><tbody></tbody></table>';
      $("wsAllExtensions").oninput = (e) => {
        for (const row of rows) row.box.checked = e.target.checked;
      };
      columnWidths.table(box);
      const table = box.querySelector("tbody");
      rows = result.extensions.map((name, i) => {
        const row = table.insertRow();
        row.innerHTML = '<td><label><input type="checkbox">' + esc(name) + '</label></td>' +
          '<td>' + (app ? `<span class="wsInput"><input aria-label="${esc(tr("Папка XML ·"))} ` + esc(name) +
            `" autocomplete="off"><button type="button" data-browse="folder" title="${esc(tr("Обзор…"))}">` +
            icon("folder-open") + '</button></span>' : `<input aria-label="${esc(tr("Имя проекта расширения"))}">`) +
          '<div class="warning" role="alert" id="wsExtError' + i + '"></div></td>';
        const [pick, input] = row.querySelectorAll("input");
        pick.value = name;
        pick.checked = previous.get(name)?.checked ?? false;
        input.value = previous.get(name)?.label ?? (app ? "" : name);
        input.setAttribute("aria-describedby", "wsExtError" + i);
        return { box: pick, input, error: row.querySelector(".warning") };
      });
      if (app) bindBrowse(box);
    }
    reading = window.createExtensionReading({
      button: read, box, post, begin, clear, render: renderExtensions, changed: validate,
    });
    read.onclick = async () => {
      if (!reading.busy) return reading.start(prepare);
      await reading.stop();
      // A stopped attempt leaves the marks: the list returns without a new request.
      if (!kept.length) return;
      renderExtensions({ extensions: kept });
      validate();
    };
    // A finished change of a connection field is a choice; typing in it starts nothing.
    box.closest(".wsWizard").addEventListener("change", () => reading.auto(prepare));
    if (!app) {
      modes = window.createImportModes(importMode, clear, changed, validate, login, () => reading.auto(prepare));
      choose = window.createBasePicker(bases, selectBase, browse, post);
      if (importApp) choose(importApp.base);
      else selectBase(null);
      $("wsBind").onchange = changed;
      $("wsPath").oninput = changed;
    }
    if (app) {
      // The engine changes how the same base is read: read the list again if it was read at all.
      if ($("wsEngine")) $("wsEngine").onchange = () => reading.restart(prepare);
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
