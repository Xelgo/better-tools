function normalized(v) {
  return String(v || "")
    .toLowerCase()
    .replace(/\s/g, "")
    .replaceAll("ё", "е");
}

const LABEL_HIT = 1;
const TIP_HIT = 2;
const EXACT_HIT = 3;

function metadataSearchTypes() {
  const types = new Map();
  for (const project of projects.nodes) {
    if (project.error) continue;
    for (const [kind, label] of Object.entries(project.schema.kinds)) {
      if (types.has(kind)) continue;
      const name = queryModel.types[kind] || label.replace(/[\s-]+(.)/gu, (_, c) => c.toUpperCase()).replaceAll("ё", "е");
      types.set(kind, { kind, name, key: normalized(name) });
    }
  }
  return types;
}

function metadataQuery(query, types) {
  const dot = query.indexOf(".");
  if (dot >= 0) {
    const prefix = query.slice(0, dot);
    for (const type of types.values()) {
      if (prefix !== type.key) continue;
      const path = query.slice(dot + 1).split(".");
      const term = path.pop();
      return path.length ? { kind: type.kind, type, path, term } : { kind: type.kind, term };
    }
  }
  return { term: query };
}

const memberGroups = new Set(["Attribute", "TabularSection", "Form", "Template"]);

function memberName(node) {
  return node.kind === "group" ? node.label.replace(/\s+(.)/gu, (_, c) => c.toUpperCase()) : node.label;
}

function memberChildren(parent) {
  if (parent.kind === "group") return parent.children;
  return (parent.children || []).filter(n => n.kind === "group" && memberGroups.has(n.type) && n.children.length);
}

async function metadataMembers({ kind, type, path, term }, ranks) {
  const matches = await ranks(kind, path[0]);
  const owners = [];
  for (const project of projects.nodes) {
    if (project.error) continue;
    for (const owner of projects.objects(kind, project))
      if (matches[owner.searchId] === EXACT_HIT && available(owner)) owners.push({ project, owner });
  }
  // Reuse the navigator's in-flight branch read without expanding the tree or opening a tab.
  const loaded = await Promise.allSettled(owners.map(({ owner }) => bslContext.expandMetadata(owner)));
  const exact = [], prefixes = [], other = [];
  for (const [i, { project, owner }] of owners.entries()) {
    if (loaded[i].status !== "fulfilled" || !available(owner) ||
        projects.forPath(owner.path) !== project || !owner.parent.children.includes(owner)) continue;
    let parent = owner;
    let prefix = type.name + "." + owner.label + ".";
    for (const segment of path.slice(1)) {
      parent = memberChildren(parent).find(n => normalized(n.label) === segment ||
        (n.kind === "group" && normalized(kindNames[n.type]) === segment));
      if (!parent) break;
      prefix += memberName(parent) + ".";
    }
    if (!parent) continue;
    for (const node of memberChildren(parent)) {
      const key = normalized(node.label);
      if (!key.includes(term)) continue;
      const bucket = key === term ? exact : key.startsWith(term) ? prefixes : other;
      bucket.push({ project, type, node, prefix, exact: key === term });
    }
  }
  return [...exact, ...prefixes, ...other];
}

