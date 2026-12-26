window.debugTools = (() => {
  const kinds = {
    ManagedClient: "Тонкий клиент",
    WEBClient: "Веб-клиент",
    MobileManagedClient: "Мобильный клиент",
    Client: "Толстый клиент",
    COMConnector: "COM-соединение",
    Server: "Сервер",
    ServerEmulation: "Сервер (файловый вариант)",
    MobileManagedServer: "Автономный сервер",
    JOB: "Фоновое задание",
    JobFileMode: "Фоновое задание (файловый вариант)",
    WEBService: "Веб-сервис",
    HTTPService: "HTTP-сервис",
    OData: "Стандартный интерфейс OData",
    WebSocket: "WebSocket",
    WebSocketFileMode: "WebSocket (файловый вариант)",
    MobileClient: "Клиент мобильного приложения",
    MobileServer: "Сервер мобильного приложения",
    MobileJobFileMode: "Фоновое задание мобильного приложения",
  };
  const tracker = window.createDebugPoints({
    changed: () => {
      render("points");
      sendPoints();
    },
    save: () => loaded && savePoints(),
  });
  const { points } = tracker, page = crypto.randomUUID();
  const contextTypes = new Set(["client", "server"]),
    serverTypes = new Set([
      "Server",
      "ServerEmulation",
      "MobileManagedServer",
      "MobileServer",
      "JOB",
      "JobFileMode",
      "MobileJobFileMode",
      "WEBService",
      "HTTPService",
      "WebSocket",
      "WebSocketFileMode",
      "OData",
    ]),
    steps = { dbgContinue: "Continue", dbgStep: "Step", dbgIn: "StepIn", dbgOut: "StepOut" };
  let settings = {
    types: ["ManagedClient", "ServerEmulation", "Server"],
    users: [],
    errors: false, // Stop at every exception.
    filters: [], // Or at the messages with one of these fragments.
  };
  let pressed; // The place on the bar of buttons where the last step was made.
  let state = {},
    target = "",
    frame = 0,
    menuState,
    rows = [],
    total = false,
    visibleRows = [],
    limit = 300;
  let generation = 0, timer, pending = Promise.resolve();
  let saving = Promise.resolve(),
    loaded, // Without the stored points nothing may overwrite them.
    ready,
    sent,
    seen, // The last change of the points that this page has.
    shownPoints = [], // The points by their rows in the list.
    typing, // Keep the row in place while its editor has focus.
    updating = new Map();
  let decorations, errorDecoration, errorFlashTimer,
    message = "",
    editorBound = false;
  const stop = () => state.stops?.[target];
  const current = () => stop()?.frames[frame];
  const checked = (value) => (value ? " checked" : "");
  const label = (kind) => kinds[kind] || kind;
  const bodies = Object.fromEntries(
    Array.from(document.querySelectorAll("[data-debug]"), (el) => [el.dataset.debug, el]),
  );
  const list = (id) =>
    $(id)
      .value.split(/[;\n]/)
      .map((s) => s.trim())
      .filter(Boolean);
  const debugContext = () => ({ session: state.session, target, stop: stop()?.id, frame });

  function fields() {
    return `<div class="dbgFields">
      <fieldset><legend>Типы предметов отладки</legend><div>
      ${Object.entries(kinds)
        .map(
          ([type, title]) =>
            `<label><input name="debugType" type="checkbox" value="${type}"${checked(settings.types.includes(type))}>${title}</label>`,
        )
        .join("")}
      </div></fieldset>
      <label>Имена пользователей 1С через точку с запятой
        <input id="dbgUsers" placeholder="Все пользователи" value="${esc(settings.users.join("; "))}"></label>
      <strong>Остановка по ошибке</strong>${debugErrors.fields()}</div>`;
  }

  function launchDialog(app, { details, field, modal, note, run }) {
    const manual = !ideSettings.profile();
    const connection = manual
      ? field("Сервер отладки", "DebugUrl", "", "", app.base.kind === "server" ? "http://host:1550" : "Локальный dbgs") +
        field("Псевдоним ИБ", "DebugAlias", app.base.ref || "DefAlias") +
        '<label class="wsCheck"><input id="dbgAttach" type="checkbox">Подключиться без запуска клиента</label>'
      : "";
    const content = note(app.base.name + " · " + details(app.base)) +
      '<div class="dbgProfilePicker">' + ideSettings.profilePicker() +
      '<button type="button" id="dbgEditProfiles" title="Настроить профили" aria-label="Настроить профили">' +
      icon("settings") + '</button></div><p id="dbgProfileSummary"></p>' +
      '<details id="dbgAdvanced"><summary>Дополнительные параметры отладки</summary>' + connection +
      '<label class="wsField"><span>Пароль отладчика</span><span class="wsInput"><input id="dbgPassword" type="password" autocomplete="off"></span></label>' +
      fields() +
      '<label class="wsCheck"><input id="dbgMeasureStart" type="checkbox">Начать замер при запуске</label></details>';
    const selected = () => ideSettings.profile(Number($("wsDebugProfile").value));
    modal("Запуск с параметрами", content, "Начать", async () => {
      const profile = selected();
      const chosen = readSettings(readRules);
      await debugErrors.change(() => ({ errors: chosen.errors, filters: chosen.filters }));
      const debugSettings = { ...chosen, points: wirePoints(), measure: $("dbgMeasureStart").checked };
      const options = profile ? { profile } : {
        debugUrl: $("wsDebugUrl").value.trim(),
        debugAlias: $("wsDebugAlias").value.trim(),
        attachOnly: $("dbgAttach").checked,
      };
      await run(app, "debug", { ...options, debugPassword: $("dbgPassword").value, debugSettings });
      await started(debugSettings);
    });
    const readRules = debugErrors.bind();
    const picker = $("wsDebugProfile");
    const password = $("dbgPassword");
    $("wsDialog").addEventListener("close", () => { password.value = ""; }, { once: true });
    picker.disabled = manual;
    $("dbgEditProfiles").onclick = () => ideSettings.open("debug");
    $("dbgAdvanced").open = manual && app.base.kind === "server";
    const updateProfile = () => {
      const profile = selected();
      password.value = "";
      $("wsError").textContent = "";
      $("dbgProfileSummary").textContent = ideSettings.profileSummary(profile);
      if (!profile) return;
      const types = quickOptions(profile).debugSettings.types;
      for (const input of $("wsFields").querySelectorAll('[name="debugType"]'))
        input.checked = types.includes(input.value);
    };
    picker.onchange = updateProfile;
    updateProfile();
  }

  function readSettings(readRules) {
    const types = Array.from(
      document.querySelectorAll('#wsFields [name="debugType"]:checked'),
      (el) => el.value,
    );
    if (!types.length) throw Error("Выберите типы предметов отладки");
    return {
      types,
      users: list("dbgUsers"),
      ...readRules(),
    };
  }

  /** The server applies the settings to the session and stores the rules for errors. */
  async function configure(next) {
    if (!loaded) throw Error("Правила остановки не загружены. Обновите окно.");
    if (!await send("configure", { settings: next })) throw Error("Сеанс отладки изменился. Повторите действие.");
    Object.assign(settings, next);
    render("points");
  }

  function panel(name, visible = true) {
    panelDock.show(bodies[name].parentElement.id, visible);
  }

  async function request(data) {
    const response = await fetch("/api/debug", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-1C-Editor": "1" },
      body: JSON.stringify(data),
    });
    const result = await response.json();
    if (!response.ok) throw Error(result.error);
    return result;
  }

  function fail(error) {
    message = error.message;
    toolbar();
    status(message, true);
  }

  function toolbar() {
    const connected = !!state.session;
    for (const id of Object.keys(steps)) $(id).disabled = !stop();
    $("dbgStart").disabled = $("dbgCustom").disabled = connected;
    $("dbgTerminate").disabled = !state.canTerminate;
    const flags = [connected, !!stop(), !!state.recording, !!state.canTerminate];
    if (menuState !== flags.join()) {
      menuState = flags.join();
      window.oneCDebugMenu?.update(...flags);
    }
    $("dbgDisconnect").disabled = $("dbgMeasure").disabled = !connected;
    $("dbgMeasure").children[1].textContent = state.recording ? "Завершить замер" : "Начать замер";
    $("wsDebug").disabled = connected || $("wsLaunch").disabled;
    $("dbgMeasure").classList.toggle("recording", !!state.recording);
    const error = current() ? stop().error : "";
    // 1C puts the place before the text of an error, and the narrow line would show only the place.
    const [, place, cause] = /^(\{[^}]*\}): *([\s\S]*)/.exec(error) || ["", "", error];
    const line = current()
      ? [cause, (cause ? "строка " : "Строка ") + current().line, place].filter(Boolean).join(" · ")
      : "";
    const text =
      message ||
      state.error ||
      line ||
      (connected ? state.application + " · " + state.address : "Нет подключения");
    $("dbgStatus").textContent = text;
    // The tooltip keeps the message as 1C wrote it.
    $("dbgStatus").title = error && text === line ? "Строка " + current().line + " · " + error : text;
    $("toggleDebug").hidden = !connected && !message;
    $("dbgStatus").classList.toggle("warning", !!(message || state.error || stop()?.error));
    $("toggleDebug").classList.toggle("paused", !!stop());
  }

  function send(op, fields = {}) {
    const data = {
      op,
      session: state.session,
      target,
      stop: stop()?.id,
      version: state.version,
      ...fields,
    };
    const task = pending.then(async () => {
      if (data.session !== state.session) return;
      const next = await request(data);
      const prior = stop()?.id,
        oldVersion = state.version,
        priorSession = state.session;
      const changed =
        JSON.stringify(state.targets) !== JSON.stringify(next.targets) ||
        JSON.stringify(state.stops) !== JSON.stringify(next.stops);
      state = next;
      if (priorSession !== state.session)
        panelDock.switchTo(state.session ? "debug" : "development");
      if (next.settings) {
        // The page owns the points. The session has their lines in the base.
        settings = { ...settings, ...next.settings };
        render("points");
        tracker.resume(state.session);
        decorate();
        sent = JSON.stringify(settings.points);
        if (loaded) sendPoints();
      }
      if (!state.session) {
        tracker.end();
        pressed = null;
      }
      if (next.rows) rows = next.rows;
      if (!stop()) target = Object.keys(next.stops || {})[0] || "";
      if (op !== "state" || prior !== stop()?.id) message = "";
      if (prior !== stop()?.id) selectFrame(0, true);
      else if (changed || priorSession !== state.session) {
        render("targets");
        render("stack");
      }
      if (oldVersion !== state.version || op === "measure" || priorSession !== state.session)
        render("measure");
      if (next.errorView) showError(next.errorView);
      toolbar();
      return true;
    });
    pending = task.catch(fail);
    return task;
  }

  async function poll() {
    clearTimeout(timer);
    try {
      await send("state");
    } catch {
      /* The next snapshot can recover a lost connection. */
    }
    if (state.session) timer = setTimeout(poll, 350);
  }

  async function started(options) {
    settings = options;
    message = "";
    await poll();
  }

  /** A button switched off by its own step gives the focus to the page. The next step needs it back. */
  function focusOnBar() {
    if (document.activeElement === document.body) pressed?.focus({ preventScroll: true });
    pressed = null;
    return $("toolbar").contains(document.activeElement);
  }

  async function navigate(row, token, automatic) {
    if (!row?.path) return;
    const node = await resolveFileNode(row.path);
    if (token !== undefined && token !== generation) return;
    const t = await show(
      node || {
        kind: "bsl",
        label: row.path,
        path: row.path,
        workspaceId: projects.forPath(row.path).workspaceId,
      },
      "bsl",
    );
    if (t?.ready && active === t && (token === undefined || generation === token)) {
      jumpLine(points.includes(row) ? row.line : tracker.shown(row), 1, !automatic || !focusOnBar());
      decorate();
      return editor.getPosition()?.lineNumber;
    }
  }

  /** "Конфигуратор…" is pressed in the error window of 1C. */
  function showError(error) {
    const token = ++generation;
    const place = error.path
      ? "Строка " + error.line
      : ["Место ошибки не найдено в проекте", error.module, error.line && "строка " + error.line].filter(Boolean).join(" · ");
    const text = (message = place + " · " + error.text);
    navigate(error, token)
      .then(async (line) => {
        if (token !== generation) return;
        const tab = active;
        await window.oneCErrorArrival?.raise();
        if (token !== generation || active !== tab) return;
        clearTimeout(errorFlashTimer);
        errorDecoration?.clear();
        if (line && errorDecoration) {
          errorDecoration.set([{
            range: new monaco.Range(line, 1, line, 1),
            options: { isWholeLine: true, className: "dbgErrorArrival" },
          }]);
          errorFlashTimer = setTimeout(() => errorDecoration.clear(), 950);
        }
        status(text, true);
      })
      .catch((failure) => fail(Error(text + " · " + failure.message)));
  }

  function selectFrame(index, automatic) {
    frame = index;
    const token = ++generation;
    if (stop()) navigate(current(), token, automatic).catch(fail);
    decorate();
    render("stack");
    render("targets");
    debuggerValues.reset();
    toolbar();
  }

  function decorate() {
    if (!editorBound) return;
    const path = active?.mode === "bsl" && active.model === editor.getModel() ? active.path : null;
    editor.updateOptions({ glyphMargin: !!path });
    const marks = [];
    if (path) {
      if (current()?.path === path) {
        const line = tracker.shown(current());
        marks.push({
          range: new monaco.Range(line, 1, line, 1),
          options: {
            isWholeLine: true,
            className: "dbgCurrent",
            linesDecorationsClassName: "dbgArrow",
          },
        });
      }
    }
    decorations.set(marks);
  }

  /** Changes made during a request go with the next one, after a failed request they go again. */
  function savePoints() {
    saving = saving
      .then(async () => {
        const changes = tracker.changes();
        if (!changes.length) return;
        const response = await fetch("/api/breakpoints", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-1C-Editor": "1" },
          body: JSON.stringify({ changes, revision: seen, page }),
        });
        const result = await response.json();
        if (!response.ok) throw Error(result.error);
        syncPoints(result);
      })
      .catch((error) => status("Точки останова не сохранены · " + error.message, true));
  }

  /** Agents and other windows work with the same points through the reader. */
  function syncPoints({ revision, edits } = {}) {
    const before = seen;
    if (!(revision > before)) return;
    const news = edits.slice(before - revision);
    if (news.some(({ by }) => by !== page)) sent = "";
    seen = revision;
    try {
      tracker.merge(news, page).catch(fail);
    } catch (error) {
      seen = before;
      fail(error);
    }
  }

  function wirePoints() {
    if (!state.session) tracker.begin();
    return tracker.wire();
  }

  function sendPoints() {
    if (!state.session || !ready) return;
    const wire = tracker.wire(),
      text = JSON.stringify(wire);
    if (text === sent) return;
    sent = text;
    send("points", { points: wire, revision: seen, page }).catch(() => (sent = ""));
  }

  function pointsChanged(field) {
    tracker.update();
    // Replacing the next control during blur would swallow a click or Tab.
    if (field) field.closest("tr").querySelector(".dbgDot").classList.toggle("blue", !!field.value);
    else render("points");
    sendPoints();
  }

  function setCondition(point, condition, field) {
    if (condition === point.condition) return;
    point.condition = condition;
    if (field) field.value = condition;
    tracker.restore(point);
    pointsChanged(field);
  }

  function openCondition(point) {
    document.activeElement.blur();
    const before = point.condition;
    return debuggerValues.editExpression("Редактировать условие", before, (condition) => {
      if (condition !== before) setCondition(point, condition);
    }, point);
  }

  async function focusCondition(e) {
    const field = e.target;
    const point = shownPoints[field.dataset.condition];
    if (!point) return;
    if (!editorBound) await editorReady;
    if (document.activeElement !== field) return;
    typing = { refresh: false };
    debuggerValues.editCondition(field, point, (condition) => {
      const { refresh } = typing;
      typing = undefined;
      if (condition !== undefined) setCondition(point, condition, field);
      // Let the next row receive focus before applying a pending update.
      if (refresh) requestAnimationFrame(() => render("points"));
    });
  }

  /** An attached session outlives an update of its base, and the lines of 1C change with it. */
  function basesUpdated(chains) {
    const before = updating;
    updating = new Map();
    for (const item of chains) {
      const texts = before.get(item.chainId);
      // A module saved after the end of the update is newer than the base.
      if (["running", "question"].includes(item.state)) updating.set(item.chainId, tracker.texts());
      else if (texts && item.state === "done" && item.updated && state.session && item.base === state.application) {
        tracker.begin(texts, (path) => item.updated.includes(projects.forPath(path)?.workspaceId));
        sendPoints();
      }
    }
  }

  function togglePoint(line, condition = false) {
    if (active?.mode !== "bsl" || active.model !== editor.getModel()) return;
    const path = active.path;
    const old = points.find((p) => p.path === path && p.line === line && !p.lost);
    const added = !old && { path, line, condition: "", enabled: true };
    if (added) points.push(added);
    else if (!condition) tracker.remove(old);
    pointsChanged();
    if (state.session && added && !tracker.baseLine(added))
      status("Этой строки ещё нет в базе. Точка сработает после обновления базы и нового запуска отладки.", true);
    if (condition) {
      panel("points");
      bodies.points.querySelector(`[data-condition="${points.indexOf(old || added)}"]`).focus();
    }
  }

  function bindEditor() {
    debuggerValues.bindEntry();
    editorBound = true;
    decorations = editor.createDecorationsCollection();
    errorDecoration = editor.createDecorationsCollection();
    editor.onDidChangeModel(decorate);
    // A text read again from the disk has no marks.
    editor.onDidChangeModelContent((e) => e.isFlush && decorate());
    editor.onMouseDown((e) => {
      if (e.target.type !== monaco.editor.MouseTargetType.GUTTER_GLYPH_MARGIN || !e.target.position)
        return;
      if (e.event.leftButton) togglePoint(e.target.position.lineNumber, e.event.shiftKey);
    });
    editor.addAction({
      id: "debug.toggle",
      label: "Установить или снять точку останова",
      contextMenuGroupId: "debug",
      run: () => togglePoint(editor.getPosition().lineNumber),
    });
    editor.addAction({
      id: "debug.condition",
      label: "Условие точки останова…",
      contextMenuGroupId: "debug",
      run: () => togglePoint(editor.getPosition().lineNumber, true),
    });
    editor.addAction({
      id: "debug.watch",
      label: "Добавить в табло",
      contextMenuGroupId: "debug",
      run: addSelection,
    });
    decorate();
  }

  const empty = (text) => `<p class="dbgEmpty">${esc(text)}</p>`;
  const table = (headers, content) =>
    `<table><thead><tr>${headers.map((h) => "<th>" + h + "</th>").join("")}</tr></thead><tbody>${content}</tbody></table>`;
  const cell = (text) => `<td title="${esc(text)}">${esc(text)}</td>`;
  const targetHeading = (name, short) =>
    `<span class="dbgHeading">${name}</span><abbr title="${name}">${short}</abbr>`;
  const link = (row, i) =>
    row.path
      ? `<button class="dbgLink" data-go="${i}" title="${esc(row.path)}">${esc(row.path)}</button>`
      : esc(row.name);
  const remove = (i) =>
    `<button data-remove="${i}" title="Удалить" aria-label="Удалить">×</button>`;

  const places = window.createDebugPlaces(tracker);
  const debugErrors = window.createDebugErrors({
    settings: () => settings, configure, body: bodies.points, render: () => render("points"), fail,
  });
  const debuggerValues = window.createDebugValues({ bodies, request, panel, debugContext, current, empty, table, cell, remove });

  function render(tab) {
    const body = bodies[tab];
    if (tab === "targets") {
      const targets = state.targets || [];
      body.innerHTML =
        (state.session
          ? `<div class="dbgInfo">${esc(state.application)} · ${esc(state.address)}</div>`
          : "") +
        (targets.length
          ? table(
              [targetHeading("Подкл.", "Вкл."), "Предмет", targetHeading("Сеанс", "№"),
                targetHeading("Пользователь", "Польз."), "Состояние"],
              targets
                .map(
                  (t, i) =>
                    `<tr><td><input type="checkbox" data-attach="${i}" aria-label="Подключить предмет"${checked(t.connected)}></td>
          <td><button class="dbgLink" data-target="${i}" ${state.stops[t.id] ? "" : "disabled"}>${esc(label(t.kind))}</button></td>
          ${cell(t.number)}${cell(t.user || "—")}${cell(!t.connected ? "Отключён" : state.stops[t.id] ? "Остановлен" : "Выполняется")}</tr>`,
                )
                .join(""),
            )
          : empty(
              state.session
                ? "Ожидание подходящих предметов отладки"
                : "Запустите приложение с отладкой или подключитесь к серверу 1С.",
            ));
    } else if (tab === "points") {
      if (typing) {
        typing.refresh = true;
        return;
      }
      shownPoints = [...points];
      const visible = (p) => tracker.available(p) || tracker.missing(p);
      const controls = () => [...body.querySelectorAll("button, [type=checkbox]")];
      const focused = controls().indexOf(document.activeElement);
      body.innerHTML = table(
        ["Вкл.", "Место остановки", "Условие срабатывания", ""],
        debugErrors.rows() + points.map((p, i) => (visible(p) ? places.row(p, i) : "")).join(""),
      ) + (points.some(visible) ? "" : empty("Щелчок слева от номера строки · Shift + щелчок для условия"));
      if (focused >= 0) controls()[focused]?.focus({ preventScroll: true });
    } else if (tab === "stack") {
      const name = state.targets?.find((t) => t.id === target);
      body.innerHTML = !stop()
        ? empty("Стек появится при остановке")
        : table(
            ["Вызов", "Строка", "Предмет"],
            stop()
              .frames.map(
                (f, i) =>
                  `<tr class="${i === frame ? "dbgSelected" : ""}"><td><button class="dbgLink" data-frame="${i}" title="${esc(f.path || "Модуль не найден в проекте")}">${esc(f.name || f.path || "Кадр " + (i + 1))}</button></td>
          ${cell(f.line)}${cell(label(name?.kind) || "—")}</tr>`,
              )
              .join(""),
          );
    } else if (tab === "measure") {
      const metric = total ? "total" : "pure";
      visibleRows = rows.filter((r) =>
        contextTypes.has(serverTypes.has(r.kind) ? "server" : "client"),
      );
      visibleRows.sort((a, b) => b[metric] - a[metric]);
      const duration = visibleRows.reduce((sum, row) => sum + row[metric], 0);
      body.innerHTML =
        `<div class="dbgInfo">
          <label><input type="checkbox" data-context="client"${checked(contextTypes.has("client"))}>Клиент</label>
          <label><input type="checkbox" data-context="server"${checked(contextTypes.has("server"))}>Сервер</label>
          <label><input type="checkbox" id="dbgTotal"${checked(total)}>Включать время вызванных процедур и функций</label>
        </div>` +
        (visibleRows.length
          ? table(
              ["Модуль", "Строка", "Код", "Вызовы", "Время, с", "Доля, %", "Предмет", "На сервер"],
              visibleRows
                .slice(0, limit)
                .map(
                  (
                    r,
                    i,
                  ) => `<tr data-line="${r.line}"><td>${link(r, i)}</td>${cell(r.line)}${cell(r.code)}${cell(r.count)}
            ${cell(r[metric].toFixed(7))}${cell(duration ? ((100 * r[metric]) / duration).toFixed(2) : "0")}
            ${cell(label(r.kind))}${cell(r.calls)}</tr>`,
                )
                .join(""),
            ) +
            (visibleRows.length > limit
              ? `<button id="dbgMore">Показать ещё · ${limit} из ${visibleRows.length}</button>`
              : "")
          : empty(
              state.recording
                ? "Идёт замер. Завершите его для просмотра строк."
                : "Нет данных замера",
            ));
    }
  }

  function addSelection() {
    const model = editor.getModel();
    const selected =
      model.getValueInRange(editor.getSelection()).trim() ||
      model.getWordAtPosition(editor.getPosition())?.word;
    panel("watch");
    debuggerValues.addWatch(selected);
    debuggerValues.focusEntry();
  }

  function click(e) {
    const tab = e.currentTarget.dataset.debug;
    const button = e.target.closest("button");
    if (!button) return;
    const d = button.dataset;
    if ("go" in d) navigate((tab === "measure" ? visibleRows : shownPoints)[d.go]).catch(fail);
    if (button.id === "dbgMore") {
      limit += 300;
      render("measure");
    }
    if ("remove" in d) {
      tracker.remove(shownPoints[d.remove]);
      pointsChanged();
    }
    if ("frame" in d) selectFrame(+d.frame);
    if ("target" in d) {
      target = state.targets[d.target].id;
      panel("stack");
      selectFrame(0);
    }
  }

  function change(e) {
    const d = e.target.dataset;
    if ("attach" in d) {
      send("target", { target: state.targets[d.attach].id, enabled: e.target.checked }).catch(() =>
        render("targets"),
      );
      return;
    }
    if ("context" in d) {
      if (e.target.checked) contextTypes.add(d.context);
      else contextTypes.delete(d.context);
      return render("measure");
    }
    if (e.target.id === "dbgTotal") {
      total = e.target.checked;
      return render("measure");
    }
    const point = shownPoints[d.enable];
    if (!point) return;
    point.enabled = e.target.checked;
    tracker.restore(point);
    pointsChanged();
  }

  function quickOptions(profile) {
    const types = new Set(settings.types);
    if (profile?.client !== "attach")
      types.add(["managed", "ordinary"].includes(profile?.client) ? "Client" : "ManagedClient");
    return { profile, debugSettings: { ...settings, types: [...types], points: wirePoints(), measure: false } };
  }

  function startOrContinue() {
    if (stop()) $("dbgContinue").click();
    else if (!state.session) projects.debugDefault();
  }

  const moduleReady = () => active?.mode === "bsl" && !!active.ready && active.model === editor.getModel();

  function editorCommand(id) {
    if (!moduleReady()) return;
    if (id === "watch") addSelection();
    else togglePoint(editor.getPosition().lineNumber);
  }

  function init(saved) {
    loaded = !!saved;
    seen = saved?.revision;
    if (loaded) Object.assign(settings, { errors: saved.errors, filters: saved.filters });
    void tracker.load(saved?.points || []).then(() => {
      ready = true;
      if (loaded) sendPoints();
    });
    editorReady.then(bindEditor).catch(fail);
    $("toggleDebug").onclick = () => panel("targets", !panelDock.isActive($("dbgTargets")));
    window.oneCErrorArrival?.onPending(() => void send("state").catch(() => {}));
    const menu = $("dbgMenu");
    if (window.oneCDebugMenu) {
      window.oneCDebugMenu.onCommand((id) => {
        if (!document.querySelector("dialog[open]")) menu.querySelector("#" + id)?.click();
      });
      const items = [...menu.querySelectorAll("button")].map(button => ({
        id: button.id, icon: button.querySelector("[data-icon]").dataset.icon,
      }));
      void nativeIcons(items).then(icons => window.oneCDebugMenu.look({ icons }))
        .catch(error => console.error("Debug menu icons", error));
    } else {
      $("dbgMenuButton").hidden = false;
      menu.onbeforetoggle = () => {
        const rect = $("dbgMenuButton").getBoundingClientRect();
        menu.style.left = Math.max(0, Math.min(rect.left, innerWidth - 300)) + "px";
        menu.style.top = rect.bottom + "px";
      };
      menu.addEventListener("click", () => menu.hidePopover(), true);
    }
    for (const button of menu.querySelectorAll("[aria-controls]"))
      button.onclick = () => panelDock.show(button.getAttribute("aria-controls"));
    $("dbgStart").onclick = projects.debugDefault;
    $("dbgCustom").onclick = projects.customDebug;
    $("dbgProfiles").onclick = () => ideSettings.open("debug");
    $("dbgSettings").onclick = () => {
      projects.modal("Настройки отладки", fields(), "Применить", () => {
        const next = readSettings(readRules);
        return debugErrors.change(() => next);
      });
      const readRules = debugErrors.bind();
    };
    debugErrors.init();
    for (const [id, action] of Object.entries(steps))
      $(id).onclick = () => {
        pressed = $("toolbar").contains(document.activeElement) ? document.activeElement : null;
        ++generation;
        debuggerValues.invalidate();
        send(action).catch(() => {});
      };
    $("dbgDisconnect").onclick = () => send("disconnect").catch(() => {});
    $("dbgTerminate").onclick = async () => {
      const { session } = state;
      const accepted = await ask(
        "Завершить отладку и принудительно закрыть запущенный клиент 1С? Несохранённые данные будут потеряны.",
        { title: "Завершение отладки", yes: "Завершить", danger: true },
      );
      // Polling went on: the answer is only for the session that was asked about.
      if (accepted && state.session === session && state.canTerminate) send("terminate").catch(() => {});
    };
    $("dbgMeasure").onclick = () =>
      send("measure", { enabled: !state.recording })
        .then(() => panel("measure"))
        .catch(() => {});
    for (const [name, body] of Object.entries(bodies)) {
      body.parentElement.querySelector(".dbgClose").onclick = () => panel(name, false);
      body.onclick = click;
      body.onchange = change;
      if (name !== "watch" && name !== "locals" && name !== "collections") render(name);
    }
    bodies.points.oncontextmenu = (e) => {
      const field = e.target.closest("tr")?.querySelector("[data-condition]");
      const point = field && shownPoints[field.dataset.condition];
      if (!point) return;
      projects.menuAt(e, [
        ["Редактировать условие", "pencil", () => openCondition(point)],
      ]);
    };
    bodies.points.addEventListener("focusin", focusCondition);
    // The first click replaces the field, so the two clicks can have different targets.
    bodies.points.addEventListener("mousedown", (e) => {
      if (e.button !== 0 || e.detail !== 2 || e.target.closest(".suggest-widget")) return;
      const field = e.target.closest("td")?.querySelector("[data-condition]");
      if (!field) return;
      e.preventDefault();
      e.stopPropagation();
      openCondition(shownPoints[field.dataset.condition]).catch(fail);
    }, true);
    debuggerValues.init();
    toolbar();
    void poll();
  }

  return {
    init, launchDialog, quickOptions, started, startOrContinue, editorCommand, moduleReady, basesUpdated,
    attach: tracker.attach, saved: tracker.saved, sourcesChanged: tracker.sourcesChanged,
    syncPoints, pointsSeen: () => seen ?? "",
    connected: () => !!state.session,
    editorFocused: () => active?.mode === "bsl" && editor.hasTextFocus(),
  };
})();
