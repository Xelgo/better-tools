window.syntaxHelp = (() => {
  let dialog, query, section, versions, results, article, path;
  let pending, index, revision = 0, reading = 0;
  let tree, more, selected, filtered;
  const expanded = new Set();

  function projectVersion(source = active?.path) {
    const project = projects.forPath(source || configuration?.path || "")?.project;
    const requested = project?.version || projects.nodes.find(n => n.project.id === project?.owner)?.project.version;
    return projects.versions.find(v => !requested || v === requested || v.startsWith(requested + ".")) || requested || "";
  }

  function build({ rows, version }) {
    const items = [], roots = [], names = new Map(), types = new Map();
    for (const [parentId, title, english, page] of rows) {
      const parent = items[parentId];
      const keys = [title, english].filter(Boolean).map(s => s.toLowerCase());
      const node = { id: items.length, title, english, page, parent, keys, children: [] };
      node.root = parent?.root ?? node.id;
      (parent ? parent.children : roots).push(node);
      items.push(node);
      // Concrete metadata types share one help page, e.g. DocumentObject.<Document name>.
      for (const key of keys) {
        if (page === "type") types.set(key.split(".<")[0], node);
        if (!names.has(key)) names.set(key, []);
        names.get(key).push(node);
      }
    }
    return { items, roots, names, types, version };
  }

  function catalog(version) {
    if (pending?.version !== version) {
      const promise = projects.post({ version }, "syntax-help").then(build);
      pending = { version, promise };
      promise.catch(() => { if (pending?.promise === promise) pending = null; });
    }
    return pending.promise;
  }

  function ancestors(node) {
    const list = [];
    for (let p = node.parent; p; p = p.parent) list.unshift(p);
    return list;
  }

  async function typeMembers(type, source) {
    const version = projectVersion(source);
    if (!type || !projects.versions.includes(version)) return [];
    const data = await catalog(version);
    const name = type.split(".")[0].toLowerCase();
    const owner = data.types.get(name);
    const members = [];
    for (const group of owner?.children || []) {
      if (group.title !== "Методы" && group.title !== "Свойства") continue;
      for (const item of group.children) {
        if (/^[\p{L}_][\p{L}\d_]*$/u.test(item.title))
          members.push({ name: item.title, method: group.title === "Методы" });
      }
    }
    return members;
  }

  async function definition(word, owner, kind) {
    const version = projectVersion();
    if (!projects.versions.includes(version)) return;
    const data = await catalog(version);
    const hits = data.names.get(word.toLowerCase());
    if (!hits?.length) return;
    const type = owner?.toLowerCase();
    const match = type && hits.find(n => ancestors(n).some(p => p.keys.includes(type)));
    return { version, text: match ? owner + "." + word : word, kind };
  }

  function button(title, handler) {
    const b = document.createElement("button");
    b.textContent = title;
    b.onclick = handler;
    return b;
  }

  function clear(message = "") {
    reading++;
    path.replaceChildren();
    article.textContent = message;
    selected = null;
    tree.querySelector('[aria-selected="true"]')?.setAttribute("aria-selected", "false");
  }

  async function show(node) {
    clear("Загрузка статьи…");
    const ticket = reading;
    selected = node;
    const row = rowFor(node);
    if (row) {
      row.setAttribute("aria-selected", "true");
      setCursor(row);
      row.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
    path.append(button("Содержание", () => browse()));
    for (const p of [...ancestors(node), node]) {
      path.append("›", button(p.title, () => browse(p)));
    }
    article.scrollTop = 0;
    try {
      const data = node.page && await projects.post({ version: index.version, page: node.id }, "syntax-help");
      if (ticket !== reading) return;
      // Only the reader's allow-listed formatting and numeric page links reach this view.
      article.innerHTML = data?.html || "";
      if (!data?.html) {
        const heading = document.createElement("h2");
        heading.textContent = node.title;
        article.append(heading);
        if (!node.children.length) article.append("Статья отсутствует в этой версии справки.");
        for (const child of node.children) article.append(button(child.title, () => browse(child)));
      }
    } catch (e) {
      if (ticket === reading) article.textContent = e.message;
    }
  }

  const rowFor = node => tree.querySelector('[data-id="' + node.id + '"]');
  const openNodes = () => filtered?.expanded || expanded;

  function setCursor(row, focus = false) {
    const previous = tree.querySelector('[tabindex="0"]');
    if (previous) previous.tabIndex = -1;
    row.tabIndex = 0;
    if (focus) row.focus();
  }

  function renderTree(cursor) {
    const open = openNodes();
    const root = section.value;
    const fragment = document.createDocumentFragment();
    function append(node, level, full) {
      if (!full && !filtered.visible.has(node)) return;
      const includeChildren = full || filtered.matches.has(node);
      const branch = node.children.length > 0;
      const unfolded = branch && open.has(node);
      const row = document.createElement("div");
      row.setAttribute("role", "treeitem");
      row.setAttribute("aria-level", level);
      row.setAttribute("aria-selected", node === selected);
      row.setAttribute("aria-label", node.title);
      if (branch) row.setAttribute("aria-expanded", unfolded);
      row.tabIndex = -1;
      row.dataset.id = node.id;
      row.style.paddingLeft = (level - 1) * 18 + "px";
      row.title = node.english ? node.title + " (" + node.english + ")" : node.title;
      const toggle = document.createElement("span");
      toggle.className = "syntaxToggle";
      toggle.setAttribute("aria-hidden", "true");
      if (branch) toggle.title = unfolded ? "Свернуть" : "Развернуть";
      const label = document.createElement("span");
      label.textContent = node.title;
      if (filtered?.matches.has(node)) label.className = "syntaxMatch";
      row.append(toggle);
      row.insertAdjacentHTML("beforeend", icon(branch ? (unfolded ? "book-open" : "book") : "file-text"));
      row.append(label);
      fragment.append(row);
      if (unfolded) {
        for (const child of node.children) append(child, level + 1, includeChildren);
      }
    }
    for (const node of index.roots) {
      if (!root || node.id === Number(root)) append(node, 1, !filtered);
    }
    tree.replaceChildren(fragment);
    more.hidden = !filtered || filtered.limit >= filtered.hits.length;
    const current = (cursor && rowFor(cursor)) || (selected && rowFor(selected)) || tree.firstElementChild;
    if (current) setCursor(current, !!cursor);
  }

  function toggle(node) {
    const open = openNodes();
    if (open.has(node)) open.delete(node);
    else open.add(node);
    renderTree(node);
  }

  function navigate(e) {
    const row = e.target.closest('[role="treeitem"]');
    if (!row) return;
    const node = index.items[Number(row.dataset.id)];
    const branch = node.children.length > 0;
    const unfolded = openNodes().has(node);
    if (e.type === "click") {
      if (branch && e.target.closest(".syntaxToggle")) toggle(node);
      else void show(node);
      return;
    }
    if (e.type === "dblclick") {
      if (branch && !e.target.closest(".syntaxToggle")) toggle(node);
      return;
    }
    let next;
    switch (e.key) {
      case "ArrowDown": next = row.nextElementSibling; break;
      case "ArrowUp": next = row.previousElementSibling; break;
      case "Home": next = tree.firstElementChild; break;
      case "End": next = tree.lastElementChild; break;
      case "ArrowRight":
        if (branch && !unfolded) toggle(node);
        else if (branch) next = row.nextElementSibling;
        break;
      case "ArrowLeft":
        if (unfolded) toggle(node);
        else if (node.parent) next = rowFor(node.parent);
        break;
      case "Enter": case " ": void show(node); break;
      default: return;
    }
    e.preventDefault();
    if (next) setCursor(next, true);
  }

  function browse(node) {
    query.value = "";
    filtered = null;
    if (!node || (section.value && Number(section.value) !== node.root)) section.value = "";
    if (node) {
      for (const p of ancestors(node)) expanded.add(p);
      if (node.children.length) expanded.add(node);
    } else {
      node = index.roots[0];
      expanded.clear();
      expanded.add(node);
      if (node.children[0]?.children.length) expanded.add(node.children[0]);
      results.scrollTop = 0;
    }
    $("syntaxCount").textContent = "Содержание";
    renderTree();
    void show(node);
  }

  function addMatches() {
    const { hits, expanded, visible, matches, limit } = filtered;
    const batch = hits.slice(limit, limit + 100);
    for (const node of batch) {
      matches.add(node);
      visible.add(node);
      for (const p of ancestors(node)) {
        expanded.add(p);
        visible.add(p);
      }
    }
    filtered.limit += batch.length;
    renderTree(limit ? batch[0] : null);
  }

  function search(kind = "") {
    if (!index) return;
    const text = query.value.trim().toLowerCase();
    const root = section.value;
    if (!text) {
      if (selected && (!root || selected.root === Number(root))) return browse(selected);
      const node = root ? index.items[Number(root)] : null;
      return browse(node);
    }
    const parts = text.split(/\s*\.\s*/);
    const term = parts.pop();
    const exact = [], prefix = [], other = [];
    for (const n of index.items) {
      if (root && n.root !== Number(root)) continue;
      if (!n.keys.some(k => k.includes(term))) continue;
      if (parts.length && !parts.every(s => ancestors(n).some(p => p.keys.includes(s)))) continue;
      if (n.keys.includes(term)) exact.push(n);
      else if (n.keys.some(k => k.startsWith(term))) prefix.push(n);
      else other.push(n);
    }
    const preferred = kind ? exact.filter(n => n.page === kind) : [];
    if (preferred.length === 1) {
      exact.splice(exact.indexOf(preferred[0]), 1);
      exact.unshift(preferred[0]);
    }
    const hits = [...exact, ...prefix, ...other];
    filtered = { hits, limit: 0, expanded: new Set(), visible: new Set(), matches: new Set() };
    $("syntaxCount").textContent = "Найдено " + hits.length;
    results.scrollTop = 0;
    addMatches();
    if (!hits.length) {
      tree.textContent = "Ничего не найдено";
      clear("Измените запрос или выберите другой раздел.");
    } else if (exact.length > 1 && preferred.length !== 1) clear("Уточните тип или выберите статью из списка.");
    else void show(hits[0]);
  }

  async function load(kind = "") {
    const ticket = ++revision;
    index = null;
    section.replaceChildren(new Option("Все разделы", ""));
    filtered = null;
    expanded.clear();
    tree.replaceChildren();
    more.hidden = true;
    $("syntaxCount").textContent = "";
    clear("Загрузка оглавления…");
    try {
      const data = await catalog(versions.value);
      if (ticket !== revision) return;
      index = data;
      for (const n of data.roots) section.add(new Option(n.title, String(n.id)));
      search(kind);
    } catch (e) {
      if (ticket === revision) clear(e.message);
    }
  }

  function open(text = "", version = projectVersion(), kind = "") {
    versions.replaceChildren(...projects.versions.map(v => new Option("1С " + v, v)));
    if (!projects.versions.includes(version)) versions.add(new Option(version || "Нет установленной 1С", version));
    versions.value = version;
    query.value = text;
    dialog.showModal();
    query.focus();
    query.select();
    return load(kind);
  }

  function install(instance) {
    dialog = $("syntaxDialog");
    query = $("syntaxQuery");
    section = $("syntaxSection");
    versions = $("syntaxVersion");
    article = $("syntaxArticle");
    path = $("syntaxPath");
    results = $("syntaxResults");
    tree = $("syntaxTree");
    more = $("syntaxMore");
    more.onclick = addMatches;
    tree.onclick = tree.ondblclick = tree.onkeydown = navigate;
    $("syntaxButton").onclick = () => open();
    $("syntaxClose").onclick = () => dialog.close();
    dialog.onclose = () => {
      if (dialog.open) return;
      revision++;
      reading++;
      index = filtered = selected = null;
      expanded.clear();
      tree.replaceChildren();
    };
    versions.onchange = () => load();
    query.oninput = section.onchange = () => search();
    dialog.onkeydown = e => {
      if (e.key === "Escape") {
        e.preventDefault();
        dialog.close();
      }
    };
    query.onkeydown = e => {
      if (e.key === "Enter" && filtered?.hits.length) browse(filtered.hits[0]);
      if (e.key === "ArrowDown") tree.querySelector('[tabindex="0"]')?.focus();
    };
    article.onclick = e => {
      const a = e.target.closest("a[data-page]");
      if (!a) return;
      e.preventDefault();
      browse(index.items[Number(a.dataset.page)]);
    };
    instance.addAction({
      id: "one-c.syntax-help",
      label: "Найти в Синтакс-помощнике",
      contextMenuGroupId: "navigation",
      contextMenuOrder: 2,
      precondition: "editorLangId == bsl",
      keybindings: [monaco.KeyMod.CtrlCmd | monaco.KeyCode.F1],
      run: () => {
        const model = instance.getModel();
        const selection = model.getValueInRange(instance.getSelection()).trim();
        return open(selection || model.getWordAtPosition(instance.getPosition())?.word || "");
      },
    });
  }
  return { install, definition, open, typeMembers };
})();
