window.formSelection = (() => {
  function extend(ids, ref, anchor, visible, event) {
    const additive = event.ctrlKey || event.metaKey;
    if (event.shiftKey) {
      const a = visible.indexOf(anchor), b = visible.indexOf(ref);
      if (!additive) ids.clear();
      if (a >= 0 && b >= 0)
        for (const id of visible.slice(Math.min(a, b), Math.max(a, b) + 1)) ids.add(id);
      else ids.add(ref);
    } else if (additive && ids.has(ref)) ids.delete(ref);
    else {
      if (!additive) ids.clear();
      ids.add(ref);
    }
    return ids;
  }

  function pick(t, ref, event) {
    const additive = event?.ctrlKey || event?.metaKey;
    const range = event?.shiftKey;
    const root = t.byId.get(ref);
    if (!root?.orderGroup || !t.byId.get(t.ref)?.orderGroup || !(range || additive)) {
      t.multi = null;
      t.anchor = ref;
      return ref;
    }
    const ids = new Set(t.multi || [t.ref]);
    const visible = range ? Array.from($("outline").querySelectorAll("[data-ref]"),
      (b) => b.dataset.ref).filter((id) => t.byId.get(id)?.orderGroup) : [];
    extend(ids, ref, t.anchor || t.ref, visible, event);
    if (ids.size && !ids.has(ref)) ref = [...ids].at(-1);
    t.multi = ids.size > 1 ? ids : null;
    if (!range) t.anchor = ref;
    return ref;
  }
  function props(t, subject, help) {
    const nodes = [...t.multi].map((id) => t.byId.get(id));
    subject.textContent = tr("Общие свойства · {length} элем.", { length: (nodes.length) + "" });
    subject.title = nodes.map((n) => n.name).join(", ");
    help.textContent = tr("Изменение применяется ко всем выделенным элементам");
    return commonFormProperties(nodes, t.changes);
  }
  function initField(t, p, field, row) {
    row.classList.toggle(
      "modified",
      p.ids.some((id) => id in t.changes),
    );
    if (!p.mixed) return;
    const hint = tr("Разные значения");
    field.title = hint;
    if (p.kind === "bool") {
      field.checked = false;
      field.indeterminate = true;
      field.setAttribute("aria-checked", "mixed");
    } else if (p.kind === "choice") {
      const option = new Option(hint, "", true, true);
      option.disabled = true;
      field.add(option, 0);
    } else {
      field.value = "";
      field.placeholder = hint;
    }
  }
  function apply(t, p, field, row, session, after) {
    const previous = t.history.at(-1);
    let batch;
    if (previous?.session === session && !t.redo.length && !["choice", "bool", "picture"].includes(p.kind)) {
      batch = previous.batch;
      previous.after = after;
    } else {
      batch = p.ids.map((id) => ({ id, before: valueOfProp(t, t.props.get(id)) }));
      t.history.push({ batch, session, ref: t.ref, refs: [...t.multi], after });
    }
    if (batch.every((item) => item.before === after)) t.history.pop();
    t.redo = [];
    for (const id of p.ids) applyValue(t, t.props.get(id), after);
    field.indeterminate = false;
    field.removeAttribute("aria-checked");
    field.title = "";
    field.placeholder = "";
    row.classList.toggle(
      "modified",
      p.ids.some((id) => id in t.changes),
    );
    mark(t);
    paintOutline(t);
    paintForm(t);
  }
  function history(t, h, redo) {
    t.multi = new Set(h.refs);
    t.anchor = h.ref;
    for (const item of h.batch) applyValue(t, t.props.get(item.id), redo ? h.after : item.before);
  }
  function restore(t, doc) {
    const key = (n) => n.kind + "." + n.name;
    const byKey = new Map(doc.nodes.filter((n) => n.orderGroup).map((n) => [key(n), n.id]));
    const restored = new Set([...t.multi].map((id) => byKey.get(key(t.byId.get(id)))));
    return restored.has(undefined) || restored.size !== t.multi.size ? null : restored;
  }
  return { pick, extend, props, initField, apply, history, restore };
})();
