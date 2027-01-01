// One role per document. Missing entries are different from explicit false values.
window.roleEditor = (() => {
  const labels = {
    Read: tr("Чтение"),
    Insert: tr("Добавление"),
    Update: tr("Изменение", {}, "right"),
    Delete: tr("Удаление"),
    View: tr("Просмотр"),
    Edit: tr("Редактирование", {}, "right"),
    Use: tr("Использование"),
    InputByString: tr("Ввод по строке"),
    Posting: tr("Проведение"),
    UndoPosting: tr("Отмена проведения"),
    TotalsControl: tr("Управление итогами"),
    Get: tr("Получение"),
    Set: tr("Установка"),
    Execute: tr("Выполнение", {}, "right"),
    Start: tr("Старт"),
    InteractiveInsert: tr("Интерактивное добавление"),
    InteractiveDelete: tr("Интерактивное удаление"),
    InteractiveSetDeletionMark: tr("Пометка удаления"),
    InteractiveClearDeletionMark: tr("Снятие пометки удаления"),
    InteractiveDeleteMarked: tr("Удаление помеченных"),
    InteractivePosting: tr("Интерактивное проведение"),
    InteractivePostingRegular: tr("Неоперативное проведение"),
    InteractiveUndoPosting: tr("Интерактивная отмена проведения"),
    InteractiveChangeOfPosted: tr("Изменение проведённых"),
    InteractiveActivate: tr("Интерактивная активизация"),
    InteractiveExecute: tr("Интерактивное выполнение"),
    InteractiveStart: tr("Интерактивный старт"),
    ReadDataHistory: tr("Чтение истории данных"),
    UpdateDataHistory: tr("Изменение истории данных"),
    UpdateDataHistorySettings: tr("Настройки истории данных"),
    UpdateDataHistoryVersionComment: tr("Изменение комментария версии"),
    ViewDataHistory: tr("Просмотр истории данных"),
    EditDataHistoryVersionComment: tr("Редактирование комментария версии"),
    SwitchToDataHistoryVersion: tr("Переход на версию"),
    ReadDataHistoryOfMissingData: tr("Чтение истории отсутствующих данных"),
    UpdateDataHistoryOfMissingData: tr("Изменение истории отсутствующих данных"),
    Administration: tr("Администрирование"),
    DataAdministration: tr("Администрирование данных"),
    UpdateDataBaseConfiguration: tr("Обновление конфигурации базы"),
    ConfigurationExtensionsAdministration: tr("Администрирование расширений"),
    ActiveUsers: tr("Активные пользователи"),
    EventLog: tr("Журнал регистрации"),
    ExclusiveMode: tr("Монопольный режим"),
    ThinClient: tr("Тонкий клиент"),
    ThickClient: tr("Толстый клиент"),
    WebClient: tr("Веб-клиент"),
    MobileClient: tr("Мобильный клиент"),
    ExternalConnection: tr("Внешнее соединение"),
    Automation: tr("Автоматизация"),
    Output: tr("Вывод"),
    SaveUserData: tr("Сохранение данных пользователя"),
    TechnicalSpecialistMode: tr("Режим технического специалиста"),
    InteractiveOpenExtDataProcessors: tr("Открытие внешних обработок"),
    InteractiveOpenExtReports: tr("Открытие внешних отчётов"),
    AnalyticsSystemClient: tr("Клиент системы аналитики"),
    CollaborationSystemInfoBaseRegistration: tr("Регистрация базы в системе взаимодействия"),
    MainWindowModeNormal: tr("Обычный режим окна"),
    MainWindowModeWorkplace: tr("Рабочее место"),
    MainWindowModeEmbeddedWorkplace: tr("Встроенное рабочее место"),
    MainWindowModeFullscreenWorkplace: tr("Полноэкранное рабочее место"),
    MainWindowModeKiosk: tr("Киоск"),
    ExclusiveModeTerminationAtSessionStart: tr("Завершение монопольного режима при начале сеанса"),
    setForNewObjects: tr("Устанавливать права для новых объектов"),
    setForAttributesByDefault: tr("Устанавливать права для реквизитов и табличных частей по умолчанию"),
    independentRightsOfChildObjects: tr("Независимые права подчинённых объектов"),
  };
  const label = (r) =>
    Object.hasOwn(labels, r)
      ? labels[r]
      : r.endsWith("PredefinedData")
        ? tr("{value} предопределённых данных", { value: (labels[r.slice(0, -14)]) + "" })
        : r;
  const columns = ["Read", "Insert", "Update", "Delete", "View", "Edit", "Posting", "Use"];
  const size = 80;
  const split = (k) => k.split(".");
  const kind = (k) => split(k).at(-2);
  const root = (k) => split(k).slice(0, 2).join(".");
  const name = (k) =>
    split(k)
      .filter((_, i) => i % 2)
      .join(" › ");
  const title = (t, k) => t.rights.labels[k] || k;
  const choices = (t, k) => [
    ...new Set([...(t.rights.types[kind(k)] || []), ...Object.keys(t.rights.assigned[k] || {})]),
  ];
  const value = (t, id) => (Object.hasOwn(t.changes, id) ? t.changes[id] : (t.initial.get(id) ?? null));
  const locked = (t) => !t.support || t.saving;
  function prepare(t, data) {
    const r = (t.rights = data.rights);
    t.n.exists = data.exists;
    Object.assign(t, {
      revision: data.revision,
      support: data.support,
      supportId: data.supportId,
      changes: {},
      history: [],
      redo: [],
      initial: new Map(),
    });
    for (const [key, obj] of Object.entries(r.assigned))
      for (const [right, v] of Object.entries(obj)) t.initial.set(key + "/" + right, v);
    for (const [key, v] of Object.entries(r.flags)) t.initial.set("@" + key, v);
    for (const c of r.conditions) t.initial.set(c.id, c.text);
    t.roleView ??= {
      query: "",
      filter: "",
      type: "",
      page: 0,
      selected: "",
      expanded: new Set(),
      fields: new Map(),
    };
    for (const k of Object.keys(r.assigned)) t.initial.set(k + "/", true);
    if (active === t) $("raw").hidden = !data.exists;
  }
  function apply(t, delta, reveal = false) {
    if (locked(t) || active !== t) return;
    const before = t.changes,
      next = { ...before };
    for (const [id, v] of Object.entries(delta)) {
      if ((t.initial.get(id) ?? null) === v) delete next[id];
      else next[id] = v;
    }
    if (JSON.stringify(next) === JSON.stringify(before)) return;
    t.history.push(before);
    t.redo = [];
    t.changes = next;
    mark(t);
    refresh(t, reveal);
  }
  function history(t, redo) {
    const stack = redo ? t.redo : t.history;
    if (!stack.length) return;
    (redo ? t.history : t.redo).push(t.changes);
    t.changes = stack.pop();
    mark(t);
    refresh(t);
  }
  function dependentChanges(deps, current, right, v) {
    const delta = {};
    const change = (r, state) => {
      if (Object.hasOwn(delta, r)) return;
      delta[r] = state;
      if (state) for (const base of deps[r] || []) change(base, true);
      else
        for (const [other, bases] of Object.entries(deps))
          if (bases.includes(r) && current(other) === true) change(other, false);
    };
    change(right, v);
    return delta;
  }
  function setRight(t, key, right, v) {
    const changed = dependentChanges(t.rights.deps, r => value(t, key + "/" + r), right, v);
    const delta = Object.fromEntries(Object.entries(changed).map(([r, state]) => [key + "/" + r, state]));
    t.roleView.selected = key;
    apply(t, delta);
    if (Object.keys(delta).length > 1)
      status(
        tr("Изменены связанные права · {value}",
          { value: (Object.keys(delta)
            .map((id) => label(id.split("/")[1]))
            .join(", ")) + "" }),
      );
  }
  function box(t, key, r) {
    const id = key + "/" + r,
      v = value(t, id);
    const state = v === null ? tr("Не задано") : v ? tr("Разрешено") : tr("Запрещено");
    return (
      '<input type="checkbox" data-right="' +
      esc(r) +
      '" title="' +
      esc(label(r) + " · " + state) +
      '" aria-label="' +
      esc(label(r) + " · " + name(key)) +
      '" ' +
      (v === true ? "checked " : "") +
      (!t.support ? "disabled " : "") +
      'class="' +
      (v === false ? "roleDenied " : "") +
      (Object.hasOwn(t.changes, id) ? "roleChanged" : "") +
      '">'
    );
  }
  function conditions(t, items) {
    const d = $("roleDialog"),
      select = $("roleCondition"),
      area = $("roleCode");
    const values = items.map((c) => value(t, c.id));
    select.replaceChildren(...items.map((c, i) => new Option(c.key ? label(c.title) : c.title, String(i))));
    const load = () => (area.value = values[+select.value]);
    area.oninput = () => (values[+select.value] = area.value);
    select.onchange = load;
    load();
    area.readOnly = locked(t);
    $("roleApply").hidden = locked(t);
    $("roleApply").onclick = () => {
      if (values.some((s) => !s.trim()))
        return ($("roleError").textContent = tr("Условие не может быть пустым"));
      d.close();
      apply(t, Object.fromEntries(items.map((c, i) => [c.id, values[i]])));
    };
    $("roleError").textContent = "";
    $("roleCancel").onclick = () => d.close();
    d.showModal();
  }
  // The project catalogue belongs to the picker. Only a role entry or one of
  // its children can contribute a root to the matrix.
  function members(t) {
    const rows = new Map();
    for (const key of Object.keys(t.rights.assigned)) {
      const owner = root(key);
      if (!rows.has(owner)) rows.set(owner, []);
      if (owner !== key) rows.get(owner).push(key);
    }
    for (const [id, state] of Object.entries(t.changes)) {
      if (!id.endsWith("/")) continue;
      const key = id.slice(0, -1);
      if (state) rows.set(key, []);
      else rows.delete(key);
    }
    return rows;
  }
  function showPicker(t, suggested = "") {
    if (locked(t)) return;
    const v = t.roleView,
      dialog = $("rolePicker"),
      input = $("roleFind"),
      type = $("rolePickType"),
      list = $("roleList"),
      add = $("roleInsert");
    const used = members(t);
    const available = t.rights.objects.filter((k) => !used.has(k));
    type.replaceChildren(new Option(tr("Все виды"), ""));
    for (const k of [...new Set(available.map(kind))].sort((a, b) =>
      title(t, a).localeCompare(title(t, b), "ru"),
    ))
      type.add(new Option(title(t, k), k));
    input.value = suggested ? name(suggested) : "";
    type.value = suggested ? kind(suggested) : "";
    function filterList() {
      const q = normalized(input.value);
      list.replaceChildren();
      const choices = available.filter(
        (k) =>
          (!type.value || kind(k) === type.value) &&
          (!q || normalized(k + " " + title(t, kind(k))).includes(q)),
      );
      const fragment = document.createDocumentFragment();
      for (const k of choices)
        fragment.append(new Option(title(t, kind(k)) + "." + name(k), k, false, k === suggested));
      list.append(fragment);
      add.disabled = !list.selectedOptions.length;
      $("roleFound").textContent = choices.length
        ? tr("Найдено · {length}", { length: (choices.length) + "" })
        : tr("Нет доступных объектов");
    }
    input.oninput = type.onchange = filterList;
    list.onchange = () => (add.disabled = !list.selectedOptions.length);
    $("roleDismiss").onclick = () => dialog.close();
    list.ondblclick = () => add.click();
    add.onclick = () => {
      const keys = [...list.selectedOptions].map((o) => o.value);
      if (!keys.length) return;
      dialog.close();
      Object.assign(v, { selected: keys[0], query: "", filter: "", type: "", page: 0 });
      $("roleType").value = $("roleFilter").value = $("roleSearch").value = "";
      apply(t, Object.fromEntries(keys.map((k) => [k + "/", true])), true);
    };
    filterList();
    dialog.showModal();
    input.select();
  }
  function removeObject(t) {
    const key = root(t.roleView.selected);
    if (!key || locked(t)) return;
    const children = members(t).get(key);
    if (children?.length || t.rights.conditions.some((c) => c.key === key))
      return status(tr("У объекта есть ограничения или права подчинённых данных. Они сохранены."), true);
    const delta = { [key + "/"]: null };
    for (const id of Object.keys(t.changes))
      if (id.startsWith(key + "/") || id.startsWith(key + "."))
        delta[id] = id === key + "/" ? null : (t.initial.get(id) ?? null);
    apply(t, delta);
  }

  const expandable = new Set(
    "Catalog Document DataProcessor Report InformationRegister AccumulationRegister AccountingRegister CalculationRegister ChartOfAccounts ChartOfCharacteristicTypes ChartOfCalculationTypes ExchangePlan BusinessProcess Task WebService HTTPService IntegrationService DocumentJournal Subsystem".split(
      " ",
    ),
  );
  async function toggleFields(t, key) {
    const v = t.roleView;
    if (v.expanded.delete(key)) {
      v.selected = key;
      refresh(t);
      return;
    }
    const obj = projects.objects(kind(key), projects.forPath(t.path)).find((n) => n.label === name(key));
    if (obj && !v.fields.has(key)) {
      try {
        v.fields.set(key, await api("rights-fields", obj.path));
      } catch (e) {
        status(e.message, true);
      }
    }
    if (active !== t || !members(t).has(key)) return;
    v.expanded.add(key);
    v.selected = key;
    refresh(t);
    if (!v.fields.get(key)?.length && !members(t).get(key).length)
      status(tr("Нет дополнительных полей в описании объекта"));
  }
  function inspector(t) {
    const v = t.roleView,
      k = v.selected,
      host = $("roleInspector");
    $("roleRemove").disabled = !k || k !== root(k) || !t.support;
    if (!k) {
      host.innerHTML = `<div class="roleTitle">${esc(tr("Выберите объект в таблице"))}</div>`;
      window.bindRolePanels(host.firstElementChild);
      return;
    }
    const rules = t.rights.conditions.filter((c) => c.key === k);
    const canExpand = k === root(k) && expandable.has(kind(k));
    const scroll = host.dataset.key === k ? host.scrollTop : 0;
    host.dataset.key = k;
    host.innerHTML =
      '<div class="roleTitle"><small>' +
      esc(title(t, kind(k))) +
      "</small><strong>" +
      esc(name(k)) +
      "</strong></div>" +
      (canExpand
        ? '<button id="roleFields">' +
          icon(v.expanded.has(k) ? "chevron-up" : "list-tree") +
          (v.expanded.has(k) ? tr("Свернуть поля") : tr("Показать поля и команды")) +
          "</button>"
        : "") +
      (rules.length
        ? '<button id="roleRls">' + icon("shield") + esc(tr("Ограничения записей · {count}", { count: rules.length })) + "</button>"
        : "") +
      `<h4>${esc(tr("Права объекта"))}</h4>`;
    window.bindRolePanels(host.firstElementChild);
    if (canExpand) $("roleFields").onclick = () => toggleFields(t, k);
    if (rules.length) $("roleRls").onclick = () => conditions(t, rules);
    for (const r of choices(t, k)) {
      const line = document.createElement("div"),
        id = k + "/" + r;
      const explicit = value(t, id) !== null;
      line.innerHTML = "<label>" + box(t, k, r) + "<span>" + esc(label(r)) + "</span></label>";
      if (rules.some((c) => c.title === r)) line.insertAdjacentHTML("beforeend", "<small>RLS</small>");
      else if (explicit && t.support) {
        const reset = document.createElement("button");
        reset.title = tr("Не задано · убрать явное значение");
        reset.innerHTML = icon("rotate-ccw");
        reset.onclick = () => setRight(t, k, r, null);
        line.append(reset);
      }
      if (!explicit && t.support) {
        const deny = document.createElement("button");
        deny.title = tr("Явно запретить");
        deny.innerHTML = icon("minus");
        deny.onclick = () => setRight(t, k, r, false);
        line.append(deny);
      }
      line.querySelector("input").onchange = (e) => setRight(t, k, r, e.target.checked);
      host.append(line);
    }
    if (!choices(t, k).length) objectNote(host, tr("Выберите вложенный объект"));
    host.scrollTop = scroll;
  }

  const glyphs = {
    Read: "book-open",
    Insert: "circle-plus",
    Update: "pencil",
    Delete: "trash-2",
    View: "eye",
    Edit: "square-pen",
    InputByString: "text-cursor-input",
    Use: "play",
    Posting: "file-check",
    UndoPosting: "file-x",
    TotalsControl: "sigma",
    InteractiveInsert: "file-plus",
    InteractiveDelete: "file-minus",
    InteractiveSetDeletionMark: "bookmark-minus",
    InteractiveClearDeletionMark: "bookmark-check",
    InteractiveDeleteMarked: "circle-x",
    InteractivePosting: "check-check",
    InteractivePostingRegular: "calendar-check",
    InteractiveUndoPosting: "undo",
    InteractiveChangeOfPosted: "file-pen",
    ReadDataHistory: "history",
    UpdateDataHistory: "rotate-cw",
    ViewDataHistory: "scan-eye",
    SwitchToDataHistoryVersion: "git-branch",
    UpdateDataHistorySettings: "settings",
    UpdateDataHistoryVersionComment: "message-square",
    EditDataHistoryVersionComment: "message-square-text",
    InteractiveDeletePredefinedData: "database-zap",
    InteractiveSetDeletionMarkPredefinedData: "database-backup",
    InteractiveClearDeletionMarkPredefinedData: "database",
    InteractiveDeleteMarkedPredefinedData: "archive-x",
    ReadDataHistoryOfMissingData: "archive",
    UpdateDataHistoryOfMissingData: "archive-restore",
    Start: "flag",
    Execute: "list-checks",
    InteractiveExecute: "check",
    InteractiveStart: "flag-triangle-right",
    InteractiveActivate: "mouse-pointer-click",
    Get: "download",
    Set: "upload",
    Administration: "shield",
    DataAdministration: "database",
    UpdateDataBaseConfiguration: "refresh-cw",
    ConfigurationExtensionsAdministration: "puzzle",
    ActiveUsers: "users",
    EventLog: "logs",
    ExclusiveMode: "lock",
    ThinClient: "monitor",
    ThickClient: "monitor-cog",
    WebClient: "globe",
    MobileClient: "smartphone",
    ExternalConnection: "plug",
    Automation: "bot",
    Output: "printer",
    SaveUserData: "save",
    TechnicalSpecialistMode: "wrench",
    InteractiveOpenExtDataProcessors: "folder-open",
    InteractiveOpenExtReports: "file-chart-column",
    AnalyticsSystemClient: "chart-column",
    CollaborationSystemInfoBaseRegistration: "messages-square",
    MainWindowModeNormal: "app-window",
    MainWindowModeWorkplace: "panels-top-left",
    MainWindowModeEmbeddedWorkplace: "panel-left",
    MainWindowModeFullscreenWorkplace: "maximize",
    MainWindowModeKiosk: "store",
  };
  function refresh(t, reveal = false) {
    if (active !== t) return;
    const v = t.roleView,
      r = t.rights,
      q = normalized(v.query),
      objects = members(t);
    const dirty = new Set(
      Object.keys(t.changes)
        .filter((id) => id.includes("/"))
        .map((id) => id.split("/")[0]),
    );
    for (const c of r.conditions) if (c.key && Object.hasOwn(t.changes, c.id)) dirty.add(c.key);
    const marked = new Set(r.conditions.filter((c) => c.key).map((c) => c.key));
    const touched = new Set([...dirty].map(root)),
      restricted = new Set([...marked].map(root));
    const types = new Set([...objects.keys()].map(kind));
    if (!types.has(v.type)) v.type = "";
    const type = $("roleType");
    type.replaceChildren(new Option(tr("Все виды"), ""));
    for (const k of [...types].sort((a, b) => title(t, a).localeCompare(title(t, b), "ru")))
      type.add(new Option(title(t, k), k));
    type.value = v.type;
    const matches = (k) => !q || normalized(k + " " + name(k) + " " + title(t, kind(k))).includes(q);
    const list = [...objects.keys()]
      .filter(
        (k) =>
          (!v.type || kind(k) === v.type) &&
          (matches(k) || objects.get(k).some(matches)) &&
          (v.filter !== "dirty" || touched.has(k)) &&
          (v.filter !== "rls" || restricted.has(k)),
      )
      .sort((a, b) => a.localeCompare(b, "ru"));
    if (reveal && list.includes(root(v.selected)))
      v.page = Math.floor(list.indexOf(root(v.selected)) / size);
    const pages = Math.max(1, Math.ceil(list.length / size));
    v.page = Math.min(pages - 1, Math.max(0, v.page));
    const chunk = list.slice(v.page * size, (v.page + 1) * size);
    const rows = [];
    const groups = new Map();
    const add = (k, depth, children, caption) => {
      const groupId = k + "#" + depth;
      const open = v.expanded.has(k) || (q && children.some(matches) && !matches(k));
      rows.push({
        k,
        depth,
        caption,
        open,
        branch: children.length > 0 || (!depth && expandable.has(kind(k))),
        rights: choices(t, k),
      });
      if (!open) return;
      const subgroups = new Map();
      for (const child of children) {
        const parts = split(child),
          index = split(k).length;
        const type = parts[index];
        const id = parts.slice(0, index + 2).join(".");
        if (!subgroups.has(type)) subgroups.set(type, new Map());
        const nodes = subgroups.get(type);
        if (!nodes.has(id)) nodes.set(id, []);
        if (child !== id) nodes.get(id).push(child);
      }
      for (const [type, nodes] of subgroups) {
        const id = groupId + ":" + type,
          keys = [...nodes.keys()];
        const expanded =
          v.expanded.has(id) ||
          (q && !matches(k) && keys.some((key) => matches(key) || nodes.get(key).some(matches)));
        groups.set(id, keys);
        rows.push({
          k: id,
          depth: depth + 1,
          caption: title(t, type),
          group: type,
          branch: true,
          open: expanded,
          rights: r.types[type] || [],
        });
        if (expanded) for (const key of keys) add(key, depth + 2, nodes.get(key), split(key).at(-1));
      }
    };
    for (const k of chunk) {
      const children = new Set([...objects.get(k), ...(v.fields.get(k) || [])]);
      add(k, 0, [...children], kind(k) === "Configuration" ? name(k) : title(t, kind(k)) + "." + name(k));
    }
    if (!rows.some((row) => row.k === v.selected)) v.selected = chunk[0] || "";
    const columnSet = new Set(columns);
    for (const row of rows) for (const key of row.rights) columnSet.add(key);
    const cols = [...columnSet];
    $("roleHead").innerHTML =
      `<th>${esc(tr("Объект"))}</th>` +
      cols
        .map(
          (c) =>
            '<th title="' +
            esc(label(c)) +
            '" aria-label="' +
            esc(label(c)) +
            '">' +
            (glyphs[c]
              ? icon(glyphs[c])
              : esc(
                  label(c)
                    .split(" ")
                    .map((w) => w[0])
                    .join("")
                    .slice(0, 3),
                )) +
            "</th>",
        )
        .join("");
    columnWidths.table($("roleGrid"));
    const body = $("roleRows");
    body.innerHTML = rows
      .map(({ k, caption, rights, branch, group, open, depth }) => {
        const control = branch
          ? '<button class="roleArrow" data-expand="' +
            esc(k) +
            '" aria-expanded="' +
            !!open +
            '" title="' +
            (open ? tr("Свернуть") : tr("Раскрыть")) +
            '">' +
            icon(open ? "chevron-down" : "chevron-right") +
            "</button>"
          : "<i></i>";
        const text =
          '<button class="roleName" title="' +
          esc(caption) +
          '">' +
          nodeIcon(group || kind(k)) +
          "<span>" +
          esc(caption) +
          "</span>" +
          ((depth ? dirty : touched).has(k) ? "<b>●</b>" : "") +
          ((depth ? marked : restricted).has(k) ? "<small>RLS</small>" : "") +
          "</button>";
        return (
          "<tr " +
          (group ? "data-group" : "data-key") +
          '="' +
          esc(k) +
          '" aria-selected="' +
          (v.selected === k) +
          '"><td><div style="padding-left:' +
          depth * 13 +
          'px">' +
          control +
          text +
          "</div></td>" +
          cols
            .map((c) => {
              if (!rights.includes(c)) return "<td></td>";
              if (!group) return "<td>" + box(t, k, c) + "</td>";
              const keys = groups.get(k),
                count = keys.filter((key) => value(t, key + "/" + c) === true).length;
              return (
                '<td><input type="checkbox" data-bulk="' +
                esc(c) +
                '" title="' +
                esc(label(c) + " · " + caption) +
                '" ' +
                (count === keys.length ? "checked" : count ? "data-mixed" : "") +
                (!t.support ? " disabled" : "") +
                "></td>"
              );
            })
            .join("") +
          "</tr>"
        );
      })
      .join("");
    for (const b of body.querySelectorAll("[data-mixed]")) b.indeterminate = true;
    if (!rows.length)
      body.innerHTML =
        '<tr><td class="roleEmpty" colspan="' +
        (cols.length + 1) +
        '">' +
        (objects.size
          ? tr("Нет объектов для выбранного отбора")
          : t.support
            ? tr("В роли нет объектов. Нажмите «Добавить».")
            : tr("В роли нет объектов")) +
        "</td></tr>";
    body.onclick = (e) => {
      if (e.target.matches("input")) return;
      const row = e.target.closest("tr"),
        key = row?.dataset.key || row?.dataset.group;
      if (!key) return;
      if (row.dataset.group || e.target.closest("[data-expand]")) {
        if (!row.dataset.group && key === root(key)) return toggleFields(t, key);
        if (!v.expanded.delete(key)) v.expanded.add(key);
        refresh(t);
        return;
      }
      v.selected = key;
      body.querySelector("[aria-selected=true]")?.setAttribute("aria-selected", "false");
      row.setAttribute("aria-selected", "true");
      inspector(t);
    };
    body.onchange = (e) => {
      const { bulk, right } = e.target.dataset,
        row = e.target.closest("tr").dataset;
      if (bulk)
        apply(t, Object.fromEntries(groups.get(row.group).map((k) => [k + "/" + bulk, e.target.checked])));
      else setRight(t, row.key, right, e.target.checked);
    };
    $("roleCount").textContent =
      tr(
        "Объекты · {value}{value2}", { value: (list.length.toLocaleString(document.documentElement.lang)) + "", value2: (pages > 1 ? "   " + (v.page + 1) + " / " + pages : "") + "" }
      );
    $("rolePrev").disabled = !v.page;
    $("roleNext").disabled = v.page + 1 >= pages;
    for (const input of $("roleFlags").querySelectorAll("input"))
      input.checked = value(t, input.dataset.flag);
    inspector(t);
    if (reveal) body.querySelector("[aria-selected=true]")?.scrollIntoView({ block: "nearest" });
  }
  function render(t) {
    const r = t.rights,
      v = t.roleView,
      host = $("rights");
    const templates = r.conditions.filter((c) => !c.key);
    host.inert = !!t.saving;
    host.innerHTML =
      `<div class="roleBar"><strong>${esc(tr("Объекты"))}</strong><button id="roleAdd">` +
      icon("circle-plus") +
      `${esc(tr("Добавить"))}</button><button id="roleRemove" title="${esc(tr("Убрать объект из роли"))}">` +
      icon("x") +
      "</button><label>" +
      icon("search") +
      `<input type="search" placeholder="${esc(tr("Найти объект"))}" id="roleSearch" aria-label="${esc(tr("Найти объект прав"))}"></label>` +
      `<select id="roleType" aria-label="${esc(tr("Вид объекта"))}"><option value="">${esc(tr("Все виды"))}</option></select>` +
      `<select id="roleFilter" aria-label="${esc(tr("Отбор"))}"><option value="">${esc(tr("Объекты роли"))}</option><option value="dirty">${esc(tr("Изменённые права"))}</option><option value="rls">${esc(tr("С ограничениями"))}</option></select>` +
      '<button id="roleProperties">' +
      icon("settings-2") +
      `${esc(tr("Свойства роли"))}</button></div>` +
      '<div class="roleMain"><div id="roleGrid"><table><thead><tr id="roleHead"></tr></thead><tbody id="roleRows"></tbody></table></div>' +
      `<div id="roleDivider" class="fieldsHandle" aria-label="${esc(tr("Ширина матрицы прав"))}"></div>` +
      '<section id="roleInspector"></section></div>' +
      `<div class="roleBar roleFooter"><button id="rolePrev" title="${esc(tr("Назад"))}">` +
      icon("chevron-left") +
      `</button><span id="roleCount"></span><button id="roleNext" title="${esc(tr("Вперёд"))}">` +
      icon("chevron-right") +
      `</button><span class="roleLegend">${esc(tr("Пусто — не задано · минус — запрещено"))}</span>` +
      '<button id="roleTemplates">' +
      icon("file-text") +
      esc(tr("Шаблоны RLS · {count}", { count: templates.length })) +
      "</button></div>" +
      '<div id="roleFlags"></div>' +
      `<dialog id="rolePicker"><strong>${esc(tr("Добавить объекты в роль"))}</strong><div class="roleBar"><input type="search" id="roleFind" placeholder="${esc(tr("Найти объект"))}" aria-label="${esc(tr("Поиск в конфигурации"))}"><select id="rolePickType" aria-label="${esc(tr("Вид метаданных"))}"></select></div><select id="roleList" multiple size="13" aria-label="${esc(tr("Объекты конфигурации"))}"></select><div class="roleBar"><span id="roleFound"></span><button id="roleDismiss">${esc(tr("Отмена"))}</button><button id="roleInsert">${esc(tr("Добавить"))}</button></div></dialog>` +
      `<dialog id="roleDialog"><strong>${esc(tr("Ограничения доступа к записям"))}</strong><select id="roleCondition"></select><textarea id="roleCode" spellcheck="false"></textarea><div class="roleBar"><span id="roleError"></span><button id="roleCancel">${esc(tr("Закрыть"))}</button><button id="roleApply">${esc(tr("Применить к черновику"))}</button></div></dialog>`;
    window.bindRolePanels();
    if (!t.support) {
      const note = document.createElement("div");
      note.className = "roleBar roleLock";
      note.innerHTML =
        icon("lock") +
        `${esc(tr("Только чтение. Изменение роли запрещено правилами поддержки."))}<button>${esc(tr("Правила поддержки"))}</button>`;
      note.querySelector("button").onclick = () => {
        projects.focus(t.n);
        supportEditor.open(t.supportId);
      };
      host.prepend(note);
    }
    for (const flag of Object.keys(r.flags)) {
      const item = document.createElement("label");
      item.innerHTML =
        '<input type="checkbox" data-flag="@' +
        flag +
        '" ' +
        (!t.support ? "disabled" : "") +
        ">" +
        esc(label(flag));
      item.firstChild.onchange = (e) => apply(t, { ["@" + flag]: e.target.checked });
      $("roleFlags").append(item);
    }
    $("roleProperties").onclick = () => show(t.n.parent, "object");
    $("roleTemplates").disabled = !templates.length;
    $("roleTemplates").onclick = () => conditions(t, templates);
    $("roleAdd").hidden = $("roleRemove").hidden = !t.support;
    $("roleAdd").onclick = () => showPicker(t);
    $("roleRemove").onclick = () => removeObject(t);
    const reset = () => {
      v.page = 0;
      $("roleGrid").scrollTop = 0;
      refresh(t);
    };
    for (const [id, key] of [
      ["roleSearch", "query"],
      ["roleType", "type"],
      ["roleFilter", "filter"],
    ]) {
      $(id).value = v[key];
      $(id).oninput = (e) => {
        v[key] = e.target.value;
        reset();
      };
    }
    function move(d) {
      v.page += d;
      $("roleGrid").scrollTop = 0;
      refresh(t);
    }
    $("rolePrev").onclick = () => move(-1);
    $("roleNext").onclick = () => move(1);
    refresh(t, true);
  }
  function links(t, host, items) {
    const project = projects.forPath(t.path),
      roles = projects.objects("Role", project);
    const select = document.createElement("select");
    select.add(new Option(tr("Выберите роль для редактирования…"), ""));
    for (const n of roles) select.add(new Option(n.label, n.path));
    const open = async (path) => {
      const n = roles.find((n) => n.path === path);
      if (!n) return;
      await choose(n);
      if (active?.mode !== "rights" || active.n.parent !== n || !active.ready) return;
      const key = t.n.kind + "." + t.n.label;
      Object.assign(active.roleView, { selected: key, query: "", type: "", filter: "" });
      render(active);
      if (!members(active).has(key)) {
        if (!locked(active) && active.rights.objects.includes(key)) showPicker(active, key);
        else status(tr("Объект не добавлен в роль"));
      }
    };
    select.onchange = () => {
      if (select.value) open(select.value).catch(err => status(err.message, true));
    };
    host.append(select);
    if (roles.length && t.n.top && !project.project.externalFolder) {
      const button = document.createElement("button");
      button.textContent = tr("Изменить права ролей…");
      button.onclick = () => openRoleMatrix(t, roles, items, {label, dependentChanges, prepare}).catch(err => status(err.message, true));
      host.append(button);
    }
    for (const item of items) objectLink(host, item.name, item.detail, () => open(item.target), { kind: "Role" });
    if (!items.length) objectNote(host, tr("Нет явно заданных прав"));
  }
  return { prepare, render, history, links };
})();
