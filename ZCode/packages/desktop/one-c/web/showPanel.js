// The only list of panels. The dock, the system menu and "Другие…" take titles, icons and groups from here.
// button: the existing command that opens the panel. reason: why that command may be disabled.
window.panelList = [
  {id: "navigator", title: tr.mark("Навигатор"), icon: "folder-tree", group: "Разработка", quick: true},
  {id: "inspector", title: tr.mark("Свойства / Структура модуля"), icon: "panel-right", group: "Разработка", quick: true,
    button: "panelToggle", reason: tr.mark("Откройте модуль, форму или объект")},
  {id: "problems", title: tr.mark("Проблемы"), icon: "triangle-alert", group: "Разработка", quick: true,
    button: "toggleProblems", reason: tr.mark("Нет доступных проектов")},
  {id: "wsPanel", title: tr.mark("Приложения"), icon: "database", group: "Разработка", quick: true},
  {id: "processes", title: tr.mark("Процессы"), icon: "list-checks", group: "Разработка", quick: true, button: "toggleProcesses"},
  {id: "wsBasesPanel", title: tr.mark("Информационные базы"), icon: "server", group: "Разработка"},
  {id: "journal", title: tr.mark("Журнал событий"), icon: "logs", group: "Разработка", button: "toggleJournal"},
  {id: "usages", title: tr.mark("Использования"), icon: "file-search", group: "Разработка"},
  {id: "searchPanel", title: tr.mark("Поиск"), icon: "search", group: "Разработка"},
  {id: "dbgPoints", title: tr.mark("Точки останова"), icon: "circle-dot", group: "Отладка", quick: true},
  {id: "dbgTargets", title: tr.mark("Предметы отладки"), icon: "monitor-dot", group: "Отладка"},
  {id: "dbgStack", title: tr.mark("Стек вызовов"), icon: "layers", group: "Отладка"},
  {id: "dbgLocals", title: tr.mark("Локальные переменные"), icon: "variable", group: "Отладка"},
  {id: "dbgWatchPanel", title: tr.mark("Табло"), icon: "eye", group: "Отладка"},
  {id: "dbgCollections", title: tr.mark("Просмотр коллекций"), icon: "table-2", group: "Отладка"},
  {id: "dbgMeasurePanel", title: tr.mark("Замеры"), icon: "gauge", group: "Отладка"},
  {id: "gitChanges", title: tr.mark("Изменения Git"), icon: "git-branch", group: "Гит", quick: true},
  {id: "gitHistory", title: tr.mark("История Git"), icon: "history", group: "Гит"},
  {id: "gitDiff", title: tr.mark("Сравнение Git"), icon: "git-compare", group: "Гит", button: "gitDiffTab"},
];

window.initPanelChoice = function initPanelChoice() {
  const menu = $("panelChoice"), dialog = $("panelDialog"), groups = $("panelGroups");
  const quick = panelList.filter(panel => panel.quick);
  const reason = panel => panel.reason && $(panel.button).disabled ? panel.reason : "";

  function open(panel) {
    if (panelDock.focusDetached?.(panel.id)) return;
    if (reason(panel)) return;
    // The project and the branch are chosen in this perspective only.
    if (panel.group === "Гит") panelDock.switchTo("git");
    if (!panel.button) panelDock.show(panel.id);
    else if (!panelDock.isActive($(panel.id))) $(panel.button).click();
    (document.querySelector('.dockTab[data-panel="' + panel.id + '"]') || $(panel.button)).focus();
  }

  function option(panel, close) {
    const button = document.createElement("button");
    button.innerHTML = icon(panel.icon);
    button.append(tr(panel.title));
    button.title = tr(reason(panel));
    button.disabled = !!button.title;
    button.onclick = () => {
      close();
      open(panel);
    };
    return button;
  }

  function showOthers() {
    groups.replaceChildren(...[tr.mark("Разработка"), tr.mark("Отладка"), tr.mark("Гит")].map(title => {
      const group = document.createElement("fieldset"), legend = document.createElement("legend");
      legend.textContent = tr(title);
      group.append(legend, ...panelList.filter(panel => !panel.quick && panel.group === title)
        .map(panel => option(panel, () => dialog.close())));
      return group;
    }));
    dialog.showModal();
    groups.querySelector("button:enabled").focus();
  }

  for (const host of [menu, groups]) host.onkeydown = e => {
    const items = [...host.querySelectorAll("button:enabled")];
    const index = items.indexOf(document.activeElement);
    const next = {ArrowDown: index + 1, ArrowUp: index - 1, Home: 0, End: items.length - 1}[e.key];
    if (next === undefined) return;
    e.preventDefault();
    items.at(next % items.length).focus();
  };
  $("panelDismiss").onclick = () => dialog.close();

  if (window.oneCPanelsMenu) {
    let sent, icons = {};
    const update = () => {
      const panels = quick.map(panel => ({id: panel.id, title: panel.title, reason: reason(panel), icon: icons[panel.id]}));
      if (sent === JSON.stringify(panels)) return;
      sent = JSON.stringify(panels);
      window.oneCPanelsMenu.update(panels);
    };
    window.oneCPanelsMenu.onCommand(id => {
      if (document.querySelector("dialog[open]")) return;
      const panel = panelList.find(item => item.id === id);
      if (panel) open(panel);
      else showOthers();
    });
    const observer = new MutationObserver(update);
    for (const panel of quick)
      if (panel.reason) observer.observe($(panel.button), {attributes: true, attributeFilter: ["disabled"]});
    update();
    void nativeIcons(quick).then(images => {
      icons = images;
      update();
    }).catch(error => console.error("Panel menu icons", error));
    return;
  }

  const button = $("panelChoiceButton");
  button.hidden = false;
  menu.onbeforetoggle = e => {
    if (e.newState !== "open") return;
    const others = document.createElement("button");
    others.textContent = tr("Другие…");
    others.onclick = () => {
      menu.hidePopover();
      showOthers();
    };
    menu.replaceChildren(...quick.map(panel => option(panel, () => menu.hidePopover())), others);
    menu.querySelector("button:enabled").autofocus = true;
    const rect = button.getBoundingClientRect();
    menu.style.left = Math.max(0, Math.min(rect.left, innerWidth - 260)) + "px";
    menu.style.top = rect.bottom + "px";
  };
};
