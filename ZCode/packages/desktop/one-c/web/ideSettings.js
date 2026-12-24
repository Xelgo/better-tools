window.ideSettings = (() => {
  const treeCommands = [
    ["treeAdd", "Добавить", "Insert"],
    ["treeEdit", "Изменить", "F2"],
    ["treeBorrow", "Добавить в расширение", "Alt+Shift+F2"],
    ["treeCopy", "Скопировать", "F9"],
    ["treeDelete", "Удалить", "Delete"],
    ["treeUp", "Переместить вверх", "Ctrl+Shift+ArrowUp"],
    ["treeDown", "Переместить вниз", "Ctrl+Shift+ArrowDown"],
    ["treeMore", "Дополнительно", "Alt+Shift+Enter"],
    ["treeProperties", "Свойства", "Alt+Enter"],
    ["treeSort", "Сортировать", ""],
    ["treeStandard", "Стандартные реквизиты", ""],
    ["treeCharacteristics", "Характеристики", ""],
    ["treeIndexes", "Дополнительные индексы", ""],
    ["treeHelp", "Справочная информация", ""],
    ["treeReferences", "Поиск ссылок на объект", ""],
    ["treeLinks", "Поиск ссылок в объекте", ""],
    ["treeAttribute", "Добавить реквизит", ""],
    ["treeColumn", "Добавить реквизит табличной части", ""],
    ["treeSection", "Добавить табличную часть", ""],
    ["treeForm", "Добавить форму", ""],
    ["treeTemplate", "Добавить макет", ""],
    ["treeCommand", "Добавить команду", ""],
    ["treeObjectModule", "Открыть модуль объекта", ""],
    ["treeManagerModule", "Открыть модуль менеджера", ""],
    ["treePredefined", "Открыть предопределённые данные", ""],
    ["treeObjectForm", "Открыть основную форму объекта", ""],
    ["treeFolderForm", "Открыть основную форму группы", ""],
    ["treeListForm", "Открыть основную форму списка", ""],
    ["treeChoiceForm", "Открыть основную форму для выбора", ""],
    ["treeFolderChoiceForm", "Открыть основную форму для выбора группы", ""],
  ];
  const inTree = id => id.startsWith("tree");
  const editorOnly = id => id === "point" || id === "watch";
  const overlaps = (id, other) => !(inTree(id) && editorOnly(other) || inTree(other) && editorOnly(id));
  const displayKey = key => key?.replace(/Insert$/, "Ins").replace(/Delete$/, "Del").replace(/Arrow(Up|Down)$/, "$1");
  const commands = [
    ["debug", "Запустить или продолжить отладку", "F5", "wsDebug"],
    ["update", "Обновить", "F7", "wsUpdate"],
    ["launch", "Запустить без отладки", "", "wsLaunch"],
    ["dbgStep", "Шаг через", "F10"],
    ["dbgIn", "Шаг в", "F11"],
    ["dbgOut", "Шаг из", "Shift+F11"],
    ["point", "Установить или снять точку останова", "F9"],
    ["watch", "Добавить выражение в табло", "Shift+F9"],
    ["dbgMeasure", "Начать или завершить замер", ""],
    ["dbgDisconnect", "Отключить отладчик", ""],
    ["dbgTerminate", "Завершить отладку", ""],
    ["save", "Сохранить текущую вкладку", "Ctrl+S", "save"],
    ["panelToggle", "Свойства или структура модуля", "F4", "panelToggle"],
    ["toggleProblems", "Проблемы BSL", "Ctrl+Shift+M", "toggleProblems"],
    ["locate", "Показать в дереве", "Ctrl+Alt+T", "locate"],
    ["searchTree", "Поиск по метаданным", "Ctrl+P"],
    ["sidebar", "Панель метаданных", "Ctrl+B", "sidebar"],
    ["ideSettings", "Настройки IDE", "", "ideSettings"],
    ...treeCommands,
  ];
  const defaults = Object.fromEntries(commands.map(([id, , key]) => [id, key]));
  const sections = [
    ["keys", "Горячие клавиши", "keyboard", shortcuts],
    ["interface", "Интерфейс", "layout-dashboard", appearance],
    ["debug", "Отладка", "bug", profiles],
  ];
  let saved = { bindings: {}, profiles: [], selected: 0 };
  let bindings = defaults;
  let controls;

  function keyName(e, navigator = false) {
    const key = navigator && (["Insert", "Delete"].includes(e.key) ||
      (e.ctrlKey || e.altKey || e.metaKey) && ["Enter", "ArrowUp", "ArrowDown"].includes(e.key)) ? e.key :
      /^F([1-9]|1\d|2[0-4])$/.test(e.key) ? e.key :
      (e.ctrlKey || e.altKey || e.metaKey) && /^(Key[A-Z]|Digit\d)$/.test(e.code) ? e.code.at(-1) : "";
    if (!key) return "";
    return [e.ctrlKey && "Ctrl", e.altKey && "Alt", e.shiftKey && "Shift", e.metaKey && "Meta", key]
      .filter(Boolean).join("+");
  }

  function dispatch(e) {
    if (e.isComposing || e.defaultPrevented) return;
    // F5 must never reload the workspace, even after removing a binding.
    if (e.key === "F5") e.preventDefault();
    if (document.querySelector("dialog[open]")) return;
    const navigator = e.target === tree || !!e.target.closest?.("#context .treeOptions");
    const key = keyName(e, navigator);
    if (!key) return;
    const command = commands.find(([id]) => bindings[id] === key && (inTree(id) ? navigator : !editorOnly(id) || !navigator)) ||
      commands.find(([id]) => ["save", "locate", "toggleProblems"].includes(id) &&
        bindings[id] === defaults[id] && key === defaults[id].replace("Ctrl+", "Meta+"));
    if (!command) return;
    const [id, , , button] = command;
    if (editorOnly(id) && !debugTools.editorFocused()) return;
    if (inTree(id)) {
      if (!e.repeat) window.runTreeCommand(id);
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    e.preventDefault();
    e.stopPropagation();
    if (e.repeat) return;
    if (id === "debug") debugTools.startOrContinue();
    else if (id === "update") projects.updateDefault();
    else if (id === "searchTree") {
      $("navigator").hidden = false;
      panelDock.refresh?.("navigator");
      $("filter").focus();
      $("filter").select();
    } else if (id === "point" || id === "watch") debugTools.editorCommand(id);
    else $(button || id).click();
  }

  function apply(settings) {
    saved = settings;
    document.body.dataset.density = saved.density || "compact";
    // Only the main editor has the map. A failed start of the editor is reported by the opened tab.
    window.editorReady.then(() => editor.updateOptions({ minimap: { enabled: !!saved.minimap } }), () => {});
    bindings = { ...defaults, ...saved.bindings };
    // 老配置可能已将新默认键分配给全局命令，保留用户原来的绑定。
    for (const [id] of treeCommands) {
      if (!(id in saved.bindings) && commands.some(([other]) => !inTree(other) && !editorOnly(other) &&
          bindings[id] && bindings[id] === bindings[other])) bindings[id] = "";
    }
    for (const [id, title, , button] of commands) {
      if (button) $(button).title = title + (bindings[id] ? " (" + bindings[id] + ")" : "");
    }
    $("closeProblems").title = "Закрыть" + (bindings.toggleProblems ? " (" + bindings.toggleProblems + ")" : "");
    for (const button of $("dbgMenu").querySelectorAll("button")) {
      const id = ["dbgStart", "dbgContinue"].includes(button.id) ? "debug" : button.id;
      button.querySelector("kbd")?.remove();
      if (!bindings[id]) continue;
      const kbd = document.createElement("kbd");
      kbd.textContent = bindings[id];
      button.append(kbd);
    }
  }

  function appearance(host, draft) {
    host.innerHTML = '<div class="ideSectionHead"><strong>Интерфейс</strong></div>' +
      controls.select("Размер интерфейса", "Density",
        [["compact", "Компактный"], ["medium", "Средний"], ["large", "Крупный"]], draft.density || "compact") +
      '<p>Меняет отступы в диалогах и высоту строк в таблицах отладчика. Размер текста кода сохраняется.</p>' +
      '<label class="wsCheck"><input type="checkbox" id="wsMinimap">Показывать карту кода</label>' +
      '<p>Уменьшенный вид модуля с названиями областей справа от текста. Нажмите на карту, чтобы перейти к этому месту.</p>';
    $("wsDensity").onchange = e => { draft.density = e.target.value; };
    $("wsMinimap").checked = !!draft.minimap;
    $("wsMinimap").onchange = e => {
      // Versions without the map reject unknown settings, so the default is not written.
      if (e.target.checked) draft.minimap = true;
      else delete draft.minimap;
    };
  }

  function shortcuts(host, draft) {
    const keys = draft.bindings;
    host.innerHTML = `<div class="ideSectionHead"><strong>Горячие клавиши</strong>
      <button type="button" id="resetBindings">Сбросить все</button></div>
      <p>Нажмите на сочетание и введите новое. Backspace снимает назначение, Esc отменяет ввод.</p>` +
      commands.map(([id, title]) => (id === "treeAdd" ? '<div class="ideSectionHead"><strong>Дерево метаданных</strong></div>' : "") +
        `<div class="ideBinding"><span>${title}</span>
        <button type="button" data-binding="${id}" aria-label="Назначить · ${title}"></button>
        <button type="button" data-reset="${id}" title="По умолчанию · ${defaults[id] || "Без назначения"}"
          aria-label="Сбросить · ${title}">${icon("rotate-ccw")}</button></div>`).join("");
    const error = $("wsError");
    for (const button of host.querySelectorAll("[data-binding]")) {
      const id = button.dataset.binding;
      const reset = host.querySelector('[data-reset="' + id + '"]');
      function finish() {
        button.textContent = displayKey(keys[id]) || "Назначить";
        button.setAttribute("aria-pressed", "false");
        reset.disabled = keys[id] === defaults[id];
        error.textContent = "";
      }
      finish();
      button.onclick = () => {
        button.focus();
        button.textContent = "Нажмите клавиши…";
        button.setAttribute("aria-pressed", "true");
      };
      button.onblur = finish;
      button.onkeydown = (e) => {
        if (button.getAttribute("aria-pressed") !== "true" || e.key === "Tab") return;
        e.preventDefault();
        e.stopPropagation();
        if (e.key === "Escape") return finish();
        if (["Control", "Alt", "Shift", "Meta"].includes(e.key)) return;
        if (e.key === "Backspace" || (!inTree(id) && e.key === "Delete")) return assign("");
        const key = keyName(e, inTree(id));
        if (!key || /^(Ctrl|Meta)\+([ACNOVWRXYZ0]|F[14]|Shift\+T)$/.test(key) ||
            ["Alt+F4", "Ctrl+Alt+1"].includes(key) || !inTree(id) && key === "Alt+Shift+F2") {
          error.textContent = "Используйте свободную F-клавишу или букву либо цифру с Ctrl, Alt или Meta.";
          return;
        }
        assign(key);
      };
      function assign(key) {
        const conflict = key && commands.find(([other]) => other !== id && overlaps(id, other) && keys[other] === key);
        if (conflict) {
          error.textContent = key + " уже назначено команде «" + conflict[1] + "».";
          return;
        }
        keys[id] = key;
        finish();
      }
      reset.onclick = () => assign(defaults[id]);
    }
    $("resetBindings").onclick = () => {
      draft.bindings = { ...defaults };
      shortcuts(host, draft);
    };
  }

  const clients = [["thin", "Тонкий клиент"], ["managed", "Толстый клиент · управляемое приложение"],
      ["ordinary", "Толстый клиент · обычное приложение"], ["attach", "Подключиться без запуска клиента"]];
  const auth = [["application", "Как в свойствах приложения"], ["prompt", "Запросить вход в 1С"],
      ["named", "Указать пользователя 1С"]];

  function launchIndex(settings = saved) {
    return settings.lastLaunched ?? settings.selected;
  }

  function profile(index = launchIndex()) {
    return saved.profiles[index];
  }

  function profilePicker() {
    const options = saved.profiles.map((p, i) => [i, p.name]);
    if (!options.length) options.push([0, "По умолчанию"]);
    return controls.select("Профиль", "DebugProfile", options, launchIndex());
  }

  function profileSummary(p) {
    if (!p) return "Тонкий клиент · Вход как в свойствах приложения";
    const client = clients.find(([id]) => id === p.client)[1];
    const login = p.auth === "named" ? "Пользователь " + p.user :
      p.auth === "prompt" ? "Вход в 1С при запуске" : "Вход как в свойствах приложения";
    return [client, p.client !== "attach" && login, p.url, p.alias].filter(Boolean).join(" · ");
  }

  function profiles(host, draft) {
    const { field, select } = controls;
    const list = draft.profiles;
    const p = list[draft.selected];
    host.innerHTML = `<div class="ideSectionHead"><strong>Конфигурации запуска</strong>
      <button id="profileAdd" type="button">${icon("plus")}Добавить</button></div>` +
      (p ? '<p id="profileLaunchHint"></p>' +
        '<div class="ideProfileSelect">' +
        select("Профиль", "Profile", list.map((item, i) => [i, item.name]), draft.selected) +
        '<button type="button" id="profileRemove" title="Удалить профиль" aria-label="Удалить профиль">' +
        icon("trash-2") + '</button></div>' +
        field("Название", "ProfileName", p.name) + select("Клиент", "Client", clients, p.client) +
        '<div id="profileLogin">' + select("Авторизация", "Auth", auth, p.auth) +
        field("Пользователь 1С", "ProfileUser", p.user) +
        field("Параметр запуска", "Parameter", p.parameter, "", "Значение /C") + '</div>' +
        field("Сервер отладки", "ProfileUrl", p.url, "", "Локальный dbgs для файловой базы") +
        field("Псевдоним ИБ", "ProfileAlias", p.alias, "", "Из параметров базы") +
        '<p>Для серверной базы укажите адрес сервера отладки. Пароли в профиле не сохраняются.</p>'
        : '<p>По умолчанию запускается тонкий клиент с авторизацией из свойств приложения. Добавьте профиль, чтобы выбрать другой клиент или способ входа.</p>');
    $("profileAdd").onclick = () => {
      let number = list.length + 1;
      while (list.some((item) => item.name === "Профиль " + number)) number++;
      draft.selected = list.push({ name: "Профиль " + number, client: "thin", auth: "application",
        user: "", parameter: "", url: "", alias: "" }) - 1;
      profiles(host, draft);
      $("wsProfileName").select();
    };
    if (!p) return;
    $("wsProfile").onchange = (e) => {
      draft.selected = Number(e.target.value);
      profiles(host, draft);
    };
    $("profileRemove").onclick = () => {
      if (draft.lastLaunched === draft.selected) delete draft.lastLaunched;
      else if (draft.lastLaunched > draft.selected) draft.lastLaunched--;
      list.splice(draft.selected, 1);
      draft.selected = Math.max(0, Math.min(list.length - 1, draft.selected));
      profiles(host, draft);
    };
    function refresh() {
      $("profileLogin").hidden = p.client === "attach";
      $("wsProfileUser").closest("label").hidden = p.auth !== "named";
      $("wsProfile").selectedOptions[0].textContent = p.name || "Без названия";
      $("profileLaunchHint").textContent = draft.lastLaunched === undefined
        ? "До первого запуска отладки используется выбранный здесь профиль."
        : "Быстрый запуск повторит последний профиль «" + list[launchIndex(draft)].name + "».";
    }
    for (const [id, prop] of Object.entries({ ProfileName: "name", Client: "client", Auth: "auth",
      ProfileUser: "user", Parameter: "parameter", ProfileUrl: "url", ProfileAlias: "alias" })) {
      $("ws" + id).oninput = (e) => {
        p[prop] = e.target.value.trim();
        if (prop === "client" && p.client === "attach") {
          p.auth = $("wsAuth").value = "application";
          p.parameter = $("wsParameter").value = "";
        }
        if (p.auth !== "named") p.user = $("wsProfileUser").value = "";
        refresh();
      };
    }
    refresh();
  }

  function open(initial = "keys") {
    const draft = { ...structuredClone(saved), bindings: { ...bindings } };
    projects.modal("Настройки IDE", `<div class="idePreferences"><nav aria-label="Разделы настроек">${sections.map(
      ([id, name, glyph]) => `<button type="button" data-section="${id}">${icon(glyph)}${name}</button>`
    ).join("")}</nav><div id="ideSection"></div></div>`, "Сохранить", async () => {
      apply(await projects.post({ settings: draft }, "ide-settings"));
    });
    const nav = document.querySelector(".idePreferences nav");
    for (const [id, , , render] of sections) {
      const button = nav.querySelector('[data-section="' + id + '"]');
      button.onclick = () => {
        $("wsError").textContent = "";
        for (const item of nav.children) item.setAttribute("aria-pressed", String(item === button));
        $("ideSection").scrollTop = 0;
        render($("ideSection"), draft);
      };
    }
    nav.querySelector('[data-section="' + initial + '"]').click();
  }

  async function init(helpers) {
    controls = helpers;
    try {
      apply(await api("ide-settings"));
    } catch (error) {
      status("Не удалось прочитать настройки IDE. " + error.message, true);
    }
    $("ideSettings").onclick = () => open();
    window.addEventListener("keydown", dispatch, true);
  }

  return {
    init, open, dispatch, key: id => bindings[id], hint: id => displayKey(bindings[id]),
    matches: (event, id) => !!bindings[id] && bindings[id] === keyName(event, inTree(id)),
    saveHint: () => bindings.save || "Сохранить",
    profile, profilePicker, profileSummary,
    launched(index) {
      if (saved.profiles[index]) saved.lastLaunched = index;
    },
  };
})();
