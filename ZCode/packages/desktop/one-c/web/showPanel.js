// The only list of panels. The dock, the system menu and "Другие…" take titles and groups from here.
// button: the existing command that opens the panel. reason: why that command may be disabled.
window.panelList = [
  {id: "navigator", title: "Навигатор", group: "Разработка", quick: true},
  {id: "inspector", title: "Свойства / Структура модуля", group: "Разработка", quick: true,
    button: "panelToggle", reason: "Откройте модуль, форму или объект"},
  {id: "problems", title: "Проблемы BSL", group: "Разработка", quick: true,
    button: "toggleProblems", reason: "Нет доступных проектов"},
  {id: "wsPanel", title: "Приложения", group: "Разработка", quick: true},
  {id: "processes", title: "Процессы", group: "Разработка", quick: true, button: "toggleProcesses"},
  {id: "wsBasesPanel", title: "Информационные базы", group: "Разработка"},
  {id: "journal", title: "Журнал событий", group: "Разработка", button: "toggleJournal"},
  {id: "dbgPoints", title: "Точки останова", group: "Отладка", quick: true},
  {id: "dbgTargets", title: "Предметы отладки", group: "Отладка"},
  {id: "dbgStack", title: "Стек вызовов", group: "Отладка"},
  {id: "dbgLocals", title: "Локальные переменные", group: "Отладка"},
  {id: "dbgWatchPanel", title: "Табло", group: "Отладка"},
  {id: "dbgCollections", title: "Просмотр коллекций", group: "Отладка"},
  {id: "dbgMeasurePanel", title: "Замеры", group: "Отладка"},
  {id: "gitChanges", title: "Изменения Git", group: "Гит", quick: true},
  {id: "gitHistory", title: "История Git", group: "Гит"},
  {id: "gitDiff", title: "Сравнение Git", group: "Гит", button: "gitDiffTab"},
];

window.initPanelChoice = function initPanelChoice() {
  const menu = $("panelChoice"), dialog = $("panelDialog"), groups = $("panelGroups");
  const quick = panelList.filter(panel => panel.quick);
  const reason = panel => panel.reason && $(panel.button).disabled ? panel.reason : "";

  function open(panel) {
    if (reason(panel)) return;
    // The project and the branch are chosen in this perspective only.
    if (panel.group === "Гит") panelDock.switchTo("git");
    if (!panel.button) panelDock.show(panel.id);
    else if (!panelDock.isActive($(panel.id))) $(panel.button).click();
    (document.querySelector('.dockTab[data-panel="' + panel.id + '"]') || $(panel.button)).focus();
  }

  function option(panel, close) {
    const button = document.createElement("button");
    button.textContent = panel.title;
    button.title = reason(panel);
    button.disabled = !!button.title;
    button.onclick = () => {
      close();
      open(panel);
    };
    return button;
  }

  function showOthers() {
    groups.replaceChildren(...["Разработка", "Отладка", "Гит"].map(title => {
      const group = document.createElement("fieldset"), legend = document.createElement("legend");
      legend.textContent = title;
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
    let sent;
    const update = () => {
      const panels = quick.map(panel => ({id: panel.id, title: panel.title, reason: reason(panel)}));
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
    return;
  }

  const button = $("panelChoiceButton");
  button.hidden = false;
  menu.onbeforetoggle = e => {
    if (e.newState !== "open") return;
    const others = document.createElement("button");
    others.textContent = "Другие…";
    others.onclick = () => {
      menu.hidePopover();
      showOthers();
    };
    menu.replaceChildren(...quick.map(panel => option(panel, () => menu.hidePopover())), others);
    const rect = button.getBoundingClientRect();
    menu.style.left = Math.max(0, Math.min(rect.left, innerWidth - 260)) + "px";
    menu.style.top = rect.bottom + "px";
  };
  menu.ontoggle = e => {
    if (e.newState === "open") menu.querySelector("button:enabled").focus();
  };
};
