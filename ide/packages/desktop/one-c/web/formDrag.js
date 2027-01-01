window.formDrag = (() => {
  let drag, marker, hold;
  const skipped = new Map();

  function prepare(t) {
    for (const el of $("outline").querySelectorAll("[data-ref]"))
      el.draggable = !!t.byId.get(el.dataset.ref)?.orderGroup;
    if (t.dataPane === "Команды" && t.doc.bindingInfo)
      for (const el of $("formData").querySelectorAll("[data-field]")) {
        if (!t.byId.has(el.dataset.field)) continue;
        el.draggable = true;
        el.title = tr("Перетащите на форму для создания кнопки");
      }
  }
  function clear() {
    if (marker) delete marker.dataset.formDrop;
    marker = null;
  }
  // Перерисовка формы ждёт, пока кнопка мыши удерживает строку списка или идёт перенос: замена
  // строки под мышью не даёт браузеру начать перенос, а замена документа отменяет его.
  function holds(t) {
    // Смена вкладки заканчивает ожидание: возврат на прежнюю не оживит старые сторожа.
    if (hold && active !== hold.t) {
      skipped.clear();
      reset();
    }
    return !!hold && hold.t === t;
  }
  function unhold() {
    if (!hold) return;
    const { off } = hold;
    hold = null;
    for (const remove of off) remove();
  }
  // Перерисовки, пришедшие во время удержания: последнюю для каждого ключа выполнит его конец.
  function defer(key, job) {
    skipped.set(key, job);
  }
  function reset() {
    clear();
    drag = null;
    unhold();
  }
  // Единственный конец переноса: его зовут drop, dragend, отпускание без переноса, Esc, уход
  // фокуса, скрытие окна и нажатие в другом месте.
  function finish() {
    reset();
    const jobs = [...skipped.values()];
    skipped.clear();
    // За отпусканием кнопки следует щелчок: строки остаются на месте, пока он не обработан.
    if (jobs.length) setTimeout(() => jobs.forEach((job) => job()));
  }
  function protect(e) {
    if (holds(active)) return;
    // Прежнее ожидание, если оно осталось от потерянного dragend, снимаем.
    unhold();
    const doc = e.target.ownerDocument || e.currentTarget;
    const win = doc.defaultView;
    const off = [];
    const on = (target, type, handler) => {
      target.addEventListener(type, handler);
      off.push(() => target.removeEventListener(type, handler));
    };
    // Событие приходит и от детей: конец ждём только от самого окна или корня документа.
    const own = (handler) => (event) => {
      if (event.target === event.currentTarget) handler();
    };
    hold = { t: active, off };
    on(doc, "mouseup", () => { if (!drag) finish(); });
    // Во время собственного переноса браузер не присылает движение мыши: так заканчивается
    // перенос, чей dragend потерялся.
    on(doc, "mousemove", (event) => { if (!event.buttons) finish(); });
    on(doc, "keydown", (event) => { if (!drag && event.key === "Escape") finish(); });
    on(doc, "visibilitychange", () => { if (doc.hidden) finish(); });
    on(doc.documentElement, "mouseleave", own(() => { if (!drag) finish(); }));
    on(win, "blur", own(() => { if (!drag) finish(); }));
    on(win, "pagehide", finish);
  }
  // Кнопка нажата на перетаскиваемой строке: до отпускания строки и документ не меняются.
  function press(e) {
    const row = e.button === 0 && active?.mode === "form" && e.target.closest?.('[draggable="true"]');
    // Новое нажатие заканчивает прежний перенос, но отложенную панель повторит конец нового.
    if (!row) return finish();
    // У перетаскиваемого элемента может остаться старое выделение. Новое браузер создаст после нажатия.
    if (e.detail === 1 && row.hasAttribute("data-control")) row.ownerDocument.getSelection()?.removeAllRanges();
    reset();
    protect(e);
  }
  function targetOf(e) {
    const el = e.target.closest("[data-ref],[data-control],[data-field]");
    if (!el) return {};
    const ref = el.dataset.ref || el.dataset.control || el.dataset.field;
    return { el, node: active.byId.get(ref) };
  }
  function start(e) {
    clear();
    drag = null;
    if (active?.mode !== "form") return;
    // Перенос мог начаться и без нажатия, которое мы видели: держим перерисовку до его конца.
    protect(e);
    if (!active.ready) return e.preventDefault();
    const row = e.target.closest("#formData .dataRow[draggable=true]");
    const selected = row?.classList.contains("picked") && formElementsDraft.selectedPaths(active);
    const path = row?.dataset.formPath || selected?.dataPaths?.[0];
    if (path && active.support && !active.saving && !active.previewing) {
      const batch = selected || { dataPaths: [path], skipped: [] };
      const table = formElementsDraft.paths(active).get(path)?.table;
      drag = { t: active, doc: active.doc, path, batch, column: table && !batch.dataPaths.includes(table) };
      e.dataTransfer.effectAllowed = "copy";
      e.dataTransfer.setData("application/x-better-tools-path", path);
      return;
    }
    const { node } = targetOf(e);
    if (!node || !node.support || active.saving || active.previewing || (!node.orderGroup && node.kind !== "Command")) {
      e.preventDefault();
      return;
    }
    const refs = active.multi?.has(node.id) ? new Set(active.multi) : new Set([node.id]);
    if (
      [...refs].some(
        (id) =>
          active.byId.get(id)?.orderGroup !== node.orderGroup || !active.byId.get(id)?.support,
      )
    ) {
      status(tr("Можно перетащить вместе только доступные элементы одной группы."), true);
      e.preventDefault();
      return;
    }
    drag = { t: active, node, refs };
    e.dataTransfer.effectAllowed = node.kind === "Command" ? "copy" : "move";
    e.dataTransfer.setData("application/x-better-tools-item", node.id);
  }

  function layoutContainer(node) {
    if (!node || !["Form", "UsualGroup", "Page"].includes(node.kind)) return false;
    // 嵌套在表格或命令栏内的组不能与表单正文交换控件。也不能移入自身的子树。
    for (let parent = node; parent; parent = active.byId.get(parent.parent)) {
      if (drag.refs.has(parent.id) || !parent.support ||
          !["Form", "UsualGroup", "Page", "Pages"].includes(parent.kind)) return false;
    }
    return true;
  }

  function destination(e) {
    clear();
    if (!drag || active !== drag.t || active.saving || active.previewing) return;
    if (drag.path ? active.doc !== drag.doc : active.byId.get(drag.node.id) !== drag.node) return;
    const command = drag.node?.kind === "Command";
    const { el, node } = targetOf(e);
    if (node?.extensionOrigin === "source") return;
    const moving = !drag.path && !command;
    if (moving && (!node?.support || drag.refs.has(node.id))) return;
    if (command && node?.parent && node.parent !== "0") return;
    let inside =
      drag.path &&
      (!node ||
        node.id === "0" ||
        ["UsualGroup", "Page"].includes(node.kind) ||
        (node.kind === "Table" && drag.column));
    if (drag.path && node && !inside && (!node.orderGroup || !node.support)) return;
    const container = e.currentTarget.documentElement || e.currentTarget;
    let anchor = el || container;
    if (command && !node?.orderGroup) anchor = container;
    const horizontal = anchor.parentElement?.matches(".horizontal:not(.stackGroup),.pages:not(.sideTabs)>.pagebar,.fp-children-horizontal,.fp-pages-tabs");
    const rect = anchor.getBoundingClientRect();
    const fraction = horizontal ? (e.clientX - rect.left) / rect.width : (e.clientY - rect.top) / rect.height;
    const after = fraction >= 0.5;
    let reparent = false;
    if (moving) {
      // 组的中部表示放入组内，边缘仍保留同级排序。根节点和页签没有可插入的相邻位置。
      inside = drag.node.kind !== "Page" && layoutContainer(node) &&
        (node.kind !== "UsualGroup" || (fraction >= 0.25 && fraction <= 0.75));
      const parent = inside ? node : active.byId.get(node.parent);
      if (!inside && !node.orderGroup) return;
      reparent = parent?.id !== drag.node.parent;
      if (reparent && (drag.node.kind === "Page" ||
          !layoutContainer(active.byId.get(drag.node.parent)) || !layoutContainer(parent))) return;
      if (!inside && !reparent && node.orderGroup !== drag.node.orderGroup) return;
    }
    marker = anchor;
    marker.dataset.formDrop =
      inside || (command && !node?.orderGroup)
        ? "inside"
        : horizontal
          ? after
            ? "right"
            : "left"
          : after
            ? "after"
            : "before";
    e.preventDefault();
    e.dataTransfer.dropEffect = command || drag.path ? "copy" : "move";
    return { node, after, command, inside, reparent };
  }
  function place(e) {
    const where = destination(e);
    const state = drag;
    if (!where) return;
    const { t, node, refs } = state;
    const { node: target, after, command } = where;
    if (state.path) {
      formElementsDraft.drop(t, state.batch, target, after, where.inside);
      return;
    }
    if (command) {
      const items = t.doc.layout.children;
      const index = items.findIndex((n) => n.ref === target?.id);
      const before = index < 0 ? "" : items[index + Number(after)]?.name;
      formBindings.launch(t, "place", node.name, before);
      return;
    }
    if (where.reparent) {
      formElementsDraft.move(t, refs, node, target, after, where.inside);
      return;
    }
    const original = t.doc.nodes.filter((n) => n.orderGroup === node.orderGroup);
    const current = ordered(t, original, "id");
    const list = current.filter((n) => !refs.has(n.id));
    const index = where.inside ? list.length : list.indexOf(target) + Number(after);
    list.splice(index, 0, ...current.filter((n) => refs.has(n.id)));
    const next = { ...t.orders };
    for (const [index, item] of list.entries()) {
      const slot = original[index].id;
      if (!item.support && slot !== item.id)
        return status(tr("Перемещение запрещено правилами поддержки."), true);
      if (slot === item.id) delete next[item.id];
      else next[item.id] = slot;
    }
    if (list.every((n) => next[n.id] === t.orders[n.id])) return;
    t.multi = refs.size > 1 ? refs : null;
    t.anchor = t.ref = node.id;
    t.history.push({ orders: next, previous: t.orders, ref: t.ref, selection: t.multi });
    t.redo = [];
    t.orders = next;
    mark(t);
    paintDocument(t, true);
  }
  function drop(e) {
    // Перемещённая строка исчезает, и dragend может не дойти до контейнера.
    try { place(e); }
    finally { finish(); }
  }
  for (const id of ["outline", "preview", "formData"]) {
    const host = $(id);
    host.addEventListener("dragstart", start);
    host.addEventListener("dragend", finish);
    host.addEventListener("mousedown", press, true);
    if (id === "formData") continue;
    host.addEventListener("dragover", destination);
    host.addEventListener("dragleave", (e) => {
      if (!host.contains(e.relatedTarget)) clear();
    });
    host.addEventListener("drop", drop);
  }
  function connectPreview(doc) {
    doc.addEventListener("dragstart", start);
    doc.addEventListener("dragend", finish);
    doc.addEventListener("mousedown", press, true);
    doc.addEventListener("dragover", destination);
    doc.addEventListener("dragleave", clear);
    doc.addEventListener("drop", drop);
  }
  return { prepare, connectPreview, holds, defer };
})();