self.createTreeSearch = function createTreeSearch() {
  const worker = new Worker("treeSearchWorker.js");
  let nextId = 0;
  let revision = 0;
  let timer;
  let openFirst = false;
  let query = "";
  let hits, memberHits, term, requestedId, resolving;
  const shortcut = filter.parentElement.querySelector("kbd");
  // The field accepts a query before the projects arrive.
  const { promise: ready, resolve: started } = Promise.withResolvers();
  let nextHint = 0;
  const pending = new Map();
  function ranks(kind, term) {
    return new Promise(resolve => {
      const hint = ++nextHint;
      pending.set(hint, resolve);
      worker.postMessage({ hint, kind, term });
    });
  }
  const members = search => metadataMembers(search, ranks);
  const hints = createTreeHints(update, shortcut, members, ranks, ready);

  async function submit() {
    timer = undefined;
    const request = ++revision;
    await ready;
    if (request !== revision) return;
    const query = normalized(filter.value);
    const search = query.includes(".") ? metadataQuery(query, metadataSearchTypes()) : { term: query };
    if (!search.path) {
      worker.postMessage({ revision: request, query, ...search });
      return;
    }
    resolving = request;
    const matches = await members(search);
    if (request !== revision) return;
    resolving = undefined;
    const memberHits = new Map(matches.map(({ node, exact }) => [node, exact ? EXACT_HIT : LABEL_HIT]));
    apply({ revision: request, query, term: search.term, memberHits });
  }

  function link(nodes, parent) {
    const entries = [];
    // Index loaded paths during the navigator's existing pass, including hidden modules.
    const project = pathOf(parent)[0];
    if (parent === project && project.cfg) project.byPath = new Map([[project.cfg.path, project.cfg]]);
    function visit(n, owner) {
      n.parent = owner;
      n.workspaceId = owner?.workspaceId || n.workspaceId || "main";
      if (n.path) project.byPath?.set(n.path, n);
      if (n.kind !== "group" && !isInlineModule(n)) {
        n.searchId ??= nextId++;
        const top = owner?.type === n.kind && (owner.parent?.project || isSubgroup(owner));
        entries.push([n.searchId, n.label, n.tip, top ? n.kind : undefined]);
      }
      n.children?.forEach((child) => visit(child, n));
    }
    nodes.forEach((n) => visit(n, parent));
    if (project.byPath) tabBar.refreshSigns(project);
    // 只传新增或更新的名称和提示，避免每次输入都复制带父引用和 XML 的整棵树。
    worker.postMessage({ entries });
    if (timer === undefined && resolving !== revision && normalized(filter.value)) void submit();
    return nodes;
  }

  function update(enter = false, id = enter ? requestedId : undefined) {
    hints.close();
    const input = normalized(filter.value);
    requestedId = id;
    clearTimeout(timer);
    timer = undefined;
    ++revision;
    openFirst = enter;
    const empty = !input;
    $("clear").hidden = empty;
    shortcut.hidden = !empty;
    if (empty) {
      query = "";
      hits = memberHits = undefined;
      tree.removeAttribute("aria-busy");
      paint();
      reveal();
    } else {
      tree.setAttribute("aria-busy", "true");
      if (enter) void submit();
      else timer = setTimeout(submit, 300);
    }
  }

  worker.onmessage = ({ data }) => {
    if (data.hint === undefined) return apply(data);
    pending.get(data.hint)?.(data.hits);
    pending.delete(data.hint);
  };

  function apply(data) {
    // 输入或清空时立即使旧请求失效，不能等到下一次防抖计时结束。
    if (data.revision !== revision) return;
    const changed = query !== data.query;
    if (changed && gitTree.filtering()) gitTree.unfold();
    query = data.query;
    term = data.term;
    hits = data.hits;
    memberHits = data.memberHits;
    tree.removeAttribute("aria-busy");
    if (changed || openFirst) tree.scrollTop = 0;
    paint();
    if (openFirst) {
      openFirst = false;
      const first = requestedId === undefined
        ? rows.find(({ n }) => hit(n) === EXACT_HIT) || rows.find(({ n }) => hit(n))
        : rows.find(({ n }) => n.searchId === requestedId && hit(n));
      if (first) {
        tree.focus();
        choose(first.n);
        reveal();
      }
    }
  }

  const hit = (n) => memberHits ? memberHits.get(n) : hits?.[n.searchId];
  return {
    link, started,
    showShortcut() {
      if (document.activeElement !== filter)
        shortcut.textContent = ideSettings.hint("searchTree")?.replace(/^Ctrl\+P$/, "Ctrl P") || "";
    },
    update,
    hints,
    hit,
    get query() {
      return query;
    },
    labelHtml: (n) => (term && (hit(n) === LABEL_HIT || hit(n) === EXACT_HIT)
      ? highlightMatch(projects.metadataLabel(n), term) : esc(projects.metadataLabel(n))),
    detailHtml: (n) =>
      hit(n) === TIP_HIT && n.tip ? highlightMatch(n.tip, query) : esc(n.dataType),
  };
};

