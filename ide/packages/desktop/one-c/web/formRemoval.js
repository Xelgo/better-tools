window.formRemoval = (() => {
  const button = $("removeFormElement");
  const selection = (t) => [...(t.multi || [t.ref])];

  // 1C creates these parts together with their owner and restores them if they are missing in the XML.
  const parts = {
    AutoCommandBar: tr("Положение командной панели"),
    SearchStringAddition: tr("Положение строки поиска"),
    ViewStatusAddition: tr("Положение состояния просмотра"),
    SearchControlAddition: tr("Положение управления поиском"),
  };
  const subtree = (t, id) =>
    t.doc.nodes.filter((n) => n.orderGroup && (n.id === id || n.id.startsWith(id + "."))).map((n) => n.id);

  /** Why the selection cannot be removed, or an empty string. */
  function obstacle(t) {
    if (!t.doc.canRemoveFormItems || !t.support) return tr("Форма доступна только для чтения");
    for (const id of selection(t)) {
      const node = t.byId.get(id);
      if (node?.extensionOrigin === "source") return tr("Чтобы изменить элемент, нажмите \"Добавить разметку\"");
      const owner = t.byId.get(node?.parent);
      if (owner && !node.orderGroup && ["Элементы", "Командная панель"].includes(node.group))
        return (owner.id === "0" ? tr("Это часть формы") : tr("Это часть элемента \"{name}\", она удаляется вместе с ним", { name: (owner.name) + "" })) +
          (parts[node.kind] ? tr(". Чтобы скрыть её, выберите \"Нет\" в свойстве \"{value}\"", { value: (parts[node.kind]) + "" }) : "");
      if (!node?.orderGroup) return tr("Выберите элемент, размещённый на форме");
      if (t.removed.includes(id)) return tr("Элемент уже удалён");
      const nodes = subtree(t, id).map((ref) => t.byId.get(ref));
      if (nodes.some((n) => !n.support)) return tr("Удаление запрещено правилами поддержки");
      if (nodes.some((n) => n.extensionOrigin === "borrowed")) return tr("Элемент принадлежит основной форме, удалить его нельзя");
    }
    return "";
  }
  const allowed = (t) => t.mode === "form" && !obstacle(t);

  function moveButton(id, form, disabled) {
    const control = $(id);
    // Смена :disabled внутри формы заставляет Chromium пересчитать стили обеих панелей
    // из-за :has(:disabled). Сохраняем состояние команды для клавиатуры и меню.
    control.disabled = !form && disabled;
    if (form && disabled) {
      control.ariaDisabled = "true";
      control.tabIndex = -1;
      if (document.activeElement === control) control.blur();
    } else {
      control.removeAttribute("aria-disabled");
      control.removeAttribute("tabindex");
    }
  }
  function toolbar(t, current, siblings) {
    const idx = siblings.indexOf(current);
    moveButton("moveUp", t.mode === "form", idx <= 0 || !current.support || !siblings[idx - 1]?.support);
    moveButton("moveDown", t.mode === "form", idx < 0 || !current.support || !siblings[idx + 1]?.support);
    attributeRemoval.toolbar(t);
    $("addFormElement").hidden = t.mode !== "form" || t.leftPane === "interface";
    $("addFormElement").disabled = !t.support || !t.doc.formPaths || t.byId.get(t.ref)?.extensionOrigin === "source";
    button.hidden = t.mode !== "form" || t.leftPane === "interface";
    const reason = t.mode === "form" ? obstacle(t) : "";
    button.disabled = !!reason;
    button.title = reason || tr("Удалить с формы (Delete)");
  }

  function history(t, h, redo) {
    t.removed = redo ? h.removed : h.previous;
    if (redo) {
      let ref = h.ref;
      while (t.removed.includes(ref)) ref = t.byId.get(ref).parent;
      t.ref = t.anchor = ref;
      t.multi = null;
    }
  }

  function remove(t) {
    if (!t?.ready || t !== active || t.saving || t.mode !== "form") return;
    const reason = obstacle(t);
    if (reason) return status(reason, true);
    const h = {
      ref: t.ref,
      selection: t.multi,
      previous: t.removed,
      removed: [...new Set([...t.removed, ...selection(t).flatMap((id) => subtree(t, id))])],
    };
    t.history.push(h);
    t.redo = [];
    history(t, h, true);
    mark(t);
    paintDocument(t, true);
    status(tr("Удалено элементов с формы: {value}. Отменить — {value2}", { value: (h.removed.length - h.previous.length) + "", value2: (ideSettings.commandKey("Ctrl+Z")) + "" }));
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
      if (!t.multi) formBindings.buttonActions(t, t.byId.get(id), action);
      action(tr("Добавить элемент…"), "plus", $("addFormElement").disabled, () => formElementsDraft.open(t));
      formClipboard.actions(t, e.currentTarget, action);
      action(tr("Удалить с формы"), "trash-2", !allowed(t), () => remove(t));
      action(tr("Переместить вверх"), "arrow-up", t.multi || $("moveUp").ariaDisabled === "true", () => moveAdjacent(-1));
      action(tr("Переместить вниз"), "arrow-down", t.multi || $("moveDown").ariaDisabled === "true", () => moveAdjacent(1));
      if (!t.multi && (id === "0" || t.doc.bindingInfo?.eventTargets?.[id]))
        action(tr("События…"), "zap", false, () => formBindings.launch(t, "event", "", "", id));
      if (!t.multi && projects.borrowTargets(t.n).length)
        action(tr("Добавить в расширение"), "file-plus", false, () => projects.borrow(t.n));
      action(tr("Свойства"), "sliders-horizontal", false, () => {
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
      const rename = id === "outline" && e.key === "F2" && !e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey;
      if (
        (!rename && e.key !== "Delete") ||
        e.repeat ||
        active?.mode !== "form" ||
        e.target.closest("input,textarea,select,[contenteditable]") ||
        document.querySelector("dialog[open]")
      )
        return;
      e.preventDefault();
      $("context").hidden = true;
      if (rename) formElementsDraft.renameItem(active);
      else remove(active);
    });
  }
  return { history, toolbar, showMenu, context };
})();
