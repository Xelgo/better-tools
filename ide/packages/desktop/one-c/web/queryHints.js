window.createQueryHints = (ctx, ui, fetchTable) => {
  const { el, button } = ui;
  const controls = new WeakMap();
  const popup = el("div", "queryHints");
  popup.id = "queryHints";
  popup.popover = "manual";
  const titles = {
    field: tr("Выражение поля"),
    condition: tr("Условие"),
    join: tr("Условие соединения"),
    source: tr("Источник данных"),
    totals: tr("Итоги"),
  };
  let current, last, choices, index, footer;
  function bind(node, kind = "field", options = {}) {
    controls.set(node, { kind, ...options });
    node.spellcheck = false;
    node.setAttribute("aria-keyshortcuts", "Control+Space");
    node.setAttribute("aria-autocomplete", "list");
    return node;
  }
  function close() {
    current?.node.removeAttribute("aria-activedescendant");
    current?.node.removeAttribute("aria-controls");
    current = choices = footer = null;
    popup.hidePopover();
    popup.remove();
    popup.replaceChildren();
  }
  function valid(request) {
    const { node, value, start, end } = request;
    return (
      current === request &&
      document.activeElement === node &&
      node.value === value &&
      node.selectionStart === start &&
      node.selectionEnd === end &&
      node.closest("dialog")?.open
    );
  }
  function insert(request, item) {
    if (!valid(request)) return close();
    const { node, result } = request;
    const { start, end, selected } = result;
    let template = item.template ?? item.label;
    if (template.endsWith(".(|)") && /^\s*\./.test(node.value.slice(end))) template = item.label;
    if (template.includes("(") && !selected && node.value[end] === "(")
      template = template.split("(")[0].trimEnd();
    const [left, right] = template.split("|");
    const argument = right == null ? "" : selected;
    const caret = start + left.length + argument.length;
    close();
    node.setRangeText(left + argument + (right ?? ""), start, end, "end");
    node.setSelectionRange(caret, caret);
    node.dispatchEvent(new Event("input", { bubbles: true }));
    if (template.endsWith(".(|)")) show(node);
  }
  function highlight(i, scroll) {
    choices[index]?.row.setAttribute("aria-selected", "false");
    index = i;
    const { row, item } = choices[index];
    row.setAttribute("aria-selected", "true");
    current.node.setAttribute("aria-activedescendant", row.id);
    footer.textContent = item.detail || item.label;
    if (scroll) {
      row.closest("details").open = true;
      row.scrollIntoView({ block: "nearest" });
    }
  }
  // A mirrored line accounts for wrapped expressions, tabs and the editor's scroll offset.
  // Returns whether the caret is in view.
  function position(node) {
    const rect = node.getBoundingClientRect(),
      style = getComputedStyle(node);
    const mirror = el("div");
    Object.assign(mirror.style, {
      position: "fixed",
      visibility: "hidden",
      left: "0",
      top: "0",
      boxSizing: "border-box",
      width: node.clientWidth + "px",
      font: style.font,
      lineHeight: style.lineHeight,
      padding: style.padding,
      tabSize: style.tabSize,
      whiteSpace: node.tagName === "INPUT" ? "pre" : style.whiteSpace,
      overflowWrap: style.overflowWrap,
    });
    const marker = el("span", "", "\u200b");
    mirror.append(node.value.slice(0, node.selectionStart), marker);
    document.body.append(mirror);
    const x = rect.left + marker.offsetLeft - node.scrollLeft;
    const line = rect.top + marker.offsetTop - node.scrollTop;
    const y = Math.max(rect.top, Math.min(rect.bottom, line));
    const below = y + marker.offsetHeight + 6;
    mirror.remove();
    const above = innerHeight - below < popup.offsetHeight + 8 && y > innerHeight - below;
    const list = popup.querySelector(".qhList");
    const free =
      (above ? y - 6 : innerHeight - below) - (popup.offsetHeight - list.offsetHeight) - 8;
    if (list.offsetHeight > free) list.style.maxHeight = Math.max(50, free) + "px";
    popup.style.left = Math.max(8, Math.min(x, innerWidth - popup.offsetWidth - 8)) + "px";
    popup.style.top = Math.max(8, above ? y - popup.offsetHeight - 6 : below) + "px";
    return line >= rect.top && line < rect.bottom && x >= rect.left && x <= rect.right;
  }
  function render(request, error, category = null) {
    const { node, result } = request;
    const list = el("div", "qhList");
    list.setAttribute("role", "listbox");
    list.setAttribute("aria-label", tr("Подсказки языка запросов"));
    list.id = "queryHintList";
    footer = el("div", "qhDetail");
    const title = el("strong", "", titles[result.kind] || tr("Язык запросов"));
    popup.replaceChildren(
      ui.bar(title, el("span", "fill"), el("small", "", "↑ ↓   Enter   Esc")),
      list,
      footer,
    );
    if (result.signature) {
      const syntax = el("div", "qhSignature");
      const [name, params] = result.signature.slice(0, -1).split("(");
      syntax.append(name + "(");
      params.split(", ").forEach((param, i) => {
        if (i) syntax.append(", ");
        syntax.append(i === result.arg ? el("strong", "", param) : param);
      });
      syntax.append(")");
      list.before(syntax);
    }
    const categories = new Set(result.groups.map((g) => g.category || tr.mark("Данные")));
    if (categories.size > 1) {
      const filters = el("div", "qhFilters");
      for (const name of [null, ...categories]) {
        const filter = button(name ? tr(name) : tr("Все"), () => render(request, null, name));
        filter.tabIndex = -1;
        filter.setAttribute("aria-pressed", String(name === category));
        filters.append(filter);
      }
      list.before(filters);
    }
    choices = [];
    for (const group of result.groups) {
      if (category !== null && (group.category || tr.mark("Данные")) !== category) continue;
      const section = el("details");
      section.open = true;
      const heading = el("summary", "", group.title);
      heading.tabIndex = -1;
      section.append(heading);
      for (const item of group.items.slice(0, 150)) {
        const i = choices.length;
        const glyph = item.metadataKind ? { kind: item.metadataKind } : "";
        const row = button(item.label, () => insert(request, item), glyph);
        row.id = "queryHint" + i;
        row.tabIndex = -1;
        row.setAttribute("role", "option");
        row.onmousemove = () => highlight(i, false);
        choices.push({ row, item });
        section.append(row);
      }
      if (group.items.length > 150)
        section.append(ui.empty(tr("Уточните начало имени для остальных вариантов")));
      list.append(section);
    }
    if (!choices.length) {
      list.append(ui.empty(error || tr("Нет подходящих вариантов")));
      footer.hidden = true;
    }
    if (!popup.isConnected) {
      node.closest("dialog").append(popup);
      popup.showPopover();
    }
    node.setAttribute("aria-controls", list.id);
    if (choices.length) highlight(0, false);
    position(node);
  }
  function show(node, automatic = false) {
    // 键盘事件必须同步取消默认操作，异步提示失败不能影响后续输入。
    requestHints(node, automatic).catch(err => {
      if (current?.node === node && node === document.activeElement) status(err.message, true);
    });
  }
  async function requestHints(node, automatic) {
    close();
    if (!ctx.inventory || !controls.has(node)) return;
    const request = { node, value: node.value, start: node.selectionStart, end: node.selectionEnd };
    current = request;
    try {
      request.result = await window.queryCompletion.complete(
        node,
        controls.get(node),
        ctx,
        fetchTable,
      );
    } catch {
      if (!valid(request)) return;
      request.result = { groups: [] };
      render(request, tr("Не удалось прочитать метаданные"));
      return;
    }
    if (!valid(request)) return;
    if (!request.result) return close();
    const { groups, prefix } = request.result;
    if (
      automatic &&
      (!groups.length ||
        groups.some((g) =>
          g.items.some((item) => !item.template && normalized(item.label) === prefix),
        ))
    )
      return close();
    render(request);
  }
  function trigger(node) {
    return button(
      tr("Подсказки"),
      () => {
        const target = node || (last?.checkVisibility() && !last.disabled ? last : $("queryText"));
        target.focus();
        show(target);
      },
      "",
      tr("Подсказки языка запросов (Ctrl+Пробел)"),
    );
  }
  function install(dialog) {
    bind($("queryText"), "text");
    for (const id of ["queryWhere", "queryHaving"]) bind($(id), "condition");
    bind($("queryValue"), "condition", { operator: $("queryCompare") });
    $("queryParse").before(trigger());
    popup.onmousedown = (e) => e.preventDefault();
    dialog.addEventListener("focusin", (e) => {
      if (controls.has(e.target)) last = e.target;
    });
    dialog.addEventListener("focusout", (e) => {
      if (e.target === current?.node) close();
    });
    dialog.addEventListener(
      "close",
      () => {
        close();
        last = null;
      },
      true,
    );
    dialog.addEventListener(
      "pointerdown",
      (e) => {
        if (current && !popup.contains(e.target)) close();
      },
      true,
    );
    dialog.addEventListener(
      "scroll",
      (e) => {
        if (!current || popup.contains(e.target)) return;
        // Typing can scroll the field, and this event comes after the list is on the screen.
        if (e.target === current.node && (!choices || position(current.node))) return;
        close();
      },
      true,
    );
    window.addEventListener("resize", () => {
      if (current) close();
    });
    dialog.addEventListener("input", (e) => {
      const node = e.target;
      if (!controls.has(node) || e.isComposing) return;
      const prefix = node.value.slice(0, node.selectionStart);
      if (
        (e.inputType === "insertText" && /(?:\.|&|[.&\p{L}_][\p{L}\d_])$/u.test(prefix)) ||
        (current && e.inputType === "deleteContentBackward" && /[\p{L}\d_.&]$/u.test(prefix))
      )
        show(node, true);
      else close();
    });
    dialog.addEventListener(
      "keydown",
      (e) => {
        if (!controls.has(e.target) || e.isComposing) return;
        if (e.code === "Space" && (e.ctrlKey || e.metaKey)) show(e.target);
        else if (!current) return;
        else if (e.key === "Escape") close();
        else if (
          !e.ctrlKey &&
          !e.metaKey &&
          !e.shiftKey &&
          choices?.length &&
          ["Enter", "Tab"].includes(e.key)
        )
          insert(current, choices[index].item);
        else if (choices?.length && ["ArrowDown", "ArrowUp"].includes(e.key)) {
          const delta = e.key === "ArrowDown" ? 1 : -1;
          highlight((index + delta + choices.length) % choices.length, true);
        } else {
          if (e.key.length > 1 && !["Shift", "Control", "Alt", "Meta"].includes(e.key)) close();
          return;
        }
        e.preventDefault();
        e.stopPropagation();
      },
      true,
    );
  }
  return { bind, trigger, install };
};
