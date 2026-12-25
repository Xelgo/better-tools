// Dialog drafts live here. Only the reader can create sources or register projects.
window.createProjectAssistant = ({ state, post, change, modal, field, select, note, val, projectNode, loginFields, loginControls, bindBrowse, details }) => {
  const templates = {
    configuration: ["Новую конфигурацию", "Новая конфигурация", "Конфигурация"],
    extension: ["Новое расширение конфигурации", "Новое расширение", "Расширение"],
    processor: [
      "Новую внешнюю обработку",
      "Новая внешняя обработка",
      "ВнешняяОбработка",
    ],
    report: ["Новый внешний отчёт", "Новый внешний отчёт", "ВнешнийОтчет"],
  };
  const actions = [
    ["Получить из Git", "git-branch", git],
    ["Найти в папке", "folder-search", () => scan("folder")],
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
    const launch = button("Помощник проектов", "folder-plus", open);
    launch.id = "wsAssistant";
    box.append(launch);
    for (const args of actions) box.append(button(...args));
    return box;
  }
  const commands = [
    ...Object.entries(templates).map(([key, [title]]) => ({
      create: key,
      action: ["Создать " + title.toLowerCase(), projectNode(key), () => create(key)],
    })),
    { action: ["Создать проект…", "plus", open], homeOnly: true },
    null,
    {
      action: ["Импорт конфигурации и расширений из информационной базы", "database", () => database()],
      id: "wsDatabaseImport",
    },
    {
      action: ["Импорт обработок и отчётов из EPF, ERF и XML", "files", () => scan("external")],
      id: "wsExternalImport",
    },
    { action: ["Импорт проектов из Git", "git-branch", git] },
    { action: ["Импорт проекта из папки…", "folder-search", () => scan("folder")] },
  ];
  function choices(box, home) {
    box.className = "wsChoices";
    box.innerHTML = home ? "<p>В рабочей области ещё нет проектов.</p>" : "";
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
    modal("Помощник проектов", '<div id="wsChoices"></div>', "", () => {});
    choices($("wsChoices"), false);
  }
  function versions(value = state().versions[0]) {
    const items = state().versions.map((v) => [v, v]);
    return select(
      "Платформа 1С",
      "Version",
      items.length ? items : [["", "Не установлена"]],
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
  const pathField = () => field("Расположение", "Path", state().workspacePath, "folder");
  function pathPreview() {
    const path = val("Path");
    $("wsDestination").textContent =
      path.replace(/[\\/]+$/, "") + (path.includes("\\") ? "\\" : "/") + val("Label");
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
    const synonym = (s) => s.replace(/([а-яёa-z])([А-ЯЁA-Z])/g, "$1 $2");
    const type = extension ? "Пустое расширение" : "Пустая конфигурация";
    modal(
      title,
      '<div class="wsWizard">' +
        (kind === "configuration" || extension ? note(type) : "") +
        field("Имя", "Name", name) +
        field("Синоним", "Synonym", synonym(name)) +
        field("Комментарий", "Comment") +
        (extension ? field("Префикс", "Prefix", "Расш1_") : "") +
        "<hr>" +
        field("Имя проекта", "Label", name) +
        check("DefaultPath", "Расположение по умолчанию") +
        pathField() +
        '<p id="wsDestination"></p>' +
        (kind === "configuration"
          ? ""
          : select("Базовый проект", "Parent", [["", "Без конфигурации"], ...owners()], "")) +
        versions() +
        "</div>",
      "Готово",
      () =>
        progress("Создание…", () =>
          change({
            op: "newProject",
            kind,
            name: val("Name"),
            synonym: val("Synonym"),
            comment: val("Comment"),
            prefix: extension ? val("Prefix") : "",
            label: val("Label"),
            path: val("Path"),
            owner: kind === "configuration" ? "" : val("Parent"),
            version: val("Version"),
          }),
        ),
      open,
    );
    syncName($("wsName"), $("wsSynonym"), synonym);
    syncName($("wsName"), $("wsLabel"));
    for (const key of ["wsName", "wsLabel", "wsPath"]) $(key).oninput = pathPreview;
    $("wsDefaultPath").onchange = () => {
      const checked = $("wsDefaultPath").checked;
      if (checked) $("wsPath").value = state().workspacePath;
      $("wsPath").closest("label").hidden = checked;
      pathPreview();
    };
    $("wsDefaultPath").onchange();
    $("wsName").select();
  }

  function git() {
    let mode;
    modal(
      "Импорт проектов из Git",
      '<div class="wsWizard"><strong>Выберите репозиторий</strong>' +
        field("Фильтр", "Filter", "", "", "Введите текст фильтра") +
        '<div class="wsChoices" id="wsGitChoices"></div></div>',
      "Далее",
      () => scan(mode, state().workspacePath, git),
      open,
    );
    $("wsApply").disabled = true;
    const list = $("wsGitChoices");
    for (const [key, title, glyph] of [
      ["folder", "Существующий локальный репозиторий", "folder-git-2"],
      ["git", "Клонировать URI", "git-branch"],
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
      ? "Клонировать репозиторий"
      : external
        ? "Импорт внешних объектов"
        : "Поиск проектов 1С";
    modal(
      title,
      '<div class="wsWizard">' +
        (clone
          ? field(
              "URI или путь",
              "Repository",
              "",
              "folder",
              "HTTPS, SSH или локальный репозиторий",
            )
          : "") +
        field(clone ? "Куда клонировать" : "Из каталога", "Path", path, "folder") +
        (clone
          ? field("Новая папка", "Folder") +
            note(
              "Используются настройки Git. Укажите адрес без пароля и токена. После отмены выбора проектов копия останется на диске.",
            )
          : check("Recursive", "Искать во вложенных папках") +
            note(
              external
                ? "Поддерживаются XML, EPF и ERF."
                : "Поиск конфигураций, расширений, внешних обработок и отчётов по XML.",
            )) +
        "</div>",
      clone ? "Клонировать" : "Далее",
      () =>
        progress(clone ? "Клонирование…" : "Поиск…", async () => {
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
      '<button type="button" id="wsAll">Выбрать все</button><button type="button" id="wsNone">Снять все</button></div>'
    );
  }
  function bindToggles(list, refresh) {
    const boxes = () => [...list.querySelectorAll('input[type="checkbox"]:enabled')];
    const update = () => {
      const count = boxes().filter((b) => b.checked).length;
      $("wsCount").textContent = "Выбрано " + count + " из " + boxes().length;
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
      ? note("Пропущено " + skipped.length + " · " + skipped.slice(0, 3).join(", "))
      : "";
    modal(
      "Выберите проекты",
      '<div class="wsWizard">' +
        note(root) +
        skippedNote +
        (projects.length
          ? toggles()
          : note("Подходящих проектов не найдено. Проверьте папку и формат выгрузки.")) +
        (projects.length
          ? '<div class="wsColumns"><span>Исходники</span><span>Имя проекта</span><span>Базовый проект</span></div>'
          : "") +
        '<div id="wsCandidates"></div>' +
        (external ? versions() : "") +
        note("Базовый проект можно выбрать позже. Привязки сохраняются в этой рабочей области.") +
        "</div>",
      "Готово",
      () =>
        progress("Подключение…", () =>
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
          ? "Конфигурация"
          : item.kind === "extension"
            ? "Расширение"
            : item.type === "ExternalReport"
              ? "Внешний отчёт"
              : "Внешняя обработка";
      row.innerHTML =
        '<label><input type="checkbox" ' +
        (item.registered ? "disabled" : "checked") +
        ">" +
        "<span><strong>" +
        esc(item.name) +
        "</strong> · " +
        type +
        "<small>" +
        esc(path(item)) +
        "</small></span></label>" +
        (item.registered
          ? "<small>Уже подключён</small>"
          : '<input aria-label="Имя проекта" title="Имя проекта" value="' +
            esc(item.name) +
            '">' +
            (item.kind !== "configuration" ? '<select aria-label="Базовый проект"></select>' : ""));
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
        parent.replaceChildren(new Option("Без конфигурации", ""));
        for (const [id, text] of configs) parent.add(new Option(text, id, false, id === before));
        parent.disabled = !box.checked || !configs.length;
      }
    });
  }

  function basePicker(bases, onSelect) {
    const input = $("wsBase"), list = $("wsBaseOptions");
    const caption = (b) => b.name + " · " + (b.folder || b.server + "\\" + b.ref);
    let selected, active;
    function close() {
      list.hidden = true;
      input.setAttribute("aria-expanded", "false");
      input.removeAttribute("aria-activedescendant");
    }
    function choose(entry) {
      input.value = caption(entry);
      input.setSelectionRange(0, 0);
      close();
      if (selected !== entry) onSelect(entry);
      selected = entry;
    }
    function highlight(index) {
      list.children[active]?.setAttribute("aria-selected", "false");
      active = index;
      const item = list.children[index];
      if (!item) return;
      item.setAttribute("aria-selected", "true");
      input.setAttribute("aria-activedescendant", item.id);
      item.scrollIntoView({ block: "nearest" });
    }
    function show() {
      const query = selected ? "" : input.value.trim().toLowerCase();
      list.replaceChildren();
      input.removeAttribute("aria-activedescendant");
      for (const entry of bases) {
        const text = caption(entry);
        if (!text.toLowerCase().includes(query)) continue;
        const item = document.createElement("div");
        item.setAttribute("role", "option");
        item.id = "wsBaseOption" + list.childElementCount;
        item.textContent = text;
        item.onclick = () => choose(entry);
        list.append(item);
      }
      list.hidden = false;
      input.setAttribute("aria-expanded", "true");
      if (!list.childElementCount) list.textContent = "База не найдена";
      highlight(selected ? bases.indexOf(selected) : 0);
    }
    list.onmousedown = (e) => e.preventDefault();
    input.onblur = close;
    input.onclick = () => {
      if (selected) input.select();
      show();
    };
    input.onfocus = () => input.select();
    input.oninput = () => {
      if (selected) onSelect(null);
      selected = null;
      show();
    };
    input.onkeydown = (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const count = list.childElementCount;
        if (list.hidden) show();
        else if (count) highlight((active + (e.key === "ArrowDown" ? 1 : -1) + count) % count);
      } else if (!list.hidden && (e.key === "Enter" || e.key === "Escape")) {
        e.preventDefault();
        if (e.key === "Enter") list.children[active]?.click();
        else close();
      }
    };
    $("wsShowBases").onmousedown = (e) => e.preventDefault();
    $("wsShowBases").onclick = () => {
      input.focus();
      if (list.hidden) show();
      else close();
    };
    return choose;
  }

  function chooseExtensionOwner(configs) {
    const dialog = document.createElement("dialog");
    dialog.id = "wsOwnerDialog";
    dialog.setAttribute("aria-labelledby", "wsOwnerTitle");
    dialog.innerHTML =
      '<div class="wsBar"><strong id="wsOwnerTitle">Выберите основную конфигурацию</strong></div>' +
      '<div class="wsOwnerList">' +
      configs.map((p, i) =>
        '<label><input type="radio" name="wsOwner" aria-label="' + esc(p.label) +
        '" aria-describedby="wsOwnerPath' + i + '" value="' + esc(p.id) + '">' +
        '<span><strong>' + esc(p.label) + '</strong><small id="wsOwnerPath' + i + '">' +
        esc(p.path) + '</small></span></label>',
      ).join("") +
      '</div><div class="wsFoot"><button type="button" disabled>Импорт</button>' +
      '<button type="button">Отмена</button></div>';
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

  function database({ exportApp: app, importApp } = {}) {
    const same = (a, b) => a.name === b.name && a.folder === b.folder && a.ref === b.ref && a.server === b.server;
    const bases = importApp
      ? [importApp.base, ...state().bases.filter((b) => !same(b, importApp.base))]
      : [...state().bases];
    for (const { base } of state().apps)
      if (!bases.some((b) => same(b, base))) bases.push(base);
    let entry = app?.base, loading = null, rows = [];
    const base = () => {
      if (!entry) throw Error("Выберите информационную базу из списка");
      return { ...entry, version: val("Version"), useStandalone: engine() === "ibcmd", ...login.values() };
    };
    const engine = () => $("wsEngine")?.value;
    const engines = [["designer", "Конфигуратор"], ["ibcmd", "Автономный сервер (ibcmd)"]];
    const connection = app
      ? '<div class="wsField"><span>Информационная база</span><div class="wsExportBase"><strong>' +
        esc(app.base.name) + '</strong><small>' + esc(details(app.base)) + '</small></div></div>' +
        (app.base.kind === "file" ? select("Выполнить через", "Engine", engines,
          app.base.useStandalone ? "ibcmd" : "designer") : "") +
        note("Для каждого объекта выберите новую или пустую папку. Проекты в рабочую область не добавятся.")
      : '<div class="wsField"><label for="wsBase">Информационная база</label><div class="wsInput wsBasePicker">' +
        '<input id="wsBase" role="combobox" aria-expanded="false" aria-autocomplete="list" aria-controls="wsBaseOptions" autocomplete="off" placeholder="Название или адрес базы">' +
        '<button id="wsShowBases" type="button" aria-label="Показать список баз">' + icon("chevron-down") + '</button>' +
        '<div id="wsBaseOptions" role="listbox" aria-label="Информационные базы" hidden></div></div></div>' +
        (bases.length ? "" : note("Добавьте базу в список запуска 1С и обновите рабочую область.")) +
        field("Папка для проектов", "Path", state().workspacePath, "folder") +
        select("Забрать из базы через", "Engine", engines) +
        '<p id="wsEngineHint" role="status" hidden>Для серверной базы доступен только Конфигуратор: ' +
        '1С не разрешает ibcmd, пока база работает под кластером.</p>' +
        '<details id="wsConnection"><summary>Параметры подключения <span id="wsConnectionInfo"></span></summary>' +
        versions() + loginFields() + '</details>';
    modal(
      app ? "Выгрузка конфигурации и расширений в XML" : "Импорт конфигурации и расширений",
      '<div class="wsWizard wsDatabase' + (app ? ' wsExport' : '') + '">' + connection + '<hr>' +
        check("ImportConfiguration", app ? "Выгрузить основную конфигурацию" : "Импортировать основную конфигурацию", true) +
        (app ? field("Папка XML", "Target", "", "folder") : field("Имя проекта", "Label")) +
        '<div id="wsLabelError" class="warning" role="alert"></div>' +
        (app ? "" : check("Bind", "Начать разработку на этой информационной базе") +
          '<div id="wsWork">' +
          select("Работать с базой через", "WorkEngine", [["designer", "Конфигуратор"], ["ibcmd", "Автономный сервер"]]) +
          check("KeepConnection", "Держать соединение с базой", false) +
          '</div><p id="wsWorkHint" role="status"></p>') + '<hr>' +
        '<div class="wsSelectionBar"><strong>Расширения базы</strong><span id="wsCount"></span>' +
        '<button id="wsReadExtensions" type="button">Обновить список</button></div>' +
        '<div id="wsExtensions"></div>' +
        '<p id="wsImportCount" aria-live="polite"></p></div>',
      app ? "Выгрузить" : "Импорт",
      async () => {
        if (!validate()) return false;
        if (app) {
          const targets = rows.filter((r) => r.box.checked).map(({ box, input }) => ({
            name: box.value, path: input.value.trim(),
          }));
          if (main.checked) targets.unshift({ name: "", path: val("Target") });
          return change({ op: "databaseExport", id: app.id, engine: engine(), targets });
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
        return change({
          op: "databaseImport",
          revision,
          owner,
          base: base(),
          importConfiguration: main.checked,
          label: main.checked ? val("Label") : "",
          bind: binds(),
          application: binds()
            ? { useStandalone: work.value === "ibcmd", keepConnection: $("wsKeepConnection").checked }
            : undefined,
          path: val("Path"),
          extensions: rows.filter((r) => r.box.checked).map(({ box, input }) => ({
            name: box.value, label: input.value.trim(),
          })),
        });
      },
      app || importApp ? null : () => { stopReading(); open(); },
    );
    const main = $("wsImportConfiguration"), box = $("wsExtensions"), read = $("wsReadExtensions");
    const configuration = { box: main, input: $(app ? "wsTarget" : "wsLabel"), error: $("wsLabelError") };
    configuration.input.setAttribute("aria-describedby", "wsLabelError");
    const work = $("wsWorkEngine");
    const modes = {
      designer: ["Конфигуратор, запускается для каждой операции.", "Агент Конфигуратора, соединение остаётся открытым."],
      ibcmd: ["ibcmd, запускается для каждой операции.", "Автономный сервер ibsrv, соединение остаётся открытым."],
    };
    let workChosen = false;
    const binds = () => main.checked && $("wsBind").checked;
    function showWork() {
      $("wsBind").closest("label").hidden = $("wsWorkHint").hidden = !main.checked;
      $("wsWork").hidden = !binds();
      work.closest("label").hidden = entry?.kind === "server";
      let hint = "Проект появится без приложения. Базу можно привязать позже.";
      if (binds()) {
        hint = modes[work.value][Number($("wsKeepConnection").checked)];
        if (work.value === "ibcmd" && $("wsWindowsAuth").checked)
          hint += " Вход Windows с ним не работает: укажите пользователя 1С в параметрах подключения.";
      }
      $("wsWorkHint").textContent = hint;
      login.show();
      $("wsLoginHint").textContent = binds()
        ? "Пароль будет зашифрован для текущего пользователя." : "Пароль нужен только для импорта и не сохранится.";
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
      let valid = !!entry && (!!app || !!val("Path")) && chosen.length > 0 && !loading;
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
            if (title && names.get(id) > 1) message = "Выберите отдельную папку для каждого объекта.";
            if (!title) valid = false;
          } else if (!title) message = "Укажите имя проекта.";
          else if (taken.has(id))
            message = "Невозможно создать новый проект «" + title + "». Проект с таким именем уже есть в рабочей области.";
          else if (names.get(id) > 1) message = "Это имя указано для нескольких проектов.";
        }
        if (message) valid = false;
        error.textContent = message;
        input.setAttribute("aria-invalid", String(!!message));
      }
      const count = chosen.length - Number(main.checked);
      $("wsCount").textContent = rows.length ? "Выбрано " + count + " из " + rows.length : "";
      if (rows.length) {
        $("wsAllExtensions").checked = count === rows.length;
        $("wsAllExtensions").indeterminate = count > 0 && count < rows.length;
      }
      if (!app) showWork();
      $("wsImportCount").textContent = !entry ? "Выберите информационную базу из списка."
        : !app && !val("Path") ? "Укажите папку для проектов."
        : !chosen.length ? "Выберите основную конфигурацию или хотя бы одно расширение."
        : app && chosen.some((r) => !r.input.value.trim()) ? "Укажите папку XML для каждого выбранного объекта."
        : valid ? (app ? "Объектов для выгрузки: " : "Новых проектов: ") + chosen.length : "";
      read.disabled = !entry;
      $("wsApply").disabled = !valid;
      return valid;
    }
    function resetReading() {
      clearInterval(loading.timer);
      loading = null;
      read.textContent = "Обновить список";
    }
    function stopReading() {
      if (!loading) return;
      const { requestId } = loading;
      resetReading();
      return post({ op: "cancelExtensionList", requestId }).catch((error) => {
        if (!loading && box.isConnected && $("wsDialog").open) $("wsError").textContent = error.message;
      });
    }
    $("wsDialog").addEventListener("close", stopReading, { once: true });
    function clear() {
      stopReading();
      rows = [];
      box.replaceChildren();
      $("wsError").textContent = "";
      validate();
    }
    const login = app ? null : loginControls(clear, () => engine() === "ibcmd" || (binds() && work.value === "ibcmd"));
    function selectBase(value) {
      const matches = value ? state().apps.filter((a) => same(value, a.base)) : [];
      const saved = value === importApp?.base ? importApp : matches.length === 1 ? matches[0] : null;
      entry = saved?.base || value;
      const way = $("wsEngine"), server = entry?.kind === "server";
      way.querySelector('[value="ibcmd"]').disabled = server;
      $("wsEngineHint").hidden = !server;
      way.disabled = work.disabled = !entry;
      way.value = work.value = entry?.useStandalone ? "ibcmd" : "designer";
      workChosen = false;
      login.reset(entry, saved?.id);
      const version = state().versions.find(
        (v) => !entry?.version || v === entry.version || v.startsWith(entry.version + "."),
      );
      if (version) $("wsVersion").value = version;
      $("wsLabel").value = entry?.name || "";
      clear();
    }
    const changed = () => {
      $("wsError").textContent = "";
      validate();
    };
    main.onchange = configuration.input.oninput = box.oninput = changed;
    if (!app) {
      const choose = basePicker(bases, selectBase);
      if (importApp) choose(importApp.base);
      else selectBase(null);
      $("wsVersion").onchange = clear;
      $("wsEngine").onchange = () => {
        if (!workChosen) work.value = engine();
        clear();
      };
      work.onchange = () => {
        workChosen = true;
        changed();
      };
      $("wsBind").onchange = $("wsKeepConnection").onchange = changed;
      $("wsPath").oninput = changed;
    }
    let requested = false;
    const previous = new Map();
    read.onclick = async () => {
      if (loading) {
        clear();
        return;
      }
      requested = true;
      if (!app) previous.clear();
      for (const row of rows)
        previous.set(row.box.value, { checked: row.box.checked, label: row.input.value });
      clear();
      const requestId = crypto.randomUUID();
      const current = () => box.isConnected && $("wsDialog").open && loading?.requestId === requestId;
      const started = Date.now();
      const progress = () => {
        box.textContent = "Получение списка расширений… " + Math.floor((Date.now() - started) / 1000) + " с";
      };
      loading = { requestId, timer: setInterval(progress, 1000) };
      try {
        read.textContent = "Остановить";
        validate();
        progress();
        const source = app ? { id: app.id, engine: engine() } : { base: base() };
        const result = await post({ op: "listExtensions", requestId, ...source });
        if (!current()) return;
        if (!result.extensions.length) {
          box.textContent = "Расширений нет";
          return;
        }
        box.innerHTML =
          '<table><thead><tr><th scope="col"><label><input type="checkbox" id="wsAllExtensions" ' +
          'aria-label="Выбрать все расширения">Имя расширения</label></th>' +
          '<th scope="col">' + (app ? "Папка XML" : "Имя проекта") + '</th></tr></thead><tbody></tbody></table>';
        $("wsAllExtensions").oninput = (e) => {
          for (const row of rows) row.box.checked = e.target.checked;
        };
        const table = box.querySelector("tbody");
        rows = result.extensions.map((name, i) => {
          const row = table.insertRow();
          row.innerHTML = '<td><label><input type="checkbox">' + esc(name) + '</label></td>' +
            '<td>' + (app ? '<span class="wsInput"><input aria-label="Папка XML · ' + esc(name) +
              '" autocomplete="off"><button type="button" data-browse="folder" title="Обзор…">' +
              icon("folder-open") + '</button></span>' : '<input aria-label="Имя проекта расширения">') +
            '<div class="warning" role="alert" id="wsExtError' + i + '"></div></td>';
          const [pick, input] = row.querySelectorAll("input");
          pick.value = name;
          pick.checked = previous.get(name)?.checked ?? false;
          input.value = previous.get(name)?.label ?? (app ? "" : name);
          input.setAttribute("aria-describedby", "wsExtError" + i);
          return { box: pick, input, error: row.querySelector(".warning") };
        });
        if (app) bindBrowse(box);
      } catch (e) {
        if (current()) {
          box.textContent = "";
          $("wsError").textContent = e.message;
        }
      } finally {
        if (current()) {
          resetReading();
          validate();
        }
      }
    };
    if (app) {
      if ($("wsEngine")) $("wsEngine").onchange = async () => {
        if (loading) await stopReading();
        if (requested && box.isConnected && $("wsDialog").open && !loading) read.onclick();
      };
      read.textContent = "Получить список";
      validate();
      configuration.input.focus();
    }
  }
  function detach(n) {
    const id = n.workspaceId;
    const linked = state().projects.filter((p) => p.owner === id);
    const revision = state().revision;
    modal(
      "Удалить проект «" + n.label + "»?",
      '<div class="wsRemoval">' +
        note(n.project.path) +
        note(
          "Проект и его привязки будут удалены из рабочей области. Информационные базы сохранятся.",
        ) +
        (linked.length
          ? note("Останутся без базовой конфигурации — " + linked.map((p) => p.label).join(", "))
          : "") +
        (tabs.some((t) => t.n.workspaceId === id) ? note("Вкладки проекта будут закрыты.") : "") +
        '<label class="wsCheck"><input id="wsDeleteSources" type="checkbox" role="switch">Удалить исходники с диска навсегда</label>' +
        '<p id="wsSourceHint" aria-live="polite">Файлы останутся на месте.</p></div>',
      "Удалить из рабочей области",
      async () => {
        if (tabs.some((t) => t.n.workspaceId === id && (t.dirty || t.saving || t.loading)))
          throw Error("Сначала сохраните изменения или закройте документы проекта.");
        const deleteSources = $("wsDeleteSources").checked;
        const failure = await change({ op: "detach", id, revision, deleteSources });
        if (failure) {
          status("Удаление исходников не завершено", true);
          modal("Удаление исходников не завершено", note(failure), "Закрыть", () => {});
          return;
        }
        status(
          deleteSources ? "Проект и исходники удалены безвозвратно" : "Проект удалён из рабочей области",
        );
      },
    );
    const toggle = $("wsDeleteSources");
    toggle.onchange = () => {
      $("wsError").textContent = "";
      $("wsApply").textContent = toggle.checked ? "Удалить навсегда" : "Удалить из рабочей области";
      $("wsSourceHint").textContent = toggle.checked
        ? "Исходники будут удалены безвозвратно. Отменить это действие нельзя."
        : "Файлы останутся на месте.";
    };
    $("wsCancel").focus();
  }
  return {
    buttons, detach,
    exportXml: (app) => database({ exportApp: app }),
    importProject: (app) => database({ importApp: app }),
    menuItems: commands.map((command) => command?.action),
    navigator: () => choices($("projectAssistant"), true),
  };
};
