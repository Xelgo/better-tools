// The reader owns the state of every base. This file draws the icon and the summary, baseChanges.js draws the tree.
window.createBaseStatus = ({ modal, projects }) => {
  const dialog = $("wsDialog");
  const problems = {
    missing: tr("база ещё не обновлялась через IDE"),
    invalid: tr("данные синхронизации повреждены или относятся к другой конфигурации"),
    failed: tr("не удалось прочитать файлы проекта или данные синхронизации"),
  };
  const exclusive = {
    temporaryAgent: tr("на время обновления IDE запускает агент Конфигуратора без динамического обновления"),
    temporaryIbsrv: tr("на время обновления IDE запускает автономный сервер (ibsrv) без динамического обновления"),
    ibsrv: tr("через постоянное соединение с автономным сервером IDE запускает его без динамического обновления"),
    agent: tr("через постоянное соединение с Конфигуратором IDE запускает его без динамического обновления"),
  };
  const kinds = { added: tr("Добавлено"), changed: tr("Изменено"), deleted: tr("Удалено") };
  const time = new Intl.DateTimeFormat(document.documentElement.lang, { dateStyle: "short", timeStyle: "short" });
  const buttons = new Map();
  const diagram = window.createBaseChanges({ kinds, refresh: () => {
    retry();
    return update();
  }, retry, done: summary });
  const known = new Set();
  let bases = new Map(), revision = -1, loading = false;

  // Следующий опрос запросит статус, даже если его версия не изменилась.
  function retry() {
    revision = -1;
  }

  const total = (counts) => Object.keys(kinds).reduce((sum, key) => sum + counts[key], 0);
  const loaded = tr("Загружено, но не применено к базе");
  const needsApply = base => base.groups.some(group => group.pendingApply);
  function unknownText({ groups }) {
    const unknown = groups.filter((g) => g.state === "unknown");
    if (unknown[0]?.problem === "missing" && unknown.length < groups.length)
      return tr("Состояние неизвестно: не все проекты обновлялись в этой базе через IDE");
    return tr("Состояние неизвестно: {value}", { value: (problems[unknown[0]?.problem] || tr("расчёт не закончен")) + "" });
  }
  function describe(base, app) {
    if (!base && known.has(app.id)) return tr("Этой базы больше нет в рабочей области");
    if (!base || base.calculating) return tr("Рассчитываем изменения…");
    if (base.state === "none") return tr("Изменений к обновлению нет");
    if (base.state === "unknown") return unknownText(base);
    const unjudged = base.groups.reduce((sum, g) => sum + (g.unjudgedTotal || 0), 0);
    const prefix = needsApply(base) ? loaded : "";
    if (prefix && !total(base.counts)) return prefix;
    return (prefix ? prefix + ". " : "") + tr(
      "Ожидают изменения: {value}{value2}{value3}", { value: (total(base.counts).toLocaleString(document.documentElement.lang)) + "", value2: (base.state === "restructure" ? tr(". Ожидается реструктуризация базы") : "") + "", value3: (unjudged ? tr(". Реструктуризацию оценить не удалось: {value}", { value: (unjudged.toLocaleString(document.documentElement.lang)) + "" }) : "") + "" }
    );
  }
  function badge(base) {
    if (!base || base.calculating) return '<b class="wsBadge">…</b>';
    if (base.state === "restructure") return '<b class="wsBadge wsLock">' + icon("lock") + "</b>";
    if (needsApply(base)) return '<b class="wsBadge">!</b>';
    return base.state === "unknown" ? '<b class="wsBadge">?</b>' : "";
  }
  function paint(button, app) {
    const base = bases.get(app.id);
    const file = app.base.kind === "file";
    const text = tr("{value} база \"{name}\" · {value2}", { value: (file ? tr("Файловая") : tr("Серверная")) + "", name: (app.base.name) + "", value2: (describe(base, app)) + "" });
    if (button.title === text) return;
    button.innerHTML = icon(file ? "database" : "server") + badge(base);
    button.dataset.state = base?.state || "unknown";
    button.title = text;
    button.setAttribute("aria-label", text);
  }

  function projectGroup(item) {
    const project = projects().find(p => p.id === item.project);
    const extension = project?.kind === "extension";
    const title = (extension ? tr("Расширение") : tr("Конфигурация")) + (project?.label ? " · " + project.label : "");
    const hint = item.state === "unknown" ? [problems[item.problem], item.details].filter(Boolean).join(". ") :
      tr("Состояние проекта на {value}{value2}", { value: (time.format(item.baselineAt * 1000)) + "", value2: (item.files ? tr(" · Файлов с отличиями {files}", { files: (item.files) + "" }) : "") + "" });
    return { item, title, hint, type: extension ? "Extension" : "Configuration" };
  }
  function summary() {
    const host = $("wsBaseStatus"), app = buttons.get(host?.dataset.app)?.app;
    if (!app) return;
    const [status, groups] = host.children;
    const base = bases.get(app.id);
    const ready = diagram.ready(groups);
    const inTree = base && (base.groups.length > 1 || !needsApply(base));
    status.classList.toggle("wsTreeStatus", ready && !base?.calculating && inTree && ["pending", "restructure"].includes(base.state));
    const text = base?.calculating || ready ? describe(base, app) : tr("Изменения пересчитаны, обновляем список…");
    if (status.textContent !== text) status.textContent = text;
  }
  function draw(host, app) {
    const base = bases.get(app.id);
    const [status, groups] = host.children;
    const reason = base?.groups.some(g => g.state === "changed" || g.pendingApply) && exclusive[base.mode];
    status.title = reason ? tr("Обновление требует монопольного доступа. {reason}", { reason: (reason) + "" }) : "";
    diagram.update(groups, app, (base?.groups || []).map(item => {
      const group = projectGroup(item);
      if (item.pendingApply && base.groups.length > 1) group.title += " · " + loaded;
      if (status.title && (item.state === "changed" || item.pendingApply)) group.hint += "\n" + status.title;
      return group;
    }));
    summary();
  }
  function show(app) {
    modal(tr("Изменения к обновлению · {name}", { name: (app.base.name) + "" }), '<div id="wsBaseStatus"><div class="wsSummary" role="status"></div>' +
      "<div></div></div>", "", () => {});
    const host = $("wsBaseStatus");
    host.dataset.app = app.id;
    $("wsCancel").textContent = tr("Закрыть");
    draw(host, app);
  }
  // Строки могли перерисоваться, пока окно открыто: прежней кнопки уже нет.
  // Событие приходит с задержкой, к этому времени окно могли открыть снова.
  dialog.addEventListener("close", () => {
    if (!dialog.open) buttons.get($("wsBaseStatus")?.dataset.app)?.button.focus();
  });

  function button(app) {
    const element = document.createElement("button");
    element.className = "wsBase";
    element.setAttribute("aria-haspopup", "dialog");
    element.onclick = () => show(app);
    buttons.set(app.id, { button: element, app });
    paint(element, app);
    return element;
  }
  async function update(next) {
    if (loading || next === revision) return;
    loading = true;
    try {
      const result = await api("base-status");
      revision = result.revision;
      bases = new Map(result.bases.map((base) => [base.applicationId, base]));
      for (const id of bases.keys()) known.add(id);
      for (const row of buttons.values()) if (row.button.isConnected) paint(row.button, row.app);
      const host = $("wsBaseStatus");
      const app = dialog.open && host && buttons.get(host.dataset.app)?.app;
      if (app) draw(host, app);
    } catch (error) {
      // Номер версии не меняется, поэтому следующий опрос повторит запрос.
      console.warn("Статус баз не получен", error);
    } finally {
      loading = false;
    }
  }
  return { button, update };
};
