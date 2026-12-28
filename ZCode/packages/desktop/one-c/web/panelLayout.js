// A side has a fixed outer axis. Only a perpendicular split needs a new node.
window.dockTree = (() => {
  const leaves = nodes => nodes.flatMap(node => node.children ? leaves(node.children) : [node]);
  const groups = layout => leaves(Object.values(layout.docks).flat());
  const axis = edge => edge === "left" || edge === "right" ? "y" : "x";
  const share = (edge, target, side) =>
    edge === "left" && side === "bottom" && target.tabs.includes("navigator") ? .3 : .5;

  function compact(nodes) {
    return nodes.flatMap(node => {
      if (!node.children) return node.tabs.length ? [node] : [];
      node.children = compact(node.children);
      if (node.children.length > 1) return [node];
      // 只有一个子节点时，继承外层占比，避免相邻区域随之变宽或变窄。
      if (node.children.length) node.children[0].weight = node.weight;
      return node.children;
    });
  }

  function parent(nodes, direction, target) {
    if (nodes.includes(target)) return {nodes, direction};
    for (const node of nodes) {
      if (!node.children) continue;
      const result = parent(node.children, node.axis, target);
      if (result) return result;
    }
  }

  function place(layout, source, id, edge, {target, join, after = false, anchor, side, group} = {}) {
    if (source === target && (group || anchor === id || source.tabs.length === 1)) return;
    const index = source.tabs.indexOf(id);
    const moving = group ? source.tabs.splice(0) : source.tabs.splice(index, 1);
    if (source.active === id) source.active = source.tabs[index] || source.tabs.at(-1);
    if (join) {
      const offset = anchor ? target.tabs.indexOf(anchor) + Number(after) : target.tabs.length;
      target.tabs.splice(offset, 0, ...moving);
      target.active = id;
    } else {
      const area = {tabs: moving, active: id, weight: source.tabs.length ? 1000 : source.weight};
      const root = layout.docks[edge];
      if (!target) root.push(area);
      else {
        const {nodes, direction} = parent(root, axis(edge), target);
        const pos = nodes.indexOf(target);
        const split = side === "left" || side === "right" ? "x" : "y";
        const next = side === "bottom" || side === "right";
        const total = direction === split ? Math.max(2, target.weight) : 2000;
        area.weight = Math.max(1, Math.round(total * share(edge, target, side)));
        if (direction === split) {
          nodes.splice(pos + Number(next), 0, area);
        } else {
          const children = next ? [target, area] : [area, target];
          nodes[pos] = {axis: split, weight: target.weight, children};
        }
        target.weight = total - area.weight;
      }
    }
    for (const key of Object.keys(layout.docks)) layout.docks[key] = compact(layout.docks[key]);
    layout.autoHide = layout.autoHide.filter(key => key !== id);
  }

  return {leaves, groups, compact, axis, share, place};
})();

