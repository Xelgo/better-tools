// A modal owns only its working copy. The tab owns the confirmed schedule and its history.
window.scheduledJobs = (() => {
  const week = tr("Пн Вт Ср Чт Пт Сб Вс").split(" ");
  const months = tr("Январь Февраль Март Апрель Май Июнь Июль Август Сентябрь Октябрь Ноябрь Декабрь").split(" ");
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  const current = t => t.scheduleDraft ?? t.doc.schedule.value;

  function element(parent, tag, text, cls) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text) el.textContent = text;
    parent.append(el);
    return el;
  }

  function button(parent, title, run, glyph) {
    const b = element(parent, "button");
    b.type = "button";
    b.title = title;
    b.setAttribute("aria-label", title);
    if (glyph) b.innerHTML = icon(glyph);
    else b.textContent = title;
    b.onclick = run;
    return b;
  }

  function modal(id, title, subtitle) {
    const d = element(document.body, "dialog", "", "jobModal");
    d.id = id;
    d.setAttribute("aria-label", title);
    const head = element(d, "div", "", "metadataHead");
    head.innerHTML = icon("calendar-clock");
    const caption = element(head, "div");
    element(caption, "strong", title);
    element(caption, "div", subtitle, "jobHint");
    button(head, tr("Закрыть"), () => d.close(), "x");
    d.onclose = () => d.remove();
    d.showModal();
    return d;
  }

  function methodField(t, p, field) {
    const box = document.createElement("div");
    box.className = "formatProperty jobHandler";
    box.append(field);
    button(box, tr("Выбрать метод"), () => pickMethod(t, p, field), "ellipsis").disabled = field.disabled;
    button(box, tr("Перейти к обработчику"), () =>
      subscriptions.navigate(t, valueOfProp(t, p)).catch(err => status(err.message, true)), "arrow-up-right");
    return box;
  }

  async function pickMethod(t, p, field) {
    const before = valueOfProp(t, p);
    const d = modal("jobMethod", tr("Выбор метода"), tr("Экспортные процедуры серверных общих модулей"));
    const body = element(d, "div", "", "jobBody");
    const label = element(body, "label", tr("Общий модуль"));
    const modules = element(label, "select");
    modules.disabled = true;
    const search = element(body, "input");
    search.type = "search";
    search.placeholder = tr("Найти процедуру");
    search.setAttribute("aria-label", search.placeholder);
    const list = element(body, "div", tr("Загрузка модулей…"), "jobList");
    const footer = element(d, "div", "", "metadataFoot");
    button(footer, tr("Создать процедуру…"), () => {
      if (!valid()) return;
      d.close();
      subscriptions.createHandler(t, t.doc.nodes[0], p, "").catch(err => status(err.message, true));
    });
    button(footer, tr("Отмена"), () => d.close());
    const valid = () => d.open && active === t && !t.saving && field.isConnected &&
      !field.disabled && t.props.get(p.id) === p && valueOfProp(t, p) === before;
    try {
      const items = await api("job-modules", t.path);
      if (!valid()) return d.close();
      if (!items.length) {
        list.textContent = tr("В конфигурации нет серверных общих модулей.");
        return;
      }
      const initial = before.split(".").at(-2)?.toLowerCase();
      for (const item of items) modules.add(new Option(item.name, item.path, false, item.name.toLowerCase() === initial));
      modules.disabled = false;
      modules.focus();
      let request = 0;
      modules.onchange = async () => {
        const ticket = ++request;
        const item = items[modules.selectedIndex];
        list.textContent = tr("Загрузка процедур…");
        search.value = "";
        search.oninput = null;
        try {
          const methods = (await bslContext.exportsOf({path: item.path.slice(0, -4) + "/Ext/Module.bsl"}))
            .filter(m => m.procedure);
          if (!valid() || ticket !== request) return;
          search.oninput = () => {
            list.replaceChildren();
            for (const method of methods) {
              if (!normalized(method.label).includes(normalized(search.value))) continue;
              const ref = "CommonModule." + item.name + "." + method.label;
              const pick = button(list, method.label, () => {
                if (valid() && before !== ref) {
                  field.value = ref;
                  field.dispatchEvent(new Event("input"));
                }
                d.close();
              });
              pick.title = method.detail;
              pick.setAttribute("aria-pressed", String(ref === before));
              element(pick, "small", "(" + method.args + ")");
            }
            if (!list.children.length) list.textContent = tr("Экспортные процедуры не найдены");
          };
          search.oninput();
        } catch (error) {
          if (ticket === request) list.textContent = error.message;
        }
      };
      modules.onchange();
    } catch (error) {
      list.textContent = error.message;
    }
  }

  function intervalText(s) {
    const parts = [s.BeginTime || "00:00:00"];
    if (s.EndTime) parts[0] += " – " + s.EndTime;
    if (s.RepeatPeriodInDay) parts.push(tr("каждые {RepeatPeriodInDay} с", { RepeatPeriodInDay: (s.RepeatPeriodInDay) + "" }));
    if (s.RepeatPause) parts.push(tr("пауза {RepeatPause} с", { RepeatPause: (s.RepeatPause) + "" }));
    if (s.CompletionTime) parts.push(tr("завершать после {CompletionTime}", { CompletionTime: (s.CompletionTime) + "" }));
    if (s.CompletionInterval) parts.push(tr("завершать через {CompletionInterval} с", { CompletionInterval: (s.CompletionInterval) + "" }));
    return parts.join(", ");
  }

  function summary(s) {
    const calendar = [];
    const date = text => text.split("-").reverse().join(".");
    if (s.BeginDate) calendar.push(tr("с {value}", { value: (date(s.BeginDate)) + "" }));
    if (s.EndDate) calendar.push(tr("по {value}", { value: (date(s.EndDate)) + "" }));
    calendar.push(s.DaysRepeatPeriod === 0 ? tr("один день") :
      s.DaysRepeatPeriod === 1 ? tr("ежедневно") : tr("каждые {DaysRepeatPeriod} дн.", { DaysRepeatPeriod: (s.DaysRepeatPeriod) + "" }));
    if (s.WeekDays.length !== 7) calendar.push(s.WeekDays.map(n => week[n - 1]).join(", ") || tr("дни недели не выбраны"));
    if (s.WeeksPeriod > 1) calendar.push(tr("каждые {WeeksPeriod} нед.", { WeeksPeriod: (s.WeeksPeriod) + "" }));
    if (s.Months.length !== 12) calendar.push(s.Months.map(n => document.documentElement.lang === "en" ? months[n - 1] : months[n - 1].toLowerCase()).join(", ") || tr("месяцы не выбраны"));
    for (const [n, title] of [[s.DayInMonth, tr("день месяца")], [s.WeekDayInMonth, tr("день недели в месяце")]]) {
      if (n) calendar.push(n < 0 ? tr("{day}-й {title} с конца", { day: -n, title }) : tr("{day}-й {title}", { day: n, title }));
    }
    return [calendar.join(" · "), intervalText(s), ...s.DetailedDailySchedules.map(intervalText)].join("\n");
  }

  function property(t) {
    return {id: "jobScheduleField", key: "Schedule", group: tr.mark("Основные"), label: tr("Расписание"),
      kind: "schedule", value: t.doc.schedule.error || summary(current(t))};
  }

  function scheduleField(t, row, label, central) {
    const box = element(row, "div", "", "jobLaunch");
    const hint = t.doc.schedule.error || (!t.scheduleDraft && !t.doc.schedule.revision ? tr("Не задано") : summary(current(t)));
    const launch = button(box, tr("Открыть"), () => openSchedule(t));
    launch.innerHTML = icon("calendar-clock") + esc(tr("Открыть"));
    launch.disabled = !!t.doc.schedule.error;
    launch.title = hint;
    launch.id = label.htmlFor = (central ? "page-" : "prop-") + "jobScheduleField";
    row.classList.toggle("modified", !!t.scheduleDraft);
    if (central) element(box, "div", hint, "jobHint");
    row.onfocusin = row.onpointerenter = () => $("propHelp").textContent =
      t.doc.schedule.error || tr("Расписание · Периодичность и время выполнения задания");
  }

  function openSchedule(t) {
    if (t.saving) return;
    const initial = current(t);
    const s = structuredClone(initial);
    const readOnly = t.support === 0 || t.doc.nodes[0].support === 0;
    const d = modal("jobSchedule", tr("Расписание"), t.n.label + (readOnly ? tr(" · Только чтение") : ""));
    const tabs = element(d, "div", "", "jobTabs");
    tabs.setAttribute("role", "tablist");
    const body = element(d, "div", "", "jobBody");
    const panels = [];
    function activate(index) {
      panels.forEach(({tab, panel}, i) => {
        panel.hidden = i !== index;
        tab.setAttribute("aria-selected", String(i === index));
        tab.tabIndex = i === index ? 0 : -1;
      });
      panels[index].tab.focus();
    }
    function section(name) {
      const index = panels.length;
      const tab = button(tabs, name, () => activate(index));
      tab.setAttribute("role", "tab");
      const panel = element(body, "fieldset");
      panel.setAttribute("role", "tabpanel");
      panel.setAttribute("aria-label", name);
      if (readOnly && index !== 1) panel.disabled = true;
      panel.id = "jobPanel" + index;
      tab.setAttribute("aria-controls", panel.id);
      panels.push({tab, panel});
      tab.onkeydown = e => {
        if (["ArrowLeft", "ArrowRight"].includes(e.key)) {
          e.preventDefault();
          activate((index + (e.key === "ArrowLeft" ? -1 : 1) + panels.length) % panels.length);
        }
      };
      return panel;
    }

    const general = section(tr("Общее")), daily = section(tr("Дневное"));
    const weekly = section(tr("Недельное")), monthly = section(tr("Месячное"));
    const output = element(body, "output");
    const error = element(body, "div", "", "jobError");
    error.setAttribute("role", "alert");
    const help = element(body, "div", "", "jobHelp");
    help.hidden = true;
    help.textContent = tr(
      "Пустые даты не ограничивают период. Ноль дней означает выполнение в один день. Время вводится с секундами. Нулевые интервалы отключают соответствующие повторы и ограничения. Для изменения интервала выберите его в списке. В месячном расписании 0 снимает условие, 1 с конца означает последний день."
    );
    const footer = element(d, "div", "", "metadataFoot");
    const helpButton = button(footer, tr("Справка"), () => {
      help.hidden = !help.hidden;
      helpButton.setAttribute("aria-expanded", String(!help.hidden));
    });
    helpButton.setAttribute("aria-expanded", "false");
    function refresh() {
      error.textContent = "";
      output.textContent = summary(s);
    }
    function check(container) {
      const invalid = container.querySelector("input:invalid");
      if (!invalid) return true;
      activate(panels.findIndex(p => p.panel.contains(invalid)));
      invalid.focus();
      invalid.reportValidity();
      return false;
    }
    function confirm() {
      if (!check(body)) return;
      if (s.EndDate && s.BeginDate > s.EndDate) {
        activate(0);
        error.textContent = tr("Дата окончания раньше даты начала");
        general.querySelector('[name="EndDate"]').focus();
        return;
      }
      if (active !== t || t.saving || current(t) !== initial) {
        error.textContent = tr("Задание изменилось. Откройте расписание заново.");
        return;
      }
      if (!same(s, initial)) {
        const after = same(s, t.doc.schedule.value) ? null : s;
        t.history.push({schedule: true, ref: t.ref, page: t.objectPage, before: t.scheduleDraft, after});
        t.redo = [];
        t.scheduleDraft = after;
        mark(t);
        paintDocument(t);
      }
      d.close();
    }
    if (!readOnly) button(footer, tr("ОК"), confirm).className = "jobOK";
    button(footer, readOnly ? tr("Закрыть") : tr("Отмена"), () => d.close());

    function input(parent, key, caption, type, unit = "", target = s, changed = refresh, limit = 2147483647) {
      const line = element(parent, "div", "", "jobLine");
      const label = element(line, "label", caption);
      const field = element(line, "input");
      field.type = type;
      field.name = key;
      field.id = label.htmlFor = "job" + key;
      field.value = target[key];
      if (type === "number") {
        field.min = 0;
        field.max = limit;
        field.required = true;
        if (unit) element(line, "span", unit);
      } else {
        if (type === "time") field.step = 1;
        else field.max = "9999-12-31";
        button(line, tr("Очистить поле «{caption}»", { caption: (caption) + "" }), () => {
          field.value = "";
          field.oninput();
          field.focus();
        }, "x");
      }
      field.oninput = () => {
        if (!field.validity.valid) return;
        const value = field.value;
        target[key] = type === "number" ? Number(value) : type === "time" && value.length === 5 ? value + ":00" : value;
        changed();
      };
      return line;
    }

    input(general, "BeginDate", tr("Дата начала"), "date");
    input(general, "EndDate", tr("Дата окончания"), "date");
    input(general, "DaysRepeatPeriod", tr("Повторять каждые"), "number", tr("дн."));
    element(general, "p", tr("Укажите 0 для выполнения в один день или 1 для ежедневного запуска."), "jobHint");

    const editor = element(daily, "div", "", "jobTimes");
    const tools = element(daily, "div", "", "jobTools");
    element(tools, "strong", tr("Детальное расписание дня"));
    const details = s.DetailedDailySchedules;
    const list = element(daily, "div", "", "jobList");
    let selected = s;
    const add = button(tools, tr("Добавить интервал"), () => {
      if (!check(editor)) return;
      const item = {BeginTime: "", EndTime: "", CompletionTime: "", RepeatPeriodInDay: 0,
        RepeatPause: 0, CompletionInterval: 0, index: null};
      details.push(item);
      select(item);
      list.scrollTop = list.scrollHeight;
      editor.querySelector("input").focus();
    }, "plus");
    add.disabled = readOnly;
    const remove = button(tools, tr("Удалить интервал"), () => {
      const i = details.indexOf(selected);
      if (i < 0) return;
      details.splice(i, 1);
      select(details[i] || details[i - 1] || s);
    }, "trash-2");
    function select(item) {
      selected = item;
      remove.disabled = readOnly || item === s;
      list.replaceChildren();
      editor.replaceChildren();
      let selectedLabel;
      for (const [i, row] of [s, ...details].entries()) {
        const title = i ? tr("Интервал {i}", { i: (i) + "" }) : tr("Основное");
        const b = button(list, title, () => { if (check(editor)) select(row); });
        b.setAttribute("aria-pressed", String(row === item));
        const text = element(b, "small", intervalText(row));
        if (row === item) selectedLabel = text;
      }
      const update = () => {
        selectedLabel.textContent = intervalText(item);
        refresh();
      };
      for (const [timeKey, timeLabel, countKey, countLabel] of [
        ["BeginTime", tr("Время начала"), "RepeatPeriodInDay", tr("Повторять через")],
        ["EndTime", tr("Время окончания"), "RepeatPause", tr("Повторять с паузой")],
        ["CompletionTime", tr("Завершать после"), "CompletionInterval", tr("Завершать через")],
      ]) {
        input(editor, timeKey, timeLabel, "time", "", item, update);
        input(editor, countKey, countLabel, "number", tr("с"), item, update);
      }
      if (readOnly) for (const el of editor.querySelectorAll("input,button")) el.disabled = true;
      refresh();
    }
    select(s);

    function checks(panel, key, caption, labels) {
      const top = element(panel, "div", "", "jobTools");
      element(top, "strong", caption);
      const group = element(panel, "div", "", "jobChecks " + key);
      const boxes = labels.map((text, i) => {
        const label = element(group, "label");
        const field = element(label, "input");
        field.type = "checkbox";
        field.checked = s[key].includes(i + 1);
        field.onchange = update;
        label.append(text);
        return field;
      });
      function update() {
        s[key] = boxes.flatMap((box, i) => box.checked ? [i + 1] : []);
        refresh();
      }
      function preset(title, count) {
        button(top, title, () => {
          boxes.forEach((box, i) => box.checked = i < count);
          update();
        });
      }
      preset(tr("Все"), labels.length);
      if (key === "WeekDays") preset(tr("Будни"), 5);
      preset(tr("Снять все"), 0);
    }
    checks(weekly, "WeekDays", tr("Дни недели"), week);
    input(weekly, "WeeksPeriod", tr("Повторять каждые"), "number", tr("нед."));
    checks(monthly, "Months", tr("Месяцы"), months);
    for (const [key, caption, max] of [["DayInMonth", tr("День месяца"), 31], ["WeekDayInMonth", tr("День недели в месяце"), 5]]) {
      const magnitude = {[key]: Math.abs(s[key])};
      const update = () => {
        s[key] = magnitude[key] * Number(direction.value);
        refresh();
      };
      const line = input(monthly, key, caption, "number", "", magnitude, update, max);
      const direction = element(line, "select");
      direction.name = key + "From";
      direction.setAttribute("aria-label", tr("{caption} · Отсчёт", { caption: (caption) + "" }));
      direction.add(new Option(tr("С начала"), "1"));
      direction.add(new Option(tr("С конца"), "-1"));
      direction.value = s[key] < 0 ? "-1" : "1";
      direction.onchange = update;
    }
    activate(0);
  }

  return {property, scheduleField, methodField, openSchedule};
})();
