// The reader owns the state of every base. This file draws the icon and the summary, baseChanges.js draws the tree.
window.createBaseStatus = ({ modal, projects }) => {
  const dialog = $("wsDialog");
  const problems = {
    missing: "база ещё не обновлялась через IDE",
    invalid: "снимок повреждён или относится к другой конфигурации",
    failed: "не удалось прочитать файлы проекта или снимок",
  };
  // Пакетный Конфигуратор здесь не указан: он может обновить базу динамически.
  const exclusive = {
    ibcmd: "автономный сервер (ibcmd) не работает с открытой базой",
    ibsrv: "через постоянное соединение с автономным сервером IDE запускает его без динамического обновления",
    agent: "через постоянное соединение с Конфигуратором IDE запускает его без динамического обновления",
  };
  const kinds = { added: "Добавлено", changed: "Изменено", deleted: "Удалено" };
  const time = new Intl.DateTimeFormat("ru-RU", { dateStyle: "short", timeStyle: "short" });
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
  function unknownText({ groups }) {
    const unknown = groups.filter((g) => g.state === "unknown");
    if (unknown[0]?.problem === "missing" && unknown.length < groups.length)
      return "Состояние неизвестно: не все проекты обновлялись в этой базе через IDE";
    return "Состояние неизвестно: " + (problems[unknown[0]?.problem] || "расчёт не закончен");
  }
  function describe(base, app) {
    if (!base && known.has(app.id)) return "Этой базы больше нет в рабочей области";
    if (!base || base.calculating) return "Рассчитываем изменения…";
    if (base.state === "none") return "Изменений к обновлению нет";
    if (base.state === "unknown") return unknownText(base);
    const unjudged = base.groups.reduce((sum, g) => sum + (g.unjudgedTotal || 0), 0);
    return "Ожидают изменения: " + total(base.counts).toLocaleString("ru") +
      (base.state === "restructure" ? ". Ожидается реструктуризация базы" : "") +
      (unjudged ? ". Реструктуризацию оценить не удалось: " + unjudged.toLocaleString("ru") : "");
  }
  function badge(base) {
    if (!base || base.calculating) return '<b class="wsBadge">…</b>';
    if (base.state === "restructure") return '<b class="wsBadge wsLock">' + icon("lock") + "</b>";
    return base.state === "unknown" ? '<b class="wsBadge">?</b>' : "";
  }
  function paint(button, app) {
    const base = bases.get(app.id);
    const file = app.base.kind === "file";
    const text = (file ? "Файловая" : "Серверная") + ' база "' + app.base.name + '" · ' + describe(base, app);
    if (button.title === text) return;
    button.innerHTML = icon(file ? "database" : "server") + badge(base);
    button.dataset.state = base?.state || "unknown";
    button.title = text;
    button.setAttribute("aria-label", text);
  }

  function projectGroup(item) {
    const project = projects().find(p => p.id === item.project);
    const extension = project?.kind === "extension";
    const title = (extension ? "Расширение" : "Конфигурация") + (project?.label ? " · " + project.label : "");
    const hint = item.state === "unknown" ? [problems[item.problem], item.details].filter(Boolean).join(". ") :
      "Снимок от " + time.format(item.baselineAt * 1000) + (item.files ? " · Файлов с отличиями " + item.files : "");
    return { item, title, hint, type: extension ? "Extension" : "Configuration" };
  }
  function summary() {
    const host = $("wsBaseStatus"), app = buttons.get(host?.dataset.app)?.app;
    if (!app) return;
    const [status, groups] = host.children;
    const base = bases.get(app.id);
    const ready = diagram.ready(groups);
    status.classList.toggle("wsTreeStatus", ready && !base?.calculating && ["pending", "restructure"].includes(base?.state));
    const text = base?.calculating || ready ? describe(base, app) : "Изменения пересчитаны, обновляем список…";
    if (status.textContent !== text) status.textContent = text;
  }
  function draw(host, app) {
    const base = bases.get(app.id);
    const [status, groups] = host.children;
    const reason = base?.groups.some(g => g.state === "changed") && exclusive[base.mode];
    status.title = reason ? "Обновление требует монопольного доступа. " + reason : "";
    diagram.update(groups, app, (base?.groups || []).map(item => {
      const group = projectGroup(item);
      if (status.title && item.state === "changed") group.hint += "\n" + status.title;
      return group;
    }));
    summary();
  }
  function show(app) {
    modal("Изменения к обновлению · " + app.base.name, '<div id="wsBaseStatus"><div class="wsSummary" role="status"></div>' +
      "<div></div></div>", "", () => {});
    const host = $("wsBaseStatus");
    host.dataset.app = app.id;
    $("wsCancel").textContent = "Закрыть";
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
