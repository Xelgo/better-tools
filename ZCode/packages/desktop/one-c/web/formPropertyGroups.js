window.formPropertyGroups = (() => {
  const sections = [
    [tr.mark("Основные"), "Title AutoTitle Enabled Customizable Group"],
    [
      tr.mark("Использование"),
      "CommandBarLocation MobileDeviceCommandBarContent CommandSet WindowOpeningMode EnterKeyBehavior AutoFillCheck AutoURL AutoTime UsePostingMode RepostOnWrite ChildrenAlign ShowTitle ShowCloseButton ConversationsRepresentation CollapseItemsByImportanceVariant UseForFoldersAndItems AutoSaveDataInSettings SaveDataInSettings SaveWindowSettings",
    ],
    [
      tr.mark("Оформление"),
      "ScalingMode ScaleVariant ConditionalAppearance HorizontalSpacing VerticalSpacing",
    ],
    [
      tr.mark("Расположение"),
      "HorizontalAlign VerticalAlign ChildItemsTitleLocation Width Height Scale VerticalScroll",
    ],
  ];
  const labels = {
    Customizable: tr("Разрешить изменять форму"),
    Group: tr("Группировка"),
    CommandSet: tr("Состав команд"),
    WindowOpeningMode: tr("Режим блокировки при открытии окна"),
    ChildrenAlign: tr("Выравнивание элементов и заголовков"),
    HorizontalAlign: tr("Горизонтальное положение подчинённых"),
    VerticalAlign: tr("Вертикальное положение подчинённых"),
    ChildItemsTitleLocation: tr("Положение заголовков подчинённых"),
    ConditionalAppearance: tr("Условное оформление"),
    ShowTitle: tr("Отображать заголовок"),
    CommandBarLocation: tr("Положение командной панели"),
  };
  const links = new Set(["CommandSet", "MobileDeviceCommandBarContent", "ConditionalAppearance"]);
  function designerLabel(p) {
    if (document.documentElement.lang === "en" || p.language || ["UserVisible", "CommandSet"].includes(p.key)) return p.label;
    return p.label.replace(/([Аа]вто)(перенос|отметка|выбор|заполнения)/g, (_, prefix, word) => prefix + " " + word)
      .replace(/ +([а-яё])/g, (_, c) => c.toUpperCase());
  }
  function designerRow(t, node, row, p, caption) {
    if (p.kind === "formEvent" || p.kind === "handler") return;
    const label = row.querySelector("label");
    label.replaceChildren();
    for (const word of caption.split(/(?<=[а-яёa-z])(?=[А-ЯЁA-Z])/)) {
      if (label.childNodes.length) label.append(document.createElement("wbr"));
      label.append(word);
    }
    if (["Title", "ToolTip", "NonselectedPictureText"].includes(p.key)) {
      const field = row.querySelector("textarea");
      if (field) field.rows = 2;
    }
    if (p.key === "Name" && node.kind !== "Button" && node.orderGroup && node.support && t.support && !node.extensionOrigin?.match(/^(borrowed|source)$/)) {
      const rename = row.querySelector("button");
      if (!rename || rename.disabled) return;
      const field = document.createElement("input");
      field.id = label.htmlFor = "fieldName-" + node.id;
      field.value = node.name;
      field.maxLength = 80;
      field.title = rename.title;
      field.commitName = async afterRename => {
        if (field.readOnly || t.saving || active !== t || t.ref !== node.id) return;
        const next = field.value.trim();
        if (next === node.name) return afterRename?.();
        field.readOnly = true;
        try {
          await formElementsDraft.submitName(t, node.name, next, afterRename);
        } catch (error) {
          status(error.message, true);
          field.setCustomValidity(error.message);
        } finally {
          field.readOnly = false;
        }
        if (field.ownerDocument.activeElement === field) field.reportValidity();
      };
      field.oninput = () => field.setCustomValidity("");
      const reset = () => {
        field.value = node.name;
        field.setCustomValidity("");
      };
      field.onkeydown = event => {
        if (event.isComposing || !["Escape", "Enter"].includes(event.key)) return;
        event.preventDefault();
        event.stopPropagation();
        if (event.key === "Escape") reset();
        else void field.commitName();
      };
      field.onblur = reset;
      rename.setAttribute("aria-label", rename.title);
      rename.innerHTML = icon("pencil");
      const box = document.createElement("div");
      box.className = "formatProperty";
      rename.replaceWith(box);
      box.append(field, rename);
    }
    if (p.key === "UserVisible" && p.kind === "userVisible") {
      const button = row.querySelector("button");
      button.title = button.textContent;
      button.textContent = tr("Открыть");
    }
    if (p.key === "CommandSet" && p.kind === "readonly" && p.implicit) {
      const button = document.createElement("button");
      button.textContent = tr("Открыть");
      button.onclick = () => projects.modal(tr("Состав команд"),
        "<p>" + esc(tr("Для этого поля нет доступных стандартных команд.")) + "</p>", tr("Закрыть"), () => {});
      row.lastElementChild.replaceWith(button);
    }
  }
  function description(node) {
    const family = node.elementType;
    if (!family) return "";
    const view = node.props.find(p => p.key === "ElementKind")?.display || tr(kindNames[node.kind]);
    if (!view || view === family) return family;
    return view.startsWith(family + " ") ? view : family + " · " + view;
  }
  function commandSet(t, node, p, label) {
    const initial = new Set(JSON.parse(p.value));
    const button = document.createElement("button");
    button.id = label.htmlFor = "command-set-" + p.id;
    button.disabled = !node.support || !t.support || p.disabled;
    button.textContent = tr("Открыть") + " · " + (p.choices.length - initial.size) + " / " + p.choices.length;
    button.onclick = () => {
      if (active !== t || t.saving) return;
      const names = {
        Add: tr("Добавить"),
        Change: tr("Изменить"),
        Copy: tr("Скопировать"),
        Delete: tr("Удалить"),
        MoveUp: tr("Вверх"),
        MoveDown: tr("Вниз"),
        Find: tr("Найти"),
        FindByCurrentValue: tr("Найти по текущему значению"),
        SearchHistory: tr("История поиска"),
        CancelSearch: tr("Отменить поиск"),
        ListSettings: tr("Настроить список"),
        LoadDynamicListSettings: tr("Выбрать настройки"),
        SaveDynamicListSettings: tr("Сохранить настройки"),
        DynamicListStandardSettings: tr("Установить стандартные настройки"),
        Refresh: tr("Обновить"),
        ShowMultipleSelection: tr("Выбрать несколько"),
        Create: tr("Создать"),
        SetDeletionMark: tr("Пометить на удаление"),
        SetDateInterval: tr("Установить период"),
        Post: tr("Провести"),
        UndoPosting: tr("Отменить проведение"),
        ChangeHistory: tr("История изменений"),
        GetURL: tr("Получить ссылку"),
        DeselectAll: tr("Снять выделение"),
        SearchEverywhere: tr("Искать везде"),
        OutputList: tr("Вывести список"),
        Print: tr("Печать"),
        PrintImmediately: tr("Печать сразу"),
        PageSetup: tr("Параметры страницы"),
        Preview: tr("Предварительный просмотр"),
        CopyToClipboard: tr("Копировать"),
        PasteFromClipboard: tr("Вставить"),
        SelectAll: tr("Выделить все"),
        Undo: tr("Отменить"),
        Redo: tr("Повторить"),
        Bold: tr("Полужирный"),
        Italic: tr("Курсив"),
        Underline: tr("Подчёркнутый"),
        TextColor: tr("Цвет текста"),
        BackColor: tr("Цвет фона"),
        Font: tr("Шрифт"),
        SaveAs: tr("Сохранить как"),
        FindNext: tr("Найти далее"),
        FindPrevious: tr("Найти предыдущее"),
        Save: tr("Сохранить"),
        CutToClipboard: tr("Вырезать"),
        Strikeout: tr("Зачёркнутый"),
      };
      const items = p.choices.map(key =>
        `<label class="wsCheck"><input type="checkbox" value="${esc(key)}">${esc(names[key] || key)}</label>`).join("");
      projects.modal(tr("Состав команд"),
        `<button type="button" id="formCommandsAll">${esc(tr("Включить все"))}</button>` +
        `<button type="button" id="formCommandsNone">${esc(tr("Выключить все"))}</button>` + `<div id="formCommandSet">${items}</div>`, tr("ОК"), () => {
          if (!button.isConnected || active !== t || t.saving || t.ref !== node.id)
            throw Error(tr("Форма изменилась. Повторите действие."));
          const excluded = inputs.filter(input => !input.checked).map(input => input.value);
          if (excluded.length === initial.size && excluded.every(key => initial.has(key))) return;
          return formElementsDraft.changeCommandSet(t, { name: node.name, excluded });
        });
      const inputs = [...$("formCommandSet").querySelectorAll("input")];
      for (const input of inputs) input.checked = !initial.has(input.value);
      $("formCommandsAll").onclick = () => inputs.forEach(input => input.checked = true);
      $("formCommandsNone").onclick = () => inputs.forEach(input => input.checked = false);
    };
    return button;
  }
  function visibility(t, node, p, label) {
    const initial = JSON.parse(p.value);
    const count = Object.keys(initial.roles).length;
    const button = document.createElement("button");
    button.id = label.htmlFor = "visibility-" + p.id;
    button.disabled = !node.support || !t.support || p.disabled;
    button.textContent = initial.common ? tr("Видно по умолчанию") : tr("Скрыто по умолчанию");
    if (count) button.textContent += tr(" · Настроено ролей — {count}", { count });
    button.insertAdjacentHTML("beforeend", icon("pencil"));
    button.onclick = () => {
      if (active !== t || t.saving) return;
      const names = t.doc.visibilityRoles;
      const options = [tr("По умолчанию"), tr("Показывать"), tr("Скрывать")];
      const rows = names.map(name =>
        `<label class="wsField"><span>${esc(name)}</span><select aria-label="${esc(name)}">` +
        ["", "true", "false"].map((value, i) =>
          `<option value="${value}">${esc(options[i])}</option>`).join("") + "</select></label>");
      projects.modal(p.label, '<label class="wsCheck"><input id="formVisibilityCommon" type="checkbox">' +
        esc(tr("Показывать для ролей без отдельной настройки")) + "</label>" +
        (names.length ? `<label class="wsField"><span>${esc(tr("Поиск роли"))}</span>` +
          '<input id="formVisibilityFilter" type="search"></label><div id="formVisibilityRoles">' +
          rows.join("") + "</div>" : ""), tr("ОК"), () => {
          if (!button.isConnected || active !== t || t.saving || t.ref !== node.id)
            throw Error(tr("Форма изменилась. Повторите действие."));
          const roles = Object.fromEntries(selects.flatMap((select, i) =>
            select.value ? [[names[i], select.value === "true"]] : []));
          const common = $("formVisibilityCommon").checked;
          if (common === initial.common && Object.keys(roles).length === count &&
              Object.entries(roles).every(([name, value]) => initial.roles[name] === value)) return;
          return formElementsDraft.changeVisibility(t, { name: node.name, common, roles });
        });
      $("formVisibilityCommon").checked = initial.common;
      const selects = [...document.querySelectorAll("#formVisibilityRoles select")];
      if (names.length) {
        selects.forEach((select, i) => {
          if (Object.hasOwn(initial.roles, names[i])) select.value = String(initial.roles[names[i]]);
        });
        const search = $("formVisibilityFilter");
        search.oninput = () => {
          const filter = search.value.trim().toLowerCase();
          selects.forEach((select, i) => select.parentElement.hidden = !names[i].toLowerCase().includes(filter));
        };
      }
    };
    return button;
  }
  function fieldOptions(p, entries, lists) {
    // 两个相邻字段可能有数千个相同的选项。只复用上一次绘制的列表，逐项核对路径、文本和提示。
    const select = lists?.get(p.key) || document.createElement("select");
    if (lists) {
      lists.delete(p.key);
      select.dataset.fieldOptions = p.key;
    }
    select.title = "";
    if (select.firstElementChild?.disabled) select.firstElementChild.remove();
    const reuse = select.length === entries.length;
    if (!reuse) select.replaceChildren();
    const path = p.kind === "dataPath";
    for (let i = 0; i < entries.length; i++) {
      const [key, entry] = entries[i];
      const label = path ? key : entry;
      const title = path ? entry.title || key : "";
      const option = reuse && select.options[i];
      if (!option) {
        const item = new Option(label, key);
        if (title) item.title = title;
        select.add(item);
      } else {
        if (option.value !== key) option.value = key;
        if (option.textContent !== label) option.textContent = label;
        if (option.title !== title) option.title = title;
      }
    }
    return select;
  }
  function controlSelect(t, node, p, label, link, lists) {
    const box = document.createElement("div");
    box.className = "formatProperty";
    const path = p.kind === "dataPath";
    const paths = path && formFieldPaths(t.doc.formPaths, t.byId, node);
    const select = path ? fieldOptions(p, paths, lists) : document.createElement("select");
    select.id = label.htmlFor = "prop-" + p.id;
    select.setAttribute("aria-label", p.label);
    if (path) {
      if (!paths.some(([key]) => key === p.value)) {
        const current = new Option(p.value || tr("Выбрать путь к данным"), p.value);
        current.disabled = true;
        select.add(current, 0);
      }
    } else {
      for (const [key, title] of Object.entries(p.choices)) select.add(new Option(title, key));
    }
    select.value = p.value;
    select.title = select.selectedOptions[0]?.text ?? p.value;
    select.disabled = !t.support || !node.support || p.disabled || select.length < 2;
    select.onchange = async () => {
      const next = select.value;
      select.value = p.value;
      if (next === p.value || select.disabled || t.saving || active !== t || t.ref !== node.id) return;
      select.disabled = true;
      try {
        if (path) await formElementsDraft.changeDataPath(t, { name: node.name, dataPath: next });
        else await formElementsDraft.changeKind(t, { name: node.name, kind: next });
      } catch (error) {
        status(error.message, true);
      } finally {
        if (box.isConnected) select.disabled = false;
      }
    };
    box.append(select);
    if (path && $("palette").classList.contains("stringField")) {
      const pick = document.createElement("button");
      pick.className = "chooseFieldPath";
      pick.setAttribute("aria-label", tr("Выбрать путь к данным"));
      pick.title = tr("Выбрать путь к данным");
      pick.innerHTML = icon("ellipsis");
      pick.disabled = !node.support || !t.support || p.disabled;
      pick.onclick = () => {
        if (t.saving || active !== t) return;
        projects.modal(tr("Выбрать путь к данным"),
          '<input id="fieldPathSearch" type="search" autocomplete="off">' +
          '<select id="fieldPathOptions" size="10" required></select>', tr("ОК"), async () => {
            if (!box.isConnected || t.saving || active !== t || t.ref !== node.id)
              throw Error(tr("Форма изменилась. Повторите действие."));
            if (list.value && list.value !== p.value)
              await formElementsDraft.changeDataPath(t, {name: node.name, dataPath: list.value});
          });
        const query = $("fieldPathSearch");
        const list = $("fieldPathOptions");
        query.placeholder = tr("Поиск");
        query.setAttribute("aria-label", query.placeholder);
        list.setAttribute("aria-label", p.label);
        const options = [...select.options].filter(o => !o.disabled);
        function filter() {
          const text = normalized(query.value);
          list.replaceChildren(...options.filter(o => normalized(o.text + " " + o.title).includes(text))
            .map(o => o.cloneNode(true)));
          list.value = p.value;
          if (list.selectedIndex < 0 && list.length) list.selectedIndex = 0;
          $("wsApply").disabled = !list.length;
        }
        query.oninput = filter;
        query.onkeydown = e => {
          if (e.key === "Escape") {
            e.preventDefault();
            $("wsCancel").click();
          } else if (e.key === "ArrowDown" && list.length) {
            e.preventDefault();
            list.focus();
          }
        };
        list.ondblclick = () => $("wsApply").click();
        filter();
        query.focus();
      };
      box.append(pick);
    }
    if (link) {
      const go = document.createElement("button");
      go.title = tr("Перейти к реквизиту");
      go.setAttribute("aria-label", go.title);
      go.innerHTML = icon("arrow-up-right");
      go.onclick = link;
      box.append(go);
    }
    return box;
  }
  function font(t, field, label, title, apply) {
    const button = document.createElement("button");
    button.className = "formFontChoice";
    button.id = label.htmlFor = "font-" + field.id;
    button.disabled = field.disabled;
    const flags = {
      bold: tr("Полужирный"), italic: tr("Курсив"),
      underline: tr("Подчёркнутый"), strikeout: tr("Зачёркнутый"),
    };
    const fields = {
      ref: ["formFontRef", tr("Шрифт стиля"), 'list="formStyleFonts" placeholder="style:…"'],
      faceName: ["formFontFace", tr("Семейство шрифта"), 'maxlength="127"'],
      height: ["formFontSize", tr("Размер шрифта"), 'type="number" min="0" max="999"'],
      scale: ["formFontScale", tr("Масштаб, %"), 'type="number" min="1" max="1000" placeholder="100"'],
    };
    function draw() {
      const value = JSON.parse(field.value || "{}");
      const selected = Object.keys(flags).filter(key => value[key] === "true");
      const parts = [value.ref, value.faceName, Number(value.height) ? value.height : "",
        value.scale && value.scale !== "100" ? value.scale + "%" : "", ...selected.map(key => flags[key])];
      button.textContent = parts.filter(Boolean).join(" · ") || field.placeholder || tr("Авто");
      button.title = title + " · " + button.textContent;
    }
    field.hidden = true;
    field.addEventListener("input", draw);
    draw();
    button.onclick = () => {
      if (t.saving) return;
      const initial = field.value;
      const attrs = JSON.parse(initial || "{}");
      const flagId = key => "formFont" + key[0].toUpperCase() + key.slice(1);
      const choices = ["TextFont", "SmallTextFont", "NormalTextFont", "LargeTextFont", "ExtraLargeTextFont"];
      projects.modal(title,
        Object.values(fields).map(([id, name, options]) =>
          `<label class="wsField"><span>${esc(name)}</span><input id="${id}" ${options}></label>`).join("") +
        '<datalist id="formStyleFonts">' + choices.map(name => `<option value="style:${name}"></option>`).join("") + "</datalist>" +
        Object.entries(flags).map(([key, name]) =>
          `<label class="wsCheck"><input type="checkbox" id="${flagId(key)}">${esc(name)}</label>`).join(""),
        tr("ОК"), () => {
          if (!button.isConnected || active !== t || t.saving || field.value !== initial)
            throw Error(tr("Форма изменилась. Повторите действие."));
          const next = { ...attrs };
          for (const [key, [id]] of Object.entries(fields)) {
            const value = $(id).value;
            if (value === (attrs[key] ?? "")) continue;
            if (value) next[key] = value;
            else delete next[key];
          }
          if (next.ref && !/^style:[\p{L}_][\p{L}\p{N}_]{0,79}$/u.test(next.ref))
            throw Error(tr("Укажите шрифт стиля в формате style:Имя."));
          for (const key of Object.keys(flags)) {
            const value = $(flagId(key)).checked;
            if (value !== (attrs[key] === "true")) next[key] = String(value);
          }
          if (JSON.stringify(next) === JSON.stringify(attrs)) return;
          next.kind = next.ref ? "StyleItem" : "Absolute";
          apply(Object.keys(next).length === 1 ? "" : JSON.stringify(next));
        });
      for (const [key, [id]] of Object.entries(fields)) $(id).value = attrs[key] ?? "";
      for (const key of Object.keys(flags)) $(flagId(key)).checked = attrs[key] === "true";
      $("formFontFace").focus();
    };
    const box = document.createElement("div");
    box.className = "formatProperty";
    box.append(field, button);
    return box;
  }
  function shortcut(t, field, label, title, apply) {
    const button = document.createElement("button");
    button.className = "formShortcutChoice";
    button.id = label.htmlFor = "shortcut-" + field.id;
    button.disabled = field.disabled;
    const compact = $("palette").classList.contains("stringField");
    const draw = () => button.textContent = field.value || field.placeholder || (compact ? "" : tr("Назначить"));
    button.setAttribute("aria-label", title);
    field.hidden = true;
    field.addEventListener("input", draw);
    draw();
    button.onclick = () => {
      if (t.saving) return;
      const initial = field.value;
      let changed = false;
      projects.modal(title,
        `<label class="wsField"><span>${esc(tr("Нажмите клавиши…"))}</span>` +
        `<span class="wsInput"><input id="formShortcut" readonly placeholder="${esc(tr("Без назначения"))}">` +
        `<button type="button" id="clearFormShortcut" aria-label="${esc(tr("Очистить"))}">${icon("x")}</button></span></label>` +
        `<p>${esc(tr("Backspace снимает назначение, Esc отменяет ввод."))}</p>`,
        tr("ОК"), () => {
          if (!button.isConnected || active !== t || t.saving || field.value !== initial)
            throw Error(tr("Форма изменилась. Повторите действие."));
          if (changed && (input.value !== initial || field.placeholder)) apply(input.value);
        });
      const input = $("formShortcut");
      input.value = initial;
      function assign(key) {
        input.value = key;
        changed = true;
        $("wsError").textContent = "";
        $("wsApply").disabled = false;
      }
      $("clearFormShortcut").onclick = () => {
        assign("");
        input.focus();
      };
      input.onkeydown = e => {
        const modifiers = [e.ctrlKey && "Ctrl", e.altKey && "Alt", e.shiftKey && "Shift"].filter(Boolean);
        if (e.key === "Escape" || (e.key === "Tab" && !e.ctrlKey && !e.altKey) ||
            (e.key === "Enter" && !modifiers.length)) return;
        e.preventDefault();
        e.stopPropagation();
        if (e.repeat || e.isComposing || ["Control", "Shift", "Alt", "Meta"].includes(e.key)) return;
        if (!modifiers.length && e.key === "Backspace") return assign("");
        const key = /^(Key[A-Z]|Digit\d)$/.test(e.code) ? e.code.at(-1) :
          e.code === "Space" ? "Space" : e.key.replace(/^Arrow/, "");
        if (!e.metaKey && (/^F([1-9]|1[0-2])$/.test(key) || (modifiers.length &&
            /^([A-Z0-9]|Space|Enter|Tab|Backspace|Insert|Delete|Home|End|Left|Right|Up|Down)$/.test(key)))) {
          const platformKey = { Backspace: "BackSpace", Insert: "Ins", Delete: "Del" }[key] || key;
          assign([...modifiers, platformKey].join("+"));
        } else {
          $("wsApply").disabled = true;
          $("wsError").textContent = tr("Используйте F1–F12 или сочетание с Ctrl, Alt или Shift.");
        }
      };
      input.focus();
    };
    const box = document.createElement("div");
    box.className = "formatProperty";
    box.append(field, button);
    return box;
  }
  const special = {
    OnOpen: tr("При открытии на клиенте"),
    OnClose: tr("При закрытии на клиенте"),
    BeforeClose: tr("Перед закрытием на клиенте"),
    ActivationProcessing: tr("Обработка активации объекта на клиенте"),
    ChoiceProcessing: tr("Обработка выбора на клиенте"),
    NewWriteProcessing: tr("Обработка записи нового объекта на клиенте"),
    ExternalEvent: tr("Внешнее событие на клиенте"),
  };
  function events(info, ref) {
    if (!info) return [];
    if (ref === "0") return info.events;
    const target = info.eventTargets?.[ref];
    return target
      ? (info.eventTypes[target.type] || []).map((e) => ({
          ...e,
          handler: target.handlers[e.event] || "",
          bindings: target.bindings?.[e.event] || [],
        }))
      : [];
  }
  function parameters(event, method) {
    if (!method || method.context !== event.context || (method.async && event.context !== "НаКлиенте")) return;
    if (!method.count && method.name === event.parameterless) return "";
    return [event.args, ...(event.alternatives || [])].find(
      args => (args ? args.split(",").length : 0) === method.count);
  }
  function eventLabel(event) {
    return document.documentElement.lang === "en" ? event.event : event.name;
  }
  function caption(name) {
    return name
      .replace(/([а-яёa-z])([А-ЯЁA-Z])/g, "$1 $2")
      .replace(/ ([А-ЯЁ])(?=[а-яё])/g, (_, l) => " " + l.toLowerCase());
  }
  function properties(t, node, layout) {
    const reference = formListReference(node, t.doc.formPaths);
    if (reference) {
      const doc = t.doc;
      formList.expand(t, reference).then(fields => {
        if (!fields || active !== t || t.doc !== doc || t.ref !== node.id || t.multi || t.formMember) return;
        // 引用字段可能在保存后才返回。重绘前记录当前焦点，避免覆盖用户的新选择。
        const restore = window.rememberPaletteFocus(t);
        paintPalette(t);
        restore?.();
      }).catch(error => status(error.message, true));
    }
    node = formListColumnKinds(node, t.doc.formPaths);
    if (!t.formMember && node.extensionOrigin === "source") $("propHelp").textContent = formOrigin(node);
    const info = t.doc.bindingInfo;
    const root = node.kind === "Form";
    const handlers = events(info, node.id);
    const rows = layout ? layout.events(handlers) : handlers;
    const known = new Set(rows.map((e) => e.event));
    const titleMode = node.props.find(p => p.key === "TitleFormatted");
    const primary = titleMode && formPrimaryTitle(t, node);
    const props = node.props.filter((p) => p.key !== "BaseForm" && !known.has(p.event) && p !== titleMode &&
      !(primary && p.key === "Title" && p !== primary));
    if (node.kind === "Command" && info && node.extensionOrigin !== "source") {
      const index = props.findIndex(p => p.key === "Action");
      const action = index < 0 ? { id: node.id + "@Action", key: "Action", value: "" } : props.splice(index, 1)[0];
      props.push({ ...action, kind: "commandAction", label: tr("Действие"), group: tr.mark("Основные") });
    }
    if (primary) props[props.indexOf(primary)] = { ...primary, titleMode };
    const result = [];
    if (node.kind === "Attribute" && node.parent === "0") {
      const otherMain = t.doc.nodes.some(n => n !== node && n.kind === "Attribute" &&
        n.parent === "0" && formProp(t,n,"MainAttribute") === "true");
      const mainKeys = ["Name", "Title", "Type", "MainAttribute"];
      const usageKeys = ["SavedData", "View", "Edit", "FunctionalOptions", "FillCheck", "UseAlways", "Save"];
      const captions = { View:tr("Просмотр"), Edit:tr("Редактирование") };
      const list = formList.properties(t, node);
      for (const key of [...mainKeys, ...usageKeys]) {
        if (key === usageKeys[0]) result.push(...list);
        for (const p of props.filter(p => p.key === key)) {
          result.push({ ...p, group: mainKeys.includes(key) ? tr.mark("Основные") : tr.mark("Использование"),
            ...(p.savedFields && { display: valueOfProp(t, p).replaceAll("\n", ", ") }),
            label: captions[key] || p.label, disabled: p.disabled || (key === "MainAttribute" && otherMain) });
        }
      }
      return result.concat(props.filter(p => !mainKeys.includes(p.key) && !usageKeys.includes(p.key) &&
        !(list.length && p.key === "Settings")));
    }
    if (root) {
      const byKey = Map.groupBy(props, (p) => p.key);
      const owner = info?.ownerKind || t.n.parent?.parent?.kind;
      for (const [group, keys] of sections)
        for (const key of keys.split(" ")) {
          const fields = byKey.get(key) || [];
          byKey.delete(key);
          if (["AutoTime", "UsePostingMode", "RepostOnWrite"].includes(key) && owner !== "Document")
            continue;
          if (
            key === "UseForFoldersAndItems" &&
            !["Catalog", "ChartOfCharacteristicTypes"].includes(owner)
          )
            continue;
          if (links.has(key)) {
            result.push({
              key,
              group,
              label: labels[key] || fields[0]?.label || key,
              kind: "formDetail",
              value: tr("Открыть"),
            });
          } else {
            for (const prop of fields) result.push({ ...prop, group, label: labels[key] || prop.label });
          }
        }
      for (const p of props) {
        if (!byKey.has(p.key) || p.kind === "handler") continue;
        if (
          p.implicit &&
          /^(Report|DetailsData|VariantAppearance|AutoShowState|CustomSettingsFolder|ViewModeApplicationOnSetReportResult)/.test(
            p.key,
          ) &&
          owner !== "Report"
        )
          continue;
        result.push({ ...p, group: tr.mark("Дополнительно") });
      }
    } else {
      const fields = props.filter((p) => p.kind !== "handler");
      result.push(...(node.elementType ? formControlProperties(fields, layout) : fields));
    }
    for (const e of rows) {
      result.push({
        key: e.event,
        label: e.name,
        display: (root && special[e.event]) || caption(eventLabel(e)),
        kind: "formEvent",
        group: tr.mark("События"),
        value: e.bindings?.map(b => b.handler).join(" ") || e.handler,
        signature: e,
      });
    }
    result.push(...props.filter((p) => p.kind === "handler"));
    return result;
  }
  async function details(t, p) {
    if (p.key === "ConditionalAppearance") return formAppearance.open(t);
    const raw = await api("text", t.path);
    if (active !== t) return;
    const root = new DOMParser().parseFromString(raw, "application/xml").documentElement;
    const items = Array.from(root.children).filter((c) => c.localName === p.key);
    const lines = items.flatMap((c) =>
      Array.from(c.querySelectorAll("*"))
        .filter((x) => !x.childElementCount && x.textContent.trim())
        .map((x) => x.textContent.trim()),
    );
    const text = lines.join("\n") || tr("В сохранённой форме отдельные настройки не заданы.");
    projects.modal(tr("{label} · просмотр", { label: (p.label) + "" }), "<pre>" + esc(text) + "</pre>", tr("Закрыть"), () => {});
  }
  function row(t, node, p) {
    const div = document.createElement("div");
    div.className = "property eventProperty";
    div.dataset.key = p.key;
    const label = document.createElement("label");
    const name = p.kind === "formEvent" ? eventLabel(p.signature) : p.label;
    for (const word of name.split(/(?<=[а-яёa-z])(?=[А-ЯЁA-Z])/)) {
      if (label.childNodes.length) label.append(document.createElement("wbr"));
      label.append(word);
    }
    label.title = p.display || p.label;
    div.append(label);
    if (p.kind === "formDetail") {
      const open = document.createElement("button");
      open.textContent = p.list ? p.value : tr("Открыть");
      if (p.removeAlways) {
        open.title = tr("Убрать только эти поля из списка \"Использовать всегда\" — {value}", { value: (p.removeAlways.join(", ")) + "" });
        open.onclick = () => formElementsDraft.changeList(t, { name: node.name, removeAlways: p.removeAlways })
          .catch(e => status(e.message, true));
      } else if (p.list) {
        open.title = tr("Открыть настройки списка");
        open.onclick = () => formList.open(t, node, p.key);
        div.ondblclick = () => formList.open(t, node, p.key);
      } else open.onclick = () => details(t, p).catch((e) => status(e.message, true));
      div.append(open);
      return div;
    }
    const event = p.signature;
    const info = t.doc.bindingInfo;
    const borrowed = node.id === "0" ? info.borrowed : info.eventTargets?.[node.id]?.borrowed;
    const bound = borrowed && event.bindings?.length ? event.bindings :
      [{callType:"", handler:event.handler || ""}];
    div.classList.toggle("boundEvent", bound.some(b => b.handler));
    const list = document.createElement("div");
    list.className = "eventBindings";
    const locked = node.support === 0 || t.support === 0;
    for (const [index, binding] of bound.entries()) {
      const {handler, callType} = binding;
      const box = document.createElement("div");
      box.className = "eventPicker eventBinding";
      box.dataset.callType = callType;
      const call = callType && tr(formHandler.calls[callType]);
      if (call) {
        const mark = document.createElement("i");
        mark.className = "callTypeMark";
        mark.title = tr("Вызывать {value}", { value: (call.toLowerCase()) + "" });
        mark.setAttribute("aria-hidden","true");
        box.append(mark);
      }
      const select = document.createElement("select");
      select.id = "event-" + event.event + (index ? "-" + callType : "");
      if (!index) label.htmlFor = select.id;
      select.setAttribute("aria-label", name + (call ? " · " + call : ""));
      select.title = (call ? call + " · " : "") + "&" + event.context + " · " +
        (handler || event.name) + "(" +
        (parameters(event, info.methods.find(m => m.name === handler)) ?? event.args) + ")";
      label.title += "\n" + select.title;
      select.add(new Option(handler, ""));
      select.add(new Option(handler ? tr("Изменить обработчик…") : tr("Создать обработчик…"), "edit"));
      if (bound.length === 1 && call) select.add(new Option(tr("Добавить обработчик…"), "new"));
      for (const method of info.methods) {
        if (method.name !== handler && parameters(event, method) !== undefined)
          select.add(new Option(method.name, "use:" + method.name));
      }
      if (handler) select.add(new Option(tr("Снять привязку…"), "remove"));
      const launch = choice => formBindings.launch(t, "event", event.event, choice, node.id, callType);
      select.disabled = locked;
      select.onchange = () => {
        const choice = select.value;
        select.value = "";
        if (choice) launch(choice);
      };
      box.append(select);
      function tool(cls, glyph, title, disabled, click) {
        const button = document.createElement("button");
        button.className = cls;
        button.title = title;
        button.setAttribute("aria-label", title);
        button.disabled = disabled;
        button.innerHTML = icon(glyph);
        button.onclick = click;
        box.append(button);
      }
      tool("clearEvent", "x", handler ? tr("Снять привязку · {handler}", { handler: (handler) + "" }) : tr("Нет привязки"),
        locked || !handler, () => launch("remove"));
      tool("openEvent", "search", handler ? tr("Открыть обработчик · {handler}", { handler: (handler) + "" }) : tr("Создать обработчик…"),
        !handler && locked, () => handler ? openHandler(t, handler) : launch("edit"));
      // 本事件的处理器随表单一起进入扩展；点击时取当前绑定，避免用过期的处理器。
      if (handler && projects.borrowTargets(t.n).length)
        tool("borrowEvent", "file-plus", tr("Добавить в расширение"), false, () => {
          const current = events(t.doc.bindingInfo, node.id).find(e => e.event === event.event)?.handler;
          if (current) projects.borrowHandler(t, current).catch(e => status(e.message, true));
        });
      list.append(box);
    }
    div.append(list);
    return div;
  }

  function comparison(t) {
    const toggle = $("changedPropsOnly");
    const node = t.mode === "form" && (t.formMember || t.byId.get(t.ref));
    const original = n => ["extension", "borrowed", "source"].includes(n?.extensionOrigin);
    const enabled = node && borrowedForm(t) && original(node) &&
      (!t.multi || [...t.multi].every(id => original(t.byId.get(id))));
    toggle.hidden = !enabled;
    toggle.classList.toggle("pressed", !!enabled && !!t.changedPropsOnly);
    toggle.setAttribute("aria-pressed", String(!!enabled && !!t.changedPropsOnly));
    toggle.onclick = () => {
      t.changedPropsOnly = !t.changedPropsOnly;
      paintPalette(t);
    };
    if (!enabled) return;
    function changed(p) {
      if (p.ids) return p.ids.some(id => changed(t.props.get(id)));
      if (p.titleMode) return node.props.some(field =>
        (field.key === "Title" || field === p.titleMode) && changed(field));
      if (p.kind === "formEvent") return !!node.changedEvents?.includes(p.key);
      if (p.kind === "formDetail") return !!node.changedProperties?.includes(p.list ? "Settings" : p.key);
      if (node.field) return !!node.field.changedProperties?.includes(p.key);
      return p.extensionChanged || valueOfProp(t, p) !== (p.baseValue ?? p.value);
    }
    function decorate(row, p) {
      function update() {
        const edited = !!changed(p);
        row.classList.toggle("changedProperty", edited);
        row.classList.toggle("inheritedProperty", !edited);
        if (!edited && t.changedPropsOnly) {
          const repaint = () => {
            if (active === t && row.isConnected && !changed(p)) paintPalette(t);
          };
          // Keep a text editor usable when the current keystroke happens to match the original.
          if (row.querySelector("textarea:focus, input:not([type=checkbox]):focus"))
            row.addEventListener("focusout", repaint, {once:true});
          else queueMicrotask(repaint);
        }
      }
      update();
      for (const control of row.querySelectorAll("input, select, textarea")) control.addEventListener("input", update);
    }
    return {changed, decorate, only: !!t.changedPropsOnly};
  }
  function refreshDependent(t, p, field, before) {
    if (t.mode !== "form") return;
    if (p.key === "TitleDataPath" || p.key === "HeaderDataPath") {
      if (!p.ids && Boolean(before) === Boolean(field.value)) return;
      // 路径从空值变为有值时会新增格式行。保留正在编辑的行、光标和同一次输入的撤销记录。
      const restore = window.rememberPaletteFocus(t);
      paintPalette(t, field.closest("[data-property]"));
      restore?.();
      return;
    }
    if (!["RadioButtonType", "CheckBoxType", "AutoMaxWidth", "AutoMaxHeight", "AutoMaxRowsCount",
      "AutoMaxCardHeight", "EnableDrag", "Behavior", "ShowInHeader", "ShowAsCard", "ExtendedEditMultipleValues"].includes(p.key)) return;
    paintPalette(t);
    $(field.id)?.focus({ preventScroll: true });
  }
  return { events, eventLabel, parameters, properties, row, comparison, designerLabel, designerRow, description,
    controlSelect, fieldOptions, shortcut, visibility, commandSet, font, refreshDependent };
})();
