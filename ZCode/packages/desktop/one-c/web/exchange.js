// Both trees use the same sparse draft. A missing key inherits the saved value, null excludes it.
window.exchangeEditor = (() => {
  const host = $("exchange");
  const value = (t, ref) =>
    Object.hasOwn(t.changes, ref) ? t.changes[ref] : t.exchange.members[ref];

  function prepare(t, data) {
    Object.assign(t, data, { changes: {}, history: [], redo: [] });
    t.n.exists = data.exists;
    const persisted = new Map(
      Object.keys(data.exchange.members).map((ref) => [ref.toLowerCase(), ref]),
    );
    t.exchangeGroups = data.exchange.groups.map(({ kind, label, names }) => ({
      kind,
      label,
      items: names.map((name) => {
        const id = kind + "." + name;
        const ref = persisted.get(id.toLowerCase()) || id;
        persisted.delete(id.toLowerCase());
        return { ref, name, key: normalized(name) };
      }),
    }));
    if (persisted.size)
      t.exchangeGroups.push({
        label: tr("Другие ссылки"),
        kind: "Other",
        items: [...persisted.values()].map((ref) => ({ ref, name: ref, key: normalized(ref) })),
      });
    const large = Object.keys(data.exchange.members).length > 120;
    t.exchangeView ??= {
      query: "",
      included: false,
      open: new Set(),
      limits: new Map(),
      scroll: [0, 0],
      folded: new Set(large ? t.exchangeGroups.map((g) => "lower:" + g.kind) : []),
    };
  }

  function change(t, items, mode) {
    if (!t.support || t.saving || active !== t) return;
    const next = { ...t.changes };
    let changed = false;
    for (const { ref } of items) {
      const old = value(t, ref);
      const saved = t.exchange.members[ref];
      const state = mode === "include" ? old || saved || "Allow" : mode;
      if ((old ?? null) === state) continue;
      if ((saved ?? null) === state) delete next[ref];
      else next[ref] = state;
      changed = true;
    }
    if (!changed) return;
    t.history.push(t.changes);
    t.redo = [];
    t.changes = next;
    draw(t);
    mark(t);
  }

  function history(t, redo) {
    const from = redo ? t.redo : t.history;
    if (!from.length || t.saving || !t.support) return;
    (redo ? t.history : t.redo).push(t.changes);
    t.changes = from.pop();
    draw(t);
    mark(t);
  }

  function button(label, glyph, action) {
    const b = document.createElement("button");
    b.title = label;
    b.setAttribute("aria-label", label);
    b.innerHTML = icon(glyph);
    b.onclick = action;
    return b;
  }

  function checkbox(t, title, count, total, update) {
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = count === total;
    input.indeterminate = count > 0 && count < total;
    input.disabled = !t.support;
    input.setAttribute("aria-label", title);
    input.onchange = () => update(input.checked);
    return input;
  }

  function automatic(t, items, name) {
    const label = document.createElement("label");
    label.className = "exAuto";
    if (!items.length) return label;
    const allowed = items.filter((item) => value(t, item.ref) === "Allow").length;
    const title = tr("Авторегистрация · {name}", { name: (name) + "" });
    const box = checkbox(t, title, allowed, items.length, (yes) =>
      change(t, items, yes ? "Allow" : "Deny"),
    );
    label.title = title + (items.length > 1 ? tr(" · для всех выбранных в группе") : "");
    label.append(box, box.indeterminate ? tr("Частично") : tr("Разрешить"));
    return label;
  }

  function row(t, group, item, lower) {
    const selected = !!value(t, item.ref);
    const line = document.createElement("div");
    line.className = "exLine exItem";
    line.dataset.ref = item.ref;
    const name = document.createElement(lower ? "div" : "label");
    name.className = "exName";
    name.title = item.ref;
    name.innerHTML =
      nodeIcon(group.kind) + "<span>" + esc(item.name) + "</span>";
    if (!lower)
      name.prepend(
        checkbox(t, tr("Включить {name}", { name: (item.name) + "" }), +selected, 1, (yes) =>
          change(t, [item], yes ? "include" : null),
        ),
      );
    line.append(name, automatic(t, selected ? [item] : [], item.name));
    if (lower) {
      const remove = button(tr("Исключить {name}", { name: (item.name) + "" }), "x", () => change(t, [item], null));
      remove.disabled = !t.support;
      line.append(remove);
    }
    return line;
  }

  function branch(t, target, group, items, selected, lower) {
    const view = t.exchangeView;
    const key = (lower ? "lower:" : "upper:") + group.kind;
    const filter = !lower && normalized(view.query);
    const set = lower ? view.folded : view.open;
    const open = lower ? !set.has(key) : set.has(key) || (!!filter && !view.folded.has(key));
    const line = document.createElement("div");
    line.className = "exLine exGroup";
    line.dataset.kind = group.kind;
    const name = document.createElement("div");
    name.className = "exName";
    const toggle = button(
      open ? tr("Свернуть {name}", { name: tr(group.label) }) : tr("Развернуть {name}", { name: tr(group.label) }),
      open ? "chevron-down" : "chevron-right",
      () => {
        if (lower || filter) {
          if (open) view.folded.add(key);
          else view.folded.delete(key);
          if (filter) view.open.delete(key);
        } else if (open) set.delete(key);
        else set.add(key);
        draw(t);
      },
    );
    toggle.setAttribute("aria-expanded", String(open));
    name.append(toggle);
    if (!lower)
      name.append(
        checkbox(t, tr("Включить группу {label}", { label: tr(group.label) }), selected.length, items.length, (yes) =>
          change(t, items, yes ? "include" : null),
        ),
      );
    const caption = document.createElement("button");
    caption.title = tr(group.label);
    caption.innerHTML =
      nodeIcon(group.kind) +
      "<span>" +
      esc(tr(group.label)) +
      "</span><small>" +
      (lower ? selected.length : selected.length + " / " + items.length) +
      "</small>";
    caption.onclick = () => toggle.click();
    name.append(caption);
    line.append(name, automatic(t, selected, tr(group.label)));
    target.append(line);
    if (!open) return;
    const limit = view.limits.get(key) || 120;
    for (const item of items.slice(0, limit)) target.append(row(t, group, item, lower));
    if (items.length > limit) {
      const more = button(tr("Показать ещё"), "chevron-down", () => {
        view.limits.set(key, limit + 120);
        draw(t);
      });
      more.className = "exMore";
      more.append(tr("Показать ещё · осталось {value}", { value: (items.length - limit) + "" }));
      target.append(more);
    }
  }

  function draw(t, upperOnly = false) {
    const view = t.exchangeView;
    const search = normalized(view.query);
    const trees = [$("exchangeAvailable"), $("exchangeSelected")];
    const focused = document.activeElement;
    const focusTree = trees.find((tree) => tree.contains(focused));
    const focusRow = focused.closest(".exLine");
    const output = trees.map(() => document.createDocumentFragment());
    let count = 0,
      found = 0;
    for (const group of t.exchangeGroups) {
      const selected = group.items.filter((item) => value(t, item.ref));
      const all = view.included || group.kind === "Other" ? selected : group.items;
      const available =
        !search || normalized(group.label).includes(search)
          ? all
          : all.filter((item) => item.key.includes(search));
      if (available.length)
        branch(
          t,
          output[0],
          group,
          available,
          available.filter((item) => value(t, item.ref)),
          false,
        );
      if (selected.length && !upperOnly) branch(t, output[1], group, selected, selected, true);
      count += selected.length;
      found += available.length;
    }
    $("exchangeCount").textContent = count;
    $("exchangeFound").textContent = (search || view.included ? tr("Найдено ") : tr("Всего ")) + found;
    trees.forEach((tree, i) => {
      if (i && upperOnly) return;
      if (!output[i].childElementCount)
        objectNote(output[i], i ? tr("Выберите объекты в верхнем списке") : tr("Нет подходящих объектов"));
      tree.replaceChildren(output[i]);
      tree.scrollTop = view.scroll[i];
    });
    if (focusTree && focusRow) {
      const line = Array.from(focusTree.children).find((el) =>
        focusRow.dataset.ref
          ? el.dataset.ref === focusRow.dataset.ref
          : el.dataset.kind === focusRow.dataset.kind,
      );
      const controls = "button,input";
      const index = [...focusRow.querySelectorAll(controls)].indexOf(focused);
      line?.querySelectorAll(controls)[index]?.focus({ preventScroll: true });
    }
  }

  function render(t) {
    const view = t.exchangeView;
    host.inert = !!t.saving;
    $("raw").hidden = !t.n.exists;
    const header =
      `<div class="exLine exHead"><span>${esc(tr("Объекты"))}</span><span>${esc(tr("Авторегистрация"))}</span></div>`;
    host.innerHTML =
      '<div class="exTools"><label class="exSearch">' +
      icon("search") +
      `<input id="exchangeSearch" type="search" placeholder="${esc(tr("Найти объект"))}" aria-label="${esc(tr("Найти объект ({key})", { key: ideSettings.commandKey("Ctrl+F") }))}"></label>` +
      `<label><input type="checkbox" id="exchangeFilter">${esc(tr("Только выбранные"))}</label><small id="exchangeFound"></small></div>` +
      header +
      `<div id="exchangeAvailable" class="exTree" aria-label="${esc(tr("Доступные объекты"))}"></div>` +
      `<div class="exTools"><strong>${esc(tr("Выбранные объекты"))}</strong><small id="exchangeCount" role="status"></small></div>` +
      header +
      `<div id="exchangeSelected" class="exTree" aria-label="${esc(tr("Выбранные объекты"))}"></div>`;
    for (const head of host.querySelectorAll(".exHead")) columnWidths.grid(head, head.nextElementSibling);
    const search = $("exchangeSearch");
    search.value = view.query;
    search.oninput = () => {
      view.query = search.value;
      view.scroll[0] = 0;
      for (const key of view.folded) if (key.startsWith("upper:")) view.folded.delete(key);
      draw(t, true);
    };
    const filter = $("exchangeFilter");
    filter.checked = view.included;
    filter.onchange = () => {
      view.included = filter.checked;
      view.scroll[0] = 0;
      draw(t, true);
    };
    host.querySelectorAll(".exTree").forEach((tree, i) => {
      tree.onscroll = () => {
        if (active === t && tree.isConnected && !host.hidden) view.scroll[i] = tree.scrollTop;
      };
    });
    draw(t);
  }
  return { prepare, render, history };
})();
