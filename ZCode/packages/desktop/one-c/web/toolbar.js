// The bar of buttons in the top line and the list of all its buttons. The actions belong to other modules:
// a button runs a command of ideSettings and repeats the state of the control that the command has elsewhere.
window.buttonBar = (() => {
  const line = "|";
  // This script comes before the common functions, so that the first paint already has the bar.
  const [store, bar, more, overflow, menu, mark, ghost] = ["toolStore", "toolbar", "toolMore", "toolOverflow", "toolList",
    "toolMark", "toolGhost"].map(id => document.getElementById(id));
  const mac = /Mac/.test(navigator.platform);
  const defaults = {
    development: ["save", "undoDraft", "redoDraft", line, "update", "wsDebug", "launch", line,
      "searchTree", "locate", "toggleProblems", "syntaxButton"],
    debug: ["dbgContinue", "dbgStep", "dbgIn", "dbgOut", "dbgCursor", "dbgTerminate", line,
      "point", "dbgShowErrors", "watch", "dbgMeasure", line, "save", "update"],
    git: ["gitRefresh", "gitFetch", "gitPull", "gitPush", line,
      "gitCommit", "gitCreate", "gitCompare", "gitStash", line, "save"],
  };

  // Why a command cannot run now, an empty line when it can.
  const off = (id, reason) => () => !$(id).disabled ? "" : typeof reason === "string" ? reason : reason();
  const base = connected => projects.busy() ? tr("Дождитесь завершения операции с базой") :
    connected && debugTools.connected() ? tr("Отладка уже идёт") : tr("Нет базы у текущей конфигурации");
  const opened = () => active && $("gitDiff").hidden ? "" : tr("Откройте объект или модуль");
  const module = () => active?.mode !== "bsl" || !$("gitDiff").hidden ? tr("Откройте модуль") :
    debugTools.moduleReady() ? "" : tr("Модуль не загружен");
  const stopped = id => off(id, tr("Доступно, когда отладчик остановился"));
  const session = id => off(id, tr("Отладка не запущена"));
  const git = id => () => gitTools.unavailable(id);

  // key: the command whose combination is shown. fixed: a combination that belongs to the editor.
  const groups = {
    [tr("Правка")]: {
      save: { title: tr("Сохранить"), icon: "save", off: off("save", tr("Нет несохранённых изменений")) },
      undoDraft: { title: tr("Отменить", {}, "undo"), icon: "undo-2", fixed: mac ? "⌘Z" : "Ctrl+Z", off: off("undoDraft", tr("Нечего отменять")) },
      redoDraft: { title: tr("Повторить", {}, "redo"), icon: "redo-2", fixed: mac ? "⇧⌘Z" : "Ctrl+Y", off: off("redoDraft", tr("Нечего повторять")) },
    },
    [tr("База")]: {
      update: { title: tr("Обновить базу"), icon: "database-backup", color: "accent", off: off("wsUpdate", base) },
      wsDebug: { title: tr("Запустить отладку"), icon: "bug", color: "green", key: "debug", off: off("wsDebug", () => base(true)) },
      launch: { title: tr("Запустить без отладки"), icon: "play", color: "green", off: off("wsLaunch", base) },
    },
    [tr("Отладка")]: {
      dbgContinue: { title: tr("Продолжить"), icon: "play", color: "green", key: "debug", off: stopped("dbgContinue") },
      dbgStep: { title: tr("Шаг через"), icon: "redo-dot", off: stopped("dbgStep") },
      dbgIn: { title: tr("Шаг в"), icon: "arrow-down-to-dot", off: stopped("dbgIn") },
      dbgOut: { title: tr("Шаг из"), icon: "arrow-up-from-dot", off: stopped("dbgOut") },
      dbgCursor: { title: tr("Идти до курсора"), icon: "mouse-pointer-2", off: () => stopped("dbgCursor")() || module() },
      dbgTerminate: { title: tr("Завершить"), icon: "square", color: "tree-rose", off: off("dbgTerminate",
        () => debugTools.connected() ? tr("Клиент запущен не из IDE") : tr("Отладка не запущена")) },
      dbgDisconnect: { title: tr("Отключить отладчик"), icon: "unplug", off: session("dbgDisconnect") },
      point: { title: tr("Точка останова"), icon: "circle-dot", color: "accent", off: module },
      dbgShowErrors: { title: tr("Остановка по ошибке"), icon: "octagon-alert", color: "tree-rose",
        on: () => $("dbgErrorRules").getAttribute("aria-pressed") === "true" },
      watch: { title: tr("Добавить в табло"), icon: "eye", off: module },
      dbgMeasure: { title: tr("Замер"), icon: "timer", off: session("dbgMeasure"),
        on: () => $("dbgMeasure").classList.contains("recording") },
    },
    [tr("Навигация")]: {
      searchTree: { title: tr("Поиск по метаданным"), icon: "search", off: off("filter", tr("Нет доступных проектов")) },
      locate: { title: tr("Показать в дереве"), icon: "locate-fixed", off: opened },
      toggleProblems: { title: tr("Проблемы"), icon: "circle-alert", off: off("toggleProblems", tr("Нет доступных проектов")),
        on: () => $("toggleProblems").getAttribute("aria-expanded") === "true" },
      syntaxButton: { title: tr("Синтакс-помощник"), icon: "book-open", fixed: mac ? "⌘F1" : "Ctrl+F1" },
      panelToggle: { title: tr("Свойства или структура модуля"), icon: "panel-right",
        off: off("panelToggle", tr("Откройте модуль, форму или объект")), on: () => !$("inspector").hidden },
      codeBack: { title: tr("Назад по коду"), icon: "arrow-left" },
      codeForward: { title: tr("Вперёд по коду"), icon: "arrow-right" },
      foldAll: { title: tr("Свернуть всё в модуле"), icon: "fold-vertical", off: module },
      unfoldAll: { title: tr("Развернуть всё в модуле"), icon: "unfold-vertical", off: module },
    },
    "Git": {
      gitRefresh: { title: tr("Обновить состояние"), icon: "refresh-cw", off: git("gitRefresh") },
      gitFetch: { title: tr("Получить изменения"), icon: "cloud-download", off: git("gitFetch") },
      gitPull: { title: tr("Получить и обновить"), icon: "arrow-down-to-line", off: git("gitPull") },
      gitPush: { title: tr("Отправить"), icon: "arrow-up-from-line", off: git("gitPush") },
      gitCommit: { title: tr("Закоммитить"), icon: "git-commit-horizontal", off: git("gitCommit") },
      gitCreate: { title: tr("Новая ветка"), icon: "git-branch", off: git("gitCreate") },
      gitCompare: { title: tr("Сравнить"), icon: "git-compare", off: git("gitCompare") },
      gitStash: { title: tr("Спрятать изменения"), icon: "archive", off: git("gitStash") },
    },
  };
  const items = Object.assign({}, ...Object.values(groups));
  const buttons = new Map();
  let sets = read(), perspective = "development", ready = false, stop, saving = Promise.resolve();
  // Ends the running drag without a change.
  let cancelDrag;

  const record = value => !!value && typeof value === "object" && !Array.isArray(value);
  const name = value => typeof value === "string" && /^[a-zA-Z]\w{0,63}$/.test(value);
  /** The same rules as in ide_settings.py. */
  function valid(value) {
    return record(value) && Object.keys(value).length <= 16 && Object.entries(value).every(([id, list]) =>
      name(id) && Array.isArray(list) && list.length <= 128 && list.every(item => item === line || name(item)));
  }

  /** The reader has checked the sets and put them into the page. */
  function read() {
    return JSON.parse(document.documentElement.dataset.toolbar || "{}");
  }

  const known = id => Object.hasOwn(items, id);
  const current = () => sets[perspective] || defaults[perspective];
  const hint = id => items[id].fixed || ideSettings.hint(items[id].key || id) || "";
  const reason = id => ready ? items[id].off?.() || "" : tr("Рабочая область открывается");
  const visible = selector => [...bar.querySelectorAll(selector)].filter(node => !node.hidden);

  // The bar is painted after every change of a module, so equal values are not written again.
  function set(node, attribute, value) {
    if (value === undefined) node.removeAttribute(attribute);
    else if (node.getAttribute(attribute) !== value) node.setAttribute(attribute, value);
  }

  function run(node) {
    if (node.getAttribute("aria-disabled") !== "true") ideSettings.run(node.dataset.tool);
  }

  function face(id) {
    const { icon: glyph, color } = items[id];
    return icon(glyph, "", color);
  }

  /** Some buttons live only here, other modules and keys use them by id even when they are off the bar. */
  function button(id) {
    if (buttons.has(id)) return buttons.get(id);
    const own = store.querySelector("#" + id), node = own || document.createElement("button");
    node.classList.add("tool");
    node.dataset.tool = id;
    node.innerHTML = face(id) + "<kbd></kbd>";
    if (!own) node.onclick = () => run(node);
    buttons.set(id, node);
    return node;
  }

  function paint(node) {
    const id = node.dataset.tool, { title, on } = items[id], key = hint(id), why = reason(id);
    const label = title + (key ? " (" + key + ")" : "");
    set(node, "title", why ? label + "\n" + why : label);
    set(node, "aria-label", label);
    if (node.lastChild.textContent !== key) node.lastChild.textContent = key;
    // A pale button keeps the focus and tells the reason. The own buttons are switched by their module.
    if (!node.id) set(node, "aria-disabled", why ? "true" : undefined);
    if (on) set(node, "aria-pressed", String(ready && on()));
  }

  /** The bar is one stop of the Tab key. */
  function setStop() {
    const nodes = visible("button").filter(node => !node.disabled);
    const next = nodes.find(node => node === document.activeElement) || nodes.find(node => node === stop) || nodes[0];
    for (const node of bar.querySelectorAll("button")) node.tabIndex = node === next ? 0 : -1;
  }

  function refresh() {
    if (!ready) watch();
    ready = true;
    for (const node of bar.querySelectorAll("[data-tool]")) paint(node);
    for (const row of overflow.querySelectorAll("[data-tool]")) paintRow(row);
    setStop();
  }

  /** What does not fit goes under the last button in the same order. An open list of it would show the previous state. */
  function fit() {
    if (overflow.matches(":popover-open")) overflow.hidePopover();
    const nodes = [...bar.querySelectorAll("[data-at]")];
    for (const node of nodes) node.hidden = false;
    while (nodes.length && (bar.scrollWidth > bar.clientWidth || !nodes.at(-1).dataset.tool)) nodes.pop().hidden = true;
    setStop();
  }

  /** Lines without buttons around them stay in the list, but are not shown. */
  function render() {
    // A drag remembers a place in the previous set.
    cancelDrag?.();
    const focused = bar.contains(document.activeElement) ? document.activeElement : null;
    const nodes = [];
    let pending;
    for (const [at, id] of current().entries()) {
      if (id === line) {
        if (nodes.length) pending ??= at;
        continue;
      }
      if (!known(id) || nodes.includes(buttons.get(id))) continue;
      if (pending !== undefined) {
        const separator = document.createElement("span");
        separator.className = "toolLine";
        separator.setAttribute("role", "separator");
        separator.dataset.at = pending;
        nodes.push(separator);
        pending = undefined;
      }
      const node = button(id);
      node.dataset.at = at;
      nodes.push(node);
    }
    bar.replaceChildren(...nodes, more);
    for (const [id, node] of buttons) if (node.id && !nodes.includes(node)) {
      delete node.dataset.at;
      store.append(node);
      paint(node);
    }
    for (const node of nodes) if (node.dataset.tool) paint(node);
    fit();
    if (focused?.isConnected && bar.contains(focused)) focused.focus({ preventScroll: true });
  }

  /** Quick changes are written in their order. */
  function write(body) {
    const sent = saving.then(() => projects.post(body, "toolbar"));
    saving = sent.catch(() => {});
    return sent;
  }

  function commit(list) {
    if (list) sets[perspective] = list;
    else delete sets[perspective];
    render();
    for (const row of menu.querySelectorAll("[data-tool]"))
      row.setAttribute("aria-checked", String(current().includes(row.dataset.tool)));
    // Only this perspective: another page may have changed the others.
    write({ toolbar: { [perspective]: list || null } })
      .catch(error => status(tr("Не удалось сохранить кнопки панели. {message}", { message: (error.message) + "" }), true));
  }

  function rowOf(id, role) {
    const row = document.createElement("button");
    row.dataset.tool = id;
    row.setAttribute("role", role);
    row.innerHTML = face(id) + "<span>" + items[id].title + "</span><kbd>" + esc(hint(id)) + "</kbd>";
    return row;
  }

  function paintRow(row) {
    const why = reason(row.dataset.tool);
    set(row, "title", why);
    set(row, "aria-disabled", why ? "true" : undefined);
  }

  function action(title, apply) {
    const row = document.createElement("button");
    row.className = "toolAction";
    row.setAttribute("role", "menuitem");
    row.textContent = title;
    row.onclick = apply;
    return row;
  }

  /** Before the opening, so that the list never moves. toolbar.css limits its width. */
  function place(popover, left) {
    const { bottom } = bar.getBoundingClientRect();
    Object.assign(popover.style, { top: bottom + "px", left: Math.max(4, Math.min(left, innerWidth - 344)) + "px",
      maxHeight: innerHeight - bottom - 8 + "px" });
  }

  function openList(left = bar.getBoundingClientRect().left) {
    const title = $("perspective").querySelector('[value="' + perspective + '"]').title;
    const note = document.createElement("p");
    note.textContent = tr("Перспектива \"{title}\". Отметьте кнопку или перетащите её на панель.", { title: (title) + "" });
    const scroll = document.createElement("div");
    scroll.className = "toolScroll";
    scroll.append(...Object.entries(groups).map(([group, list]) => {
      const host = document.createElement("div"), caption = document.createElement("small");
      host.setAttribute("role", "group");
      host.setAttribute("aria-label", group);
      caption.textContent = group;
      host.append(caption, ...Object.keys(list).map(id => {
        const row = rowOf(id, "menuitemcheckbox");
        row.insertAdjacentHTML("afterbegin", icon("check", "toolCheck"));
        row.setAttribute("aria-checked", String(current().includes(id)));
        row.onclick = () => commit(current().includes(id) ? current().filter(other => other !== id) : [...current(), id]);
        return row;
      }));
      return host;
    }));
    menu.replaceChildren(note, scroll, action(tr("Сбросить панель"), () => commit()), action(tr("Настройка…"), () => {
      menu.hidePopover();
      ideSettings.open("keys");
    }));
    place(menu, left);
    menu.showPopover();
    menu.querySelector("button").focus({ preventScroll: true });
  }

  overflow.onbeforetoggle = e => {
    if (e.newState !== "open") return;
    const rows = [...bar.querySelectorAll("[data-at][hidden]")].map(node => {
      if (!node.dataset.tool) return document.createElement("hr");
      const row = rowOf(node.dataset.tool, "menuitem");
      paintRow(row);
      row.onclick = () => {
        overflow.hidePopover();
        run(row);
      };
      return row;
    });
    if (rows[0]?.tagName === "HR") rows.shift();
    const left = more.getBoundingClientRect().left;
    overflow.replaceChildren(...rows, action(tr("Кнопки панели…"), () => {
      overflow.hidePopover();
      openList(left);
    }));
    overflow.querySelector("button").autofocus = true;
    place(overflow, left);
  };

  function step(e, nodes, back, forward) {
    if (e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return;
    const index = nodes.indexOf(document.activeElement);
    const next = { [forward]: index + 1, [back]: index - 1, Home: 0, End: nodes.length - 1 }[e.key];
    if (next === undefined || !nodes.length) return;
    e.preventDefault();
    nodes.at(next % nodes.length).focus();
  }
  for (const host of [menu, overflow])
    host.onkeydown = e => step(e, [...host.querySelectorAll("button")], "ArrowUp", "ArrowDown");
  bar.onkeydown = e => step(e, visible("button").filter(node => !node.disabled), "ArrowLeft", "ArrowRight");
  bar.addEventListener("focusin", e => {
    stop = e.target;
    setStop();
  });

  bar.oncontextmenu = e => {
    e.preventDefault();
    const left = e.clientX;
    // Linux and macOS ask for the menu before the button is released, and the release would close the list.
    if (e.buttons) window.addEventListener("pointerup", () => setTimeout(() => openList(left)), { once: true });
    else openList(left);
  };

  /** The place in the set under the pointer. Nothing when the pointer is outside of the bar. */
  function target(x, y) {
    const area = bar.getBoundingClientRect(), margin = 10;
    if (x < area.left - margin || x > area.right + margin || y < area.top - margin || y > area.bottom + margin) return;
    const nodes = visible("[data-at]").map(node => ({ at: Number(node.dataset.at), rect: node.getBoundingClientRect() }));
    const before = nodes.find(({ rect }) => x < rect.left + rect.width / 2);
    if (before) return { at: before.at, x: before.rect.left };
    const last = nodes.at(-1);
    return last ? { at: last.at + 1, x: last.rect.right } : { at: current().length, x: area.left };
  }

  function drag(host, down) {
    const source = down.target.closest(host === bar ? "[data-at]" : "[data-tool]");
    if (down.button !== 0 || !down.isPrimary || !source) return;
    const id = source.dataset.tool || line;
    const at = host === bar ? Number(source.dataset.at) : current().indexOf(id);
    const events = new AbortController(), options = { signal: events.signal, capture: true };
    let moving = false, drop;

    function move(e) {
      if (e.pointerId !== down.pointerId) return;
      if (!moving) {
        if (Math.hypot(e.clientX - down.clientX, e.clientY - down.clientY) < 5) return;
        moving = true;
        host.setPointerCapture(down.pointerId);
        ghost.innerHTML = id === line ? "" : face(id);
        ghost.append(document.createElement("span"));
        ghost.showPopover();
        document.body.classList.add("movingTool");
      }
      drop = target(e.clientX, e.clientY);
      ghost.lastChild.textContent = drop || host !== bar ? "" : tr("Убрать с панели");
      ghost.style.left = e.clientX + 10 + "px";
      ghost.style.top = e.clientY + 12 + "px";
      mark.hidden = !drop;
      if (!drop) return;
      const area = bar.getBoundingClientRect();
      Object.assign(mark.style, { left: drop.x - 1 + "px", top: area.top + 5 + "px", height: area.height - 10 + "px" });
    }

    function end(accepted) {
      events.abort();
      cancelDrag = null;
      if (!moving) return;
      ghost.hidePopover();
      mark.hidden = true;
      document.body.classList.remove("movingTool");
      // The release of a dragged button is not a click.
      const swallow = e => {
        e.preventDefault();
        e.stopPropagation();
      };
      window.addEventListener("click", swallow, { capture: true, once: true });
      setTimeout(() => window.removeEventListener("click", swallow, true));
      if (!accepted || !drop && host !== bar) return;
      const list = [...current()];
      if (at >= 0) list.splice(at, 1);
      if (drop) list.splice(at >= 0 && at < drop.at ? drop.at - 1 : drop.at, 0, id);
      if (list.join() !== current().join()) commit(list);
    }

    cancelDrag = () => end(false);
    window.addEventListener("pointermove", move, options);
    window.addEventListener("pointerup", e => { if (e.pointerId === down.pointerId) end(true); }, options);
    window.addEventListener("pointercancel", () => end(false), options);
    window.addEventListener("blur", () => end(false), { signal: events.signal });
    window.addEventListener("keydown", e => {
      if (!moving || e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      end(false);
    }, options);
  }
  for (const host of [bar, menu, overflow]) host.addEventListener("pointerdown", e => drag(host, e));

  /** The controls of the commands change in many places, the bar only looks at them. */
  function watch() {
    const observer = new MutationObserver(refresh);
    const attributes = { attributes: true, attributeFilter: ["disabled", "hidden", "class", "aria-pressed", "aria-expanded"] };
    for (const id of ["wsUpdate", "wsDebug", "wsLaunch", "dbgContinue", "dbgStep", "dbgIn", "dbgOut", "dbgTerminate",
      "dbgCursor", "dbgDisconnect", "dbgMeasure", "dbgErrorRules", "filter", "toggleProblems", "inspector",
      "gitBar", "gitRefresh", "gitCommit", "gitCreate", "gitCompare"]) observer.observe($(id), attributes);
    observer.observe($("gitAction"), { ...attributes, subtree: true });
    observer.observe($("gitStatus"), { attributes: true, attributeFilter: ["title"] });
  }

  if (window.oneCToolbar) window.oneCToolbar.onOpen(() => {
    if (!document.querySelector("dialog[open]")) openList();
  });
  render();
  new ResizeObserver(fit).observe(bar);

  return {
    refresh, valid,
    sets: () => sets,
    /** The last change is written. */
    flush: () => saving,
    /** All the sets at once. The bar changes only after they are saved. */
    async replace(next) {
      await write({ toolbar: next, replace: true });
      sets = next;
      render();
    },
    show(name) {
      perspective = name;
      if (menu.matches(":popover-open")) menu.hidePopover();
      render();
    },
    /** The combinations have changed, and with them the width of the buttons. */
    keysChanged() {
      for (const node of buttons.values()) paint(node);
      fit();
    },
  };
})();
