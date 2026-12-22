window.formRemoval = (() => {
  const button = $("removeFormElement");
  const selection = (t) => [...(t.multi || [t.ref])];

  function allowed(t) {
    if (t.mode !== "form" || !t.doc.canRemoveFormItems || !t.support) return false;
    return selection(t).every((id) => {
      const node = t.byId.get(id);
      return (
        node?.orderGroup &&
        node.support &&
        !t.removed.includes(id) &&
        !t.doc.nodes.some((child) => child.orderGroup && child.id.startsWith(id + "."))
      );
    });
  }

  function toolbar(t) {
    attributeRemoval.toolbar(t);
    $("addFormElement").hidden = t.mode !== "form" || t.leftPane === "interface";
    $("addFormElement").disabled = !t.support || !t.doc.formPaths;
    button.hidden = t.mode !== "form" || t.leftPane === "interface";
    button.disabled = !allowed(t);
  }

  function history(t, h, redo) {
    t.removed = redo ? h.removed : h.previous;
    if (redo) {
      t.ref = t.anchor = t.byId.get(h.ref).parent;
      t.multi = null;
    }
  }

  function remove(t) {
    if (!t || t !== active || t.saving || !allowed(t)) return;
    const h = {
      ref: t.ref,
      selection: t.multi,
      previous: t.removed,
      removed: [...t.removed, ...selection(t)],
    };
    t.history.push(h);
    t.redo = [];
    history(t, h, true);
    mark(t);
    paintDocument(t, true);
    status("Удалено с формы: " + (h.removed.length - h.previous.length) + ". Отменить — Ctrl+Z");
  }
  button.onclick = () => remove(active);

  function context(e) {
    const t = active;
    const el = e.target.closest("[data-control],[data-ref]");
    if (t?.mode !== "form" || !t.ready || t.saving) return;
    const id = el?.dataset.control || el?.dataset.ref || "0";
    if (!t.byId.has(id)) return;
    e.preventDefault();
    if (!t.multi?.has(id)) selectItem(t, id, false, false);
    showMenu(t, e, action => {
      action("Добавить элемент…", "plus", $("addFormElement").disabled, () => formElementsDraft.open(t));
      action("Удалить с формы", "trash-2", !allowed(t), () => remove(t));
      action("Переместить вверх", "arrow-up", t.multi || $("moveUp").disabled, () => moveAdjacent(-1));
      action("Переместить вниз", "arrow-down", t.multi || $("moveDown").disabled, () => moveAdjacent(1));
      if (!t.multi && (id === "0" || t.doc.bindingInfo?.eventTargets?.[id]))
        action("События…", "zap", false, () => formBindings.launch(t, "event", "", "", id));
      action("Свойства", "sliders-horizontal", false, () => {
        if (t.panelClosed) $("panelToggle").click();
        $("filterProps").focus();
      });
    });
  }

  function showMenu(t, e, populate) {
    const menu = $("context");
    menu.replaceChildren();
    const doc = t.doc;
    function action(text, glyph, disabled, run, shortcut) {
      const item = document.createElement("button");
      item.innerHTML = icon(glyph) + "<span>" + esc(text) + "</span>";
      if (shortcut) {
        const hint = document.createElement("small");
        hint.textContent = shortcut;
        item.append(hint);
      }
      item.disabled = disabled;
      item.onclick = () => {
        menu.hidden = true;
        if (t === active && t.doc === doc && !t.saving) run();
      };
      menu.append(item);
    }
    populate(action);
    menu.hidden = false;
    menu.style.left = Math.max(0, Math.min(e.clientX, innerWidth - menu.offsetWidth - 8)) + "px";
    menu.style.top = Math.max(0, Math.min(e.clientY, innerHeight - menu.offsetHeight - 8)) + "px";
  }

  for (const id of ["outline", "preview"]) {
    const host = $(id);
    host.tabIndex = -1;
    host.addEventListener("contextmenu", context);
    host.addEventListener("click", (e) => {
      if (active?.mode === "form" && e.target.closest("[data-ref],[data-control]"))
        host.focus({ preventScroll: true });
    });
    host.addEventListener("keydown", (e) => {
      if (
        e.key !== "Delete" ||
        e.repeat ||
        active?.mode !== "form" ||
        e.target.closest("input,textarea,select,[contenteditable]") ||
        document.querySelector("dialog[open]")
      )
        return;
      e.preventDefault();
      $("context").hidden = true;
      remove(active);
    });
  }
  return { history, toolbar, showMenu };
})();
