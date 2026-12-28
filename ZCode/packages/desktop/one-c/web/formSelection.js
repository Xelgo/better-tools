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
    const nodes = [...t.multi].map((id) => formPaletteNode(t.byId.get(id), t.doc.formPaths, t.changes));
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

function paintForm(t, focus = false) {
  if (!t.doc.layout) return;
  if (t.doc.formPreview && window.formCoreBridge.show(t, focus, previewLook(t.doc.layout))) return;
  paintFallbackForm(t, focus);
}
function paintFallbackForm(t, focus) {
  const layout = structuredClone(t.doc.layout);
  const look = previewLook(layout);
  const commands = new Map(t.doc.nodes.filter(n => n.kind === "Command").map(n => [n.name, n]));
  function patch(x) {
    const node = t.byId.get(x.ref);
    if (node) {
      if (node.kind === "RadioButtonField") {
        const items = node.props.find(p => p.key === "ChoiceList")?.choiceItems;
        if (items?.length) x.choices = items.map((item, i) => x.choices?.[i] || item.title || item.value);
      }
      const title = formPrimaryTitle(t, node);
      if (title && (title.value || title.id in t.changes)) x.title = valueOfProp(t, title);
      const command = x.CommandName?.startsWith("Form.Command.") && commands.get(x.cmd);
      if (command) {
        const commandTitle = command.props.find(p=>p.key==="Title");
        if (commandTitle && !(title && valueOfProp(t, title))) x.title = valueOfProp(t,commandTitle);
        x.commandRepresentation = formProp(t, command, "Representation") || x.commandRepresentation;
      }
      const own = node.props.find(p => p.kind === "picture" && p.key === "Picture");
      const inherited = command && command.props.find(p => p.kind === "picture");
      if (own) {
        const commandPicture = inherited ? t.changes[inherited.id] ?? x.commandPicture : x.commandPicture;
        x.picture = (t.changes[own.id] ?? x.ownPicture) || commandPicture;
      }
      // Localized properties arrive with the primary translation first.
      const translations = new Set();
      for (const p of node.props) {
        if (p.key === "TitleFormatted") {
          x.formattedTitle = valueOfProp(t, p) === "true";
          continue;
        }
        // В 8.5 группа без Representation выше группы с явным WeakSeparation.
        const implicitGroup = look !== "taxi" && x.kind === "UsualGroup" && p.key === "Representation";
        if ((layout.previewAttributes || implicitGroup) && p.implicit && !(p.id in t.changes)) continue;
        if (p.kind === "picture" && ["ValuesPicture", "ChoiceButtonPicture"].includes(p.key)) {
          x[p.key] = valueOfProp(t, p);
          continue;
        }
        if ((p.key === "TitleFont" || (p.id in t.changes && p.key === "Font")) && formPropertyEditor(p) === "font") {
          const key = p.key === "TitleFont" ? "titleFont" : "font";
          const value = valueOfProp(t, p);
          if (value) {
            x[key] = JSON.parse(value);
            if (x[key].ref) x[key].style = x[key].ref.slice(6);
          } else delete x[key];
          continue;
        }
        if (p.id in t.changes && formPropertyEditor(p) === "color") {
          const color = valueOfProp(t, p);
          if (color === "auto") delete x[p.key];
          else x[p.key] = color;
          continue;
        }
        if (["InputHint","NonselectedPictureText","EditFormat","Format","ToolTip","FooterText"].includes(p.key)) {
          if (translations.has(p.key)) continue;
          translations.add(p.key);
        } else if (!["bool", "number", "choice"].includes(p.kind)) continue;
        x[p.key] = valueOfProp(t, p);
      }
    }
    const bar = t.byId.get(x.barRef);
    if (bar) x.autofill = formProp(t, bar, "Autofill") !== "false";
    if (x.kind === "Table") for (const key of ["SearchStringAddition", "SearchControlAddition", "ViewStatusAddition"]) {
      const addition = t.byId.get(x[key]?.ref);
      if (addition) x[key].Visible = formProp(t, addition, "Visible") || x[key].Visible;
    }
    for (const k of ["children", "bar"]) {
      x[k] = ordered(t, x[k], "ref").filter(n => !t.removed.includes(n.ref));
      x[k].forEach(patch);
    }
  }
  patch(layout);
  for (const column of t.doc.nodes) {
    if (column.kind !== "Column") continue;
    const parent = t.byId.get(column.parent);
    const title = column.props.find(p=>p.key==="Title");
    if (parent?.kind==="Attribute" && title && title.id in t.changes)
      layout.columnTitles[parent.name+"."+column.name] = valueOfProp(t,title);
  }
  const pane = window.renderForm(layout, t.n, t.pages, window.formPreviewAttributes(t), look);
  $("preview").replaceChildren(pane);
  // Marked before the sizes are read, otherwise the styles are calculated once more.
  for (const el of chosenControls(pane, new Set([t.ref, ...t.multi || []]))) el.classList.add("controlSelected");
  pane.fitPages();
  highlightControl(t, focus);
}
const chosenControls = (pane, ids) =>
  ids ? [...pane.querySelectorAll("[data-control]")].filter((el) => ids.has(el.dataset.control)) : [];
function highlightControl(t, focus) {
  const pane = $("preview").firstElementChild;
  if (!pane) return;
  if (pane.highlightForm) return pane.highlightForm(t, focus);
  const marked = new Set(chosenControls(pane, t.multi));
  const el = pane.revealControl?.(t.ref, focus) || pane.querySelector('[data-control="' + t.ref + '"]');
  marked.add(el);
  pane.querySelectorAll(".controlSelected").forEach((old) => marked.has(old) || old.classList.remove("controlSelected"));
  for (const item of marked) item?.classList.add("controlSelected");
  if (el && focus) el.scrollIntoView({ block: "nearest", inline: "nearest" });
}
