// Reconcile the loaded tree in place so tabs keep their node references.
window.linkProjectTree = (project, treeData) => {
  project.children = link(reconcileTree(project.children, treeData.children), project);
  for (const g of project.children)
    for (const c of g.children || []) {
      if (c.kind === "group") for (const obj of c.children || []) obj.top = true;
      else c.top = true;
    }
  project.cfg.stamp = treeData.stamp;
  if (project.project.kind !== "extension") return;
  const languages = projects.objects("Language", project);
  for (const t of tabs) {
    const name = t.borrowWarning?.languageWarning?.name;
    if (!name || t.n.workspaceId !== project.workspaceId) continue;
    if (!languages.some(n => n.label === name && n.extensionOrigin !== "unknown")) continue;
    delete t.borrowWarning.languageWarning;
    if (!t.borrowWarning.listWarning && !t.borrowWarning.formWarning) delete t.borrowWarning;
    if (active && ownerTab(t) === ownerTab(active)) mark(active);
  }
};

window.refreshProjectTitle = (project, doc) => {
  const {cfg, data} = project;
  if (doc) {
    const value = key => doc.nodes[0].props.find(p => p.key === key)?.value;
    data.name = value("Name") || cfg.label;
    data.title = value("Synonym") || data.name;
    data.version = value("Version") || "";
    data.vendor = value("Vendor") || "";
  }
  cfg.label = data.name;
  paint();
};

/** Keep the draft if an unchanged line separates each pair of edits. */
function mergeDraft(t, text) {
  const base = t.savedText.split(/\r\n?|\n/), mine = t.model.getLinesContent(), disk = text.split(/\r\n?|\n/);
  const edits = window.moduleLineChanges(base, mine).concat(window.moduleLineChanges(base, disk));
  const result = [];
  let end = 0;
  for (const edit of edits.sort((a, b) => a.from - b.from)) {
    if (result.length && edit.from <= end) return text;
    result.push(base.slice(end, edit.from), edit.part);
    end = edit.to;
  }
  result.push(base.slice(end));
  return result.flat().join("\n");
}

/** Show the text that another program has written. The cursor and the scroll position stay at their code. */
window.reloadText = (t, text, undoable = false, join = false) => {
  const { model } = t;
  const from = model.getLinesContent(), to = text.split(/\r\n|\r|\n/);
  const changes = window.moduleLineChanges(from, to);
  if (!changes.length) return false;
  const shown = active === t && editor.getModel() === model;
  const view = shown ? editor.saveViewState() : t.view;
  // 单次整段替换会把中间未改动代码的标记留在错误的字符偏移。按原行号从后往前移动。
  const move = (p, key = "lineNumber") => {
    for (const edit of changes) if (p && p[key] > edit.to) p[key] += edit.delta;
  };
  for (const cursor of view?.cursorState || []) {
    move(cursor.selectionStart);
    move(cursor.position);
  }
  move(view?.viewState?.firstPosition);
  const folding = view?.contributionsState?.["editor.contrib.folding"];
  for (const region of folding?.collapsedRegions || []) {
    move(region, "startLineNumber");
    move(region, "endLineNumber");
  }
  if (folding) folding.lineCount = to.length;
  if (undoable) {
    // Changes come from the end. Monaco keeps the order of insertions at one position, so put them in reading order.
    const edits = changes.map(e => window.moduleLineEdit(model, e.from, e.to, e.part)).reverse();
    if (join) model.popStackElement();
    else model.pushStackElement();
    model.pushEditOperations(shown ? editor.getSelections() : null, edits, () => null);
    model.pushStackElement();
  } else model.setValue(text);
  if (shown) editor.restoreViewState(view);
  return true;
};

