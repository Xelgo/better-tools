window.ideSettings = (() => {
  const treeCommands = [
    ["treeAdd", tr("Добавить"), "Insert"],
    ["treeEdit", tr("Изменить"), "F2"],
    ["treeBorrow", tr("Добавить в расширение"), "Alt+Shift+F2"],
    ["treeCopy", tr("Создать копию…"), "F9"],
    ["treeDelete", tr("Удалить"), "Delete"],
    ["treeUp", tr("Переместить вверх"), "Ctrl+Shift+ArrowUp"],
    ["treeDown", tr("Переместить вниз"), "Ctrl+Shift+ArrowDown"],
    ["treeMore", tr("Дополнительно"), "Alt+Shift+Enter"],
    ["treeProperties", tr("Свойства"), "Alt+Enter"],
    ["treeSort", tr("Сортировать"), ""],
    ["treeStandard", tr("Стандартные реквизиты"), ""],
    ["treeCharacteristics", tr("Характеристики"), ""],
    ["treeIndexes", tr("Дополнительные индексы"), ""],
    ["treeHelp", tr("Справочная информация"), ""],
    ["treeReferences", tr("Поиск ссылок на объект"), ""],
    ["treeLinks", tr("Поиск ссылок в объекте"), ""],
    ["treeAttribute", tr("Добавить реквизит"), ""],
    ["treeColumn", tr("Добавить реквизит табличной части"), ""],
    ["treeSection", tr("Добавить табличную часть"), ""],
    ["treeForm", tr("Добавить форму"), ""],
    ["treeTemplate", tr("Добавить макет"), ""],
    ["treeCommand", tr("Добавить команду"), ""],
    ["treeObjectModule", tr("Открыть модуль объекта"), ""],
    ["treeManagerModule", tr("Открыть модуль менеджера"), ""],
    ["treePredefined", tr("Открыть предопределённые данные"), ""],
    ["treeObjectForm", tr("Открыть основную форму объекта"), ""],
    ["treeFolderForm", tr("Открыть основную форму группы"), ""],
    ["treeListForm", tr("Открыть основную форму списка"), ""],
    ["treeChoiceForm", tr("Открыть основную форму для выбора"), ""],
    ["treeFolderChoiceForm", tr("Открыть основную форму для выбора группы"), ""],
  ];
  const inTree = id => id.startsWith("tree");
  const editorAction = id => ["fold", "unfold", "foldAll", "unfoldAll", "formatBlock", "togglePipe"].includes(id);
  const editorOnly = id => id === "point" || id === "watch" || id === "definition" || editorAction(id);
  const overlaps = (id, other) => !(inTree(id) && editorOnly(other) || inTree(other) && editorOnly(id));
  // Minus and plus are stored as KeyboardEvent.code: the main row and the numeric pad are different keys.
  const signs = { Minus: ["-", "-"], Equal: ["+", "="], NumpadSubtract: ["Num -", "numsub"], NumpadAdd: ["Num +", "numadd"] };
  const signKey = /(Minus|Equal|NumpadSubtract|NumpadAdd)$/;
  // Older versions reject these keys in the saved settings.
  const recentKey = /(Minus|Equal|NumpadSubtract|NumpadAdd|ArrowLeft|ArrowRight)$/;
  // Option with the arrows moves the cursor by words on macOS.
  const mac = /Mac/.test(navigator.platform);
  // In a Mac browser Command opens, closes and restores the browser's own tabs.
  const showCommand = key => mac && (window.oneCDebugMenu || !["Ctrl+T", "Ctrl+W", "Ctrl+Shift+T"].includes(key));
  const commandKey = key => showCommand(key) ? key.replace("Ctrl+Shift+", "⇧⌘").replace("Ctrl+", "⌘") : key;
  const displayKey = key => key?.replace(/Insert$/, "Ins").replace(/Delete$/, "Del").replace(/Arrow(Up|Down|Left|Right)$/, "$1")
    .replace(signKey, name => signs[name][0])
    .replace(/^(Ctrl\+)?(Alt\+)?(Shift\+)?Meta\+/, (prefix, ctrl, alt, shift) =>
      mac ? (ctrl ? "⌃" : "") + (alt ? "⌥" : "") + (shift ? "⇧" : "") + "⌘" : prefix);
  const commands = [
    ["debug", tr("Запустить или продолжить отладку"), "F5", "wsDebug"],
    ["update", tr("Обновить", {}, "update"), "F7", "wsUpdate"],
    ["launch", tr("Запустить без отладки"), "", "wsLaunch"],
    ["dbgStep", tr("Шаг через"), "F10"],
    ["dbgIn", tr("Шаг в"), "F11"],
    ["dbgOut", tr("Шаг из"), "Shift+F11"],
    ["dbgCursor", tr("Идти до курсора"), ""],
    ["dbgDisableAll", tr("Отключить все точки останова"), ""],
    ["dbgEnableAll", tr("Включить все точки останова"), ""],
    ["dbgRemoveAll", tr("Убрать все точки останова"), ""],
    ["point", tr("Установить или снять точку останова"), "F9"],
    ["watch", tr("Добавить выражение в табло"), "Shift+F9"],
    ["definition", tr("Перейти к определению в модуле"), "F12"],
    ["findUsages", tr("Найти использования"), "Shift+F12"],
    ["fold", tr("Свернуть блок под курсором"), ""],
    ["unfold", tr("Развернуть блок под курсором"), ""],
    ["foldAll", tr("Свернуть всё в модуле"), "Ctrl+NumpadSubtract"],
    ["unfoldAll", tr("Развернуть всё в модуле"), "Ctrl+NumpadAdd"],
    ["formatBlock", tr("Форматировать"), "Alt+Shift+F"],
    ["togglePipe", tr("Добавить/убрать перенос строки"), ""],
    ["dbgMeasure", tr("Начать или завершить замер"), ""],
    ["dbgDisconnect", tr("Отключить отладчик"), ""],
    ["dbgTerminate", tr("Завершить отладку"), ""],
    ["dbgShowErrors", tr("Остановка по ошибке"), ""],
    ["save", tr("Сохранить текущую вкладку"), "Ctrl+S", "save"],
    ["editorZoom", tr("Развернуть редактор"), ""],
    ["panelToggle", tr("Свойства или структура модуля"), "F4", "panelToggle"],
    ["toggleProblems", tr("Проблемы"), "Ctrl+Shift+M", "toggleProblems"],
    ["searchModules", tr("Найти в модулях"), "Ctrl+Shift+F"],
    ["replaceModules", tr("Заменить в модулях"), "Ctrl+Shift+H"],
    ["searchNext", tr("Следующее совпадение"), "F8", "searchNext"],
    ["searchPrevious", tr("Предыдущее совпадение"), "Shift+F8", "searchPrevious"],
    ["locate", tr("Показать в дереве"), "Ctrl+T", "locate"],
    ["codeBack", tr("Вернуться к предыдущему месту в коде"), mac ? "Ctrl+Minus" : "Alt+ArrowLeft"],
    ["codeForward", tr("Перейти к следующему месту в коде"), mac ? "Ctrl+Shift+Minus" : "Alt+ArrowRight"],
    ["searchTree", tr("Поиск по метаданным"), "Ctrl+P"],
    ["sidebar", tr("Панель метаданных"), "Ctrl+B", "sidebar"],
    ["ideSettings", tr("Настройки IDE"), "", "ideSettings"],
    ["gitRefresh", tr("Git: обновить состояние"), ""],
    ["gitFetch", tr("Git: получить изменения"), ""],
    ["gitPull", tr("Git: получить и обновить"), ""],
    ["gitPush", tr("Git: отправить"), ""],
    ["gitCommit", tr("Git: закоммитить"), ""],
    ["gitCreate", tr("Git: новая ветка"), ""],
    ["gitCompare", tr("Git: сравнить"), ""],
    ["gitStash", tr("Git: спрятать изменения"), ""],
    ...treeCommands,
  ];
  const defaults = Object.fromEntries(commands.map(([id, , key]) => [id, key]));
  const sections = [
    ["keys", tr("Горячие клавиши"), "keyboard", shortcuts],
    ["interface", tr("Интерфейс"), "layout-dashboard", appearance],
    ["editor", tr("Редактор"), "code", editorSettings],
    ["modules", tr("Модули BSL"), "file-code", (host, draft) => bslSettings.open(host, draft, saveFile)],
    ["debug", tr("Отладка"), "bug", profiles],
    ["transfer", tr("Импорт и экспорт"), "arrow-left-right", transfer],
  ];
  const densities = [["compact", tr("Компактный")], ["medium", tr("Средний")], ["large", tr("Крупный")]];
  let saved = { bindings: {}, profiles: [], selected: 0 };
  let bindings = defaults, controls;
  function keyName(e, navigator = false) {
    const key = navigator && (["Insert", "Delete"].includes(e.key) ||
      (e.ctrlKey || e.altKey || e.metaKey) && ["Enter", "ArrowUp", "ArrowDown"].includes(e.key)) ? e.key :
      /^F([1-9]|1\d|2[0-4])$/.test(e.key) ? e.key :
      (e.ctrlKey || e.altKey || e.metaKey) && /^(Key[A-Z]|Digit\d)$/.test(e.code) ? e.code.at(-1) :
      (e.ctrlKey || e.altKey || e.metaKey) && (e.code in signs || e.altKey && /^Arrow(Left|Right)$/.test(e.code)) ? e.code : "";
    if (!key) return "";
    return [e.ctrlKey && "Ctrl", e.altKey && "Alt", e.shiftKey && "Shift", e.metaKey && "Meta", key].filter(Boolean).join("+");
  }
  // The recorder and the import accept the same combinations.
  function allowed(id, key) {
    if (!/^(Ctrl\+)?(Alt\+)?(Shift\+)?(Meta\+)?(F([1-9]|1\d|2[0-4])|[A-Z\d]|Insert|Delete|Enter|Arrow(Up|Down)|Minus|Equal|Numpad(Subtract|Add))$/.test(key) &&
        !/^(Ctrl\+)?Alt\+(Shift\+)?Arrow(Left|Right)$/.test(key) ||
        // On macOS these change the size of the window.
        key.includes("Meta+") && !/Ctrl|Alt/.test(key) && signKey.test(key) ||
        /^(Ctrl|Meta)\+([ACNOVWRXYZ0]|F[14]|Shift\+T)$/.test(key) || ["Alt+F4", "Ctrl+Alt+1"].includes(key)) return false;
    const last = key.split("+").at(-1);
    if (!inTree(id) && (/^(Insert|Delete|Enter|Arrow(Up|Down))/.test(last) || key === "Alt+Shift+F2")) return false;
    return /^(F\d+|Insert|Delete)$/.test(last) || /Ctrl|Alt|Meta/.test(key);
  }
  function conflict(id, key, keys) {
    return key && commands.find(([other]) => other !== id && overlaps(id, other) && keys[other] === key);
  }

  // On Windows and Linux a released Alt moves the focus to the menu of the window, unless another key came in between.
  // The window does not see the keys handled here, so the page also handles this release.
  let altUsed = false;
  function released(e) {
    if (e.key !== "Alt") return;
    if (altUsed) e.preventDefault();
    altUsed = false;
  }

  const aliases = ["save", "locate", "toggleProblems", "searchModules", "replaceModules"];
  if (mac) aliases.push("searchTree", "sidebar");
  const steps = mac ? { dbgStep: "Ctrl+Meta+6", dbgIn: "Ctrl+Meta+7", dbgOut: "Ctrl+Meta+8" } : {};
  function commandAlias(id, keys = bindings) {
    if (keys[id] !== defaults[id]) return;
    const key = steps[id] || (aliases.includes(id) && defaults[id].replace(/^Ctrl\+(Shift\+)?/, "$1Meta+"));
    if (key && !Object.values(keys).includes(key)) return key;
  }
  function hint(id, keys = bindings) {
    const alias = showCommand(keys[id]) && commandAlias(id, keys);
    return alias && steps[id] ? displayKey(keys[id]) + " / " + displayKey(alias) : displayKey(alias || keys[id]);
  }

  function dispatch(e) {
    if (e.key === "Alt" && !e.repeat) altUsed = false;
    if (e.isComposing || e.defaultPrevented) return;
    // F5 must never reload the workspace, even after removing a binding.
    if (e.key === "F5") e.preventDefault();
    if (document.querySelector("dialog[open]")) return;
    const navigator = e.target === tree || !!e.target.closest?.("#context .treeOptions");
    const key = keyName(e, navigator);
    if (!key) return;
    const command = commands.find(([id]) => bindings[id] === key && (inTree(id) ? navigator : !editorOnly(id) || !navigator)) ||
      commands.find(([id]) => commandAlias(id) === key) ||
      // A browser on Windows and Linux keeps Ctrl+T for its tabs, so the previous default still works.
      commands.find(([id]) => id === "locate" && bindings[id] === defaults[id] && key === "Ctrl+Alt+T");
    const module = active?.mode === "bsl" && editor?.hasTextFocus();
    if (!command) {
      // Do not let Monaco run the old shortcut after the user has cleared or changed it.
      if (module && (key === "F12" || key === "Shift+F12")) {
        e.preventDefault();
        e.stopPropagation();
      }
      return;
    }
    const [id] = command;
    // The spreadsheet owns Bold only while the grid has keyboard focus.
    if (id === "sidebar" && bindings[id] === defaults[id] && e.target.id === "sheetViewport") return;
    // Keep Monaco's built-in navigation and choice of definitions on the default key.
    if (id === "definition" && key === defaults.definition) return;
    if ((id === "definition" || id === "findUsages" && !navigator) && !module) return;
    if (editorOnly(id) && id !== "definition" && !(editorAction(id) ? editor?.hasTextFocus() : debugTools.editorFocused())) return;
    // Leave Monaco's diagnostics keys alone outside the search results.
    const navigation = id === "searchNext" || id === "searchPrevious";
    const control = navigation && searchResults.control(id);
    if (navigation && (!control || control.disabled)) return;
    altUsed = e.altKey;
    if (inTree(id) || navigator && id === "findUsages") {
      if (!e.repeat) window.runTreeCommand(id);
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    e.preventDefault();
    e.stopPropagation();
    if (!e.repeat) {
      if (control) control.click();
      else if (id === "save" && e.target.closest?.("#inspector, #structure")) window.saveFromPanel(e.target);
      else run(id);
    }
  }

  /** Runs a command for its key or its button. Without a function of its own it clicks the control with this id. */
  function run(id) {
    const button = commands.find(([other]) => other === id)?.[3];
    if (id === "debug") debugTools.startOrContinue();
    else if (id === "editorZoom") panelDock.toggleEditor?.();
    else if (id === "definition") bslContext.goToDefinition();
    else if (id === "findUsages") usageSearch.start();
    else if (id === "update") projects.updateDefault();
    else if (id === "codeBack" || id === "codeForward") codeHistory.go(id === "codeBack" ? -1 : 1);
    else if (id === "searchModules") moduleSearch.open();
    else if (id === "replaceModules") moduleSearch.openReplace();
    else if (id === "searchTree") {
      $("navigator").hidden = false;
      panelDock.refresh?.("navigator");
      $("filter").focus();
      $("filter").select();
    } else if (editorAction(id)) {
      if (editor?.getModel()) editor.getAction((id.endsWith("All") ? "editor." : "one-c.") + id).run();
    } else if (id === "point" || id === "watch") debugTools.editorCommand(id);
    else if (id.startsWith("git")) gitTools.run(id);
    else $(button || id).click();
  }

  function apply(settings) {
    saved = settings;
    document.body.dataset.density = saved.density || "compact";
    // Only the main editor has the map. A failed start of the editor is reported by the opened tab.
    window.editorReady.then(() => {
      editor.updateOptions({ minimap: { enabled: !!saved.minimap } });
      applyBslAppearance(saved.editor);
    }, () => {});
    setAutosave(saved.autosave || 0);
    const kept = { ...saved.bindings };
    // Saved settings repeat the default keys: the previous default gives way to Ctrl+T while that key is free.
    if (kept.locate === "Ctrl+Alt+T" && !conflict("locate", defaults.locate, kept)) delete kept.locate;
    bindings = { ...defaults, ...kept };
    // 老配置可能已将新默认键分配给全局命令，保留用户原来的绑定。
    for (const [id] of commands) {
      if (!(id in kept) && conflict(id, bindings[id], kept)) bindings[id] = "";
    }
    for (const [id, title, , button] of commands) {
      if (button) $(button).title = title + (bindings[id] ? " (" + hint(id) + ")" : "");
      if (id === "searchNext" || id === "searchPrevious") $(id.replace("search", "usage")).title = $(id).title;
    }
    $("closeProblems").title = tr("Закрыть") + (bindings.toggleProblems ? " (" + hint("toggleProblems") + ")" : "");
    $("find").title = tr("Найти ({key})", { key: commandKey("Ctrl+F") });
    if (mac) $("preSearch").nextElementSibling.textContent = "⌘F";
    treeSearch.showShortcut();
    $("formatApplyHint").textContent = tr("{key} применяет строку в черновике. Esc закрывает окно без изменений.",
      { key: commandKey("Ctrl+Enter") });
    $("formatApply").title = tr("Применить ({key})", { key: commandKey("Ctrl+Enter") });
    $("queryRevert").title = tr("Отменить последнее изменение текста ({key})", { key: commandKey("Ctrl+Z") });
    const keys = { save: hint("save") };
    for (const button of $("dbgMenu").querySelectorAll("button")) {
      const id = ["dbgStart", "dbgContinue"].includes(button.id) ? "debug" : button.id;
      button.querySelector("kbd")?.remove();
      if (!bindings[id]) continue;
      keys[button.id] = (commandAlias(id) || bindings[id]).replace(signKey, name => signs[name][1]).replace("Arrow", "");
      const kbd = document.createElement("kbd");
      kbd.textContent = hint(id);
      button.append(kbd);
    }
    window.oneCDebugMenu?.look({ keys });
    for (const button of document.querySelectorAll("[data-points-command]")) {
      const key = hint(button.dataset.pointsCommand);
      button.title = button.getAttribute("aria-label") + (key ? " (" + key + ")" : "");
    }
    buttonBar.keysChanged();
  }

  let themeSaving = Promise.resolve();
  function switchTheme(theme = ideTheme.next()) {
    ideTheme.set(theme);
    // Quick clicks are written in their order.
    themeSaving = themeSaving.then(() => projects.post({ theme }, "theme"))
      .catch(error => status(tr("Не удалось сохранить тему. {error}", { error: error.message }), true));
  }

  function appearance(host, draft) {
    host.innerHTML = `<div class="ideSectionHead"><strong>${tr("Интерфейс")}</strong></div>` +
      controls.select(tr("Тема"), "Theme", [["system", tr("Как в системе")],
        ["light", tr("Светлая")], ["dark", tr("Тёмная")]], draft.theme) +
      controls.select(tr("Язык интерфейса"), "Language", [["system", tr("Как в системе")],
        ["ru", "Русский"], ["en", "English"]], draft.language) +
      controls.select(tr("Размер интерфейса"), "Density", densities, draft.density || "compact") +
      `<p>${tr("Меняет отступы в диалогах и высоту строк в таблицах отладчика. Размер текста кода сохраняется.")}</p>` +
      `<label class="wsCheck"><input type="checkbox" id="wsInitGit">${tr("Автоматически создавать Git-репозиторий для новых проектов")}</label>` +
      `<label class="wsCheck"><input type="checkbox" id="wsMinimap">${tr("Показывать карту кода")}</label>` +
      `<p>${tr("Уменьшенный вид модуля с названиями областей справа от текста. Нажмите на карту, чтобы перейти к этому месту.")}</p>`;
    $("wsLanguage").onchange = e => { draft.language = e.target.value; };
    $("wsTheme").onchange = e => { draft.theme = e.target.value; };
    $("wsDensity").onchange = e => { draft.density = e.target.value; };
    $("wsInitGit").checked = !!draft.initGit;
    $("wsInitGit").onchange = e => { draft.initGit = e.target.checked; };
    $("wsMinimap").checked = !!draft.minimap;
    $("wsMinimap").onchange = e => {
      // Versions without the map reject unknown settings, so the default is not written.
      if (e.target.checked) draft.minimap = true;
      else delete draft.minimap;
    };
  }

  const fontName = /^[\p{L}\p{N}_. -]{1,80}$/u;
  function editorSettings(host, draft) {
    const prefs = draft.editor || {}, calls = draft.serverCalls ??= serverCalls.settings();
    const git = draft.gitColors ??= gitTree.settings();
    const highlights = { serverCalls: [calls, serverCalls.colors], gitColors: [git, gitTree.colors] };
    host.innerHTML = `<div class="ideSectionHead"><strong>${tr("Редактор")}</strong>
      <button type="button" id="resetEditorSettings">${tr("Восстановить по умолчанию")}</button></div>
      <label class="wsField"><span>${tr("Автосохранение модулей, секунд")}</span><input type="number" id="wsAutosave"
        min="0" max="3600" step="1"></label>
      <p>${tr("IDE сама сохраняет изменённые модули с этим интервалом, формы и объекты только по команде. При 0 автосохранение выключено.")}</p>
      <div class="wsField"><label for="wsEditorFont">${tr("Семейство шрифта")}</label><div class="ideFont">
        <input type="text" id="wsEditorFont" maxlength="80">
        <select id="wsEditorFonts" aria-label="${tr("Выбрать шрифт из списка")}">${bslFonts.map(name =>
          `<option value="${name}">${name}${hasFont(name) ? "" : tr(" · нет в системе")}</option>`).join("")}</select></div></div>
      <p id="editorFontNote" role="status" hidden></p>
      <label class="wsField"><span>${tr("Размер шрифта, пкс")}</span><input type="number" id="wsEditorFontSize"
        min="10" max="36" step="1" placeholder="15"></label>` +
      controls.select(tr("Палитра"), "EditorPalette", [["light", tr("Светлая")], ["dark", tr("Тёмная")]],
        document.body.classList.contains("dark") ? "dark" : "light") +
      '<div class="ideColors">' + [...Object.entries(bslColorGroups), ["serverCalls", [tr("Вызовы сервера")]],
        ["gitColors", [tr("Изменения Git")]]].map(([id, [label]]) =>
        `<label><span>${label}</span><input type="color" data-editor-color="${id}"></label>`).join("") + '</div>' +
      `<label class="wsCheck"><input type="checkbox" id="wsServerCalls">${tr("Выделять вызовы сервера в клиентском коде")}</label>` +
      `<label class="wsCheck"><input type="checkbox" id="wsGitColors">${tr("Выделять изменения Git в навигаторе")}</label>` +
      `<pre id="editorColorPreview" aria-label="${tr("Предпросмотр оформления")}"><span data-preview="keywords">Процедура</span> <span data-preview="functions">Показать</span>(<span data-preview="variables">Имя</span>)
    <span data-preview="variables">Привет</span> = <span data-preview="strings">"Привет"</span>;
<span class="debugLinePreview">    <span data-preview="functions">Сообщить</span>(<span data-preview="numbers">42</span>);</span>
    <span data-preview="serverCalls">ЗаписатьНаСервере</span>();
    <span data-preview="comments">// Комментарий</span>
<span data-preview="keywords">КонецПроцедуры</span></pre>`;
    const family = $("wsEditorFont"), size = $("wsEditorFontSize"), theme = $("wsEditorPalette");
    const inputs = [...host.querySelectorAll("[data-editor-color]")];
    const preview = $("editorColorPreview"), note = $("editorFontNote"), list = $("wsEditorFonts");
    list.selectedIndex = -1;
    family.placeholder = actingFont(bslFontOptions().fontFamily) || tr("Моноширинный шрифт системы");
    family.value = prefs.fontFamily || "";
    $("wsAutosave").value = draft.autosave || 0;
    $("wsAutosave").oninput = e => {
      if (Number(e.target.value)) draft.autosave = Number(e.target.value);
      else delete draft.autosave;
    };
    size.value = prefs.fontSize ?? "";
    const color = group => highlights[group] ? highlights[group][0][theme.value] || highlights[group][1][theme.value]
      : prefs.colors?.[theme.value]?.[group] || bslDefaultColor(group, theme.value);
    function paint() {
      for (const input of inputs) input.value = color(input.dataset.editorColor);
      preview.style.backgroundColor = color("background");
      preview.style.color = color("text");
      preview.querySelector(".debugLinePreview").style.backgroundColor = color("debugLine");
      for (const token of preview.querySelectorAll("[data-preview]")) token.style.color = color(token.dataset.preview);
      $("wsServerCalls").checked = !calls.off;
      $("wsGitColors").checked = !git.off;
      if (calls.off) preview.querySelector('[data-preview="serverCalls"]').style.color = color("functions");
      const options = bslFontOptions({ fontFamily: fontName.test(prefs.fontFamily || "") ? prefs.fontFamily : undefined,
        fontSize: size.validity.valid ? prefs.fontSize : undefined });
      preview.style.fontFamily = options.fontFamily;
      preview.style.fontSize = options.fontSize + "px";
      preview.style.lineHeight = options.lineHeight + "px";
      // The name stays in the settings: the workspace may be opened on another system.
      const missing = fontName.test(prefs.fontFamily || "") && !hasFont(prefs.fontFamily);
      note.hidden = !missing;
      note.textContent = missing ? tr('Шрифта "{name}" в системе нет. Код выводится шрифтом {font}.',
        { name: prefs.fontFamily, font: actingFont("monospace") || tr("системы") }) : "";
    }
    function update() {
      if (Object.keys(prefs).length) draft.editor = prefs;
      else delete draft.editor;
      paint();
    }
    family.oninput = () => {
      const name = family.value.trim();
      if (name) prefs.fontFamily = name;
      else delete prefs.fontFamily;
      update();
    };
    list.onchange = () => {
      family.value = list.value;
      list.selectedIndex = -1;
      family.oninput();
    };
    size.oninput = () => {
      if (size.value) prefs.fontSize = Number(size.value);
      else delete prefs.fontSize;
      update();
    };
    theme.onchange = paint;
    for (const input of inputs) input.oninput = () => {
      const id = input.dataset.editorColor, skin = theme.value;
      if (highlights[id]) {
        const [custom, standard] = highlights[id];
        if (input.value === standard[skin]) delete custom[skin];
        else custom[skin] = input.value;
        return paint();
      }
      const colors = prefs.colors ??= {}, selected = colors[skin] ??= {};
      if (input.value === bslDefaultColor(id, skin)) delete selected[id];
      else selected[id] = input.value;
      if (!Object.keys(selected).length) delete colors[skin];
      if (!Object.keys(colors).length) delete prefs.colors;
      update();
    };
    for (const [box, custom] of [["wsServerCalls", calls], ["wsGitColors", git]]) $(box).onchange = e => {
      if (e.target.checked) delete custom.off;
      else custom.off = true;
      paint();
    };
    $("resetEditorSettings").onclick = () => {
      delete draft.editor;
      delete draft.autosave;
      draft.serverCalls = {};
      draft.gitColors = {};
      editorSettings(host, draft);
    };
    paint();
  }

  function shortcuts(host, draft) {
    const keys = draft.bindings;
    host.innerHTML = `<div class="ideSectionHead"><strong>${tr("Горячие клавиши")}</strong>
      <button type="button" id="resetBindings">${tr("Сбросить все")}</button></div>
      <p>${tr("Нажмите на сочетание и введите новое. Backspace снимает назначение, Esc отменяет ввод. Num - и Num + находятся на цифровом блоке.")}</p>` +
      commands.map(([id, title]) => (id === "treeAdd" ? `<div class="ideSectionHead"><strong>${tr("Дерево метаданных")}</strong></div>` : "") +
        `<div class="ideBinding"><span>${esc(title)}</span>
        <button type="button" data-binding="${id}" aria-label="${tr("Назначить · {name}", { name: esc(title) })}"></button>
        <button type="button" data-reset="${id}" title="${tr("По умолчанию · {key}", { key: hint(id, defaults) || tr("Без назначения") })}"
          aria-label="${tr("Сбросить · {name}", { name: esc(title) })}">${icon("rotate-ccw")}</button></div>`).join("");
    const error = $("wsError");
    for (const button of host.querySelectorAll("[data-binding]")) {
      const id = button.dataset.binding;
      const reset = host.querySelector('[data-reset="' + id + '"]');
      function finish() {
        button.textContent = hint(id, keys) || tr("Назначить");
        button.setAttribute("aria-pressed", "false");
        reset.disabled = keys[id] === defaults[id];
        error.textContent = "";
      }
      finish();
      button.onclick = () => {
        button.focus();
        button.textContent = tr("Нажмите клавиши…");
        button.setAttribute("aria-pressed", "true");
      };
      button.onblur = finish;
      button.onkeydown = (e) => {
        if (button.getAttribute("aria-pressed") !== "true" || e.key === "Tab") return;
        e.preventDefault();
        e.stopPropagation();
        altUsed = e.altKey;
        if (e.key === "Escape") return finish();
        if (["Control", "Alt", "Shift", "Meta"].includes(e.key)) return;
        if (e.key === "Backspace" || (!inTree(id) && e.key === "Delete")) return assign("");
        const key = keyName(e, inTree(id));
        if (!allowed(id, key)) {
          error.textContent = tr("Используйте свободную F-клавишу или букву, цифру, минус либо плюс с Ctrl, Alt или Meta. Стрелки влево и вправо доступны с Alt.");
          return;
        }
        assign(key);
      };
      function assign(key) {
        const other = conflict(id, key, keys);
        if (other) {
          error.textContent = tr('{key} уже назначено команде «{name}».', { key: displayKey(key), name: other[1] });
          return;
        }
        keys[id] = key;
        finish();
        for (const other of host.querySelectorAll('[data-binding][aria-pressed="false"]'))
          other.textContent = hint(other.dataset.binding, keys) || tr("Назначить");
      }
      reset.onclick = () => assign(defaults[id]);
    }
    $("resetBindings").onclick = () => {
      draft.bindings = { ...defaults };
      shortcuts(host, draft);
    };
  }

  const fileFormat = "better-tools-ide-settings", fileVersion = 1, fileLimit = 64 * 1024;
  const record = value => !!value && typeof value === "object" && !Array.isArray(value);
  const brief = names => names.slice(0, 5).map(name => name.slice(0, 40)).join(", ") +
    (names.length > 5 ? tr(" и ещё {count}", { count: names.length - 5 }) : "");

  function checkedEditor(value) {
    if (value === undefined) return;
    if (!record(value) || Object.keys(value).some(key => !["fontFamily", "fontSize", "colors"].includes(key)))
      throw Error(tr("Проверьте формат настроек редактора."));
    const { fontFamily, fontSize, colors } = value;
    if (fontFamily !== undefined && (typeof fontFamily !== "string" || !fontFamily.trim() || !fontName.test(fontFamily)))
      throw Error(tr("Проверьте имя шрифта редактора."));
    if (fontSize !== undefined && (!Number.isInteger(fontSize) || fontSize < 10 || fontSize > 36))
      throw Error(tr("Укажите размер шрифта от 10 до 36 пикселей."));
    if (colors !== undefined && (!record(colors) || Object.entries(colors).some(([theme, palette]) =>
      !["light", "dark"].includes(theme) || !record(palette) || Object.entries(palette).some(([key, color]) =>
        !Object.hasOwn(bslColorGroups, key) || typeof color !== "string" || !/^#[0-9a-f]{6}$/i.test(color)))))
      throw Error(tr("Проверьте цвета редактора."));
    return Object.keys(value).length ? value : undefined;
  }

  // Only the settings named here get into the file. Debug profiles hold logins, addresses and launch parameters.
  function exported(draft) {
    return JSON.stringify({
      format: fileFormat, version: fileVersion,
      // The default keys of these two commands depend on the system, the file must not carry them to another one.
      bindings: Object.fromEntries(commands.map(([id]) => [id, draft.bindings[id]])
        .filter(([id, key]) => !["codeBack", "codeForward"].includes(id) || key !== defaults[id])),
      density: draft.density || "compact", minimap: !!draft.minimap, autosave: draft.autosave || 0,
      editor: checkedEditor(draft.editor) || {}, toolbar: draft.toolbar || buttonBar.sets(),
      serverCalls: draft.serverCalls || serverCalls.settings(),
      gitColors: draft.gitColors || gitTree.settings(),
    }, null, 2) + "\n";
  }

  /** Checks the whole text and returns new settings. The draft stays as it is. */
  function imported(text, draft) {
    let data;
    try {
      data = JSON.parse(text);
    } catch {
      throw Error(tr("Файл повреждён или это не файл настроек IDE."));
    }
    if (!record(data) || data.format !== fileFormat) throw Error(tr("Это не файл настроек IDE."));
    const { format, version, bindings: keys, density = draft.density || "compact", minimap = !!draft.minimap,
      autosave = draft.autosave || 0, editor: editorLook = draft.editor, toolbar: buttons, serverCalls: calls, gitColors, ...rest } = data;
    if (!Number.isInteger(version) || version < 1) throw Error(tr("В файле неверно указана версия формата."));
    if (version > fileVersion)
      throw Error(tr("Файл создан в более новой версии программы. Обновите better tools и повторите импорт."));
    if (!record(keys)) throw Error(tr("В файле нет списка горячих клавиш."));
    if (!densities.some(([id]) => id === density)) throw Error(tr("В файле неверно указан размер интерфейса."));
    if (typeof minimap !== "boolean") throw Error(tr("В файле неверно указана настройка карты кода."));
    if (!Number.isInteger(autosave) || autosave < 0 || autosave > 3600)
      throw Error(tr("В файле неверно указано время автосохранения."));
    if (buttons !== undefined && !buttonBar.valid(buttons)) throw Error(tr("В файле неверно указаны кнопки панели."));
    if (calls !== undefined && !serverCalls.valid(calls)) throw Error(tr("В файле неверно указан цвет вызовов сервера."));
    if (gitColors !== undefined && !serverCalls.valid(gitColors)) throw Error(tr("В файле неверно указан цвет изменений Git."));
    const known = {}, ignored = Object.keys(rest), released = [];
    for (const [id, key] of Object.entries(keys)) {
      const command = commands.find(([other]) => other === id);
      if (!command) {
        ignored.push(id);
        continue;
      }
      if (typeof key !== "string" || key && !allowed(id, key))
        throw Error(tr('В файле недопустимое сочетание для команды "{name}".', { name: command[1] }));
      const other = conflict(id, key, known);
      if (other) throw Error(tr('В файле сочетание {key} назначено двум командам: "{first}" и "{second}".',
        { key: displayKey(key), first: other[1], second: command[1] }));
      known[id] = key;
    }
    // A command that is newer than the file keeps its combination unless the file gives it to another one.
    const next = { ...draft.bindings, ...known };
    for (const [id, title] of commands) {
      if (id in known || !conflict(id, next[id], known)) continue;
      next[id] = "";
      released.push(title);
    }
    return { bindings: next, density, minimap, autosave, editorLook: checkedEditor(editorLook), buttons, calls, gitColors, ignored, released };
  }

  /** Returns the text for the user. A cancelled choice of the place is an AbortError, as in the browser. */
  async function saveFile(name, text) {
    const done = tr("Настройки записаны в файл.");
    if (window.oneCSaveSettings) {
      const { canceled, error } = await window.oneCSaveSettings(name, text);
      if (canceled) throw new DOMException("", "AbortError");
      if (error) throw Error(error);
      return done;
    }
    if (window.showSaveFilePicker) {
      const handle = await window.showSaveFilePicker({ suggestedName: name,
        types: [{ description: tr("Настройки IDE"), accept: { "application/json": [".json"] } }] });
      const stream = await handle.createWritable();
      await stream.write(text);
      await stream.close();
      return done;
    }
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([text], { type: "application/json" }));
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    return tr("Файл передан в загрузки браузера.");
  }

  function transfer(host, draft) {
    host.innerHTML = `<div class="ideSectionHead"><strong>${tr("Импорт и экспорт")}</strong></div>
      <p>${tr('Перенесите настройки в другую рабочую область или на другой компьютер. В файл попадут горячие клавиши, кнопки панели, размер интерфейса, карта кода и параметры редактора. Конфигурации запуска, базы, пути и пароли в него не записываются.')}</p>
      <div class="ideTransfer"><button type="button" id="settingsExport">${icon("download")}${tr("Экспортировать…")}</button>
      <button type="button" id="settingsImport">${icon("upload")}${tr("Импортировать…")}</button>
      <input type="file" id="settingsFile" accept=".json,application/json" aria-label="${tr("Файл настроек IDE")}" hidden></div>
      <p id="settingsResult" role="status"></p>`;
    const error = $("wsError"), input = $("settingsFile"), result = $("settingsResult");
    const clear = () => { error.textContent = result.textContent = ""; };
    $("settingsExport").onclick = async () => {
      clear();
      try {
        result.textContent = await saveFile("better-tools-settings.json", exported(draft));
      } catch (problem) {
        if (problem.name !== "AbortError" && result.isConnected)
          error.textContent = tr("Не удалось записать файл. {error}", { error: problem.message });
      }
    };
    $("settingsImport").onclick = () => input.click();
    input.onchange = async () => {
      const file = input.files[0];
      if (!file) return;
      clear();
      try {
        if (file.size > fileLimit) throw Error(tr("Файл слишком большой. Файл настроек IDE занимает не больше 64 КБ."));
        const text = await file.text();
        // The dialog could have been closed or switched to another section.
        if (!result.isConnected) return;
        const { bindings: keys, density, minimap, autosave, editorLook, buttons, calls, gitColors, ignored, released } = imported(text, draft);
        if (buttons) draft.toolbar = buttons;
        if (calls) draft.serverCalls = calls;
        if (gitColors) draft.gitColors = gitColors;
        Object.assign(draft, { bindings: keys, density });
        if (minimap) draft.minimap = true;
        else delete draft.minimap;
        if (autosave) draft.autosave = autosave;
        else delete draft.autosave;
        if (editorLook) draft.editor = editorLook;
        else delete draft.editor;
        result.textContent = [tr('Настройки загружены. Чтобы применить их, нажмите "Сохранить".'),
          ignored.length && tr("Пропущены неизвестные параметры: {names}.", { names: brief(ignored) }),
          released.length && tr("Остались без сочетания, потому что оно занято: {names}.", { names: brief(released) })].filter(Boolean).join(" ");
      } catch (problem) {
        if (result.isConnected) error.textContent = tr("{error} Текущие настройки не изменены.", { error: problem.message });
      } finally {
        // The same file can be chosen again after a correction.
        input.value = "";
      }
    };
  }

  const clients = [["thin", tr("Тонкий клиент")], ["managed", tr("Толстый клиент · управляемое приложение")],
      ["ordinary", tr("Толстый клиент · обычное приложение")], ["attach", tr("Подключиться без запуска клиента")]];
  const auth = [["application", tr("Как в свойствах приложения")], ["prompt", tr("Запросить вход в 1С")],
      ["named", tr("Указать пользователя 1С")]];

  function launchIndex(settings = saved) {
    return settings.lastLaunched ?? settings.selected;
  }

  function profile(index = launchIndex()) {
    return saved.profiles[index];
  }

  function profilePicker() {
    const options = saved.profiles.map((p, i) => [i, p.name]);
    if (!options.length) options.push([0, tr("По умолчанию")]);
    return controls.select(tr("Профиль"), "DebugProfile", options, launchIndex());
  }

  function profileSummary(p) {
    if (!p) return tr("Тонкий клиент · Вход как в свойствах приложения");
    const client = clients.find(([id]) => id === p.client)[1];
    const login = p.auth === "named" ? tr("Пользователь {name}", { name: p.user }) :
      p.auth === "prompt" ? tr("Вход в 1С при запуске") : tr("Вход как в свойствах приложения");
    return [client, p.client !== "attach" && login, p.url, p.alias].filter(Boolean).join(" · ");
  }

  function profiles(host, draft) {
    const { field, select } = controls;
    const list = draft.profiles;
    const p = list[draft.selected];
    host.innerHTML = `<div class="ideSectionHead"><strong>${tr("Конфигурации запуска")}</strong>
      <button id="profileAdd" type="button">${icon("plus")}${tr("Добавить")}</button></div>` +
      (p ? '<p id="profileLaunchHint"></p>' +
        '<div class="ideProfileSelect">' +
        select(tr("Профиль"), "Profile", list.map((item, i) => [i, item.name]), draft.selected) +
        `<button type="button" id="profileRemove" title="${tr("Удалить профиль")}" aria-label="${tr("Удалить профиль")}">` +
        icon("trash-2") + '</button></div>' +
        field(tr("Название"), "ProfileName", p.name) + select(tr("Клиент"), "Client", clients, p.client) +
        '<div id="profileLogin">' + select(tr("Авторизация"), "Auth", auth, p.auth) +
        field(tr("Пользователь 1С"), "ProfileUser", p.user) +
        field(tr("Параметр запуска"), "Parameter", p.parameter, "", tr("Значение /C")) + '</div>' +
        field(tr("Сервер отладки"), "ProfileUrl", p.url, "", tr("Локальный dbgs для файловой базы")) +
        field(tr("Псевдоним ИБ"), "ProfileAlias", p.alias, "", tr("Из параметров базы")) +
        `<p>${tr("Для серверной базы укажите адрес сервера отладки. Пароли в профиле не сохраняются.")}</p>`
        : `<p>${tr("По умолчанию запускается тонкий клиент с авторизацией из свойств приложения. Добавьте профиль, чтобы выбрать другой клиент или способ входа.")}</p>`);
    $("profileAdd").onclick = () => {
      let number = list.length + 1;
      while (list.some(item => item.name === "Профиль " + number || item.name === "Profile " + number)) number += 1;
      draft.selected = list.push({ name: tr("Профиль {number}", { number }), client: "thin", auth: "application",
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
      $("wsProfile").selectedOptions[0].textContent = p.name || tr("Без названия");
      $("profileLaunchHint").textContent = draft.lastLaunched === undefined
        ? tr("До первого запуска отладки используется выбранный здесь профиль.")
        : tr('Быстрый запуск повторит последний профиль "{name}".', { name: list[launchIndex(draft)].name });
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
    draft.language = document.documentElement.dataset.language;
    draft.theme = ideTheme.mode;
    projects.modal(tr("Настройки IDE"), `<div class="idePreferences"><nav aria-label="${tr("Разделы настроек")}">${sections.map(
      ([id, name, glyph]) => `<button type="button" data-section="${id}">${icon(glyph)}${name}</button>`
    ).join("")}</nav><div id="ideSection"></div></div>`, tr("Сохранить"), async () => {
      // The default ones are not written: older versions can read the file and each system has its own.
      // Neither is a default key given up for a chosen one: another system may have it free.
      const own = Object.entries(draft.bindings).filter(([id, key]) => key !== defaults[id] ? key || bindings[id] || id in saved.bindings
        : !recentKey.test(key));
      if (!checkedEditor(draft.editor)) delete draft.editor;
      const { toolbar: buttons, serverCalls: calls, gitColors, theme, language, modules, ...settings } = draft;
      if (modules) await bslSettings.save(modules);
      apply(await projects.post({ settings: { ...settings, bindings: Object.fromEntries(own) } }, "ide-settings"));
      if (active?.ready && active.mode === "bsl" && !$("inspector").hidden) paintPalette(active);
      if (buttons) await buttonBar.replace(buttons).catch(error => {
        throw Error(tr("Настройки сохранены, кроме кнопок панели. {error}", { error: error.message }));
      });
      if (calls) await serverCalls.save(calls).catch(error => {
        throw Error(tr("Настройки сохранены, кроме цвета вызовов сервера. {error}", { error: error.message }));
      });
      if (gitColors) await gitTree.save(gitColors).catch(error => {
        throw Error(tr("Настройки сохранены, кроме цвета изменений Git. {error}", { error: error.message }));
      });
      if (theme !== ideTheme.mode) switchTheme(theme);
      if (language !== document.documentElement.dataset.language) {
        await themeSaving;
        await ideLanguage.change(language);
      }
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
      // The default combinations work, so the menus and hints must show them.
      apply(saved);
      status(tr("Не удалось прочитать настройки IDE. {error}", { error: error.message }), true);
    }
    $("ideSettings").onclick = () => open();
    $("theme").onclick = () => switchTheme();
    window.addEventListener("keydown", dispatch, true);
    window.addEventListener("keyup", released, true);
  }

  return {
    init, open, dispatch, run, released, key: id => bindings[id], hint, commandKey, modifier: mac ? "⌘" : "Ctrl",
    matches(event, id) {
      const key = keyName(event, inTree(id));
      return !!key && (bindings[id] === key || commandAlias(id) === key);
    },
    saveHint: () => hint("save") || tr("Сохранить"),
    profile, profilePicker, profileSummary,
    launched(index) {
      if (saved.profiles[index]) saved.lastLaunched = index;
    },
  };
})();