function createTreeHints(update, shortcut, members, ranks, ready) {
  const list = $("treeHints");
  let choices = [], current = 0, generation = 0;
  let queued;

  function close() {
    ++generation;
    queued = undefined;
    if (!choices.length) return;
    choices = [];
    list.hidePopover();
    list.replaceChildren();
    filter.setAttribute("aria-expanded", "false");
    filter.removeAttribute("aria-activedescendant");
  }

  function select(index) {
    list.children[current]?.setAttribute("aria-selected", "false");
    current = (index + choices.length) % choices.length;
    const row = list.children[current];
    row.setAttribute("aria-selected", "true");
    filter.setAttribute("aria-activedescendant", row.id);
    row.scrollIntoView({ block: "nearest" });
  }

  const limit = 80;
  async function objectChoices(types, { kind, term }) {
    const hits = kind || term ? await ranks(kind, term) : null;
    const kinds = [], exact = [], prefixes = [], other = [];
    const shownTypes = new Set();
    for (const project of projects.nodes) {
      if (project.error) continue;
      for (const type of types.values()) {
        if (kind && type.kind !== kind) continue;
        const objects = projects.objects(type.kind, project);
        if (!kind && type.key.startsWith(term) && !shownTypes.has(type.kind) && objects.some(available)) {
          shownTypes.add(type.kind);
          kinds.push({ type });
        }
        if (!kind && !term) continue;
        for (const node of objects) {
          const rank = hits[node.searchId];
          if (!rank) continue;
          const bucket = rank === EXACT_HIT ? exact : rank === 2 ? prefixes : other;
          if (bucket.length < limit && available(node)) bucket.push({ type, node, project });
        }
      }
    }
    return [...kinds, ...exact, ...prefixes, ...other];
  }

  async function show(explicit) {
    close();
    const query = normalized(filter.value);
    if (!explicit && !query.includes(".")) return;
    const ticket = generation;
    if (explicit) queued = [];
    await ready;
    if (ticket !== generation) return;
    const types = metadataSearchTypes();
    // Without projects there is nothing to wait for: the keys must work as usual at once.
    if (!types.size) return close();
    const search = metadataQuery(query, types);
    if (!explicit && !search.kind) return;
    const matches = await (search.path ? members(search) : objectChoices(types, search));
    if (ticket !== generation || document.activeElement !== filter) return;
    const keys = queued || [];
    queued = undefined;
    choices = matches.slice(0, limit);
    if (!choices.length) return;
    list.innerHTML = choices.map(({ type, node, project }, i) => {
      const label = node ? memberName(node) + (node.kind === "group" ? "." : "") : type.name + ".";
      const detail = node
        ? [!search.kind && type.name, projects.nodes.length > 1 && project.label].filter(Boolean).join(" · ")
        : "";
      return '<div role="option" id="treeHint' + i + '" data-i="' + i + '" title="' +
        esc([label, detail].filter(Boolean).join(" · ")) + '">' + nodeIcon(node || type.kind) +
        "<span>" + esc(label) + "</span>" + (detail ? "<small>" + esc(detail) + "</small>" : "") + "</div>";
    }).join("");
    list.showPopover();
    filter.setAttribute("aria-expanded", "true");
    select(0);
    for (const key of keys) {
      if (key === "Tab" || key === "Enter") return accept(current, key === "Enter");
      select(current + (key === "ArrowDown" ? 1 : -1));
    }
  }

  function accept(index, open) {
    const { type, node, prefix } = choices[index];
    const group = node?.kind === "group";
    filter.value = (prefix || type.name + ".") + (node ? memberName(node) : "") + (group ? "." : "");
    // 只用节点 ID 定位要打开的实例，不能按所选项目过滤同名的配置和扩展对象。
    update(open && !!node && !group, node?.searchId);
    if (!node || group) void show(true);
  }

  filter.onfocus = () => { shortcut.textContent = "Ctrl Space"; };
  filter.onblur = () => {
    treeSearch.showShortcut();
    close();
  };
  list.onmousedown = (e) => e.preventDefault();
  list.onclick = (e) => {
    const row = e.target.closest("[role=option]");
    if (row) accept(+row.dataset.i, true);
  };
  return {
    close,
    input(e) {
      const visible = choices.length > 0 || !!queued;
      update();
      if (!e.isComposing && filter.value) void show(visible);
    },
    keydown(e) {
      if (e.ctrlKey && (e.code === "Space" || e.key === " ")) void show(true);
      else if (queued && e.key === "Escape") close();
      else if (queued && !e.shiftKey && ["ArrowDown", "ArrowUp", "Tab", "Enter"].includes(e.key))
        queued.push(e.key);
      else if (!choices.length) return false;
      else if (e.key === "Escape") close();
      else if (e.key === "ArrowUp" || e.key === "ArrowDown") select(current + (e.key === "ArrowDown" ? 1 : -1));
      else if (e.key === "Enter" || (e.key === "Tab" && !e.shiftKey)) accept(current, e.key === "Enter");
      else return false;
      e.preventDefault();
      e.stopPropagation();
      return true;
    },
  };
}

function highlightMatch(text, query) {
  // 规范化会去掉空白，标记需要映射回原文，保留大小写、ё 和词间空格。
  const value = normalized(text);
  const offsets = [];
  if (/\s/.test(text) || value.length !== text.length) {
    let offset = 0;
    for (const char of text) {
      const end = offset + char.length;
      const length = normalized(char).length;
      for (let i = 0; i < length; i++) offsets.push([offset, end]);
      offset = end;
    }
  }
  let html = "";
  let last = 0;
  for (let i = value.indexOf(query); i !== -1; i = value.indexOf(query, i + query.length)) {
    const start = offsets[i]?.[0] ?? i;
    const end = offsets[i + query.length - 1]?.[1] ?? i + query.length;
    html += esc(text.slice(last, start)) + "<mark>" + esc(text.slice(start, end)) + "</mark>";
    last = end;
  }
  return html + esc(text.slice(last));
}