window.reloadModule = (t, doc, { agent = false, notified = false } = {}) => {
  // A search repeated after sync() already reads the new file, even while the tab is reloading.
  if (!notified) {
    usageSearch.changed(t.path);
    moduleSearch.changed(t.path);
  }
  t.revision = doc.revision;
  const wasLocked = t.support === 0;
  t.support = doc.support;
  t.moduleEvents = doc.moduleEvents;
  const draft = agent && t.dirty;
  const text = draft ? mergeDraft(t, doc.text) : doc.text;
  // 内容变更通知会清除提示。保留被替换的草稿，直到用户编辑或保存，文件重载也并入同一步撤销。
  const replaced = !t.dirty && t.mcpNotice;
  const warning = !t.dirty && t.borrowWarning;
  // 重读模块时 Monaco 会同步触发 mark，暂时把模块标为已修改。保留所属表单的提示。
  const skipped = !t.dirty && t.formTab?.skippedWarning;
  const merged = draft && text.replace(/\r\n?/g, "\n") !== doc.text.replace(/\r\n?/g, "\n");
  let changed;
  t.applyingMcp = agent;
  try {
    changed = window.reloadText(t, text, agent || replaced, replaced);
  } finally {
    delete t.applyingMcp;
  }
  if (warning) t.borrowWarning = warning;
  if (skipped) t.formTab.skippedWarning = skipped;
  t.savedText = doc.text;
  if (t.mode === "bsl" && wasLocked !== (t.support === 0)) bslContext.attach(t);
  t.saved = merged ? null : t.model.getAlternativeVersionId();
  if (agent || replaced) {
    t.outside = false;
    delete t.autosaveError;
    debugTools.saved(t, doc.text, t.saved);
    // The tab has no edits now, but closing it would lose the replaced draft without a question.
    if (replaced || (draft && changed && !merged)) t.replacedDraft = true;
    if (replaced) t.mcpNotice = replaced;
    else if (draft && changed) t.mcpNotice = merged
      ? tr("MCP обновил модуль. Ваши правки остались во вкладке.")
      : tr("MCP заменил черновик. {key} вернёт его за один шаг.", { key: ideSettings.commandKey("Ctrl+Z") });
    else if (!merged) {
      delete t.mcpNotice;
      delete t.replacedDraft;
    }
  }
  mark(t);
  if (active === t) {
    updateEditorAccess(t);
    updateMethods(t);
  }
};

/** The identifiers of elements are their positions, so folded groups and chosen pages are found by names. */
function viewMove(t, previous) {
  const key = (nodes, id) => {
    const names = [];
    for (let n = nodes.get(id); n; n = nodes.get(n.parent)) names.push(n.kind, n.name);
    return names.join("/");
  };
  const found = new Map(t.doc.nodes.map(n => [key(t.byId, n.id), n.id]));
  // A row of another composition keeps its identifier: the caller compares the path or the name of the row.
  return id => (previous.has(id) ? found.get(key(previous, id)) : id);
}
function keepView(t, previous) {
  const move = viewMove(t, previous);
  t.collapsed = new Set([...t.collapsed].map(value => {
    const [id, ...group] = value.split(":");
    return [move(id), ...group].join(":");
  }));
  // The preview keeps the chosen pages, the open menus and the folded groups of the form.
  for (const part of ["pages", "openMenus", "sections"])
    if (t.pages[part])
      t.pages[part] = Object.fromEntries(Object.entries(t.pages[part]).map(([ref, value]) => [move(ref), move(value)]));
  return move;
}

function bindMcpStatus(events) {
  const badge = $("mcpStatus");
  let reset;
  function show(state, label, url = "") {
    clearTimeout(reset);
    badge.dataset.state = state;
    badge.textContent = label;
    badge.disabled = !url;
    $("proxyOpen").disabled = !url;
    badge.title = url ? tr("Скопировать URL сервера MCP · {url}", { url }) : label;
    badge.onclick = url ? async function copy() {
      let message;
      try {
        await navigator.clipboard.writeText(url);
        message = tr("URL скопирован");
      } catch {
        message = tr("Не удалось скопировать");
      }
      if (badge.onclick !== copy) return;
      badge.textContent = message;
      clearTimeout(reset);
      reset = setTimeout(() => { badge.textContent = label; }, 1800);
    } : null;
  }
  events.addEventListener("mcp", ({ data }) => {
    if (data) return show("ready", tr("MCP работает"), data);
    events.close();
    show("disabled", tr("MCP отключён"));
  });
  events.onerror = () => show("offline", tr("MCP недоступен"));
}

