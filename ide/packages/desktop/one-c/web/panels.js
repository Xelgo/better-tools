// Placement is independent of visibility. A panel keeps its slot while closed.
window.panelDock = {
  // 编辑器放大只遮住面板，不能改变搜索结果等命令所用的选中页签。
  isSelected: panel => !panel.hidden && !panel.classList.contains("dockInactive"),
  isActive: panel => panelDock.isSelected(panel) && !panel.closest("main.panelZoom"),
  // The tree works before the layout is read. The layout then shows the panel of the open module itself.
  bslInspector: () => false,
  bindApplications(onOpen) {
    const apps = $("wsPanel"), bases = $("wsBasesPanel"), toggle = $("applications");
    function update(focus) {
      toggle.setAttribute("aria-expanded", String(!apps.hidden || !bases.hidden));
      panelDock.refresh?.(focus);
      editor?.layout();
    }
    function showPanel(show = true, focus = apps.id) {
      apps.hidden = bases.hidden = !show;
      update(show ? focus : null);
      if (show) onOpen();
    }
    for (const [button, panel] of [[$("wsClose"), bases], [$("wsCloseApps"), apps]]) {
      button.onclick = () => {
        panel.hidden = true;
        update();
      };
    }
    toggle.onclick = () => {
      if (apps.hidden && bases.hidden) {
        showPanel(true, null);
        if (!panelDock.isActive(apps) && !panelDock.isActive(bases)) panelDock.refresh?.(apps.id);
      } else if (apps.hidden) showPanel();
      else if (bases.hidden) showPanel(true, bases.id);
      else if (panelDock.together?.(apps, bases))
        showPanel(!panelDock.isActive(apps) && !panelDock.isActive(bases));
      else if (!panelDock.isActive(apps)) showPanel();
      else if (!panelDock.isActive(bases)) showPanel(true, bases.id);
      else showPanel(false);
    };
    return showPanel;
  },
};
window.initPanels = function initPanels(saved) {
  const main = document.querySelector("main");
  const menu = $("panelMenu"), preview = $("panelPreview");
  const labels = {left: tr("Слева"), right: tr("Справа"), top: tr("Сверху"), bottom: tr("Снизу")};
  const edges = Object.keys(labels);
  const vertical = edge => edge === "left" || edge === "right";
  const dock = edge => main.querySelector('[data-dock-edge="' + edge + '"] .dock');
  const {panels, layouts, presets, named, changedOnly, linkWithEditor} = readDockLayouts(saved, edges, dock);
  const splits = {
    form: ["structure", "elementsPane", "formDivider", "--elements", false],
    preview: ["work", "structure", "splitter", "--above", true],
    fields: ["structure", "elementsPane", "fieldsDivider", "--fieldsWidth", false],
    common: ["objectOtherFields", "standardArea", "commonDivider", "--standardHeight", true],
    role: ["rights", "roleGrid", "roleDivider", "--roleGridWidth", false],
  };
  let windows;
  const visible = () => panels.filter(panel => windows?.detached(panel.id)
    ? layout.visible.includes(panel.id) : !panel.hidden).map(panel => panel.id);
  let perspective = "development", layout = layouts.development;
  // The choice for modules is separate from `visible`: forms and other tabs hide the inspector themselves.
  for (const item of Object.values(layouts))
    item.inspector ??= item === layouts.development || item.visible.includes("inspector");
  panelDock.bslInspector = () => layout.inspector;
  panelDock.rememberInspector = visible => {
    if (layout.inspector === visible) return;
    layout.inspector = visible;
    save();
  };
  const areaOf = id => dockTree.groups(layout).find(area => area.tabs.includes(id));
  const open = id => !windows.detached(id) && !$(id).hidden;
  const available = id => open(id) && !layout.autoHide.includes(id);
  const selected = area => available(area.active) ? area.active : area.tabs.find(available);
  const tabs = new Map();
  windows = createPanelWindows(main, tabs, renderDocks, id => {
    const area = areaOf(id);
    if (area) area.active = id;
    $(id).hidden = false;
    if (layout.autoHide.includes(id) && !panelDock.editorZoomed()) peek = id;
    renderDocks();
  });
  let saving = Promise.resolve();
  gitTree.initFilter(changedOnly, save);
  const linkButton = $("linkWithEditor");
  linkButton.ariaPressed = String(!!linkWithEditor);
  linkButton.onclick = () => {
    const enabled = linkButton.ariaPressed !== "true";
    linkButton.ariaPressed = String(enabled);
    if (enabled && active) locate(tabTreeNode(active));
    save();
  };
  function save() {
    layout.visible = visible();
    const {development, ...perspectives} = layouts;
    const body = JSON.stringify({...development, perspectives, named, changedOnly: gitTree.changedOnly || undefined,
      linkWithEditor: linkButton.ariaPressed === "true" || undefined});
    saving = saving.then(async () => {
      const response = await apiFetch("layout", {
        method: "POST", keepalive: new Blob([body]).size < 60000, body,
        headers: {"Content-Type": "application/json", "X-1C-Editor": "1"},
      });
      // 只检查状态码会让未读响应占用页面的 keepalive 配额，后续保存会在发出前失败。
      const result = await response.json();
      if (!response.ok || !result.saved) throw Error();
    }).catch(() => status(tr("Не удалось сохранить расположение панелей"), true));
  }
  function size(key, value) {
    if (value == null && key === "left" && perspective === "debug" &&
        dockTree.leaves(layout.docks.left).some(area => area.tabs.includes("navigator"))) value = layouts.development.sizes.left;
    const split = splits[key];
    const target = split ? $(split[0]) : dock(key).parentElement;
    const property = split ? split[3] : "--size";
    if (value == null) target.style.removeProperty(property);
    else target.style.setProperty(property, value + (split ? "%" : "px"));
  }
  const flyout = $("dockFlyout"), rails = {}, railButtons = new Map();
  const branches = new WeakMap();
  let peek = null;
  for (const edge of edges) {
    const frame = dock(edge).parentElement;
    const rail = rails[edge] = document.createElement("div");
    rail.className = "dockRail";
    rail.dataset.edge = edge;
    rail.hidden = true;
    if (edge === "left" || edge === "top") frame.before(rail);
    else frame.after(rail);
  }
  function positionFlyout() {
    if (!peek) return;
    const edge = railButtons.get(peek).parentElement.dataset.edge;
    const rail = rails[edge].getBoundingClientRect();
    const bounds = (vertical(edge) ? $("middle") : main).getBoundingClientRect();
    const width = vertical(edge) ? Math.min(bounds.width - rail.width, layout.sizes[edge] || 380) : rail.width;
    const height = vertical(edge) ? rail.height : Math.min(bounds.height - rail.height, layout.sizes[edge] || 285);
    const left = edge === "right" ? rail.left - width : edge === "left" ? rail.right : rail.left;
    const top = edge === "bottom" ? rail.top - height : edge === "top" ? rail.bottom : rail.top;
    Object.assign(flyout.style, {width: width + "px", height: height + "px", left: left + "px", top: top + "px"});
  }
  function collapse() {
    if (!peek) return;
    windows.restoreZoom();
    peek = null;
    renderDocks();
  }
  function toggleAutoHide(id) {
    windows.restoreZoom();
    peek = null;
    if (layout.autoHide.includes(id)) {
      layout.autoHide = layout.autoHide.filter(key => key !== id);
      areaOf(id).active = id;
    } else layout.autoHide.push(id);
    renderDocks();
    save();
    (available(id) ? tabs : railButtons).get(id).focus({preventScroll: true});
  }
  new ResizeObserver(positionFlyout).observe($("middle"));
  document.addEventListener("pointerdown", e => {
    if (peek && !e.target.closest("#dockFlyout, .dockRail, :popover-open, dialog, #context, #wsMenu, footer, header"))
      collapse();
  }, true);
  main.addEventListener("focusin", e => {
    if (peek && !e.target.closest(".dockRail, :popover-open, dialog")) collapse();
  });
  window.addEventListener("keydown", e => {
    if (peek && e.key === "Escape" && !e.defaultPrevented &&
        !document.querySelector("dialog[open], :popover-open, #wsMenu:not([hidden]), #context:not([hidden])")) {
      const button = railButtons.get(peek);
      e.preventDefault();
      collapse();
      button.focus();
    }
  });
  function insert(host, child, index) {
    if (host.children[index] !== child) host.insertBefore(child, host.children[index] || null);
  }
  function renderGroup(area, append) {
    const active = selected(area);
    const here = area.tabs.filter(id => !windows.detached(id));
    const grouped = here.filter(available).length > 1;
    let index = 0;
    for (const id of here) {
      const panel = $(id), tab = tabs.get(id);
      const auto = layout.autoHide.includes(id);
      const current = id === active || id === peek;
      panel.classList.toggle("dockInactive", !current);
      panel.firstElementChild.classList.toggle("grouped", id === active && grouped);
      panel.style.flexGrow = area.weight;
      if (id === peek) insert(flyout, panel, 0);
      else append(panel);
      tab.hidden = panel.hidden;
      tab.setAttribute("aria-selected", String(current));
      tab.tabIndex = current ? 0 : -1;
      const own = auto || !active;
      const strip = $(own ? id : active).firstElementChild.querySelector(".dockTabs");
      insert(strip, tab, own ? 0 : index++);
    }
    return active && $(active);
  }
  function renderNodes(host, nodes, direction, used) {
    let previous, index = 0;
    const append = child => insert(host, child, index++);
    for (const node of nodes) {
      let element;
      if (node.children) {
        let split = branches.get(node);
        if (!split) {
          split = document.createElement("div");
          split.className = "dock dockSplit";
          split.dataset.axis = node.axis;
          branches.set(node, split);
        }
        used.add(split);
        append(split);
        split.style.flexGrow = node.weight;
        split.hidden = !renderNodes(split, node.children, node.axis, used);
        if (!split.hidden) element = split;
      } else element = renderGroup(node, append);
      if (!element) continue;
      if (previous) {
        element.before(areaSeparator(direction, previous.node, node, previous.element, element));
        index++;
      }
      previous = {node, element};
    }
    return !!previous;
  }
  function renderDocks() {
    windows.refresh();
    if (peek && (!open(peek) || !layout.autoHide.includes(peek))) peek = null;
    flyout.hidden = !peek;
    const used = new Set();
    main.querySelectorAll(".areaGrip").forEach(grip => grip.remove());
    for (const edge of edges) {
      const nodes = layout.docks[edge];
      const rail = rails[edge];
      const ids = dockTree.leaves(nodes).flatMap(area => area.tabs).filter(id => layout.autoHide.includes(id) && open(id));
      rail.hidden = !ids.length;
      for (const [index, id] of ids.entries()) {
        const button = railButtons.get(id);
        button.setAttribute("aria-expanded", String(peek === id));
        insert(rail, button, index);
      }
      while (rail.children.length > ids.length) rail.lastChild.remove();
      renderNodes(dock(edge), nodes, dockTree.axis(edge), used);
    }
    for (const el of main.querySelectorAll(".dockSplit")) if (!used.has(el)) el.remove();
    positionFlyout();
    $("applications").setAttribute("aria-expanded", String(!$("wsPanel").hidden || !$("wsBasesPanel").hidden));
    for (const [button, id] of [["toggleProcesses", "processes"], ["toggleProblems", "problems"],
      ["toggleJournal", "journal"], ["toggleDebug", "dbgTargets"]]) {
      $(button).setAttribute("aria-expanded", String(panelDock.isActive($(id))));
    }
  }
  function applyLayout(next) {
    layout = layouts[perspective] = next;
    restore();
    save();
    editor?.layout();
  }
  const resetLayout = () => applyLayout(structuredClone(presets[perspective]));
  initLayoutMenu({
    named, perspective: () => perspective, snapshot: () => structuredClone({...layout, visible: visible()}),
    apply: applyLayout, reset: resetLayout, save,
  });
  function restore() {
    peek = null;
    $("layoutMenu").hidePopover();
    windows.restoreZoom();
    for (const panel of panels) if (!windows.detached(panel.id)) panel.hidden = !layout.visible.includes(panel.id);
    // A comparison may cover the module, its panel cannot be closed then.
    const module = active?.ready && active.mode === "bsl" && !$("panelToggle").disabled;
    if (module && !windows.detached("inspector")) $("inspector").hidden = !layout.inspector;
    if (module && layout.inspector) paintPalette(active);
    $("panelToggle").classList.toggle("pressed", !$("inspector").hidden);
    renderDocks();
    for (const edge of edges) {
      size(edge, layout.sizes[edge]);
    }
    for (const [key, [parent]] of Object.entries(splits)) {
      $(parent).classList.toggle("flip-" + key, layout.flipped.includes(key));
      size(key, layout.sizes[key]);
    }
  }

  // Capture only the handle. Moving the actual node is deferred until release.
  function gesture(handle, start) {
    handle.addEventListener("pointerdown", down => {
      if (handle.ownerDocument !== document || handle.closest(".panel.panelZoom")) return;
      if (down.button !== 0 || !down.isPrimary) return;
      const action = start(down);
      if (!action) return;
      const ctrl = new AbortController();
      const options = {signal: ctrl.signal};
      const capture = down.target.closest(".panelHandle, #wsBases button") || handle;
      capture.setPointerCapture(down.pointerId);
      function end(cancelled) {
        ctrl.abort();
        if (capture.hasPointerCapture(down.pointerId)) capture.releasePointerCapture(down.pointerId);
        action.end(cancelled);
      }
      // On the window: a list painted again takes the captured row away, and the events go to the element under the pointer.
      window.addEventListener("pointermove", e => {
        if (e.pointerId === down.pointerId) action.move(e);
      }, options);
      window.addEventListener("pointerup", e => {
        if (e.pointerId === down.pointerId) end(false);
      }, options);
      window.addEventListener("pointercancel", () => end(true), options);
      capture.addEventListener("lostpointercapture", () => end(true), options);
      window.addEventListener("blur", () => end(true), options);
      window.addEventListener("keydown", e => {
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          end(true);
        }
      }, {capture: true, signal: ctrl.signal});
    });
  }

  function separator(key, handle, first, horizontal, reversed, label) {
    const dimension = horizontal ? "height" : "width";
    const coord = horizontal ? "clientY" : "clientX";
    const split = splits[key];
    const scale = () => split ? 100 / $(split[0]).getBoundingClientRect()[dimension] : 1;
    const current = () => first.getBoundingClientRect()[dimension] * scale();
    const clamp = value => {
      const min = split ? 22 : horizontal ? 140 : 240;
      const max = split ? (key === "preview" ? 75 : 78) :
        horizontal ? main.clientHeight / 2 : main.clientWidth - 325;
      return Math.round(Math.max(min, Math.min(max, value)));
    };
    function commit(value) {
      if (value == null) delete layout.sizes[key];
      else layout.sizes[key] = value;
      size(key, value);
      save();
    }
    handle.tabIndex = 0;
    handle.setAttribute("role", "separator");
    handle.setAttribute("aria-orientation", horizontal ? "horizontal" : "vertical");
    if (label) handle.setAttribute("aria-label", label);
    gesture(handle, down => {
      const origin = current(), factor = scale() * (reversed() ? -1 : 1);
      // 拖动中途停顿也不应触发昂贵的预览布局。取消、失焦和释放共用 end。
      let finish;
      panelDock.resizing = new Promise(resolve => { finish = resolve; });
      let next;
      return {
        move(e) {
          next = clamp(origin + (e[coord] - down[coord]) * factor);
          size(key, next);
        },
        end(cancelled) {
          panelDock.resizing = null;
          finish();
          if (cancelled) size(key, layout.sizes[key]);
          else if (next != null) commit(next);
        },
      };
    });
    handle.onkeydown = e => {
      const keys = horizontal ? ["ArrowUp", "ArrowDown"] : ["ArrowLeft", "ArrowRight"];
      if (!keys.includes(e.key)) return;
      e.preventDefault();
      const delta = (split ? 3 : 16) * ((e.key === keys[0]) === reversed() ? 1 : -1);
      commit(clamp(current() + delta));
    };
    handle.ondblclick = () => commit(null);
  }

  function areaSeparator(direction, first, second, a, b) {
    const grip = document.createElement("div");
    grip.className = "areaGrip";
    const column = direction === "y";
    grip.tabIndex = 0;
    grip.setAttribute("role", "separator");
    grip.setAttribute("aria-orientation", column ? "horizontal" : "vertical");
    grip.setAttribute("aria-label", tr("Размер соседних областей"));
    const length = column ? "height" : "width";
    const coord = column ? "clientY" : "clientX";
    function resize() {
      const origin = a.getBoundingClientRect()[length];
      const span = origin + b.getBoundingClientRect()[length];
      const sum = first.weight + second.weight;
      const min = parseFloat(getComputedStyle(a)[column ? "minHeight" : "minWidth"]);
      const max = span - parseFloat(getComputedStyle(b)[column ? "minHeight" : "minWidth"]);
      let weight = first.weight;
      function draw(value) {
        a.style.flexGrow = value;
        b.style.flexGrow = sum - value;
      }
      return {
        adjust(delta) {
          if (max <= min) return;
          const size = Math.min(max, Math.max(min, origin + delta));
          weight = Math.max(1, Math.min(sum - 1, Math.round(sum * size / span)));
          draw(weight);
        },
        end(cancelled) {
          if (cancelled) return draw(first.weight);
          if (weight === first.weight) return;
          first.weight = weight;
          second.weight = sum - weight;
          save();
        },
      };
    }
    gesture(grip, down => {
      const action = resize();
      return {move: e => action.adjust(e[coord] - down[coord]), end: action.end};
    });
    grip.onkeydown = e => {
      const keys = column ? ["ArrowUp", "ArrowDown"] : ["ArrowLeft", "ArrowRight"];
      if (!keys.includes(e.key)) return;
      e.preventDefault();
      const action = resize();
      action.adjust(e.key === keys[0] ? -16 : 16);
      action.end(false);
    };
    return grip;
  }

  function openMenu(button, choices) {
    menu.replaceChildren();
    function option(label, glyph, apply) {
      const item = document.createElement("button");
      item.innerHTML = icon(glyph);
      item.append(label);
      item.onclick = () => {
        menu.hidePopover();
        apply();
        if (button.ownerDocument === document && button.offsetWidth) button.focus({preventScroll: true});
      };
      menu.append(item);
    }
    for (const choice of choices) option(...choice);
    option(tr("Сбросить расположение панелей"), "rotate-ccw", resetLayout);
    const rect = button.getBoundingClientRect();
    menu.showPopover();
    menu.style.left = Math.max(0, Math.min(rect.left, innerWidth - menu.offsetWidth)) + "px";
    menu.style.top = Math.max(0, Math.min(rect.bottom, innerHeight - menu.offsetHeight)) + "px";
    menu.firstChild.focus();
  }

  function movable(bar, title, choices, destination, wholeBar = false) {
    const button = document.createElement("button");
    button.className = "panelHandle";
    button.innerHTML = icon("grip-vertical");
    button.title = wholeBar ? tr("Перетащите группу или выберите расположение") :
      tr("Перетащите панель или выберите расположение");
    button.setAttribute("aria-label", tr("Переместить панель «{title}»", { title: (title) + "" }));
    button.setAttribute("aria-controls", menu.id);
    bar.prepend(button);
    if (wholeBar) {
      bar.classList.add("panelBar");
      const tab = tabs.get(bar.parentElement.id);
      tab.oncontextmenu = e => {
        if (tab.ownerDocument !== document) return;
        e.preventDefault();
        activate(tab.dataset.panel);
        openMenu(tab, choices());
      };
    }
    draggable(wholeBar ? bar : button, button, destination, () => openMenu(button, choices()));
  }

  function draggable(handle, button, destination, click) {
    let dragged = false;
    if (button) button.onclick = e => {
      if (!dragged || !e.detail) click();
    };
    gesture(handle, down => {
      const row = down.target.closest("#wsBases button");
      if (!button && !row?.ondblclick) return;
      if (button && !button.contains(down.target) && down.target.closest("button, input, select, label, a")) return;
      dragged = false;
      let drop;
      return {
        move(e) {
          if (!dragged && Math.hypot(e.clientX - down.clientX, e.clientY - down.clientY) < 5) return;
          dragged = true;
          document.body.classList.add("movingPanel");
          compass.hidden = true;
          drop = destination(e.clientX, e.clientY, row, down.target.closest(".panelHandle"));
          preview.hidden = !drop;
          if (drop) {
            preview.dataset.label = drop.label || "";
            for (const prop of ["left", "top", "width", "height"])
              preview.style[prop] = drop.rect[prop] + "px";
          }
        },
        end(cancelled) {
          compass.hidden = true;
          preview.hidden = true;
          document.body.classList.remove("movingPanel");
          if (cancelled) return;
          if (drop) drop.apply();
        },
      };
    });
  }
  // 隐藏表示面板已关闭，非活动标签只隐藏内容，保留原有搜索和编辑状态。
  function refreshPanels(id) {
    if (id && windows.focus(id)) return;
    if (id) {
      windows.restoreZoom(id);
      peek = layout.autoHide.includes(id) && open(id) ? id : null;
    }
    const area = id && areaOf(id);
    const changed = area && available(id) && area.active !== id;
    if (changed) area.active = id;
    renderDocks();
    if (changed || visible().join() !== layout.visible.join()) save();
  }

  function activate(id) {
    refreshPanels(id);
    tabs.get(id).focus({preventScroll: true});
    tabs.get(id).scrollIntoView({block: "nearest", inline: "nearest"});
  }

  function place(id, edge, options = {}) {
    windows.restoreZoom();
    peek = null;
    dockTree.place(layout, areaOf(id), id, edge, options);
    renderDocks();
    tabs.get(id).scrollIntoView({block: "nearest", inline: "nearest"});
    save();
  }

  const compass = $("dockCompass");
  for (const [side, glyph] of Object.entries({top: "arrow-up", left: "arrow-left", center: "panels-top-left",
    right: "arrow-right", bottom: "arrow-down"})) {
    const mark = document.createElement("span");
    mark.dataset.side = side;
    mark.innerHTML = icon(glyph);
    compass.append(mark);
  }

  function dropSide(rect, x, y, edge, heading) {
    const cx = rect.left + rect.width / 2, cy = rect.top + rect.height / 2;
    compass.style.left = cx + "px";
    compass.style.top = cy + "px";
    compass.hidden = false;
    const dx = x - cx, dy = y - cy;
    const horizontal = dx < 0 ? "left" : "right", verticalSide = dy < 0 ? "top" : "bottom";
    const across = Math.abs(dx) / rect.width > .22;
    const along = Math.abs(dy) / rect.height > .22;
    let side = "center";
    if (Math.max(Math.abs(dx), Math.abs(dy)) < 51) {
      if (Math.max(Math.abs(dx), Math.abs(dy)) > 17) side = Math.abs(dx) > Math.abs(dy) ? horizontal : verticalSide;
    } else if (!heading) {
      if (along && (!across || vertical(edge))) side = verticalSide;
      else if (across) side = horizontal;
    }
    for (const mark of compass.children) mark.classList.toggle("chosen", mark.dataset.side === side);
    return side;
  }

  function dockTarget(id, x, y, group) {
    const bounds = main.getBoundingClientRect();
    if (x < bounds.left || x > bounds.right || y < bounds.top || y > bounds.bottom) return;
    const hit = document.elementFromPoint(x, y);
    const panel = hit?.closest("[data-dock-edge] .dock > .panel");
    if (panel) {
      const edge = panel.closest("[data-dock-edge]").dataset.dockEdge;
      const target = areaOf(panel.id);
      const same = target.tabs.includes(id);
      if (same && (group || target.tabs.length === 1)) return;
      const rect = panel.getBoundingClientRect();
      const onCompass = Math.abs(x - rect.left - rect.width / 2) < 51 &&
        Math.abs(y - rect.top - rect.height / 2) < 51;
      const tab = !onCompass && hit.closest(".dockTab");
      if (tab) {
        const anchor = tab.dataset.panel;
        if (anchor === id) return;
        const mark = tab.getBoundingClientRect();
        const after = x >= mark.left + mark.width / 2;
        mark.x = (after ? mark.right : mark.left) - 2;
        mark.width = 4;
        return {rect: mark, apply: () => place(id, edge, {target, group, join: true, after, anchor})};
      }
      const side = dropSide(rect, x, y, edge, hit.closest(".panelBar"));
      if (side === "center") {
        if (same) return;
        return {rect, label: group ? tr("Объединить группы") : tr("Добавить вкладку"),
          apply: () => place(id, edge, {target, group, join: true})};
      }
      if (side === "top" || side === "bottom") {
        const height = rect.height * dockTree.share(edge, target, side);
        if (side === "bottom") rect.y += rect.height - height;
        rect.height = height;
      } else {
        rect.width /= 2;
        if (side === "right") rect.x += rect.width;
      }
      return {rect, label: labels[side], apply: () => place(id, edge, {target, group, side})};
    }
    const distances = {
      left: (x - bounds.left) / bounds.width, right: (bounds.right - x) / bounds.width,
      top: (y - bounds.top) / bounds.height, bottom: (bounds.bottom - y) / bounds.height,
    };
    const edge = hit?.closest("[data-dock-edge]")?.dataset.dockEdge ||
      edges.reduce((a, b) => distances[a] < distances[b] ? a : b, "left");
    if (distances[edge] > 0.23 && !hit?.closest("[data-dock-edge]")) return;
    const column = vertical(edge);
    const rect = dock(edge).getBoundingClientRect();
    if (!rect.width) {
      const area = (column ? $("middle") : main).getBoundingClientRect();
      const thickness = layout.sizes[edge] || (column ? area.width / 4 : area.height / 4);
      rect.width = column ? Math.min(area.width - 325, thickness) : area.width;
      rect.height = column ? area.height : Math.min(area.height / 2, thickness);
      rect.x = edge === "right" ? area.right - rect.width : area.left;
      rect.y = edge === "bottom" ? area.bottom - rect.height : area.top;
    } else {
      const count = layout.docks[edge].filter(node => dockTree.leaves([node]).some(selected)).length + 1;
      if (column) {
        rect.height /= count;
        rect.y += (count - 1) * rect.height;
      } else {
        rect.width /= count;
        rect.x += (count - 1) * rect.width;
      }
    }
    return {rect, label: labels[edge], apply: () => place(id, edge, {group})};
  }

  for (const edge of edges) {
    const frame = dock(edge).parentElement;
    separator(edge, frame.querySelector(".dockGrip"), frame, !vertical(edge),
      () => edge === "bottom" || edge === "right", tr("Размер панелей · {edge}", { edge: (labels[edge]) + "" }));
  }
  for (const panel of panels) {
    const id = panel.id, bar = panel.firstElementChild;
    const heading = bar.firstElementChild;
    const {title: caption, icon: glyph} = panelList.find(item => item.id === id);
    const title = tr(caption);
    panel.classList.add("panel");
    const strip = document.createElement("div");
    strip.className = "dockTabs";
    strip.setAttribute("role", "tablist");
    strip.setAttribute("aria-label", tr("Панели"));
    const tab = document.createElement("button");
    tab.className = "dockTab";
    tab.dataset.panel = id;
    tab.title = title;
    tab.setAttribute("aria-label", title);
    tab.innerHTML = icon(glyph);
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", id);
    heading.before(strip);
    tab.append(heading);
    strip.append(tab);
    tabs.set(id, tab);
    windows.install(panel, tab, title);
    const railButton = document.createElement("button");
    railButton.dataset.peek = id;
    railButton.title = title;
    railButton.setAttribute("aria-controls", id);
    railButton.innerHTML = icon(glyph);
    railButton.append(title);
    railButton.onclick = () => {
      if (peek === id) collapse();
      else activate(id);
    };
    railButtons.set(id, railButton);
    const pin = document.createElement("button");
    pin.className = "dockPin";
    pin.title = tr("Закрепить панель");
    pin.setAttribute("aria-label", pin.title);
    pin.innerHTML = icon("pin");
    pin.onclick = () => toggleAutoHide(id);
    bar.querySelector(".panelDetach").before(pin);
    const destination = (x, y, row, handle) => dockTarget(id, x, y, !!handle && peek !== id);
    draggable(tab, tab, destination, () => activate(id));
    tab.onkeydown = e => {
      if (windows.detached(id)) return;
      if (id === peek) return;
      const ids = areaOf(id).tabs.filter(available);
      const offset = ids.indexOf(id);
      const target = {ArrowLeft: (offset + ids.length - 1) % ids.length,
        ArrowRight: (offset + 1) % ids.length, Home: 0, End: ids.length - 1}[e.key];
      if (target === undefined) return;
      e.preventDefault();
      activate(ids[target]);
    };
    movable(bar, title, () => {
      const choices = edges.map(edge => [labels[edge], "panel-" + edge, () => place(id, edge)]);
      for (const edge of edges) {
        for (const area of dockTree.leaves(layout.docks[edge])) {
          const other = selected(area);
          if (other && !area.tabs.includes(id)) choices.push([
            tr("Во вкладки с «{textContent}»", { textContent: (tabs.get(other).textContent) + "" }), "panels-top-left",
            () => place(id, edge, {target: area, join: true}),
          ]);
        }
      }
      const auto = layout.autoHide.includes(id);
      const nav = areaOf("navigator");
      if (!auto && selected(nav) === "navigator" && !nav.tabs.includes(id) &&
          dockTree.leaves(layout.docks.left).includes(nav)) {
        choices.unshift([tr("Перенести группу под навигатор"), "panel-bottom",
          () => place(id, "left", {target: nav, side: "bottom", group: true})]);
      }
      return [...windows.choices(panel),
        [auto ? tr("Закрепить панель") : tr("Автоматически скрывать"), auto ? "pin" : "pin-off",
          () => toggleAutoHide(id)], ...choices];
    }, destination, true);
  }
  draggable($("wsBases"), null, (x, y, row) => {
    const hit = document.elementFromPoint(x, y);
    const tab = hit?.closest(".dockTab");
    const target = tab || hit?.closest("#wsPanel");
    if (!target || (tab && tab !== tabs.get("wsPanel"))) return;
    return {
      rect: target.getBoundingClientRect(),
      label: tr("Привязать базу"),
      apply() {
        const current = [...$("wsBases").children].find(el => el.dataset.base === row.dataset.base);
        if (!current?.ondblclick || $("wsPanel").hidden) return;
        if (tab) activate("wsPanel");
        current.ondblclick();
      },
    };
  });
  restore();
  panelDock.toggleEditor = () => {
    if (!active && $("gitDiff").hidden) return;
    collapse();
    windows.toggleEditor();
    if (!$("gitDiff").hidden) $("gitDiffTab").focus({preventScroll: true});
    else if (active?.model) editor.focus();
    else document.querySelector("#tabs .tab.active")?.focus({preventScroll: true});
  };
  panelDock.refresh = refreshPanels;
  panelDock.show = (id, open = true) => {
    if (windows.detached(id)) {
      if (open) windows.focus(id);
      else windows.attach(id);
      return;
    }
    $(id).hidden = !open;
    refreshPanels(open ? id : null);
    if (open) tabs.get(id).scrollIntoView({block: "nearest", inline: "nearest"});
    editor?.layout();
  };
  panelDock.switchTo = name => {
    if (perspective === name || !Object.hasOwn(layouts, name)) return;
    layout.visible = visible();
    perspective = name;
    for (const button of $("perspective").children)
      button.setAttribute("aria-pressed", String(button.value === name));
    layout = layouts[name];
    $("gitBar").hidden = $("gitDiffTab").hidden = name !== "git";
    buttonBar.show(name);
    gitTools.showComparison(name === "git");
    restore();
    editor?.layout();
    if (name === "git") gitTools.open();
  };
  for (const button of $("perspective").children) {
    button.onclick = () => panelDock.switchTo(button.value);
    button.disabled = false;
  }
  panelDock.together = (a, b) => areaOf(a.id) === areaOf(b.id);

  function bindSplit(key) {
    const [, first, handle, , horizontal] = splits[key];
    separator(key, $(handle), $(first), horizontal, () => layout.flipped.includes(key),
      key === "preview" ? tr("Высота состава формы") : null);
  }
  for (const key of Object.keys(splits)) if (key !== "role") bindSplit(key);
  function flip(key) {
    const index = layout.flipped.indexOf(key);
    if (index < 0) layout.flipped.push(key);
    else layout.flipped.splice(index, 1);
    $(splits[key][0]).classList.toggle("flip-" + key, index < 0);
    save();
  }

  function paired(bar, title, pair, sibling) {
    const isForm = () => $("work").classList.contains("withForm");
    movable(bar, title, () => {
      const key = pair();
      const choices = [[key === "common" ? tr("Поменять реквизиты местами") : tr("Поменять колонки местами"),
        key === "common" ? "arrow-up-down" : "arrow-left-right", () => flip(key)]];
      if (isForm()) choices.push([layout.flipped.includes("preview") ? tr("Состав над формой") : tr("Состав под формой"),
        "panel-top", () => flip("preview")]);
      if (key === "common") choices.push([tr("Поменять колонки местами"), "arrow-left-right", () => flip("fields")]);
      return choices;
    }, (x, y) => {
      const hit = document.elementFromPoint(x, y);
      if (isForm() && $("preview").contains(hit))
        return {rect: $("preview").getBoundingClientRect(), apply: () => flip("preview")};
      if (pair() === "common" && $("elementsPane").contains(hit))
        return {rect: $("elementsPane").getBoundingClientRect(), apply: () => flip("fields")};
      const target = sibling();
      if (target.contains(hit)) return {rect: target.getBoundingClientRect(), apply: () => flip(pair())};
    });
  }
  paired($("elementsPane").firstElementChild, tr("Состав"),
    () => $("structure").classList.contains("objectData") ? "fields" : "form",
    () => $("structure").classList.contains("objectData") ? $("objectOtherFields") : $("dataPane"));
  paired($("dataPane").firstElementChild, tr("Данные формы"), () => "form", () => $("elementsPane"));
  // The role editor rebuilds its table on tab changes and the title on selection.
  window.bindRolePanels = bar => {
    if (!bar) return bindSplit("role");
    paired(bar, tr("Права объекта"), () => "role", () => $("roleGrid"));
  };
  for (const name of ["standard", "common"]) {
    const toggle = $(name + "Toggle");
    const bar = document.createElement("div");
    bar.className = "fieldHeading";
    toggle.before(bar);
    bar.append(toggle);
    paired(bar, toggle.textContent.trim(), () => "common",
      () => $(name === "standard" ? "commonArea" : "standardArea"));
  }
  initPanelChoice();
  buttonBar.refresh();
};
