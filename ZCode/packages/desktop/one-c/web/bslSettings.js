// A dialog owns its drafts until Save. The reader supplies the schema, rule catalog and defaults.
window.bslSettings = (() => {
  const post = body => projects.post(body, "bsl-settings");
  const options = (rows, value) => rows.map(([id, label]) =>
    `<option value="${esc(id)}" ${id === value ? "selected" : ""}>${esc(label)}</option>`).join("");
  const button = (id, text) => `<button type="button" id="${id}">${text}</button>`;
  const wrap = [["indent", tr("Отступ")], ["align", tr("Выравнивание")], ["none", tr("Без переноса")]];
  const groups = [
    ["general", tr("Общие"), [
      ["lineLength", tr("Максимальная длина строки")], ["tabSize", tr("Размер табуляции")]]],
    ["blank", tr("Пустые строки"), [
      ["minBlank", tr("Минимум пустых строк подряд")], ["maxBlank", tr("Максимум пустых строк подряд")],
      ["spaceAfterComma", tr("Пробел между параметрами")], ["spaceEmpty", tr("Пробел на месте пропущенного параметра")]]],
    ["indent", tr("Отступ"), [
      ["indentMethod", tr("Отступ внутри метода")], ["spaces", tr("Использовать пробелы вместо табуляции")]]],
    ["wrap", tr("Автоперенос"), [
      ["binary", tr("Бинарные выражения"), wrap], ["calls", tr("Вызовы методов"), wrap],
      ["parameters", tr("Параметры метода"), wrap], ["relaxed", tr("Сохранять пробелы при присваивании")]]],
    ["style", tr("Эталоны"), [
      ["keywords", tr("Регистр ключевых слов"), [["mixed", tr("СмешанныйРегистр")], ["lower", tr("нижний регистр")], ["upper", tr("ВЕРХНИЙ РЕГИСТР")]]],
      ["parentheses", tr("Новый объект без параметров"), [["keep", tr("Не изменять")], ["always", tr("Всегда со скобками")], ["never", tr("Всегда без скобок")]]],
      ["semicolon", tr("Завершать последний оператор точкой с запятой")]]],
    ["directives", tr("Препроцессор"), [
      ["flatDirectives", tr("Не учитывать отступ для препроцессора")]]],
  ];
  const example = `процедура Рассчитать(Цена,Ставка,Количество,Скидка)
#Если Сервер Тогда
// Расчёт суммы заказа
Запрос    = Новый Запрос();
Запрос.Текст = "ВЫБРАТЬ 1";
Итого = (Цена + Ставка) * Количество - Скидка;


Если Итого > 0 Тогда
Вывести(Итого,,Цена,Скидка);
КонецЕсли;
#КонецЕсли
Возврат
конецпроцедуры`.split("\n");

  function formatter(state, fmt, render) {
    const custom = fmt.mode === "custom";
    const fields = groups.find(([key]) => key === state.tab)[2];
    $("bslBody").innerHTML = `<label class="wsField">${tr("Форматирование")}
      <select id="bslMode">${options([["indent", tr("Только отступы по образцу модуля")],
        ["custom", tr("По настройкам")], ["off", tr("Выключено")]], fmt.mode)}</select></label>
      ${custom ? `<div class="bslRow bslTabs">${groups.map(([key, label]) =>
        `<button type="button" data-format-tab="${key}" aria-pressed="${state.tab === key}">${label}</button>`).join("")}</div>
        <div class="bslSplit"><div>${fields.map(([key, title, choices]) => {
          const attr = `id="bsl${key[0].toUpperCase() + key.slice(1)}" data-option="${key}"`;
          if (typeof fmt[key] === "boolean") return `<label class="wsCheck"><input type="checkbox" ${attr} ${fmt[key] ? "checked" : ""}>${title}</label>`;
          const [min, max] = state.limits[key] || [];
          return `<label class="wsField">${title}${choices ? `<select ${attr}>${options(choices, fmt[key])}</select>` :
            `<input ${attr} type="number" required min="${min}" max="${max}" value="${fmt[key]}">`}</label>`;
        }).join("")}</div>
        <div><strong>${tr("Предпросмотр")}</strong><pre id="bslPreview"></pre></div></div>` : ""}`;
    $("bslMode").onchange = e => { fmt.mode = e.target.value; render(); };
    if (!custom) return;
    for (const item of $("bslBody").querySelectorAll("[data-format-tab]"))
      item.onclick = () => { state.tab = item.dataset.formatTab; render(); };
    let revision = 0;
    async function preview() {
      const version = ++revision;
      const output = $("bslPreview");
      if (fmt.minBlank > fmt.maxBlank || Object.entries(state.limits).some(([key, [lo, hi]]) =>
        !Number.isInteger(fmt[key]) || fmt[key] < lo || fmt[key] > hi)) {
        output.textContent = tr("Проверьте диапазоны числовых параметров.");
        return;
      }
      output.style.tabSize = fmt.tabSize;
      const source = bslFormatter.format(example, fmt).join("\n");
      output.textContent = source;
      await window.editorReady;
      if (!output.isConnected || version !== revision) return;
      const html = await monaco.editor.colorize(source, "bsl", { tabSize: fmt.tabSize });
      if (!output.isConnected || version !== revision) return;
      const prefs = editor.getOptions(), { EditorOption } = monaco.editor;
      output.style.fontFamily = prefs.get(EditorOption.fontFamily);
      output.style.fontSize = prefs.get(EditorOption.fontSize) + "px";
      const background = editor.getDomNode()?.querySelector(".monaco-editor-background");
      if (background) output.style.background = getComputedStyle(background).backgroundColor;
      output.innerHTML = html.replace(/<br\s*\/?>/gi, "\n").trimEnd();
    }
    // Monaco 初始化或着色失败时保留已写入的纯文本预览。
    function refreshPreview() {
      preview().catch(error => console.error(error));
    }
    for (const item of $("bslBody").querySelectorAll("[data-option]")) item.oninput = () => {
      fmt[item.dataset.option] = item.type === "checkbox" ? item.checked : item.type === "number" ? item.valueAsNumber : item.value;
      refreshPreview();
    };
    refreshPreview();
  }

  function clearParameters(profile, code) {
    for (const key of ["parameters", "severity"]) {
      if (!profile[key]) continue;
      delete profile[key][code];
      if (!Object.keys(profile[key]).length) delete profile[key];
    }
  }

  function ruleSettings(state, profile, code, inherited) {
    const host = $("bslRuleSettings");
    host.replaceChildren();
    host.scrollTop = 0;
    if (!code) return;
    const english = document.documentElement.lang === "en";
    const title = state.rules[code][english ? 1 : 0];
    const levels = [[0, tr("По умолчанию")], [1, tr("Ошибка")], [2, tr("Предупреждение")],
      [3, tr("Информация")], [4, tr("Подсказка")]];
    const fields = state.parameters[code] || {};
    const values = profile.parameters?.[code] || {};
    const native = state.native[state.scope][code] || {};
    const controls = Object.entries(fields).map(([key, [base, ru, en, min = 0]]) => {
      const value = values[key] ?? native[key] ?? base, caption = esc(english ? en : ru);
      const attr = `data-param="${key}"`;
      if (typeof base === "boolean")
        return `<label class="wsCheck" title="${key}"><input type="checkbox" ${attr} ${value ? "checked" : ""}>${caption}</label>`;
      const input = Array.isArray(base)
        ? `<textarea rows="3" ${attr}>${esc(value.join("\n"))}</textarea><small>${tr("По одному значению в строке")}</small>`
        : typeof base === "number"
          ? `<input ${attr} type="number" required min="${min}" max="2147483647" value="${value}">`
          : `<input ${attr} type="text" value="${esc(value)}">`;
      return `<label title="${key}">${caption}${input}</label>`;
    });
    host.innerHTML = `<strong>${esc(title)}</strong><code>${esc(code)}</code>
      <fieldset ${inherited ? "disabled" : ""}>
        <label>${tr("Уровень сообщения")}<select id="bslSeverity">${options(levels, profile.severity?.[code] || 0)}</select></label>
        ${controls.join("")}
        ${button("bslClearParams", tr("Сбросить параметры"))}
      </fieldset>`;
    const mark = () => {
      const changed = !!(profile.parameters?.[code] || profile.severity?.[code]);
      $("bslClearParams").disabled = !changed;
      $("bslRuleList").querySelector(`[data-code="${code}"]`).classList.toggle("configured", changed);
    };
    $("bslSeverity").onchange = e => {
      const value = Number(e.target.value);
      if (value) (profile.severity ??= {})[code] = value;
      else if (profile.severity) {
        delete profile.severity[code];
        if (!Object.keys(profile.severity).length) delete profile.severity;
      }
      mark();
    };
    for (const input of host.querySelectorAll("[data-param]")) {
      const key = input.dataset.param;
      input.oninput = () => {
        const value = input.type === "checkbox" ? input.checked : input.type === "number" ? input.valueAsNumber :
          input.type === "textarea" ? input.value.split("\n").map(x => x.trim()).filter(Boolean) : input.value;
        // An object in diagnostics.parameters also enables a rule. Keep the current
        // switch when editing a rule that is off by default in this project.
        if (!(state.activation[state.scope][code] ?? state.rules[code][2])) profile.rules[code] ??= false;
        ((profile.parameters ??= {})[code] ??= {})[key] = value;
        mark();
      };
    }
    $("bslClearParams").onclick = () => {
      clearParameters(profile, code);
      ruleSettings(state, profile, code, inherited);
    };
    mark();
  }

  function validation(state, config, render, inherited) {
    const { profiles, selected } = config, profile = profiles[selected], { rules } = profile;
    $("bslBody").innerHTML = `<fieldset class="bslRow" ${inherited ? "disabled" : ""}>
      <select id="bslProfile" aria-label="${tr("Профиль")}">${options(profiles.map((p, i) => [i, p.name]), selected)}</select>
      <input id="bslName" aria-label="${tr("Название профиля")}" maxlength="64" required value="${esc(profile.name)}">
      ${button("bslCopy", tr("Дублировать профиль"))}${button("bslDelete", tr("Удалить профиль"))}</fieldset>
      <div class="bslRow"><input type="search" id="bslSearch" placeholder="${tr("Поиск по названию или коду")}" value="${esc(state.search)}">
      ${button("bslEnable", tr("Включить все"))}${button("bslDisable", tr("Отключить все"))}
      ${button("bslRulesReset", tr("Сбросить правила"))}</div>
      <div class="bslChecks"><div id="bslRuleList"></div><div id="bslRuleSettings"></div></div>`;
    for (const id of ["bslEnable", "bslDisable", "bslRulesReset"]) $(id).disabled = inherited;
    $("bslProfile").onchange = e => { config.selected = Number(e.target.value); render(); };
    $("bslName").oninput = e => { profile.name = $("bslProfile").selectedOptions[0].textContent = e.target.value; };
    $("bslCopy").disabled = profiles.length >= 32;
    $("bslCopy").onclick = () => {
      let i = 2, name;
      do name = profile.name.slice(0, 55) + " (" + i++ + ")";
      while (profiles.some(p => p.name === name));
      config.selected = profiles.push({ ...structuredClone(profile), name }) - 1;
      render();
      $("bslName").select();
    };
    $("bslDelete").disabled = profiles.length === 1;
    $("bslDelete").onclick = () => {
      profiles.splice(selected, 1);
      config.selected = Math.min(selected, profiles.length - 1);
      render();
    };
    const list = $("bslRuleList");
    function refresh() {
      const query = state.search.trim().toLowerCase(), groups = new Map();
      for (const [code, [ru, en, enabled]] of Object.entries(state.rules)) {
        const type = problemRules.classify(code, 2).type;
        const title = state.local.includes(code) ? "BetterTools" : problemRules.types[type][0];
        const params = Object.entries(state.parameters[code] || {}).flatMap(([key, [, ru, en]]) => [key, ru, en]);
        if (![code, ru, en, title, ...params].some(value => value.toLowerCase().includes(query))) continue;
        if (!groups.has(title)) groups.set(title, []);
        groups.get(title).push([code, document.documentElement.lang === "en" ? en : ru,
          Object.keys(profile.parameters?.[code] || {}).length > 0 || (state.activation[state.scope][code] ?? enabled)]);
      }
      const shown = [...groups.values()].flat();
      if (!shown.some(([code]) => code === state.rule)) state.rule = shown[0]?.[0];
      list.replaceChildren();
      function select(code) {
        state.rule = code;
        list.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
        list.querySelector(`[data-code="${code}"]`)?.setAttribute("aria-pressed", "true");
        ruleSettings(state, profile, code, inherited);
      }
      function toggle(codes, enabled) {
        for (const [code] of codes) rules[code] = enabled;
        refresh();
      }
      for (const [title, rows] of groups) {
        const group = document.createElement("details");
        group.open = !!query || rows.some(([code]) => code === state.rule);
        group.innerHTML = `<summary><input type="checkbox" aria-label="${esc(title)}"> ${esc(title)} · ${rows.length}</summary>` +
          rows.map(([code, label, enabled]) =>
            `<div class="bslRule"><input type="checkbox" aria-label="${esc(label)}" data-rule="${code}" ${rules[code] ?? enabled ? "checked" : ""}>
              <button type="button" data-code="${code}" title="${code}" class="${profile.parameters?.[code] || profile.severity?.[code] ? "configured" : ""}">${esc(label)}${state.parameters[code] ? icon("sliders-horizontal", "bslTunable") : ""}</button></div>`).join("");
        for (const input of group.querySelectorAll("input")) input.disabled = inherited;
        for (const item of group.querySelectorAll("[data-code]")) item.onclick = () => select(item.dataset.code);
        const all = group.querySelector("summary input");
        const checkboxes = [...group.querySelectorAll("[data-rule]")];
        function count() {
          const n = checkboxes.filter(c => c.checked).length;
          all.checked = n === rows.length;
          all.indeterminate = n > 0 && !all.checked;
        }
        all.onchange = () => {
          for (const c of checkboxes) rules[c.dataset.rule] = c.checked = all.checked;
          count();
        };
        for (const c of checkboxes) c.onchange = () => { rules[c.dataset.rule] = c.checked; count(); select(c.dataset.rule); };
        count();
        list.append(group);
      }
      if (!groups.size) list.textContent = tr("Ничего не найдено");
      select(state.rule);
      const selectedRow = list.querySelector('[aria-pressed="true"]');
      if (selectedRow) list.scrollTop += selectedRow.getBoundingClientRect().top - list.getBoundingClientRect().top - 36;
      $("bslEnable").onclick = () => toggle(shown, true);
      $("bslDisable").onclick = () => toggle(shown, false);
      $("bslRulesReset").onclick = () => {
        for (const [code] of shown) {
          delete rules[code];
          clearParameters(profile, code);
        }
        refresh();
      };
    }
    $("bslSearch").oninput = e => { state.search = e.target.value; refresh(); };
    refresh();
  }

  async function open(host, draft, saveFile) {
    const panel = document.createElement("div");
    panel.id = "bslPreferences";
    host.replaceChildren(panel);
    if (!draft.modules) {
      try {
        const revision = projects.revision, data = await post({ op: "read" });
        if (!panel.isConnected) return;
        const id = active?.path && projects.forPath(active.path)?.workspaceId;
        data.scopes[""] = { ...structuredClone(data.defaults), ...data.scopes[""] };
        draft.modules = { ...data, reset: [], revision, initial: structuredClone(data.scopes), scope: id || "",
          section: "formatting", tab: "general", search: "" };
      } catch (error) {
        if (panel.isConnected) $("wsError").textContent = error.message;
        return;
      }
    }
    const state = draft.modules, { scopes, defaults } = state;
    function render() {
      const { scope, section } = state;
      const own = scopes[scope], effective = { ...defaults, ...scopes[""], ...own };
      const inherited = !!scope && !own[section];
      const current = own[section] || structuredClone(effective[section]);
      const areas = [["", tr("IDE по умолчанию")], ...projects.nodes.filter(n => scopes[n.workspaceId])
        .map(n => [n.workspaceId, n.label])];
      panel.innerHTML = `<label class="wsField">${tr("Настройки для")}<select id="bslScope">${options(areas, scope)}</select></label>
        <div class="bslRow bslTabs">
          ${button("bslFormatting", tr("Форматирование"))}${button("bslValidation", tr("Валидация"))}
          ${scope ? `<label class="wsCheck"><input type="checkbox" id="bslInherited" ${inherited ? "checked" : ""}>${tr("Использовать настройки IDE")}</label>` : ""}
        </div>
        <fieldset id="bslBody"></fieldset>
        <div class="ideTransfer">${button("bslExport", tr("Экспортировать…"))}${button("bslImport", tr("Импортировать…"))}
          ${button("bslReset", tr("Восстановить по умолчанию"))}
          <input hidden type="file" id="bslSettingsFile" accept=".json,application/json"></div>
        <div role="status" id="bslResult"></div>`;
      const ignored = state.ignoredJsonFields[scope];
      const error = state.jsonSettingsError[scope];
      if (error || ignored?.length) {
        const warning = document.createElement("div");
        warning.textContent = error || tr("Анализатор пропустит поля JSON — {fields}.",
          { fields: ignored.join(", ") });
        panel.prepend(warning);
      }
      for (const [key, path] of Object.entries(state.errors)) {
        const warning = document.createElement("div"), reset = document.createElement("button");
        warning.textContent = tr("Не удалось прочитать настройки BSL из файла {path}.", { path });
        reset.type = "button";
        reset.textContent = tr("Сбросить настройки файла");
        reset.onclick = () => {
          state.reset.push(key);
          delete state.errors[key];
          scopes[key] = structuredClone(state.initial[key]);
          state.scope = key;
          render();
        };
        warning.append(reset);
        panel.prepend(warning);
      }
      $("bslScope").onchange = e => { state.scope = e.target.value; state.tab = "general"; render(); };
      for (const [id, key] of [["bslFormatting", "formatting"], ["bslValidation", "validation"]]) {
        $(id).setAttribute("aria-pressed", String(section === key));
        $(id).onclick = () => { state.section = key; render(); };
      }
      if (scope) $("bslInherited").onchange = e => {
        if (e.target.checked) delete own[section];
        else own[section] = current;
        render();
      };
      if (section === "formatting") {
        formatter(state, current, render);
        if (inherited)
          for (const field of $("bslBody").querySelectorAll("input, select")) field.disabled = true;
      } else validation(state, current, render, inherited);
      $("bslReset").onclick = () => {
        if (scope) delete own[section];
        else own[section] = structuredClone(defaults[section]);
        render();
      };
      const result = $("bslResult"), file = $("bslSettingsFile");
      $("bslExport").onclick = async () => {
        try {
          const data = await post({ op: "validate", data: { ...defaults, ...scopes[""], ...own } });
          if (result.isConnected) result.textContent = await saveFile("better-tools-bsl.json", JSON.stringify(data, null, 2));
        } catch (error) {
          if (error.name !== "AbortError") result.textContent = error.message;
        }
      };
      $("bslImport").onclick = () => file.click();
      file.onchange = async () => {
        const input = file.files[0];
        if (!input) return;
        try {
          if (input.size > 65536) throw Error(tr("Файл слишком большой. Файл настроек IDE занимает не больше 64 КБ."));
          const data = await post({ op: "validate", data: JSON.parse(await input.text()) });
          if (!result.isConnected) return;
          scopes[scope] = data;
          state.tab = "general";
          render();
          $("bslResult").textContent = tr('Настройки загружены. Чтобы применить их, нажмите "Сохранить".');
        } catch (error) {
          result.textContent = tr("{error} Текущие настройки не изменены.", { error: error.message });
        } finally {
          file.value = "";
        }
      };
    }
    render();
  }

  async function save(state) {
    const changes = Object.fromEntries(Object.entries(state.scopes).filter(([id, data]) =>
      state.reset.includes(id) || JSON.stringify(data) !== JSON.stringify(state.initial[id])));
    if (!Object.keys(changes).length) return;
    const applied = await post({ op: "save", changes, revision: state.revision, stamps: state.stamps, reset: state.reset });
    if (applied.backups.length) status(tr("Копии прежних настроек BSL сохранены в {paths}", { paths: applied.backups.join(", ") }));
    Object.assign(state.stamps, applied.stamps);
    for (const key of applied.saved) state.initial[key] = structuredClone(changes[key]);
    state.reset = state.reset.filter(key => !applied.saved.includes(key));
    const changed = new Set();
    for (const node of projects.nodes) {
      const data = applied[node.workspaceId];
      if (!data) continue;
      if (JSON.stringify(node.project.bslFormatting || state.defaults.formatting) !== JSON.stringify(data.formatting))
        changed.add(node.workspaceId);
      node.project.bslFormatting = data.formatting;
      const toggled = !!node.project.bslChecksDisabled !== data.disabled;
      node.project.bslChecksDisabled = data.disabled;
      if ((data.recheck || toggled) && node.cfg?.path) {
        if (data.restart) bslContext.resetProject(node.cfg.path);
        window.bslDiagnostics?.recheckProject(node.workspaceId);
      }
    }
    for (const tab of tabs)
      if (tab.mode === "bsl" && tab.model && changed.has(projects.forPath(tab.path)?.workspaceId))
        bslIndents.configure(tab);
    if (applied.saveError) throw Error(applied.saveError);
  }
  return { open, save };
})();
