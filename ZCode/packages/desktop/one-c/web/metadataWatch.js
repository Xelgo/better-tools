// Reconcile the loaded tree in place so tabs keep their node references.
window.linkProjectTree = (project, treeData) => {
  project.children = link(reconcileTree(project.children, treeData.children), project);
  for (const g of project.children)
    for (const c of g.children || []) {
      if (c.kind === "group") for (const obj of c.children || []) obj.top = true;
      else c.top = true;
    }
  project.cfg.stamp = treeData.stamp;
};

window.refreshProjectTitle = (project, doc) => {
  const {cfg, data} = project;
  if (doc) {
    const value = key => doc.nodes[0].props.find(p => p.key === key)?.value;
    data.name = value("Name") || cfg.label;
    data.title = value("Synonym") || data.name;
    data.version = value("Version") || "";
  }
  cfg.label = data.name;
  if (configuration === cfg) {
    $("name").textContent = data.title;
    $("version").textContent = data.version || "";
  }
  paint();
};

window.watchMetadata = () => {
  let running = false,
    requested = false;
  let token = "", revision = 0;
  const button = $("reload");
  const editing = (t) => t.dirty || t.saving || t.previewing || t.loading;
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
    return result;
  }

  async function update(n, manual) {
    const project = projects.forPath(n.path);
    if (!project) return;
    // 旧请求可能在支持规则写入后才返回，不能覆盖已重新计算的权限。
    const supportRevision = project.data.delivery.revision;
    const owner = project.project.owner;
    const stale = () => projects.forPath(n.path) !== project || project.data.delivery.revision !== supportRevision ||
      project.project.owner !== owner;
    if (n.mode === "form") {
      n.pendingMetadata = true;
      if (editing(n)) return;
      const revision = n.revision;
      const sequence = n.formReadSequence = (n.formReadSequence || 0) + 1;
      const doc = await api("document", n.path);
      if (sequence !== n.formReadSequence || stale() || !tabs.includes(n) || editing(n) || n.revision !== revision) return;
      n.pendingMetadata = false;
      const changed = doc.revision !== revision;
      let repaint = changed;
      if (changed) window.prepareDocument(n, doc, true);
      else {
        // 表单 XML 不变时，所属对象、模块和公共资源也会改变预览。保留选择和撤销栈。
        n.doc.stamp = doc.stamp;
        const keys = ["layout", "bindingInfo", "formPaths", "documentPurpose", "baseFormAttributes", "baseFormMembers", "extensionForm"];
        if (doc.baseFormAttributes || n.doc.baseFormAttributes) keys.push("nodes");
        for (const key of keys) {
          if (JSON.stringify(n.doc[key]) === JSON.stringify(doc[key])) continue;
          n.doc[key] = doc[key];
          if (key === "nodes") {
            n.byId = new Map(doc.nodes.map(node => [node.id, node]));
            n.props = new Map(doc.nodes.flatMap(node => node.props.map(p => [p.id, p])));
          }
          if (["nodes", "baseFormAttributes", "baseFormMembers"].includes(key)) n.formMember = null;
          repaint = true;
        }
      }
      await formBindings.syncModule(n);
      if (active === n && !editing(n) && (repaint || manual)) paintDocument(n);
      const source = tabs.find((t) => t.mode === "xml" && t.path === n.path && t.ready);
      if (source) {
        const text = await api("text", n.path);
        if (tabs.includes(source) && source.model.getValue() !== text) source.model.setValue(text);
      }
      return;
    }
    const root = project.cfg === n && n.kind === "Configuration";
    const card = tabs.find((t) => t.mode === "object" && t.n === n);
    const raw = tabs.find((t) => t.mode === "xml" && t.path === n.path && t.ready);
    const needsDoc = card?.ready && !editing(card);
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
      $("metadataDialog").open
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
        $("total").textContent = data.count.toLocaleString("ru") + " объектов метаданных";
      }
      window.refreshProjectTitle(project);
    } else {
      if (!manual && n.kind === "Subsystem") window.refreshSubsystems(project.cfg.path);
      else if (!manual && n.top) subsystemEditor.invalidate(project);
      if (!card?.structure) refreshChildren({ n }, data.children);
      n.stamp = data.stamp;
    }
    if (raw && tabs.includes(raw) && raw.model && raw.model.getValue() !== text)
      raw.model.setValue(text);
    if (!card || !tabs.includes(card)) return;
    if (!doc || editing(card)) {
      // 保留草稿及原始修订号，撤销本地修改后再更新卡片。树和模块补全已使用新字段。
      if (card.ready) card.pendingMetadata = true;
      if (card.dirty && !manual)
        status("Изменён состав объекта «" + n.label + "». Черновик сохранён во вкладке.", true);
      return;
    }
    card.pendingMetadata = false;
    if (doc.revision === card.revision && !manual && doc.schedule?.revision === card.doc?.schedule?.revision
        && doc.schedule?.error === card.doc?.schedule?.error) return;
    window.prepareDocument(card, doc, true);
    if (active === card) paintDocument(card);
    else if (active?.mode === "bsl" && active.n.parent === n)
      window.renderObjectEditor(card, active.n);
  }

  async function updateText(t) {
    t.pendingMetadata = true;
    if (editing(t)) return;
    const project = projects.forPath(t.path);
    const revision = t.revision;
    const xml = t.mode === "xml";
    const doc = await api(xml ? "text" : "document", t.path);
    if (!tabs.includes(t) || editing(t) || t.revision !== revision || projects.forPath(t.path) !== project) return;
    t.pendingMetadata = false;
    if (xml) {
      if (t.model.getValue() !== doc) t.model.setValue(doc);
      return;
    }
    if (doc.revision === revision) return;
    const view = active === t && editor.getModel() === t.model ? editor.saveViewState() : null;
    t.revision = doc.revision;
    t.support = doc.support;
    t.moduleEvents = doc.moduleEvents;
    t.model.setValue(doc.text);
    t.saved = t.model.getAlternativeVersionId();
    mark(t);
    if (view) {
      editor.restoreViewState(view);
      updateEditorAccess(t);
      updateMethods(t);
    }
  }

  async function refresh(manual) {
    const response = await fetch("/api/source-changes?after=" + revision + "&token=" + encodeURIComponent(token) +
      "&points=" + debugTools.pointsSeen());
    const changes = await response.json();
    if (!response.ok) throw Error(changes.error);
    debugTools.syncPoints(changes.points);
    if (changes.cacheRunning || changes.platformRunning) projects.processStarted();
    await projects.updateBaseStatus(changes.baseStatus);
    const changed = new Set(changes.paths);
    const reset = (project) => changes.reset || changes.roots.includes(project.workspaceId);
    const retry = tabs.some(t => t.pendingMetadata && !editing(t));
    if (!manual && !changes.polling && !changes.reset && !changes.roots.length && !changed.size && !retry) {
      token = changes.token;
      revision = changes.revision;
      return;
    }
    await window.thumbnails.refresh(changes, manual);
    const loaded = targets();
    const contextChanges = new Set(changes.roots);
    const affected = new Set();
    const forms = new Set();
    const subsystems = new Set();
    for (const path of changed) {
      const project = projects.forPath(path);
      if (!project) continue;
      const rel = path.slice(project.project.prefix.length);
      if (/\.(bsl|xml)$/i.test(rel)) contextChanges.add(project.workspaceId);
      if (rel.endsWith(".xml") || rel.includes("/Ext/Form/Items/") || /^(CommonPictures|StyleItems|Styles)\//.test(rel))
        forms.add(project);
      if (rel.startsWith("Ext/") && project.project.kind === "configuration") affected.add(project.cfg.path);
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
        const response = await fetch("/api/metadata-stamps", {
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
        const form = n.mode === "form";
        const base = form && project.project.kind === "extension" && n.doc.baseFormAttributes &&
          projects.nodes.find(p => p.workspaceId === project.project.owner);
        const dependency = form && (forms.has(project) || changed.has(path.slice(0, -4) + "/Module.bsl") ||
          (base && (reset(base) || forms.has(base))));
        const stamp = form ? n.doc.stamp : n.stamp;
        const contextRoot = n === project.cfg && project.project.kind === "extension";
        const availabilityChanged = contextRoot && stamps && (stamps[path] === null) !== !!project.offline;
        if (manual || reset(project) || changed.has(path) || affected.has(path) || dependency ||
            availabilityChanged ||
            pending.has(path) || (stamps?.[path] && stamps[path] !== stamp)) {
          if (stamps && stamps[path] !== stamp) contextChanges.add(project.workspaceId);
          try {
            await update(n, manual);
            if (n === project.cfg && project.offline) {
              project.offline = false;
              contextChanges.add(project.workspaceId);
            }
          } catch (error) {
            if (contextRoot && !project.offline) {
              project.offline = true;
              contextChanges.add(project.workspaceId);
            }
            if (manual || n === active || active?.n === n) status(error.message, true);
          }
        }
      }
    }
    const editors = tabs.filter(t => t.ready && t.model);
    for (const t of editors) {
      if (!tabs.includes(t)) continue;
      const project = projects.forPath(t.path);
      if (!project || !(manual || reset(project) || changed.has(t.path) || t.pendingMetadata)) continue;
      if (t.mode === "xml" && loaded.has(t.path)) continue;
      try {
        await updateText(t);
      } catch (error) {
        if (active === t) status(error.message, true);
      }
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
      if (manual) status("Навигатор обновлён");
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
  window.refreshBorrowedMetadata = async (project, paths, destination) => {
    const changed = new Set(paths);
    // A repeat may produce no writes while the loaded navigator still predates the adoption.
    if (destination && !walkTree(project.children, node => node.path === destination)) {
      const parent = walkTree(project.children, node =>
        node.top && node.path && destination.startsWith(node.path.slice(0, -4) + "/"));
      if (!parent) changed.add(project.cfg.path);
      else if (parent.children) changed.add(parent.path);
    }
    if (changed.has(project.cfg.path)) await update(project.cfg, false);
    const module = tabs.find(t => t.mode === "bsl" && t.path === destination && t.ready && !editing(t));
    if (module) await updateText(module);
    for (const n of targets().values()) {
      const projection = n.mode === "form" && n.doc.baseFormAttributes && projects.forPath(n.path) === project;
      if (n !== project.cfg && (changed.has(n.path) || projection)) await update(n, false);
    }
    treeSearch.update();
  };
  // Electron 拦截页面跳转，直接刷新导航树和索引，避免丢失标签页及 Monaco 的撤销栈。
  button.onclick = () => check(true);
  window.addEventListener("focus", () => check());
  document.addEventListener("visibilitychange", () => check());
  setInterval(check, 600);
};