window.watchMetadata = () => {
  const events = new EventSource("/api/module-events");
  bindMcpStatus(events);
  // 文件监听无法发现注册表变更。串行处理创建和打开请求，重连时由轮询补齐丢失的版本。
  let workspaceUpdates = Promise.resolve();
  function syncWorkspace(command) {
    workspaceUpdates = workspaceUpdates.then(async () => {
      await projects.syncWorkspace(command);
      if (command.refresh) void check(true);
      if (!command.path) return;
      const project = projects.forPath(command.path);
      if (!project?.cfg) return;
      // 新表单的 XML 已写入，但父节点可能还未收到文件通知。
      if (!await resolveFileNode(command.path)) {
        await update(project.cfg, true);
        for (const n of targets().values()) {
          if (n !== project.cfg && n.workspaceId === project.workspaceId && n.path?.endsWith(".xml") &&
              command.path.startsWith(n.path.slice(0, -4) + "/")) await update(n, true);
        }
      }
      await window.openReference(command.path);
    }).catch(error => status(error.message, true));
    return workspaceUpdates;
  }
  events.addEventListener("workspace", ({ data }) => syncWorkspace(JSON.parse(data)));
  events.addEventListener("debug", ({ data }) => window.launchAgentDebug(JSON.parse(data)));
  window.addEventListener("pagehide", () => events.close());
  events.onmessage = async ({ data }) => {
    const { path, revision, check, digest } = JSON.parse(data);
    const t = tabs.find(tab => tab.mode === "bsl" && tab.path === path);
    if (check) {
      let state = t?.loading ? "pending" : "closed";
      if (t?.ready) {
        const bytes = new TextEncoder().encode(t.model.getValue(monaco.editor.EndOfLinePreference.LF));
        const hash = await crypto.subtle.digest("SHA-256", bytes);
        const hex = Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2, "0")).join("");
        if (hex === digest) state = t.replacedDraft ? "replaced" : "current";
        else state = t.dirty ? "edited" : "pending";
      }
      return bslContext.rpc({ action: "tabState", path, check, state });
    }
    if (!t) return;
    t.mcpRevision = revision;
    const project = projects.forPath(path);
    const current = () => tabs.includes(t) && projects.forPath(path) === project && t.mcpRevision === revision;
    try {
      await t.loading;
      await t.saving;
      if (!current() || !t.ready || t.revision === revision) return;
      const previous = t.revision;
      const doc = await api("document", path);
      await t.saving;
      // A newer write (including a non-MCP save) must never inherit the agent's priority.
      if (current() && doc.revision === revision && t.revision === previous) window.reloadModule(t, doc, { agent: true });
    } catch (error) {
      if (current()) status(error.message, true);
    }
  };
  let running = false,
    requested = false;
  let token = "", revision = 0;
  const button = $("reload");
  // Кнопка мыши на строке формы и диалог колонок активной формы оставляют форму на потом:
  // перерисовка заменила бы удерживаемую строку, а новый документ отменил бы диалог.
  const editing = (t) =>
    t.dirty || t.saving || t.previewing || t.loading || formDrag.holds(t) ||
    (t === active && !!$("wsDialog")?.open && !!$("wsDialog").querySelector("#newListColumns"));
  /** The tabs that are not in the tree and are neither forms nor cards. */
  const watched = (t) => t.ready && (t.model || visualFiles.includes(t.mode));
  function targets() {
    const result = new Map();
    function collect(n) {
      if (n.stamp != null && n.path) result.set(n.path, n);
      for (const c of n.children || []) if (c.children) collect(c);
    }
    for (const project of projects.nodes) {
      if (!project.cfg || project.error) continue;
      result.set(project.cfg.path, project.cfg);
      collect(project);
    }
    for (const t of tabs) {
      if (t.mode === "form" && t.ready) result.set(t.path, t);
      if (t.mode === "object" && t.ready) result.set(t.path, t.n);
    }
    // Without a native watcher the stamps show the changes of the other documents too.
    for (const t of tabs)
      if (watched(t) && !result.has(t.path)) result.set(t.path, t);
    return result;
  }

  async function update(n, manual, typeOnly = false, dependencies = false) {
    const project = projects.forPath(n.path);
    if (!project) return;
    // 旧请求可能在支持规则写入后才返回，不能覆盖已重新计算的权限。
    const supportRevision = project.data.delivery.revision;
    const owner = project.project.owner;
    const stale = () => projects.forPath(n.path) !== project || project.data.delivery.revision !== supportRevision ||
      project.project.owner !== owner;
    if (n.mode === "form") {
      n.pendingMetadata = true;
      // Изменение зависимости меняет превью списка: перерисовка нужна и тогда, когда нажатие на
      // строку заставит отбросить ответ этого чтения.
      if (dependencies && /<MainAttribute>/.test(n.doc.formPreview?.xml)) n.pendingPaint = true;
      if (editing(n)) return;
      const revision = n.revision;
      const sequence = n.formReadSequence = (n.formReadSequence || 0) + 1;
      const doc = await api("document", n.path);
      if (sequence !== n.formReadSequence || stale() || !tabs.includes(n) || editing(n) || n.revision !== revision) return;
      n.pendingMetadata = false;
      const changed = doc.revision !== revision;
      let repaint = changed || !!n.pendingPaint;
      const previous = n.byId;
      let move = null;
      if (changed) {
        window.prepareDocument(n, doc, true);
        move = keepView(n, previous);
      } else {
        // 表单 XML 不变时，所属对象、模块和公共资源也会改变预览。保留选择和撤销栈。
        n.doc.stamp = doc.stamp;
        const keys = ["layout", "formPreview", "bindingInfo", "formPaths", "mainPaths", "documentPurpose", "baseFormAttributes", "baseFormMembers", "extensionForm"];
        if (doc.baseFormAttributes || n.doc.baseFormAttributes) keys.push("nodes");
        for (const key of keys) {
          const snapshot = key === "nodes" ? formCoreBridge.nodeSnapshot : JSON.stringify;
          if (snapshot(n.doc[key]) === snapshot(doc[key])) continue;
          n.doc[key] = doc[key];
          if (key === "nodes") {
            n.byId = new Map(doc.nodes.map(node => [node.id, node]));
            n.props = new Map(doc.nodes.flatMap(node => node.props.map(p => [p.id, p])));
            // Узлы заменены без замены документа: идентификаторы строк могли сдвинуться.
            move = viewMove(n, previous);
          }
          if (["nodes", "baseFormAttributes", "baseFormMembers"].includes(key)) n.formMember = null;
          repaint = true;
        }
      }
      if (repaint || ((manual || dependencies) && /<MainAttribute>/.test(doc.formPreview?.xml))) {
        formCoreBridge.refreshContext(n);
        repaint = true;
      }
      await formBindings.syncModule(n);
      // Нажатие на строку или диалог пришли во время чтения модуля: документ уже заменён, а строки
      // ждут перерисовки, которую сделает следующий проход.
      if (editing(n) && repaint) n.pendingMetadata = n.pendingPaint = true;
      if (active === n && !editing(n) && (repaint || manual)) {
        // Перерисовка заменяет строки списков. Возвращаем фокус на прежнюю строку, если он ушёл
        // на страницу: уход в другой элемент (поле фильтра, панель свойств) отменяет возврат.
        const restore = window.rememberRowFocus(n) ||
          (!changed && previous === n.byId ? window.rememberPaletteFocus(n) : null);
        paintDocument(n);
        restore?.(move);
      }
      const source = tabs.find((t) => t.mode === "xml" && t.path === n.path && t.ready);
      if (source) {
        const text = await api("text", n.path);
        if (tabs.includes(source)) window.reloadText(source, text);
      }
      return;
    }
    const root = project.cfg === n && n.kind === "Configuration";
    const card = tabs.find((t) => t.mode === "object" && t.n === n);
    const raw = tabs.find((t) => t.mode === "xml" && t.path === n.path && t.ready);
    const needsDoc = card?.ready && !editing(card);
    // The stamp of the description. A saved module leaves it as it was.
    const known = n.stamp ?? card?.doc?.stamp;
    const revision = card?.revision;
    const [data, schema, doc, text] = await Promise.all([
      api(root ? "tree" : "branch", n.path),
      root ? api("metadata", n.path) : null,
      needsDoc ? api("document", n.path) : null,
      raw ? api("text", n.path) : null,
    ]);
    // 删除或重新绑定项目、保存本地草稿时，不能将旧请求应用到新节点。
    if (
      stale() ||
      card?.saving ||
      card?.revision !== revision ||
      ($("metadataDialog").open && !typeOnly)
    )
      return;
    if (root) {
      subsystemEditor.invalidate(project);
      window.refreshSubsystems(project.cfg.path);
      project.data = data;
      Object.assign(n, {
        count: data.count,
        support: data.support,
        supportId: data.supportId,
      });
      window.linkProjectTree(project, data);
      Object.assign(project.schema, schema);
      if (configuration === n && !subsystemPaths) {
        $("total").textContent = tr("{value} объектов метаданных", { value: (data.count.toLocaleString(document.documentElement.lang)) + "" });
      }
      window.refreshProjectTitle(project);
    } else {
      if (!manual && n.kind === "Subsystem") window.refreshSubsystems(project.cfg.path);
      else if (!manual && n.top) subsystemEditor.invalidate(project);
      if (!card?.structure) refreshChildren({ n }, data.children);
      n.stamp = data.stamp;
    }
    if (raw && tabs.includes(raw) && raw.model) window.reloadText(raw, text);
    if (!card || !tabs.includes(card)) return;
    if (!doc || editing(card)) {
      // 保留草稿及原始修订号，撤销本地修改后再更新卡片。树和模块补全已使用新字段。
      if (card.ready) card.pendingMetadata = true;
      if (card.dirty && !manual && data.stamp !== known)
        status(tr("Изменён состав объекта «{label}». Черновик сохранён во вкладке.", { label: (n.label) + "" }), true);
      return;
    }
    card.pendingMetadata = false;
    if (doc.revision === card.revision && !manual && doc.schedule?.revision === card.doc?.schedule?.revision
        && doc.schedule?.error === card.doc?.schedule?.error) return;
    const previous = card.byId;
    window.prepareDocument(card, doc, true);
    keepView(card, previous);
    if (active === card) paintDocument(card);
    else if (active?.mode === "bsl" && active.n.parent === n)
      window.renderObjectEditor(card, active.n);
  }

  /** A deleted or broken file is not read for ever: its next change is a new event. */
  function failed(t) {
    t.attempts = (t.attempts || 0) + 1;
    if (t.attempts < 5) return;
    t.attempts = 0;
    t.pendingMetadata = false;
  }

  async function updateText(t, notified) {
    t.pendingMetadata = true;
    if (editing(t)) return;
    const project = projects.forPath(t.path);
    const revision = t.revision;
    const xml = t.mode === "xml";
    const doc = await api(xml ? "text" : "document", t.path);
    if (!tabs.includes(t) || editing(t) || t.revision !== revision || projects.forPath(t.path) !== project) return;
    t.pendingMetadata = false;
    if (xml) window.reloadText(t, doc);
    else if (doc.revision !== revision) window.reloadModule(t, doc, { notified });
  }

  /** Schemas, spreadsheets, rights and other documents with their own editors. */
  async function updateVisual(t, schemaRevisions) {
    t.pendingMetadata = true;
    // A window over the document would write its answer into the new version.
    const busy = () => editing(t) || (active === t && document.querySelector("dialog[open]"));
    if (busy()) return;
    const project = projects.forPath(t.path);
    const revision = t.revision;
    const doc = await api("document", t.path);
    if (!tabs.includes(t) || busy() || t.revision !== revision || projects.forPath(t.path) !== project) return;
    t.pendingMetadata = false;
    if (t.mode === "dcs") schemaRevisions?.set(t.path, doc.revision);
    if (doc.revision === revision) return;
    if (t.mode === "dcs") {
      dcsEditor.prepare(t, doc);
      t.history = [];
      t.redo = [];
      dcsEditor.refreshSupport(t);
    } else {
      const visual = dataEditors[t.mode] || sheetEditor;
      if (active === t) visual.remember?.(t);
      visual.prepare(t, doc);
      if (active === t) visual.render(t);
    }
    mark(t);
  }

  /** The draft stays. Its owner learns about the other version before the save is refused. */
  async function warnDraft(t) {
    const { revision } = t;
    const doc = await api("document", t.path).catch(() => null);
    if (!doc || !t.dirty || t.saving || t.revision !== revision) return;
    if (doc.revision === revision && !t.outside) return;
    t.outside = doc.revision !== revision &&
      tr("Файл изменён на диске, ваши правки остались во вкладке. Чтобы получить новую версию, отмените их.");
    mark(t);
  }

  async function refresh(manual) {
    const response = await apiFetch("source-changes?after=" + revision + "&token=" + encodeURIComponent(token) +
      "&git=1&points=" + debugTools.pointsSeen() + "&history=" + gitHistory.watched());
    const changes = await response.json();
    if (!response.ok) throw Error(changes.error);
    if (changes.workspaceRevision > projects.revision)
      await projects.syncWorkspace({ revision: changes.workspaceRevision });
    void gitTree.refresh(changes, manual);
    gitBlame.sync(changes.git);
    gitMethodFilter.sync(changes.git);
    usageSearch.sync(changes);
    gitHistory.follow(changes.history);
    debugTools.syncPoints(changes.points);
    if (changes.cacheRunning || changes.platformRunning || changes.mcpRunning) projects.processStarted();
    await projects.updateBaseStatus(changes.baseStatus);
    const changed = new Set(changes.paths);
    moduleSearch.sync(changes);
    const reset = (project) => changes.reset || changes.roots.includes(project.workspaceId);
    const retry = tabs.some(t => t.ready && t.pendingMetadata && !editing(t));
    if (!manual && !changes.polling && !changes.reset && !changes.roots.length && !changed.size && !retry) {
      token = changes.token;
      revision = changes.revision;
      return;
    }
    await window.thumbnails.refresh(changes, manual);
    // The answer to a request in progress may be older than the change.
    for (const t of tabs)
      if (t.loading && (changed.has(t.path) || reset(projects.forPath(t.path) || {}) ||
          (t.mode === "form" && (changed.size || changes.roots.length)))) t.pendingMetadata = true;
    const loaded = targets();
    const contextChanges = new Set(changes.roots);
    const affected = new Set();
    const forms = new Set();
    const subsystems = new Set();
    for (const path of changed) {
      const project = projects.forPath(path);
      if (!project) continue;
      const rel = path.slice(project.project.prefix.length);
      // 外部对象的已打开模块由 didChange 同步。保存时再刷新整个上下文会销毁索引并重复诊断。
      // 依赖扩展、主配置和未打开的文件仍需刷新分析器的源文件快照。
      const tab = loaded.get(path);
      const liveExternal = project.project.kind === "external" && tab?.mode === "bsl" && tab.support !== 0;
      if (!liveExternal && /\.(bsl|xml)$/i.test(rel)) contextChanges.add(project.workspaceId);
      if ((rel.endsWith(".xml") && !rel.endsWith("/Ext/Rights.xml") && !rel.endsWith("/Ext/Form.xml")) ||
          rel.includes("/Ext/Form/Items/") || /^(CommonPictures|StyleItems|Styles)\//.test(rel))
        forms.add(project);
      if (rel.startsWith("Ext/") && project.project.kind === "configuration") affected.add(project.cfg.path);
      if (rel.startsWith("Languages/") && project.project.kind === "extension") affected.add(project.cfg.path);
      if (rel.endsWith("/Ext/Form.xml") || rel.endsWith("/Ext/Form/Module.bsl")) continue;
      // The parent descriptor may be untouched when a module or a nested form is added.
      for (let i = path.indexOf("/"); i >= 0; i = path.indexOf("/", i + 1))
        affected.add(path.slice(0, i) + ".xml");
      // The filter also depends on the branches that have not been opened in the tree.
      const [folder, name] = rel.replace(/\.xml$/, "").split("/");
      if (folder === "Subsystems" && !loaded.has(project.project.prefix + folder + "/" + name + ".xml"))
        subsystems.add(project.cfg.path);
    }
    for (const path of subsystems) void window.refreshSubsystems(path);
    const pending = new Set(tabs.filter(t => t.pendingMetadata && !editing(t)).map(t => t.path));
    const paths = [...loaded.keys()];
    for (let i = 0; i < paths.length; i += 128) {
      const batch = paths.slice(i, i + 128);
      let stamps;
      if (manual || changes.polling) {
        const response = await apiFetch("metadata-stamps", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-1C-Editor": "1" },
          body: JSON.stringify({ paths: batch }),
        });
        stamps = await response.json();
        if (!response.ok) throw Error(stamps.error);
      }
      for (const path of batch) {
        const n = loaded.get(path);
        const project = projects.forPath(path);
        if (!project) continue;
        if (watched(n)) {
          if (stamps && stamps[path] !== n.stamp) changed.add(path);
          if (stamps) n.stamp = stamps[path];
          continue;
        }
        const form = n.mode === "form";
        const base = form && project.project.kind === "extension" &&
          projects.nodes.find(p => p.workspaceId === project.project.owner);
        const dependency = form && (forms.has(project) || changed.has(path.slice(0, -4) + "/Module.bsl") ||
          (base && (reset(base) || forms.has(base) ||
            changed.has(base.project.prefix + path.slice(project.project.prefix.length)))));
        const stamp = form ? n.doc.stamp : n.stamp;
        const contextRoot = n === project.cfg && project.project.kind === "extension";
        const availabilityChanged = contextRoot && stamps && (stamps[path] === null) !== !!project.offline;
        if (manual || reset(project) || changed.has(path) || affected.has(path) || dependency ||
            availabilityChanged ||
            pending.has(path) || (stamps?.[path] && stamps[path] !== stamp)) {
          const stampChanged = stamps && stamps[path] !== stamp;
          const previousRevision = n.revision;
          const previousModule = form && n.doc.bindingInfo?.moduleRevision;
          try {
            await update(n, manual, false, dependency || reset(project));
            // 表单指纹包含 Module.bsl。轮询时区分模块保存和表单 XML 变化。
            const moduleOnly = form && project.project.kind === "external" &&
              n.moduleTab?.ready && n.moduleTab.support !== 0 && n.revision === previousRevision &&
              n.doc.bindingInfo?.moduleRevision !== previousModule;
            if (stampChanged && !moduleOnly) contextChanges.add(project.workspaceId);
            // 轮询可能只更新了配置树的时间戳，通知里没有路径，仍需清理已删除对象的检查结果。
            if (n === project.cfg && n.stamp !== stamp) changed.add(path);
            if (n === project.cfg && project.offline) {
              project.offline = false;
              contextChanges.add(project.workspaceId);
            }
          } catch (error) {
            if (stampChanged) contextChanges.add(project.workspaceId);
            if (contextRoot && !project.offline) {
              project.offline = true;
              contextChanges.add(project.workspaceId);
            }
            if (form) failed(n);
            if (manual || n === active || active?.n === n) status(error.message, true);
          }
        }
      }
    }
    const schemaRevisions = new Map();
    for (const t of tabs.filter(watched)) {
      if (!tabs.includes(t)) continue;
      const project = projects.forPath(t.path);
      // The model of a package and the predefined items also depend on the description of the object.
      const described = visualFiles.includes(t.mode) && changed.has(t.n.parent?.path);
      if (!project || !(manual || reset(project) || changed.has(t.path) || described || t.pendingMetadata)) continue;
      const other = loaded.get(t.path);
      if (t.mode === "xml" && other && other !== t && !editing(other)) continue;
      try {
        await (t.model ? updateText(t, reset(project) || changes.paths.includes(t.path)) : updateVisual(t, schemaRevisions));
      } catch (error) {
        failed(t);
        if (active === t) status(error.message, true);
      }
    }
    for (const t of [...tabs]) {
      const project = projects.forPath(t.path);
      if (t.dirty && !t.saving && project && (reset(project) || changed.has(t.path))) await warnDraft(t);
      if (t.dirty || t.pendingMetadata) continue;
      t.outside = false;
      t.attempts = 0;
    }
    await debugTools.sourcesChanged(path => {
      const project = projects.forPath(path);
      return project && (manual || reset(project) || changed.has(path));
    });
    for (const project of projects.nodes) {
      const { visibleExtensions, kind, id } = project.project;
      if (!project.cfg || !visibleExtensions?.length) continue;
      if (manual || changes.reset || visibleExtensions.some(key => contextChanges.has(key)) ||
          (kind === "external" && (contextChanges.has(id) || contextChanges.has(project.project.owner)))) {
        bslContext.resetProject(project.cfg.path, true);
        window.bslDiagnostics?.recheckProject(id);
      }
    }
    void window.bslDiagnostics?.filesChanged(changed, reset);
    window.objectCheck?.changed(changed, reset, schemaRevisions);
    void serverCalls.refresh(changes, changed, manual);
    // A window opened meanwhile has kept some cards as they were. Read the same changes after it is closed.
    if ($("metadataDialog").open) return;
    revision = changes.revision;
    token = changes.token;
  }

  async function check(manual = false) {
    if (running) {
      requested ||= manual;
      return;
    }
    if (!manual && (document.hidden || projects.busy() || $("metadataDialog").open)) return;
    running = true;
    if (manual) button.disabled = true;
    try {
      await refresh(manual);
      if (manual) status(tr("Навигатор обновлён"));
    } catch (e) {
      if (manual) status(e.message, true);
    } finally {
      button.disabled = running = false;
      if (requested) {
        requested = false;
        void check(true);
      }
    }
  }
  window.refreshBorrowedMetadata = async (project, paths, destination, typeOnly = false) => {
    const changed = new Set(paths);
    // A repeat may produce no writes while the loaded navigator still predates the adoption.
    if (destination && !walkTree(project.children, node => node.path === destination)) {
      const parent = walkTree(project.children, node =>
        node.top && node.path && destination.startsWith(node.path.slice(0, -4) + "/"));
      if (!parent) changed.add(project.cfg.path);
      else if (parent.children) changed.add(parent.path);
    }
    if (changed.has(project.cfg.path)) await update(project.cfg, false, typeOnly);
    const module = tabs.find(t => t.mode === "bsl" && t.path === destination && t.ready && !editing(t));
    if (module) await updateText(module);
    for (const n of targets().values()) {
      const projection = n.mode === "form" && n.doc.baseFormAttributes && projects.forPath(n.path) === project;
      if (n === project.cfg || (!changed.has(n.path) && !projection)) continue;
      if (!watched(n)) await update(n, false);
      else if (n.model) await updateText(n);
      else await updateVisual(n);
    }
    treeSearch.update();
  };
  window.refreshSubsystemCards = paths => {
    const open = targets();
    return Promise.allSettled(paths.map(({path}) => {
      const n = open.get(path);
      if (n) return watched(n) ? updateText(n) : update(n, true);
    }));
  };
  // Electron 拦截页面跳转，直接刷新导航树和索引，避免丢失标签页及 Monaco 的撤销栈。
  button.onclick = () => check(true);
  window.addEventListener("focus", () => check());
  document.addEventListener("visibilitychange", () => check());
  setInterval(check, 600);
};
