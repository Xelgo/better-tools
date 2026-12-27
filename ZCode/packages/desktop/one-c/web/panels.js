// Placement is independent of visibility. A panel keeps its slot while closed.
window.panelDock = {
  isActive: panel => !panel.hidden && !panel.classList.contains("dockInactive"),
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
  const areaFor = id => ({tabs: [id], active: id, weight: 1000});
  const panels = edges.flatMap(edge => Array.from(dock(edge).children));
  const defaults = {
    version: 2,
    docks: Object.fromEntries(edges.map(edge => [edge, Array.from(dock(edge).children, el => areaFor(el.id))])),
    sizes: {},
    flipped: [],
  };
  const bottom = defaults.docks.bottom;
  const apps = bottom.find(area => area.active === "wsPanel");
  apps.tabs.unshift("problems");
  const extraTabs = ["processes", "journal", "searchPanel", "usages"];
  apps.tabs.push(...extraTabs);
  defaults.docks.bottom = bottom.filter(area => !["problems", ...extraTabs].includes(area.active));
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
  defaults.visible = visible();
  defaults.inspector = true;
  function normalize(layout, debug = false) {
    // Resolve only original dock children, including the old debugger's saved position.
    const registered = new Set(panels.map(panel => panel.id));
    for (const edge of edges) {
      const areas = layout.docks[edge];
      layout.docks[edge] = layout.version === 1 ? areas.map(areaFor) : areas;
      for (const area of layout.docks[edge]) {
        area.tabs = area.tabs.map(id => id === "debugPanel" ? "dbgTargets" : id).filter(id => registered.delete(id));
        if (!area.tabs.includes(area.active)) area.active = area.tabs[0];
      }
      layout.docks[edge] = layout.docks[edge].filter(area => area.tabs.length);
    }
    layout.version = 2;
    const savedApps = Object.values(layout.docks).flat().find(area => area.tabs.includes("wsPanel"));
    if (savedApps) {
      for (const id of extraTabs) if (registered.delete(id)) savedApps.tabs.push(id);
    }
    if (debug && registered.has("dbgCollections")) {
      const bottom = layout.docks.bottom;
      const oldWatch = bottom.at(-1);
      // 旧调试透视的默认监视区需要迁移，用户移动过的布局保留原位置。
      if (oldWatch?.tabs.length === 1 && oldWatch.active === "dbgWatchPanel" &&
          bottom.at(-2)?.active === "dbgLocals") {
        layout.docks.right.push(bottom.pop());
      }
      for (const edge of ["left", "right"]) {
        const areas = layout.docks[edge];
        const index = areas.findIndex((area) => area.tabs.includes("dbgWatchPanel"));
        if (index >= 0) {
          areas.splice(index + 1, 0, areaFor("dbgCollections"));
          registered.delete("dbgCollections");
          break;
        }
      }
    }
    for (const id of registered) layout.docks[$(id).closest("[data-dock-edge]").dataset.dockEdge].push(areaFor(id));
    layout.visible = (layout.visible ?? visible()).filter(id => panels.includes($(id)));
    return layout;
  }
  function preset(left, bottom, sizes, right = [], weights = {}) {
    const groups = list => list.map(([id, ...others]) => ({
      active: id, tabs: [id, ...others], weight: weights[id] ?? 1000,
    }));
    return normalize({
      version: 2, sizes, flipped: [], inspector: false, visible: [...left, ...bottom, ...right].flat(),
      docks: {left: groups(left), bottom: groups(bottom), top: [], right: groups(right)},
    });
  }
  const presets = {
    development: defaults,
    debug: preset(
      [["navigator"]], [["dbgStack", "dbgPoints", "dbgMeasurePanel"], ["dbgTargets"], ["dbgLocals"]],
      {bottom: 210, right: 415}, [["dbgWatchPanel"], ["dbgCollections"]],
      {dbgStack: 1410, dbgTargets: 540, dbgLocals: 1050},
    ),
    git: preset([["gitChanges"]], [["gitHistory"]], {left: 355, bottom: 340}),
  };
  function restoreDebug(saved) {
    if (!saved) return structuredClone(presets.debug);
    const layout = normalize(saved, true);
    const { left, bottom } = layout.docks;
    // 仅迁移旧版默认布局，保留手动调整的分组、宽度和可见性。
    const single = (area, id) => area?.tabs.length === 1 && area.active === id;
    const moved = single(bottom[1], "dbgTargets");
    const stack = bottom[0], locals = bottom[moved ? 2 : 1];
    const points = moved ? 0 : 1;
    if (layout.visible.includes("navigator") || (!moved && !single(left[0], "dbgTargets")) ||
        !single(left[points], "dbgPoints") || !single(left[points + 1], "navigator") ||
        stack?.tabs.join() !== "dbgStack,dbgMeasurePanel" || !single(locals, "dbgLocals")) return layout;
    if (!moved) bottom.splice(1, 0, left.shift());
    left.shift();
    stack.tabs.splice(1, 0, "dbgPoints");
    layout.visible.push("navigator");
    if (layout.sizes.left === 335) delete layout.sizes.left;
    if (layout.sizes.bottom === 245) layout.sizes.bottom = presets.debug.sizes.bottom;
    if (!moved && stack.weight === 1000 && locals.weight === 1000) {
      bottom.slice(0, 3).forEach((area, i) => area.weight = presets.debug.docks.bottom[i].weight);
    }
    return layout;
  }
  const {perspectives = {}, ...development} = saved || structuredClone(defaults);
  const layouts = {
    development: normalize(development),
    debug: restoreDebug(perspectives.debug),
    git: perspectives.git ? normalize(perspectives.git) : structuredClone(presets.git),
  };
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
  const areaOf = id => Object.values(layout.docks).flat().find(area => area.tabs.includes(id));
  const available = id => !windows.detached(id) && !$(id).hidden;
  const selected = area => available(area.active) ? area.active : area.tabs.find(available);
  const tabs = new Map();
  windows = createPanelWindows(main, tabs, renderDocks, id => {
    const area = areaOf(id);
    if (area) area.active = id;
    $(id).hidden = false;
    renderDocks();
  });
  let saving = Promise.resolve();
  gitTree.initFilter(saved?.changedOnly, save);

  function save() {
    layout.visible = visible();
    const {development, ...perspectives} = layouts;
    const body = JSON.stringify({...development, perspectives, changedOnly: gitTree.changedOnly || undefined});
    saving = saving.then(async () => {
      const response = await apiFetch("layout", {
        method: "POST", keepalive: true, body,
        headers: {"Content-Type": "application/json", "X-1C-Editor": "1"},
      });
      // 只检查状态码会让未读响应占用页面的 keepalive 配额，后续保存会在发出前失败。
      const result = await response.json();
      if (!response.ok || !result.saved) throw Error();
    }).catch(() => status(tr("Не удалось сохранить расположение панелей"), true));
  }

  function size(key, value) {
    if (value == null && key === "left" && perspective === "debug" &&
        layout.docks.left.some(area => area.tabs.includes("navigator"))) value = layouts.development.sizes.left;
    const split = splits[key];
    const target = split ? $(split[0]) : dock(key).parentElement;
    const property = split ? split[3] : "--size";
    if (value == null) target.style.removeProperty(property);
    else target.style.setProperty(property, value + (split ? "%" : "px"));
  }

  function renderDocks() {
    windows.refresh();
    $("applications").setAttribute("aria-expanded", String(!$("wsPanel").hidden || !$("wsBasesPanel").hidden));
    for (const edge of edges) {
      const host = dock(edge);
      host.querySelectorAll(".areaGrip").forEach(grip => grip.remove());
      let previous, index = 0;
      for (const area of layout.docks[edge]) {
        const active = selected(area);
        if (area.tabs.includes("processes"))
          $("toggleProcesses").setAttribute("aria-expanded", String(active === "processes"));
        if (area.tabs.includes("problems"))
          $("toggleProblems").setAttribute("aria-expanded", String(active === "problems"));
        if (area.tabs.includes("journal"))
          $("toggleJournal").setAttribute("aria-expanded", String(active === "journal"));
        if (area.tabs.includes("dbgTargets"))
          $("toggleDebug").setAttribute("aria-expanded", String(active === "dbgTargets"));
        const here = area.tabs.filter(id => !windows.detached(id));
        if (!here.length) continue;
        const strip = $(active || here[0]).firstElementChild.querySelector(".dockTabs");
        strip.parentElement.classList.toggle("grouped", here.filter(available).length > 1);
        for (const [i, id] of here.entries()) {
          const panel = $(id), tab = tabs.get(id);
          panel.classList.toggle("dockInactive", id !== active);
          panel.style.flexGrow = area.weight;
          if (host.children[index] !== panel) host.insertBefore(panel, host.children[index] || null);
          index++;
          tab.hidden = panel.hidden;
          tab.setAttribute("aria-selected", String(id === active));
          tab.tabIndex = id === active ? 0 : -1;
          if (strip.children[i] !== tab) strip.insertBefore(tab, strip.children[i] || null);
        }
        if (!active) continue;
        if (previous) {
          $(active).before(areaSeparator(edge, previous, area));
          index++;
        }
        previous = area;
      }
    }
  }

  function restore() {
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
      if (handle.ownerDocument !== document || handle.closest(".panelZoom")) return;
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
      let next;
      return {
        move(e) {
          next = clamp(origin + (e[coord] - down[coord]) * factor);
          size(key, next);
        },
        end(cancelled) {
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

  function areaSeparator(edge, first, second) {
    const grip = document.createElement("div");
    grip.className = "areaGrip";
    const column = vertical(edge);
    grip.tabIndex = 0;
    grip.setAttribute("role", "separator");
    grip.setAttribute("aria-label", tr("Размер соседних областей"));
    grip.setAttribute("aria-orientation", column ? "horizontal" : "vertical");
    const a = $(selected(first)), b = $(selected(second));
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
        if (button.ownerDocument === document) button.focus({preventScroll: true});
      };
      menu.append(item);
    }
    for (const choice of choices) option(...choice);
    option(tr("Сбросить расположение панелей"), "rotate-ccw", () => {
      layout = layouts[perspective] = structuredClone(presets[perspective]);
      restore();
      save();
    });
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
    button.title = tr("Перетащите панель или выберите расположение");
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
          drop = destination(e.clientX, e.clientY, row);
          preview.hidden = !drop;
          if (drop) {
            preview.dataset.label = drop.label || "";
            for (const prop of ["left", "top", "width", "height"])
              preview.style[prop] = drop.rect[prop] + "px";
          }
        },
        end(cancelled) {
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
    if (id) windows.restoreZoom(id);
    const area = id && areaOf(id);
    const changed = area && !$(id).hidden && area.active !== id;
    if (changed) area.active = id;
    renderDocks();
    if (changed || visible().join() !== layout.visible.join()) save();
  }

  function activate(id) {
    refreshPanels(id);
    tabs.get(id).focus({preventScroll: true});
    tabs.get(id).scrollIntoView({block: "nearest", inline: "nearest"});
  }

  function place(id, edge, {target, join, after = false, anchor} = {}) {
    windows.restoreZoom();
    const source = areaOf(id);
    const oldIndex = source.tabs.indexOf(id);
    source.tabs.splice(oldIndex, 1);
    if (source.active === id) source.active = source.tabs[oldIndex] || source.tabs.at(-1);
    if (join) {
      const index = anchor ? target.tabs.indexOf(anchor) + Number(after) : target.tabs.length;
      target.tabs.splice(index, 0, id);
      target.active = id;
    } else {
      const areas = layout.docks[edge];
      const index = target ? areas.indexOf(target) + Number(after) : areas.length;
      const area = areaFor(id);
      if (!source.tabs.length) area.weight = source.weight;
      areas.splice(index, 0, area);
    }
    for (const key of edges) layout.docks[key] = layout.docks[key].filter(area => area.tabs.length);
    renderDocks();
    tabs.get(id).scrollIntoView({block: "nearest", inline: "nearest"});
    save();
  }

  function dockTarget(id, x, y) {
    const bounds = main.getBoundingClientRect();
    if (x < bounds.left || x > bounds.right || y < bounds.top || y > bounds.bottom) return;
    const hit = document.elementFromPoint(x, y);
    const panel = hit?.closest(".dock > .panel");
    if (panel) {
      const edge = panel.closest("[data-dock-edge]").dataset.dockEdge;
      const target = areaOf(panel.id);
      const tab = hit.closest(".dockTab");
      const rect = panel.getBoundingClientRect();
      if (tab) {
        const anchor = tab.dataset.panel;
        if (anchor === id) return;
        const mark = tab.getBoundingClientRect();
        const after = x >= mark.left + mark.width / 2;
        mark.x = (after ? mark.right : mark.left) - 2;
        mark.width = 4;
        return {rect: mark, apply: () => place(id, edge, {target, join: true, after, anchor})};
      }
      const column = vertical(edge);
      const ratio = column ? (y - rect.top) / rect.height : (x - rect.left) / rect.width;
      if (hit.closest(".panelBar") || (ratio >= 0.28 && ratio <= 0.72)) {
        if (target.tabs.includes(id)) return;
        return {rect, label: tr("Добавить вкладку"), apply: () => place(id, edge, {target, join: true})};
      }
      if (panel.id === id && target.tabs.length === 1) return;
      const after = ratio > 0.5;
      if (column) {
        rect.height /= 2;
        if (after) rect.y += rect.height;
      } else {
        rect.width /= 2;
        if (after) rect.x += rect.width;
      }
      return {rect, label: tr("Отдельная область"), apply: () => place(id, edge, {target, after})};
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
      const count = layout.docks[edge].filter(selected).length + 1;
      if (column) {
        rect.height /= count;
        rect.y += (count - 1) * rect.height;
      } else {
        rect.width /= count;
        rect.x += (count - 1) * rect.width;
      }
    }
    return {rect, label: labels[edge], apply: () => place(id, edge)};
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
    const destination = (x, y) => dockTarget(id, x, y);
    draggable(tab, tab, destination, () => activate(id));
    tab.onkeydown = e => {
      if (windows.detached(id)) return;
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
        for (const area of layout.docks[edge]) {
          const other = selected(area);
          if (other && !area.tabs.includes(id)) choices.push([
            tr("Во вкладки с «{textContent}»", { textContent: (tabs.get(other).textContent) + "" }), "panels-top-left",
            () => place(id, edge, {target: area, join: true}),
          ]);
        }
      }
      return [...windows.choices(panel), ...choices];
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
  for (const button of $("perspective").children)
    button.onclick = () => panelDock.switchTo(button.value);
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