window.readDockLayouts = (saved, edges, dock) => {
  const areaFor = id => ({tabs: [id], active: id, weight: 1000});
  const panels = edges.flatMap(edge => Array.from(dock(edge).children));
  const defaults = {
    version: 3, autoHide: [],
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
  defaults.visible = panels.filter(panel => !panel.hidden).map(panel => panel.id);
  defaults.inspector = true;
  function normalize(layout, debug = false) {
    // Resolve only original dock children, including the old debugger's saved position.
    const registered = new Set(panels.map(panel => panel.id));
    for (const edge of edges) {
      const areas = layout.docks[edge];
      layout.docks[edge] = layout.version === 1 ? areas.map(areaFor) : areas;
      for (const area of dockTree.leaves(layout.docks[edge])) {
        area.tabs = area.tabs.map(id => id === "debugPanel" ? "dbgTargets" : id).filter(id => registered.delete(id));
        if (!area.tabs.includes(area.active)) area.active = area.tabs[0];
      }
      layout.docks[edge] = dockTree.compact(layout.docks[edge]);
    }
    layout.version = 3;
    layout.autoHide = (layout.autoHide || []).filter(id => panels.includes($(id)));
    const savedApps = dockTree.groups(layout).find(area => area.tabs.includes("wsPanel"));
    if (savedApps) {
      for (const id of extraTabs) if (registered.delete(id)) savedApps.tabs.push(id);
    }
    if (debug && registered.has("dbgCollections")) {
      const bottom = layout.docks.bottom;
      const oldWatch = bottom.at(-1);
      // 旧调试透视的默认监视区需要迁移，用户移动过的布局保留原位置。
      if (oldWatch?.tabs?.length === 1 && oldWatch.active === "dbgWatchPanel" &&
          bottom.at(-2)?.active === "dbgLocals") {
        layout.docks.right.push(bottom.pop());
      }
      for (const edge of ["left", "right"]) {
        const areas = layout.docks[edge];
        const index = areas.findIndex((area) => area.tabs?.includes("dbgWatchPanel"));
        if (index >= 0) {
          areas.splice(index + 1, 0, areaFor("dbgCollections"));
          registered.delete("dbgCollections");
          break;
        }
      }
    }
    for (const id of registered) layout.docks[$(id).closest("[data-dock-edge]").dataset.dockEdge].push(areaFor(id));
    layout.visible = (layout.visible ?? defaults.visible).filter(id => panels.includes($(id)));
    return layout;
  }
  function preset(left, bottom, sizes, right = [], weights = {}) {
    const groups = list => list.map(([id, ...others]) => ({
      active: id, tabs: [id, ...others], weight: weights[id] ?? 1000,
    }));
    return normalize({
      version: 3, sizes, flipped: [], inspector: false, visible: [...left, ...bottom, ...right].flat(),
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
    const single = (area, id) => area?.tabs?.length === 1 && area.active === id;
    const moved = single(bottom[1], "dbgTargets");
    const stack = bottom[0], locals = bottom[moved ? 2 : 1];
    const points = moved ? 0 : 1;
    if (layout.visible.includes("navigator") || (!moved && !single(left[0], "dbgTargets")) ||
        !single(left[points], "dbgPoints") || !single(left[points + 1], "navigator") ||
        stack?.tabs?.join() !== "dbgStack,dbgMeasurePanel" || !single(locals, "dbgLocals")) return layout;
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
  const {perspectives = {}, named = [], changedOnly, linkWithEditor, ...development} = saved || structuredClone(defaults);
  const layouts = {
    development: normalize(development),
    debug: restoreDebug(perspectives.debug),
    git: perspectives.git ? normalize(perspectives.git) : structuredClone(presets.git),
  };
  for (const item of named) normalize(item.layout);
  return {panels, layouts, presets, named, changedOnly, linkWithEditor};
};

window.initLayoutMenu = ({named, perspective, snapshot, apply, reset, save}) => {
  const menu = $("layoutMenu"), list = $("layoutList"), field = $("layoutName");
  const store = $("layoutStore"), hint = $("layoutHint");
  const current = () => named.filter(entry => entry.perspective === perspective());
  const name = () => field.value.replace(/[\p{Z}\p{C}]/gu, " ").trim();
  const existing = () => current().find(entry => entry.name === name());

  function update() {
    const taken = existing();
    const full = !taken && named.length >= 30;
    store.disabled = full || !name();
    store.textContent = taken ? tr("Заменить") : tr("Сохранить");
    hint.textContent = full ? tr("Сохранено 30 раскладок. Удалите одну из них.") :
      taken ? tr("Раскладка с таким именем будет заменена.") : "";
    hint.hidden = !hint.textContent;
  }

  function render() {
    list.replaceChildren();
    for (const item of current()) {
      const row = document.createElement("div");
      const load = document.createElement("button"), remove = document.createElement("button");
      load.textContent = load.title = item.name;
      load.onclick = () => {
        menu.hidePopover();
        apply(structuredClone(item.layout));
      };
      remove.className = "removeLayout";
      remove.innerHTML = icon("trash-2");
      remove.title = tr("Удалить раскладку «{name}»", {name: item.name});
      remove.setAttribute("aria-label", remove.title);
      remove.onclick = () => {
        if (!remove.dataset.confirm) {
          remove.dataset.confirm = "true";
          remove.textContent = tr("Удалить?");
          remove.focus();
          return;
        }
        named.splice(named.indexOf(item), 1);
        save();
        render();
        field.focus();
      };
      remove.onblur = () => {
        delete remove.dataset.confirm;
        remove.innerHTML = icon("trash-2");
      };
      row.append(load, remove);
      list.append(row);
    }
    update();
  }

  field.oninput = update;
  $("layoutForm").onsubmit = e => {
    e.preventDefault();
    if (store.disabled) return;
    const entry = existing();
    if (entry) entry.layout = snapshot();
    else named.push({name: name(), perspective: perspective(), layout: snapshot()});
    save();
    menu.hidePopover();
  };
  $("layoutReset").onclick = () => {
    menu.hidePopover();
    reset();
  };
  $("layoutButton").popoverTargetElement = menu;
  $("layoutButton").onclick = e => {
    e.preventDefault();
    if (menu.matches(":popover-open")) return menu.hidePopover();
    field.value = "";
    $("layoutHeading").textContent = tr("Раскладки") + " · " +
      $("perspective").querySelector('[aria-pressed="true"]').title;
    render();
    menu.showPopover();
    const rect = $("layoutButton").getBoundingClientRect();
    menu.style.top = rect.bottom + 4 + "px";
    menu.style.left = Math.max(4, Math.min(innerWidth - menu.offsetWidth - 4, rect.right - menu.offsetWidth)) + "px";
    (list.querySelector("button") || field).focus();
  };
};
