window.predefinedEditor = (() => {
  const grid = $("preGrid"), body = $("preRows"), search = $("preSearch"), dialog = $("preDialog");
  const records = t => t.changes.rows || t.predefined.rows;
  const locked = t => t.saving || !t.support;
  const normalize = s => s.toLowerCase().replaceAll("ё", "е");
  const current = t => records(t).find(r => r.id === t.selectedId);

  function prepare(t, data) {
    if (active === t && t.ready) t.scroll = grid.scrollTop;
    Object.assign(t, data, {changes: {}, history: [], redo: []});
    t.n.exists = data.predefined.exists;
    t.query ??= "";
    t.selectedId ??= "";
  }

  function sync(t) {
    const disabled = locked(t);
    $("preAdd").disabled = disabled;
    $("preGroup").hidden = !t.predefined.folders;
    $("preGroup").disabled = disabled;
    $("preEdit").disabled = $("preDelete").disabled = disabled || !current(t);
    $("preExpand").hidden = $("preCollapse").hidden = !t.predefined.hierarchy;
    $("preExpand").disabled = $("preCollapse").disabled = !!t.query;
    $("raw").hidden = !t.n.exists;
  }

  function index(rows) {
    const children = new Map();
    for (const row of rows) {
      if (!children.has(row.parent)) children.set(row.parent, []);
      children.get(row.parent).push(row);
    }
    return children;
  }

  function subtree(t, id) {
    const children = index(records(t)), result = new Set([id]);
    for (const key of result) for (const r of children.get(key) || []) result.add(r.id);
    return result;
  }

  function select(t, id, reveal = false) {
    body.querySelector('[aria-selected="true"]')?.setAttribute("aria-selected", "false");
    t.selectedId = id;
    const line = document.getElementById("pre-" + id);
    if (line) {
      line.setAttribute("aria-selected", "true");
      grid.setAttribute("aria-activedescendant", line.id);
      if (reveal) line.scrollIntoView({block: "nearest"});
    } else grid.removeAttribute("aria-activedescendant");
    sync(t);
  }

  function draw(t, reveal = false) {
    const rows = records(t), children = index(rows);
    const q = normalize(t.query.trim());
    const matches = new Set(rows.filter(r => !q ||
      [r.name, r.code, r.description].some(v => normalize(v).includes(q))).map(r => r.id));
    const keep = new Set(matches);
    if (q) {
      const parents = new Map(rows.map(r => [r.id, r.parent]));
      for (const key of keep) if (parents.get(key)) keep.add(parents.get(key));
    }
    const html = [];
    function visit(parent, depth) {
      for (const row of children.get(parent) || []) {
        const id = row.id;
        if (!keep.has(id)) continue;
        const branch = children.has(id), open = q || !t.collapsed.has(id);
        const arrow = branch ? icon(open ? "chevron-down" : "chevron-right") : "";
        const symbol = row.folder ? nodeIcon(branch && open ? "OpenPredefinedFolder" : "PredefinedFolder", "preFolder")
                                  : nodeIcon("PredefinedItem", "preItem");
        const title = [row.name, row.typeLabel].filter(Boolean).join("\n");
        html.push('<div class="preLine" role="row" id="pre-' + esc(id) + '" data-id="' + esc(id) +
          '" aria-level="' + (depth + 1) + '" aria-selected="false"' +
          (branch ? ' aria-expanded="' + !!open + '"' : "") + '>' +
          '<span role="gridcell" style="--indent:' + depth + '" title="' + esc(title) + '">' +
          '<span class="preArrow">' + arrow + '</span>' + symbol + '<span>' + esc(row.name) + '</span></span>' +
          '<span role="gridcell" title="' + esc(row.code) + '">' + esc(row.code) + '</span>' +
          '<span role="gridcell" title="' + esc(row.description) + '">' + esc(row.description) + '</span></div>');
        if (branch && open) visit(id, depth + 1);
      }
    }
    visit("", 0);
    body.innerHTML = html.join("");
    $("preCount").textContent = q ? tr("Найдено {size} из {length}", { size: (matches.size) + "", length: (rows.length) + "" }) : tr("Всего {length}", { length: (rows.length) + "" });
    $("preEmpty").hidden = !!html.length;
    $("preEmpty").textContent = rows.length ? tr("Ничего не найдено") :
      !t.support ? tr("Нет предопределённых данных") : tr("Список пуст. Нажмите «Элемент», чтобы добавить первую запись.");
    const selected = document.getElementById("pre-" + t.selectedId);
    select(t, selected ? t.selectedId : body.firstElementChild?.dataset.id || "", reveal);
  }

  function render(t) {
    search.value = t.query;
    draw(t);
    grid.scrollTop = t.scroll || 0;
  }

  function restore(t, state) {
    t.changes = state.changes;
    t.selectedId = state.selected;
    search.value = t.query = "";
    const parents = new Map(records(t).map(r => [r.id, r.parent]));
    for (let p = parents.get(t.selectedId); p; p = parents.get(p)) t.collapsed.delete(p);
    draw(t, true);
    mark(t);
    grid.focus();
  }

  const snapshot = t => ({changes: t.changes, selected: t.selectedId});
  function change(t, rows, selected) {
    t.history.push(snapshot(t));
    t.redo = [];
    const changes = JSON.stringify(rows) === JSON.stringify(t.predefined.rows) ? {} : {rows};
    restore(t, {changes, selected});
  }

  function history(t, redo) {
    const state = (redo ? t.redo : t.history).pop();
    if (!state) return;
    (redo ? t.history : t.redo).push(snapshot(t));
    restore(t, state);
  }

  function edit(t, row, folder = false) {
    if (locked(t)) return;
    const model = t.predefined, rows = records(t), sel = current(t);
    const canParent = r => model.hierarchy && (!model.folders || r.folder);
    const parent = sel && canParent(sel) ? sel.id : sel?.parent || "";
    const item = row || {id: crypto.randomUUID(), parent, folder, name: "", code: "", description: ""};
    const name = $("preName"), code = $("preCode"), description = $("preDescription");
    const parents = $("preParent"), types = $("preType");
    $("preTitle").textContent = item.folder ? (row ? tr("Изменить группу") : tr("Добавить группу")) :
      (row ? tr("Изменить элемент") : tr("Добавить элемент"));
    $("preApply").textContent = row ? tr("Применить") : tr("Добавить");
    $("preError").textContent = "";
    name.value = item.name;
    code.value = item.code;
    description.value = item.description;
    code.parentElement.hidden = !model.codeLength;
    code.maxLength = model.codeLength;
    description.parentElement.hidden = !model.descriptionLength;
    description.maxLength = model.descriptionLength;
    let suggest = !row;
    description.oninput = () => { suggest = false; };
    name.oninput = () => {
      if (suggest) description.value = name.value.replaceAll("_", " ")
        .replace(/(\p{Ll})(\p{Lu})/gu, (_, a, b) => a + " " + b.toLowerCase()).slice(0, model.descriptionLength);
    };
    const excluded = subtree(t, item.id);
    parents.parentElement.hidden = !model.hierarchy;
    parents.replaceChildren(new Option(tr("В корне"), ""));
    for (const r of rows) if (canParent(r) && !excluded.has(r.id)) parents.add(new Option(r.name, r.id));
    parents.value = item.parent;
    const hasType = !item.folder && model.kind === "ChartOfCharacteristicTypes";
    types.parentElement.hidden = !hasType;
    types.replaceChildren();
    if (row && item.typeIndex === undefined) types.add(new Option(item.typeLabel || tr("Без типа"), "keep"));
    if (model.types.length > 1) types.add(new Option(tr("Все типы плана"), "all"));
    model.types.forEach((label, i) => types.add(new Option(label, i)));
    if (item.typeIndex !== undefined) types.value = String(item.typeIndex);
    if (!types.length) types.add(new Option(tr("Без типа"), "all"));
    const account = model.kind === "ChartOfAccounts";
    for (const id of ["preAccount", "preOrder", "preOffBalance"]) $(id).parentElement.hidden = !account;
    $("preAccount").value = item.account || "Active";
    $("preOrder").value = item.order || "";
    $("preOrder").parentElement.hidden = !account || !model.orderLength;
    $("preOrder").maxLength = model.orderLength;
    $("preOffBalance").checked = !!item.offBalance;
    $("preForm").onsubmit = e => {
      e.preventDefault();
      if (active !== t || locked(t)) return;
      const next = {...item, name: name.value.trim(), code: code.value,
                    description: description.value, parent: parents.value};
      function error(message, field) {
        $("preError").textContent = message;
        field.focus();
      }
      if (!/^[\p{L}_][\p{L}\p{N}_]*$/u.test(next.name))
        return error(tr("Начните имя с буквы или _. Допустимы буквы, цифры и _."), name);
      if (rows.some(r => r.id !== item.id && r.name.toLowerCase() === next.name.toLowerCase()))
        return error(tr("Такое имя уже используется"), name);
      if (model.numeric && next.code && !/^\d+$/.test(next.code))
        return error(tr("Код должен состоять из цифр"), code);
      const codeKey = s => model.numeric ? s.replace(/^0+(?=\d)/, "") : s.toLowerCase();
      const changedCode = next.code !== item.code || (model.perParent && next.parent !== item.parent);
      if (model.uniqueCodes && changedCode && next.code && rows.some(r => r.id !== item.id &&
          (!model.perParent || r.parent === next.parent) && codeKey(r.code) === codeKey(next.code)))
        return error(tr("Такой код уже используется"), code);
      if (hasType && types.value !== "keep") {
        next.typeIndex = types.value === "all" ? "all" : Number(types.value);
        next.typeLabel = types.selectedOptions[0].text;
      }
      if (account) Object.assign(next, {account: $("preAccount").value,
        order: $("preOrder").value, offBalance: $("preOffBalance").checked});
      dialog.close();
      if (row && JSON.stringify(next) === JSON.stringify(row)) return;
      change(t, row ? rows.map(r => r === row ? next : r) : [...rows, next], item.id);
    };
    dialog.showModal();
    name.select();
    name.focus();
  }

  function remove(t) {
    const row = current(t);
    if (!row || locked(t)) return;
    const ids = subtree(t, row.id), modal = $("preRemoval");
    $("preQuestion").textContent = tr("Удалить «{name}»{value}?",
      { name: (row.name) + "", value: (ids.size > 1 ? tr(" со всеми вложенными записями ({value})", { value: (ids.size - 1) + "" }) : "") + "" });
    $("preConfirm").onclick = () => {
      modal.close();
      if (active === t && !locked(t)) change(t, records(t).filter(r => !ids.has(r.id)), row.parent);
    };
    modal.showModal();
  }

  $("preCancel").onclick = () => dialog.close();
  $("preKeep").onclick = () => $("preRemoval").close();
  $("preAdd").onclick = () => edit(active);
  $("preGroup").onclick = () => edit(active, null, true);
  $("preEdit").onclick = () => edit(active, current(active));
  $("preDelete").onclick = () => remove(active);
  $("preExpand").onclick = () => { active.collapsed.clear(); draw(active, true); };
  $("preCollapse").onclick = () => {
    active.collapsed = new Set(records(active).map(r => r.parent));
    draw(active, true);
  };
  search.oninput = () => {
    active.query = search.value;
    draw(active);
    grid.scrollTop = 0;
  };
  search.onkeydown = e => { if (e.key === "Enter" || e.key === "ArrowDown") grid.focus(); };
  function toggle(t, id) {
    if (t.query) return;
    if (t.collapsed.has(id)) t.collapsed.delete(id);
    else t.collapsed.add(id);
    draw(t, true);
  }
  body.onclick = e => {
    const line = e.target.closest("[data-id]");
    if (!line) return;
    grid.focus();
    select(active, line.dataset.id);
    if (e.target.closest(".preArrow") && line.hasAttribute("aria-expanded")) toggle(active, line.dataset.id);
  };
  body.ondblclick = e => {
    if (e.target.closest("[data-id]") && !e.target.closest(".preArrow")) $("preEdit").click();
  };
  grid.onkeydown = e => {
    const t = active, row = current(t);
    const line = body.querySelector('[aria-selected="true"]');
    const expanded = line?.getAttribute("aria-expanded");
    const go = el => { if (el) select(t, el.dataset.id, true); };
    switch (e.key) {
      case "Insert": $(e.ctrlKey && t.predefined.folders ? "preGroup" : "preAdd").click(); break;
      case "Delete": remove(t); break;
      case "Enter": case "F2": $("preEdit").click(); break;
      case "Home": go(body.firstElementChild); break;
      case "End": go(body.lastElementChild); break;
      case "ArrowDown": go(line?.nextElementSibling); break;
      case "ArrowUp": go(line?.previousElementSibling); break;
      case "ArrowRight":
        if (expanded === "false") toggle(t, row.id);
        else if (expanded === "true") go(line.nextElementSibling);
        break;
      case "ArrowLeft":
        if (expanded === "true" && !t.query) toggle(t, row.id);
        else if (row?.parent) select(t, row.parent, true);
        break;
      default: return;
    }
    e.preventDefault();
  };
  return {prepare, render, sync, history};
})();
