// A detached panel keeps its nodes and handlers. Only its document changes.
window.createPanelWindows = (main, tabs, render, restoreTab) => {
  const floating = new Map(), actions = new Map(), sizes = new Map();
  let zoom, leaving = false;
  // The Rust shell owns the window of a detached panel and closes it after `panelClosed`.
  const owned = () => window.btDesktop?.panelWindows === true;

  function command(button, title, glyph, click) {
    button.title = title;
    button.setAttribute("aria-label", title);
    button.innerHTML = icon(glyph);
    button.onclick = click;
  }

  function controls(panel) {
    if (panel === main) {
      render();
      // 放大时只修改 main 的类，面板自身的 MutationObserver 看不到这次可见性变化。
      for (const item of main.querySelectorAll(".dock > .panel")) item.dispatchEvent(new Event("panelvisibility"));
      editor?.layout();
      return;
    }
    const { expand, detach, pin } = actions.get(panel.id);
    const out = floating.has(panel.id);
    expand.hidden = out;
    pin.hidden = !out || !window.oneCPanelAction;
    command(expand, zoom === panel ? tr("Восстановить размер панели") : tr("Развернуть панель"),
      zoom === panel ? "minimize-2" : "maximize-2", () => toggle(panel));
    command(detach, out ? tr("Вернуть панель в IDE") : tr("Открепить панель"),
      out ? "panel-bottom-open" : "external-link", () => out ? attach(panel.id) : separate(panel));
  }

  function size() {
    if (!zoom || zoom === main) return;
    const r = main.getBoundingClientRect();
    zoom.style.setProperty("--panel-inset", [r.top, innerWidth-r.right, innerHeight-r.bottom, r.left]
      .map(v => v + "px").join(" "));
  }

  function restoreZoom(except) {
    if (!zoom || zoom.id === except) return;
    const panel = zoom;
    zoom = null;
    panel.classList.remove("panelZoom");
    panel.style.removeProperty("--panel-inset");
    controls(panel);
  }

  function toggle(panel) {
    if (floating.has(panel.id)) return;
    const previous = zoom;
    restoreZoom();
    if (previous === panel) return;
    zoom = panel;
    size();
    panel.classList.add("panelZoom");
    controls(panel);
  }

  new ResizeObserver(size).observe(main);
  window.addEventListener("keydown", e => {
    if (!zoom || zoom === main || e.key !== "Escape" || e.defaultPrevented ||
        document.querySelector("dialog[open], :popover-open, #wsMenu:not([hidden])")) return;
    e.preventDefault();
    restoreZoom();
  });

  function scrollState(panel) {
    const rows = [];
    for (const el of [panel, ...panel.querySelectorAll("*")]) {
      if (el.scrollTop || el.scrollLeft) rows.push([el, el.scrollLeft, el.scrollTop]);
    }
    return () => {
      for (const [el, left, top] of rows) el.scrollTo(left, top);
    };
  }

  function attach(id, closing = false) {
    const entry = floating.get(id);
    if (!entry || leaving) return;
    if (!closing && zoom === main) restoreZoom();
    const { panel, child, doc } = entry;
    // The user may have resized the window: the next detach opens the panel at that size.
    if (child.innerWidth > 0 && child.innerHeight > 0)
      sizes.set(id, [child.innerWidth, child.innerHeight]);
    const restoreScroll = scrollState(panel);
    for (const menu of doc.querySelectorAll("#wsMenu, #context")) {
      menu.hidden = true;
      document.body.append(menu);
    }
    floating.delete(id);
    main.querySelector(".dock").append(panel);
    controls(panel);
    restoreTab(id);
    panel.dispatchEvent(new Event("panelvisibility"));
    restoreScroll();
    if (owned()) window.btDesktop.panelClosed(entry.windowId);
    else if (!closing && !child.closed) child.close();
    if (zoom !== main) tabs.get(id).focus({ preventScroll: true });
    editor?.layout();
  }

  function focus(id) {
    const entry = floating.get(id);
    if (!entry) return false;
    entry.panel.hidden = false;
    if (window.oneCPanelAction) window.oneCPanelAction(id, "focus");
    else entry.child.focus();
    return true;
  }

  function theme(doc) {
    doc.documentElement.lang = document.documentElement.lang;
    doc.body.classList.toggle("dark", document.body.classList.contains("dark"));
    doc.body.dataset.density = document.body.dataset.density || "";
    doc.body.style.cssText = document.body.style.cssText;
    doc.documentElement.style.cssText = document.documentElement.style.cssText;
  }

  function documentKey(e, id) {
    if (e.defaultPrevented || e.isComposing || document.querySelector("dialog[open]")) return;
    if (ideSettings.matches(e, "save")) {
      ideSettings.dispatch(e);
      return;
    }
    if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
    if (e.code === "KeyS" && !e.shiftKey) e.preventDefault();
    if (id !== "inspector" && id !== "structure") return;
    if (!["KeyZ", "KeyY"].includes(e.code) || !$("gitDiff").hidden) return;
    const action = visualShortcut(active, e);
    if (!action) return;
    e.preventDefault();
    e.stopPropagation();
    action();
  }

  const observer = new MutationObserver(() => {
    for (const { doc } of floating.values()) theme(doc);
  });
  for (const node of [document.body, document.documentElement])
    observer.observe(node, { attributes: true, attributeFilter: ["class", "style", "lang", "data-density"] });

  function separate(panel) {
    const id = panel.id;
    if (focus(id)) return;
    // The size the user chose for this panel in this session, else the size of the dock.
    const [width, height] = sizes.get(id) ||
      [Math.min(1100, Math.max(600, panel.clientWidth)), Math.min(850, Math.max(500, panel.clientHeight))];
    // Returns can arrive after another detach or a reload. Give each native window its own id.
    const windowId = owned() ? "w" + crypto.randomUUID().replaceAll("-", "") : id;
    // The shell reads the window id and size from the fragment: the features of `window.open`
    // do not reach WebKitGTK, and the native window needs them before the page is there.
    // Electron and WebView2 take the name and keep the plain address.
    const address = owned() ? "about:blank#bt-panel=" + windowId + "&width=" + Math.round(width) +
      "&height=" + Math.round(height) : "about:blank";
    // WebKit releases a closed window later: the same name would open the panel in the window that
    // is about to disappear. Electron and WebView2 close it at once and know the panel by its name.
    const child = window.open(address, "bt-panel-" + id + (owned() ? "-" + windowId : ""),
      "popup,width=" + width + ",height=" + height);
    if (!child) return status(tr("Не удалось открыть окно панели. Разрешите всплывающие окна."), true);
    const doc = child.document;
    const { title, pin } = actions.get(id);
    doc.title = title + " · Better Tools";
    window.btDesktop?.panelTitle?.(windowId, doc.title);
    const base = doc.createElement("base");
    base.href = document.baseURI;
    doc.head.append(base);
    doc.body.classList.add("panelWindow");
    theme(doc);
    const styles = [...document.head.querySelectorAll('link[rel="stylesheet"]')].map(link => {
      const copy = doc.createElement("link");
      copy.rel = "stylesheet";
      copy.href = link.href;
      return new Promise(resolve => {
        copy.onload = copy.onerror = resolve;
        doc.head.append(copy);
      });
    });
    const host = doc.createElement("div");
    host.className = "dock";
    doc.body.append(host);
    const restoreScroll = scrollState(panel);
    restoreZoom();
    floating.set(id, { child, doc, panel, windowId });
    const bar = panel.firstElementChild;
    bar.classList.remove("grouped");
    bar.querySelector(".dockTabs").append(tabs.get(id));
    host.append(panel);
    // The keys of the detached window are corrected before the page reads them.
    keyLayout.install(child, windowId);
    child.addEventListener("keydown", e => documentKey(e, id), true);
    child.addEventListener("keyup", ideSettings.released, true);
    doc.addEventListener("visibilitychange", () => panel.dispatchEvent(new Event("panelvisibility")));
    panel.dispatchEvent(new Event("panelvisibility"));
    pin.setAttribute("aria-pressed", "false");
    controls(panel);
    child.addEventListener("pagehide", () => {
      if (floating.get(id)?.child === child) attach(id, true);
    }, { once: true });
    doc.addEventListener("pointerdown", e => {
      for (const menu of doc.querySelectorAll("#wsMenu, #context"))
        if (!menu.contains(e.target)) menu.hidden = true;
    });
    doc.addEventListener("keydown", e => {
      const menu = doc.getElementById("wsMenu");
      if (e.key === "Escape" && menu) menu.hidden = true;
    });
    render();
    Promise.all(styles).then(() => {
      if (floating.get(id)?.child === child) restoreScroll();
    }).catch(error => console.warn("Could not restore detached panel scroll position", id, error));
    editor?.layout();
  }

  function install(panel, tab, title) {
    const bar = panel.firstElementChild;
    const button = name => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = name;
      return item;
    };
    const expand = button("panelExpand"), detach = button("panelDetach"), pin = button("panelPin");
    actions.set(panel.id, { expand, detach, pin, title });
    command(pin, tr("Поверх остальных окон"), "pin", () => {
      const pressed = pin.getAttribute("aria-pressed") !== "true";
      window.oneCPanelAction(panel.id, pressed ? "pin" : "unpin");
      pin.setAttribute("aria-pressed", String(pressed));
    });
    const close = bar.querySelector('[data-icon="x"]');
    if (close) {
      close.classList.add("panelHide");
      close.before(pin, detach, expand);
    }
    else bar.append(pin, detach, expand);
    controls(panel);
    tab.ondblclick = () => toggle(panel);
    bar.addEventListener("dblclick", e => {
      if (e.target === bar || e.target.classList.contains("fill")) toggle(panel);
    });
  }

  window.addEventListener("pagehide", () => {
    leaving = true;
    observer.disconnect();
    for (const { child, windowId } of floating.values()) {
      if (owned()) window.btDesktop.panelClosed(windowId);
      else child.close();
    }
  });
  // The shell asks before it closes the window of a panel: the page returns the panel first.
  window.oneCPanelClose = windowId => {
    for (const [id, entry] of floating) {
      if (entry.windowId === windowId) return attach(id, true);
    }
  };
  panelDock.findDetached = id => {
    for (const { doc } of floating.values()) {
      const el = doc.getElementById(id);
      if (el) return el;
    }
  };
  panelDock.restoreZoom = restoreZoom;
  panelDock.focusDetached = focus;
  panelDock.editorZoomed = () => zoom === main;
  panelDock.focusEditor = (raise = true) => {
    if (zoom !== main) restoreZoom();
    if (raise && floating.size) window.focus();
  };
  return {
    install, restoreZoom, toggleEditor: () => toggle(main), focus, attach, detached: id => floating.has(id),
    choices: panel => [
      [actions.get(panel.id).expand.title, zoom === panel ? "minimize-2" : "maximize-2", () => toggle(panel)],
      [tr("Открепить панель"), "external-link", () => separate(panel)],
    ],
    refresh() {
      if (zoom?.hidden) restoreZoom();
      for (const { panel } of floating.values()) panel.hidden = false;
    },
  };
};
