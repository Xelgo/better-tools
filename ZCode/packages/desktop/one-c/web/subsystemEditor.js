// Both trees project the same direct membership draft. Descendants belong to the navigator filter.
window.subsystemEditor = (() => {
  const indexes = new WeakMap();
  const fullName = name => name.replaceAll(".", " › ");

  function canJoin(t) {
    const project = projects.forPath(t.path);
    return t.n.top && project && project.project.kind !== "external" &&
      project.schema.subsystemKinds.some(item => item.kind === t.n.kind);
  }

  function showing(path) {
    return active?.mode === "object" && active.objectPage === "Подсистемы" &&
      projects.forPath(active.path)?.cfg?.path === path;
  }

  async function memberships(t, host) {
    const group = objectGroup(host, tr.mark("Подсистемы"));
    const loading = objectNote(group, tr("Загрузка…"));
    const project = projects.forPath(t.path);
    const editable = canJoin(t);
    try {
      const items = await (editable ? api("subsystem-memberships", t.path) : window.getSubsystems(project.cfg.path));
      if (!group.isConnected || active !== t) return;
      if (!editable) {
        loading.remove();
        objectReferences(group, items.filter(s => s.paths.includes(t.path)).map(s => ({
          name: fullName(s.name), target: project.project.prefix + "Subsystems/" +
            s.name.split(".").join("/Subsystems/") + ".xml",
        })), "Subsystem");
      } else if (items.length) {
        loading.textContent = tr("Флажок задаёт прямое включение.");
        drawMemberships(t, group, items);
      } else loading.textContent = tr("В проекте нет подсистем");
    } catch (err) {
      loading.textContent = err.message;
    }
  }

  function drawMemberships(t, group, items) {
    const tree = document.createElement("ul");
    tree.className = "objectSubsystems";
    const itemsByName = new Map();
    const rows = [];
    const selected = item => t.subsystemMemberships?.get(item.path)?.include ?? item.direct;
    for (const item of items) {
      const branch = document.createElement("li");
      const parent = itemsByName.get(item.name.split(".").slice(0, -1).join("."));
      const row = document.createElement("div");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.setAttribute("aria-label", tr("Включить в {name}", { name: fullName(item.name) }));
      input.disabled = !item.revision || !t.support || !t.doc.nodes[0].support;
      row.append(input);
      const label = item.name.split(".").at(-1);
      const link = objectLink(row, label, "", () => {
        void window.openReference(item.path).catch(err => status(err.message, true));
      }, {kind: "Subsystem"});
      const detail = document.createElement("small");
      link.setAttribute("aria-label", label);
      link.insertBefore(detail, link.lastElementChild);
      branch.append(row);
      if (parent) {
        if (!parent.lastElementChild.matches("ul")) parent.append(document.createElement("ul"));
        parent.lastElementChild.append(branch);
      } else tree.append(branch);
      itemsByName.set(item.name, branch);
      rows.push({item, input, detail});
      input.onchange = () => {
        if (t.saving || active !== t || input.disabled) {
          input.checked = selected(item);
          return;
        }
        const before = t.subsystemMemberships;
        const after = new Map(before);
        const base = before?.get(item.path) ?? item;
        if (input.checked === base.direct) after.delete(item.path);
        else after.set(item.path, {name: item.name, revision: base.revision, direct: base.direct, include: input.checked});
        t.subsystemMemberships = after.size ? after : null;
        t.history.push({memberships: true, before, after: t.subsystemMemberships, ref: t.ref, page: t.objectPage});
        t.redo = [];
        mark(t);
        sync();
      };
    }
    const note = objectNote(group, tr("Список подсистем изменился. Отмените правки для недоступных подсистем."));
    group.append(tree);

    function sync() {
      const ancestors = new Set();
      for (const {item} of rows) {
        if (!selected(item) && !item.viaOwn) continue;
        for (let end = item.name.lastIndexOf("."); end > 0; end = item.name.lastIndexOf(".", end - 1))
          ancestors.add(item.name.slice(0, end));
      }
      note.hidden = !t.subsystemMemberships ||
        [...t.subsystemMemberships.values()].every(change => itemsByName.has(change.name));
      for (const {item, input, detail} of rows) {
        input.checked = selected(item);
        const changed = t.subsystemMemberships?.get(item.path);
        const hints = [];
        if (changed && item.revision !== changed.revision) hints.push(tr("Состав изменён на диске"));
        else if (input.disabled) hints.push(tr("Только чтение"));
        if (item.viaOwn) hints.push(tr("В отборе через элементы объекта"));
        if (ancestors.has(item.name)) hints.push(tr("В отборе через подчинённые подсистемы"));
        detail.textContent = hints.join(" · ");
        detail.hidden = hints.length === 0;
      }
    }
    sync();
  }

  function saveError(t) {
    const changed = tabs.find(tab => t.subsystemMemberships?.has(tab.path) &&
      (tab.dirty || tab.saving || tab.previewing));
    if (changed) return tr("Сохраните или отмените правки в подсистеме «{name}».", { name: changed.n.label });
  }

  window.addEventListener("subsystemsChanged", ({detail: {path}}) => {
    if (showing(path)) window.renderObjectEditor(active);
  });

  function saved(t) {
    const project = projects.forPath(t.path);
    if (!project) return;
    if (t.n.kind === "Subsystem") window.refreshSubsystems(project.cfg.path);
    else if (t.n.top && t.doc.nodes[0].props.some(p => p.key === "Synonym" && p.id in t.changes))
      indexes.delete(project);
  }

  function synonyms(project) {
    let index = indexes.get(project);
    if (!index) {
      index = { request: api("subsystem-synonyms", project.cfg.path) };
      indexes.set(project, index);
      index.request.then(data => { index.data = data; }, () => {
        if (indexes.get(project) === index) indexes.delete(project);
      });
    }
    return index;
  }

  function render(t, host, prop) {
    if (!prop?.members) return objectNote(host, tr("В описании подсистемы отсутствует свойство «Состав»"));
    const project = projects.forPath(t.path);
    const state = t.subsystemView ??= { query: "", open: new Set(), folded: new Set() };
    const editable = !!t.support && !!t.doc.nodes[0].support;
    const pane = document.createElement("div");
    pane.className = "subsystemEditor";
    pane.innerHTML =
      '<div class="subSearchBar">' + icon("search") +
      `<input type="search" id="subsystemSearch" placeholder="${esc(tr("Поиск по имени или синониму"))}" ` +
      `aria-label="${esc(tr("Поиск по имени или синониму"))}" title="${esc(tr("Поиск по имени или синониму ({key})", { key: ideSettings.commandKey("Ctrl+F") }))}">` +
      '<small role="status"></small></div>' +
      `<div id="subsystemAvailable" class="subTree" aria-label="${esc(tr("Доступные объекты"))}"></div>` +
      `<h3>${esc(tr("Входящие в подсистему объекты"))} <span></span></h3>` +
      `<div id="subsystemSelected" class="subTree" aria-label="${esc(tr("Состав подсистемы"))}"></div>`;
    host.append(pane);
    const [bar, available, heading, selected] = pane.children;
    const search = bar.querySelector("input"), info = bar.querySelector("small");
    search.value = state.query;
    const index = synonyms(project);
    const byRef = new Map();
    const groups = project.schema.subsystemKinds.map(group => {
      const items = projects.objects(group.kind, project).map(n => {
        const ref = group.kind + "." + n.label;
        const title = index.data?.[ref] || "";
        const item = { ref, name: n.label, key: normalized(n.label), group, title, synonym: normalized(title) };
        byRef.set(ref.toLowerCase(), item);
        return item;
      });
      return { ...group, items };
    });
    const members = () => t.structure?.subsystemContent ?? prop.members;
    const original = new Set(prop.members.map(ref => ref.toLowerCase()));
    const membership = () => new Set(members().map(ref => ref.toLowerCase()));
    let checked = membership();
    let loading = index.data ? "" : tr("Чтение синонимов…");

    function change(ref, include) {
      const key = ref.toLowerCase();
      if (!editable || t.saving || t.previewing || active !== t || !pane.isConnected) return;
      if (checked.has(key) === include) return;
      const next = members().filter(s => !original.has(s.toLowerCase()) && s.toLowerCase() !== key);
      if (include && !original.has(key)) next.push(ref);
      const retained = prop.members.filter(s => {
        const id = s.toLowerCase();
        return key === id ? include : checked.has(id);
      });
      metadataTools.editSubsystem(t, [...retained, ...next], prop.members);
      checked = membership();
      for (const input of available.querySelectorAll("input"))
        if (input.value.toLowerCase() === key) input.checked = include;
      drawSelected();
    }

    function branch(parent, kind, label, count, lower, filtering = false) {
      const group = document.createElement("details");
      if (kind !== "General") group.dataset.kind = kind;
      group.innerHTML = "<summary>" + nodeIcon(kind) + "<span>" +
        esc(tr(label)) + "</span><small>" + count + "</small></summary>";
      group.open = lower ? !state.folded.has(kind) : filtering || state.open.has(kind);
      group.ontoggle = () => {
        if (!group.isConnected || filtering) return;
        const set = lower ? state.folded : state.open;
        if (lower ? !group.open : group.open) set.add(kind);
        else set.delete(kind);
      };
      parent.append(group);
      return group;
    }

    function row(item, lower) {
      const { name, title, ref, group } = item;
      const label = document.createElement(lower ? "div" : "label");
      label.className = "subMember";
      label.title = title ? name + " · " + title : ref;
      label.innerHTML = nodeIcon(group?.kind) + "<span>" + esc(name) +
        "</span>" + (title ? "<small>" + esc(title) + "</small>" : "");
      if (lower) {
        const remove = document.createElement("button");
        remove.innerHTML = icon("x");
        remove.title = tr("Исключить {name}", { name: (name) + "" });
        remove.setAttribute("aria-label", remove.title);
        remove.disabled = !editable;
        remove.onclick = () => change(ref, false);
        label.append(remove);
      } else {
        const input = document.createElement("input");
        input.type = "checkbox";
        input.value = ref;
        input.checked = checked.has(ref.toLowerCase());
        input.disabled = !editable;
        input.onchange = () => {
          change(ref, input.checked);
          input.checked = checked.has(ref.toLowerCase());
        };
        label.prepend(input);
      }
      return label;
    }

    function drawSelected() {
      const scroll = selected.scrollTop;
      const buckets = new Map();
      for (const ref of members()) {
        const item = byRef.get(ref.toLowerCase()) || { ref, name: ref };
        const kind = item.group?.kind;
        if (!buckets.has(kind)) buckets.set(kind, []);
        buckets.get(kind).push(item);
      }
      selected.replaceChildren();
      heading.querySelector("span").textContent = checked.size;
      if (!checked.size) objectNote(selected, tr("Выберите объекты в верхнем списке"));
      for (const { kind, label } of [...groups, { label: tr("Другие ссылки") }]) {
        const items = buckets.get(kind);
        if (!items) continue;
        const folder = branch(selected, kind || "Other", label, items.length, true);
        for (const item of items) folder.append(row(item, true));
      }
      selected.scrollTop = scroll;
    }

    function drawAvailable() {
      const q = normalized(state.query);
      const results = groups.map(g => ({ ...g, items: q ? g.items.filter(item =>
        item.key.includes(q) || item.synonym?.includes(q)) : g.items }));
      const count = results.reduce((sum, g) => sum + g.items.length, 0);
      const common = results.reduce((sum, g) => sum + (g.general ? g.items.length : 0), 0);
      info.textContent = loading || (q ? tr("Найдено {count}", { count: (count) + "" }) : "");
      available.replaceChildren();
      if (q && !count) {
        objectNote(available, loading || tr("Ничего не найдено"));
        return;
      }
      const general = common || !q ? branch(available, "General", tr("Общие"), common, false, !!q) : null;
      for (const { kind, label, general: shared, items } of results) {
        if (q && !items.length) continue;
        const folder = branch(shared ? general : available, kind, label, items.length, false, !!q);
        // 展开时按批次创建行，避免一次为整个大型配置生成图标和复选框。
        let pos = 0;
        function appendBatch() {
          const stop = Math.min(pos + 150, items.length);
          const fragment = document.createDocumentFragment();
          while (pos < stop) fragment.append(row(items[pos++], false));
          if (!items.length) objectNote(fragment, tr("Нет объектов"));
          if (pos < items.length) {
            const more = document.createElement("button");
            more.className = "subMore";
            more.textContent = tr("Показать ещё · осталось {value}", { value: (items.length - pos) + "" });
            more.onclick = () => { more.remove(); appendBatch(); };
            fragment.append(more);
          }
          folder.append(fragment);
        }
        if (folder.open) appendBatch();
        else folder.addEventListener("toggle", () => {
          if (folder.open && folder.childElementCount === 1) appendBatch();
        });
      }
    }
    search.oninput = () => {
      state.query = search.value;
      drawAvailable();
      available.scrollTop = 0;
    };
    search.onkeydown = e => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      search.value = "";
      search.oninput();
    };
    drawAvailable();
    drawSelected();
    if (index.data) return;
    index.request.then(data => {
      if (!pane.isConnected || active !== t) return;
      for (const item of byRef.values()) {
        item.title = data[item.ref] || "";
        item.synonym = normalized(item.title);
      }
      loading = "";
      const scroll = available.scrollTop;
      drawAvailable();
      available.scrollTop = scroll;
      drawSelected();
    }, err => {
      loading = tr("Доступен поиск только по имени");
      drawAvailable();
      info.title = err.message;
    });
  }
  return { render, saved, canJoin, memberships, showing, saveError, invalidate: project => indexes.delete(project) };
})();
