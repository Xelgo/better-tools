window.formatEditor = (() => {
  const { aliases, parse, change, validate, preview } = window.formatModel;
  // Locale identifiers from the Format() entry of the 8.3.27 syntax assistant.
  const codes =
    `af af_NA af_ZA am am_ET ar ar_AE ar_BH ar_DZ ar_EG ar_IQ ar_JO ar_KW ar_LB ar_LY ar_MA ar_OM ar_QA
ar_SA ar_SD ar_SY ar_TN ar_YE as as_IN az az_AZ az_Cyrl az_Cyrl_AZ az_Latn az_Latn_AZ be be_BY bg
bg_BG bn bn_IN ca ca_ES cs cs_CZ cy cy_GB da da_DK de de_AT de_BE de_CH de_DE de_LI de_LU el el_CY
el_GR en en_AU en_BE en_BW en_BZ en_CA en_GB en_HK en_IE en_IN en_JM en_MH en_MT en_NA en_NZ en_PH
en_PK en_SG en_TT en_US en_VI en_ZA en_ZW es es_AR es_BO es_CL es_CO es_CR es_DO es_EC es_ES es_GT
es_HN es_MX es_NI es_PA es_PE es_PR es_PY es_SV es_US es_UY es_VE et et_EE eu eu_ES fa fa_AF fa_IR
fi fi_FI fo fo_FO fr fr_BE fr_CA fr_CH fr_FR fr_LU fr_MC fr_SN ga ga_IE gl gl_ES gu gu_IN he he_IL
hi hi_IN hr hr_HR hu hu_HU hy hy_AM hy_AM_REVISED id id_ID is is_IS it it_CH it_IT ja ja_JP ka ka_GE
kk kk_KZ kl kl_GL kn kn_IN ko ko_KR kok kok_IN ky ky_KY lt lt_LT lv lv_LV mk mk_MK ml ml_IN mr mr_IN
ms ms_BN ms_MY mt mt_MT nb nb_NO nl nl_BE nl_NL nn nn_NO om om_ET om_KE or or_IN pa pa_IN pl pl_PL
ps ps_AF pt pt_BR pt_PT ro ro_RO ru ru_RU ru_UA sk sk_SK sl sl_SI so so_DJ so_ET so_KE so_SO sq
sq_AL sr sr_BA sr_CS sr_Cyrl sr_Cyrl_BA sr_Cyrl_CS sr_Cyrl_ME sr_Cyrl_RS sr_Latn sr_Latn_BA
sr_Latn_CS sr_Latn_ME sr_Latn_RS sr_ME sr_RS sv sv_FI sv_SE sw sw_KE sw_TZ ta ta_IN te te_IN th
th_TH ti ti_ER ti_ET tr tr_TR uk uk_UA ur ur_PK uz uz_Cyrl uz_Cyrl_UZ uz_Latn uz_Latn_UZ uz_UZ vi
vi_VN zh zh_CN zh_Hans zh_Hans_CN zh_Hans_SG zh_Hant zh_Hant_HK zh_Hant_MO zh_Hant_TW zh_HK zh_MO
zh_SG
zh_TW`.split(/\s+/);
  const spaces = [
    [" ", tr("Пробел")],
    ["\u00a0", tr("Неразрывный пробел")],
  ];
  const styles = {
    D: tr("Дата"),
    DD: tr("Длинная дата"),
    T: tr("Время"),
    DT: tr("Дата и время"),
    DDT: tr("Длинная дата и время"),
  };
  const local = Object.entries(styles).flatMap(([key, label]) =>
    [key, key.replaceAll("D", "Д").replace("T", "В")].map((code) => [code, code + " · " + label]),
  );
  const fields = {
    Л: [tr("Язык (Страна)"), "ru_RU", tr("Язык и регион. Введите код или выберите его из списка."), codes],
    ЧЦ: [
      tr("Длина"),
      "10",
      tr("Общее число цифр. Без указания точности дробная часть округляется до целого."),
    ],
    ЧДЦ: [tr("Точность"), "2", tr("Количество цифр после разделителя дробной части.")],
    ЧС: [tr("Сдвиг"), "0", tr("3 делит на 1000, −3 умножает на 1000.")],
    ЧРД: [
      tr("Разделитель дробной части"),
      ",",
      tr("Один символ между целой и дробной частью."),
      [",", ".", "-"],
    ],
    ЧРГ: [
      tr("Разделитель групп"),
      "",
      tr("Пустое значение задаёт неразрывный пробел. Чтобы отключить группировку, выберите ЧГ=0."),
      [...spaces, ",", ".", "'", "-"],
    ],
    ЧГ: [
      tr("Группировка"),
      "3,0",
      tr("0 отключает группы, 3 отделяет три последние цифры, 3,0 повторяет тройки, 3,2 отделяет тройку и далее пары."),
      ["0", "3", "3,0", "3,2", "2,0", "4,0"],
    ],
    ЧН: [
      tr("Представление нуля"),
      "",
      tr("Текст вместо нуля. Пустое значение показывает сам ноль."),
      ["0", "—", "Нет", "Ноль"],
    ],
    ЧО: [
      tr("Представление отрицательных чисел"),
      "1",
      tr("Код от 0 до 4 задаёт скобки или положение минуса."),
      ["(1,1)", "-1,1", "- 1,1", "1,1-", "1,1 -"].map((label, i) => [i, i + " · " + label]),
    ],
    ЧВН: [
      tr("Выводить лидирующие нули"),
      "",
      tr("Дополняет число нулями слева до указанной длины. Достаточно включить параметр."),
    ],
    ЧФ: [
      tr("Шаблон форматирования числа"),
      "Ч",
      tr("Ч или N заменяется числом. Литеральный текст можно заключить в кавычки."),
      ["Ч", "Ч руб.", "Ч %", "Ч тыс.", "$N", "N %"],
    ],
    ДФ: [
      tr("Формат даты"),
      "dd.MM.yyyy",
      tr("д/d — день, ддд/ddd и дддд/dddd — день недели. М/M — месяц, МММ/MMM и ММММ/MMMM — название месяца. к/q — квартал. г/y, гг/yy, гггг/yyyy — год. Ч/H и ч/h — часы в 24- и 12-часовом формате, м/m — минуты, с/s — секунды, вв/tt — AM/PM. Двойной символ добавляет начальный ноль. ДФ имеет приоритет над ДЛФ."),
      [
        "dd.MM.yy",
        "dd.MM.yyyy",
        "dd.MM.yyyy HH:mm:ss",
        "yyyy-MM-dd",
        "HH:mm",
        "HH:mm:ss",
        "дд.ММ.гггг",
        "д ММММ гггг 'г.'",
        "дддд, д ММММ",
        "к 'кв.' гггг",
      ],
    ],
    ДЛФ: [
      tr("Локальный формат даты"),
      "DT",
      tr("Д/D — дата, ДД/DD — длинная дата, В/T — время, ДВ/DT и ДДВ/DDT добавляют время к дате."),
      local,
    ],
    ДП: [
      tr("Представление пустой даты"),
      "Пустая дата",
      tr("Подстановка для 01.01.0001 00:00:00. Очистите дату примера, чтобы проверить."),
      ["Пустая дата", "Не указана", "—"],
    ],
    БЛ: [
      tr("Представление значения булево Ложь"),
      "Нет",
      tr("Текст для Ложь."),
      ["Нет", "Ложь", "Выключено", "Отключено", "0", "False"],
    ],
    БИ: [
      tr("Представление значения булево Истина"),
      "Да",
      tr("Текст для Истина."),
      ["Да", "Истина", "Включено", "1", "True"],
    ],
  };

  const controls = new Map();
  let dialog, text, tabs, samples, current, target;

  function createField(key) {
    const [title, fallback, hint, options] = fields[key];
    const row = document.createElement("div");
    row.className = "formatField";
    row.dataset.key = key;
    const label = document.createElement("label");
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    const code = key + " / " + aliases[key];
    label.title = code + " — " + hint;
    label.append(checkbox, title);
    row.append(label);
    const term = document.createElement("dt");
    const info = document.createElement("dd");
    term.textContent = code;
    info.textContent = title + ". " + hint;
    $("formatReference").append(term, info);
    let input;
    const update = (value) => {
      const parsed = parse(text.value);
      if (parsed.error) return;
      text.value = change(parsed, key, value);
      refresh(false);
    };
    if (key !== "ЧВН") {
      const fixed = key === "ЧО" || key === "ДЛФ";
      const box = document.createElement("div");
      box.className = "formatValue";
      input = document.createElement(fixed ? "select" : "input");
      input.setAttribute("aria-label", title);
      input.dataset.format = key;
      input.autocomplete = "off";
      input.spellcheck = false;
      if (["ЧЦ", "ЧДЦ", "ЧС"].includes(key)) {
        input.type = "number";
        input.min = key === "ЧС" ? -38 : 0;
        input.max = 38;
      }
      box.append(input);
      if (options) {
        const list = fixed ? input : document.createElement("select");
        if (!fixed) {
          list.setAttribute("aria-label", tr("Варианты — {title}", { title: (title) + "" }));
          list.add(new Option(tr("Выбрать…"), ""));
          list.options[0].disabled = true;
          const arrow = document.createElement("div");
          arrow.className = "formatDropdown";
          arrow.innerHTML = icon("chevron-down");
          arrow.append(list);
          box.append(arrow);
          list.onchange = () => {
            input.value = list.value;
            list.selectedIndex = 0;
            input.dispatchEvent(new Event("input"));
            input.focus();
          };
        }
        const languages = key === "Л" && new Intl.DisplayNames(document.documentElement.lang, { type: "language" });
        for (const item of options) {
          const [value, name] = Array.isArray(item) ? item : [item, item];
          const caption = languages
            ? value + " · " + languages.of(value.replaceAll("_", "-"))
            : name;
          list.add(new Option(caption, value));
        }
      }
      if (["ЧРГ", "ЧРД", "ЧН", "ДП"].includes(key)) {
        const clear = document.createElement("button");
        clear.innerHTML = icon("x");
        clear.title = tr("Очистить значение");
        clear.setAttribute("aria-label", tr("Очистить — {title}", { title: (title) + "" }));
        clear.onclick = () => {
          input.value = "";
          input.dispatchEvent(new Event("input"));
          input.focus();
        };
        box.append(clear);
      }
      input.oninput = () => {
        checkbox.checked = true;
        update(input.value);
      };
      row.append(box);
    }
    checkbox.onchange = () => {
      if (checkbox.checked && input && !input.value) input.value = fallback;
      update(checkbox.checked ? (input?.value ?? "") : null);
    };
    controls.set(key, { checkbox, input, row });
    return row;
  }

  function showTab(tab, sync = false) {
    current = tab.dataset.type;
    for (const item of tabs) {
      const selected = item === tab;
      item.setAttribute("aria-selected", String(selected));
      item.tabIndex = selected ? 0 : -1;
      $(item.getAttribute("aria-controls")).hidden = !selected;
      const box = item.dataset.type === "date" ? $("formatDateBox") : samples[item.dataset.type];
      box.hidden = !selected;
    }
    refresh(sync);
  }

  function message(value, warning = false) {
    $("formatMessage").textContent = value;
    $("formatMessage").classList.toggle("warning", warning);
  }

  function refresh(sync) {
    const parsed = parse(text.value);
    const v = parsed.values;
    const error = parsed.error || validate(v);
    $("formatApply").disabled = !!error;
    for (const [key, { checkbox, input, row }] of controls) {
      row.inert = !!parsed.error;
      if (sync) {
        checkbox.checked = !!v && key in v;
        const value = v?.[key] ?? "";
        if (input) input.value = key === "ДЛФ" ? value.toUpperCase() : value;
      }
      row.classList.toggle("checked", checkbox.checked);
    }
    const unknown = parsed.entries?.filter((e) => !e.key).map((e) => e.name);
    message(
      error || (unknown?.length ? tr("Без предпросмотра для {value}", { value: (unknown.join(", ")) + "" }) : ""),
      !!error,
    );
    const output = $("formatResult");
    let result = "";
    if (!error) {
      try {
        result = preview(current, samples[current].value, v);
      } catch (e) {
        message(e instanceof RangeError ? tr("Локаль недоступна для примера") : e.message, true);
      }
    }
    output.textContent = output.title = result;
  }

  function apply() {
    if (!target?.commit || $("formatApply").disabled) return;
    if (text.value !== target.initial && !target.commit(text.value)) {
      message(tr("Исходные данные изменились. Скопируйте строку и откройте конструктор заново."), true);
      return;
    }
    dialog.close();
  }

  function init() {
    dialog = $("formatDialog");
    text = $("formatText");
    tabs = [...$("formatTabs").children];
    samples = { number: $("formatNumber"), date: $("formatDate"), bool: $("formatBool") };
    for (const key of Object.keys(fields)) {
      const host = { Л: "Locale", Ч: "Numbers", Д: "Dates", Б: "Bools" }[key[0]];
      $("format" + host).append(createField(key));
    }
    for (const item of tabs) item.onclick = () => showTab(item);
    $("formatTabs").onkeydown = (e) => {
      if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
      e.preventDefault();
      const next = tabs[(tabs.indexOf(e.target) + (e.key === "ArrowLeft" ? 2 : 1)) % 3];
      next.focus();
      showTab(next);
    };
    text.oninput = () => refresh(true);
    for (const sample of Object.values(samples)) sample.oninput = () => refresh(false);
    $("formatEmptyDate").onclick = () => {
      samples.date.value = "";
      refresh(false);
      samples.date.focus();
    };
    $("formatApply").onclick = apply;
    $("formatClose").onclick = $("formatCancel").onclick = () => dialog.close();
    const help = $("formatHelpDialog");
    $("formatHelp").onclick = () => help.showModal();
    help.querySelector("button").onclick = () => help.close();
    $("formatCopy").onclick = async () => {
      try {
        await navigator.clipboard.writeText(text.value);
        message(tr("Строка скопирована"));
      } catch {
        text.focus();
        text.select();
        message(tr("Нажмите {value}, чтобы скопировать строку", { value: (ideSettings.commandKey("Ctrl+C")) + "" }));
      }
    };
    dialog.onkeydown = (e) => {
      e.stopPropagation();
      if (help.open) return;
      if (e.key === "F1") {
        e.preventDefault();
        help.showModal();
      }
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        apply();
      }
    };
    dialog.onclose = () => {
      target?.restore?.();
      target = null;
    };
  }

  function open(initial, commit, type, restore) {
    if (!dialog) init();
    if (dialog.open) return;
    target = { initial, commit, restore };
    $("formatApply").hidden = !commit;
    $("formatCancel").textContent = commit ? tr("Отмена") : tr("Закрыть");
    $("formatHeading").textContent = tr("Конструктор форматной строки") + (commit ? "" : tr(" · Только чтение"));
    text.value = initial;
    samples.number.value = "-987 654,321";
    const now = new Date();
    samples.date.value = new Date(+now - now.getTimezoneOffset() * 60000)
      .toISOString()
      .slice(0, 19);
    samples.bool.value = "true";
    const key = parse(initial).entries?.find((e) => e.key && e.key !== "Л")?.key;
    const auto = type?.startsWith("Дата") ? 1 : type === "Булево" ? 2 : 0;
    showTab(tabs[key ? { Ч: 0, Д: 1, Б: 2 }[key[0]] : auto], true);
    dialog.showModal();
    tabs.find((t) => t.dataset.type === current).focus();
  }

  function install(instance) {
    function fromEditor() {
      const model = instance.getModel();
      if (model?.getLanguageId() !== "bsl" || active?.saving) return;
      const readOnly = instance.getOption(monaco.editor.EditorOption.readOnly);
      const version = model.getVersionId();
      const captured = bslLiteral.capture(model, instance.getSelection());
      const initial =
        captured.mode === "selection" && !captured.source.includes("=") ? "" : captured.source;
      open(
        initial,
        readOnly ? null : (value) => {
          if (
            instance.getModel() !== model || active?.saving || model.getVersionId() !== version ||
            instance.getOption(monaco.editor.EditorOption.readOnly)
          ) return false;
          instance.pushUndoStop();
          const ok = instance.executeEdits("formatBuilder", [
            {
              range: captured.range,
              text: bslLiteral.quote(captured, value),
              forceMoveMarkers: true,
            },
          ]);
          instance.pushUndoStop();
          return ok;
        },
        null,
        () => instance.focus(),
      );
    }
    instance.addAction({
      id: "one-c.format",
      label: tr("Конструктор форматной строки…"),
      contextMenuGroupId: "1_modification",
      contextMenuOrder: 2,
      precondition: "editorLangId == bsl",
      keybindings: [monaco.KeyMod.CtrlCmd | monaco.KeyMod.Alt | monaco.KeyCode.KeyF],
      run: fromEditor,
    });
  }
  return { install, open };
})();
