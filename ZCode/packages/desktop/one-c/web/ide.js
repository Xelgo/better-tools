const tree = $("tree"),
  filter = $("filter"),
  tabs = [];
let selected, active, rows = [];
const esc = (v) =>
  String(v ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
async function api(op, path = "") {
  const headers = op === "document" ? formCoreBridge.headers(path) : {};
  const r = await apiFetch(op + "?path=" + encodeURIComponent(path), { headers });
  const data = await r.json();
  if (!r.ok) throw Object.assign(Error(data.error), { status: r.status });
  if (data?.propertyTemplates) formCoreBridge.expand(data);
  return data;
}
const treeSearch = createTreeSearch();
const { link } = treeSearch;
const branch = (n) =>
  !!(n.children?.some(c => !isInlineModule(c)) ||
    (!["Configuration", "CommonModule", "CommonForm"].includes(n.kind) && n.path && !n.children && !documentKinds.includes(n.kind)));
const isForm = (n) => ["Form", "CommonForm"].includes(n.kind);
function pathOf(n) {
  const chain = [];
  for (; n; n = n.parent) chain.unshift(n);
  return chain;
}
function navigatorPath(n) {
  const path = pathOf(n);
  return path[0]?.collection ? [path[0].collection, ...path] : path;
}

let subsystemPaths = null;
function available(n) {
  if (!subsystemPaths) return true;
  if (n.top) return subsystemPaths.has(n.path);
  return n.children?.some(available);
}
function isSubgroup(n) {
  return n.kind === "group" && n.parent?.parent?.project;
}
function groupCount(n) {
  let items = n.children;
  if (n.type === "Document") items = items.filter(c => c.kind === "Document");
  if (n.type === "General") items = items.filter(c => c.kind !== "group" || c.children.length);
  return subsystemPaths && (n.parent?.project || isSubgroup(n)) ? items.filter(available).length : items.length;
}
function paint(loadingBranches = false) {
  window.bslDiagnostics?.selectionChanged();
  const q = treeSearch.query;
  const changed = gitTree.filtering();
  const first = Math.floor(tree.scrollTop / rowHeight);
  const anchor = changed && first > 0 && rows[first]?.n;
  const oldLength = rows.length;
  const bottom = loadingBranches && anchor && tree.scrollHeight - tree.scrollTop <= tree.clientHeight + 1;
  rows = [];
  const drafts = new Map(tabs.filter(t => t.mode === "object" && Object.keys(t.orders).length)
    .map(t => [t.path, t]));
  function append(n, depth, match) {
    if (isInlineModule(n)) return;
    if (subsystemPaths && (n.top || isSubgroup(n) ||
      (n.parent?.project && n.kind === "group" && !n.children.length)) && !available(n)) return;
    if (changed && !gitTree.marked(n) &&
        !(n.project?.kind === "externalFolder" && n.children.some(gitTree.marked))) return;
    const hit = treeSearch.hit(n);
    const filtering = q && !match && !hit;
    if (filtering && !n.children?.length) return;
    const pos = rows.length;
    const row = { n, depth, filtering, open: !!(changed || n.open || filtering) };
    rows.push(row);
    if (row.open && n.cfg?.kind === "Configuration" && !subsystemPaths) append(n.cfg,depth+1,match || hit);
    if (row.open && n.children) {
      const draft = n.kind === "group" && drafts.get(n.children[0]?.owner);
      const children = draft ? ordered(draft, n.children, "ref") : n.children;
      let count = 0;
      for (const c of children) {
        const before = rows.length;
        append(c, depth + 1, match || hit);
        if (changed && rows.length > before && (n.type !== "Document" || c.kind === "Document")) count++;
      }
      if (changed) row.count = count;
    }
    const empty = rows.length === pos + 1;
    const keepProject = n.project && !q && !subsystemPaths;
    if (empty && (filtering || (changed && n.kind === "group" && !keepProject))) rows.pop();
    else if (changed ? gitTree.folded.has(n) : filtering && n.foldQuery === q) {
      rows.length = pos + 1;
      row.open = false;
    }
    if (changed) row.leaf = empty && (row.open || !gitTree.needsBranch(n));
  }
  projects.roots.filter(available).forEach((n) => append(n, 0, false));
  const index = anchor ? rows.findIndex(r => r.n === anchor) : -1;
  let top;
  if (index >= 0) {
    const shift = bottom ? rows.length - oldLength : index - first;
    top = Math.max(0, tree.scrollTop + shift * rowHeight);
  }
  renderTreeRows(true, top);
}

const rowHeight = 27;
tree.style.setProperty("--tree-row-height", rowHeight + "px");
let windowStart, windowEnd, windowHtml;
function renderTreeRows(force = false, scrollTop) {
  // 常用单字可能命中上万行。只创建可视区及缓冲行，否则后台检索后仍会阻塞输入。
  const first = Math.floor((scrollTop ?? tree.scrollTop) / rowHeight);
  const last = first + Math.ceil(tree.clientHeight / rowHeight) + 1;
  if (gitTree.changedOnly) void gitTree.loadBranches(first, last);
  if (!force && first >= windowStart && (last <= windowEnd || windowEnd === rows.length)) return;
  const start = Math.max(0, Math.min(first, rows.length) - 16);
  const end = Math.min(rows.length, last + 16);
  windowStart = start;
  windowEnd = end;
  function rowHtml(i) {
    const { n, depth, open, count, leaf } = rows[i];
    const expandable = !leaf && branch(n);
    const group = n.kind === "group";
    const detail = treeSearch.detailHtml(n);
    const support = projects.isConfiguration(n) ? n.support : undefined;
    const version = n.kind === "Configuration" && n.parent.data.version;
    const git = n.git?.branch && n.git.root === n.project.gitRoot && n.git;
    const sharedFolder = n.project?.kind === "externalFolder";
    const branchLabel = git && !n.collection && (sharedFolder ? git.branch : `[${git.folder} ${git.branch}]`);
    const info = git ? tr("\nGit · {root}\nВетка · {branch}\nИзменено файлов · {count}", { root: (git.root) + "", branch: (git.branch) + "", count: (git.count) + "" }) : "";
    return (
      '<div role="treeitem" aria-level="' +
      (depth + 1) +
      '" ' +
      (expandable ? 'aria-expanded="' + open + '" ' : "") +
      'data-i="' +
      i +
      '" class="row ' +
      (treeSelection() === n || memberClipboard.picked(n) ? "selected " : "") +
      (depth === 0 ? "root projectRow" : depth===1 && group ? "projectSection" : "") +
      (n.collection || sharedFolder ? " externalProjectRow" : "") +
      (n.collection ? " externalMemberRow" : "") +
      '" style="--depth:' +
      depth +
      '" title="' +
      esc(projects.metadataTitle(n, support) + info) +
      '"><span class="arrow">' +
      (expandable ? icon(open ? "chevron-down" : "chevron-right") : "") +
      "</span>" +
      projects.metadataIcon(n) +
      supportEditor.badge(support) +
      (gitTree.changed(n) ? '<span class="label gitChanged">' : '<span class="label">') +
      treeSearch.labelHtml(n) +
      "</span>" +
      (branchLabel ? '<small class="gitBranch">' + esc(branchLabel) + "</small>" : "") +
      (version ? '<small class="configVersion">' + esc(version) + "</small>" : "") +
      (n.project ? projects.detail(n) : group
        ? "<small>" + (count ?? groupCount(n)) + "</small>"
        : detail
          ? '<small class="typeLabel">' + detail + "</small>"
          : "") +
      (n.project ? `<button class="removeProject" title="${esc(tr("Удалить проект…"))}" aria-label="${esc(tr("Удалить проект «{label}»", { label: n.label }))}">` + icon("trash-2") + "</button>" : "") +
      (n.path?.endsWith(".xml") && n.kind !== "xml" && n.exists !== false
        ? `<button class="source" title="${esc(tr("Посмотреть XML"))}">` + nodeIcon("xml") + "</button>"
        : "") +
      "</div>"
    );
  }
  const spacer = (count) =>
    '<div aria-hidden="true" style="height:' + count * rowHeight + 'px"></div>';
  let html = "";
  if (start > 0) {
    // 滚动到分组中间时仍保留吸顶的根节点。
    let root = start;
    while (rows[root].depth) root--;
    let section = start;
    while (rows[section].depth>1) section--;
    if (root < section && section < start)
      html = spacer(start-2)+rowHtml(root)+rowHtml(section);
    else html = root < start ? spacer(start - 1) + rowHtml(root) : spacer(start);
  }
  for (let i = start; i < end; i++) html += rowHtml(i);
  html = rows.length ? html + spacer(rows.length - end) : gitTree.empty();
  if (html !== windowHtml) tree.innerHTML = html;
  windowHtml = html;
  if (scrollTop !== undefined) tree.scrollTop = scrollTop;
  window.thumbnails.paint(rows);
  const shifts = [];
  for (const mark of tree.querySelectorAll("mark:first-of-type")) {
    const label = mark.parentElement;
    const left = mark.offsetLeft - label.offsetLeft;
    if (left + mark.offsetWidth > label.clientWidth)
      shifts.push([
        label,
        Math.max(0, left - Math.max(0, (label.clientWidth - mark.offsetWidth) / 2)),
      ]);
  }
  for (const [label, x] of shifts) label.scrollLeft = x;
}
tree.addEventListener("scroll", () => renderTreeRows());
new ResizeObserver(() => renderTreeRows(true)).observe(tree);

function notice(msg) {
  $("notice").textContent = msg;
  $("notice").hidden = !msg;
}
function status(msg, error = false, report = true) {
  if (error && report) window.eventLog?.report("warning", msg);
  $("status").textContent = msg;
  $("status").classList.toggle("error", error);
  $("status").title = msg;
}
function reconcileTree(nodes, fresh) {
  // 按所属分支和文件地址复用节点，避免已打开的模块仍指向旧的对象树。
  const key = n => n.kind + "#" + (n.path || n.type || n.label);
  const known = new Map(nodes.map(n => [key(n), n]));
  return fresh.map(next => {
    const old = known.get(key(next));
    if (!old) return next;
    if (!next.extensionOrigin) delete old.extensionOrigin;
    if (next.children) next.children = reconcileTree(old.children || [], next.children);
    else if (next.owner) delete old.children;
    return Object.assign(old, next);
  });
}
function refreshChildren(t, refreshed) {
  t.n.children = link(reconcileTree(t.n.children || [], refreshed), t.n);
  paint();
  // Тип реквизита может ссылаться на другой объект. Источник проверяет сама панель.
  if (active?.ready && active.mode === "form") $("formData").refreshSource?.(t.n);
}
async function expand(n) {
  await bslContext.expandMetadata(n);
  n.open = true;
}
async function resolveFileNode(path, unfold = true) {
  const project=projects.forPath(path);
  if (!project) return;
  let node = path === project.cfg?.path ? project.cfg : walkTree(project.children, (c) => c.path === path);
  while (!node) {
    const parent = walkTree(project.children, (c) =>
      !c.children && c.path?.endsWith(".xml") && path.startsWith(c.path.slice(0, -4) + "/"));
    if (!parent) break;
    if (unfold) await expand(parent);
    else await bslContext.expandMetadata(parent);
    node = walkTree(parent.children, (c) => c.path === path);
  }
  return node;
}
let treeRequest = 0, activationRequest = 0, openingBranch;
async function choose(n, arrow = false, raw = false) {
  const serial = ++treeRequest;
  selected = n;
  projects.focus(n);
  try {
    if (n.project && n.error) return projects.settings(n);
    if (n.kind==="Configuration") return await show(n,raw?"xml":"object");
    if (raw) {
      await show(n, "xml");
      return;
    }
    if (n.kind === "group" || (arrow && branch(n))) {
      if (gitTree.filtering()) {
        if (!gitTree.folded.delete(n)) gitTree.folded.add(n);
      } else if (rows.find((r) => r.n === n)?.filtering) {
        const q = treeSearch.query;
        n.foldQuery = n.foldQuery === q ? "" : q;
      } else if (n.open) n.open = false;
      else await expand(n);
      return;
    }
    if (n.owner) {
      if (n.children) n.open = true;
      const owner = pathOf(n).find((p) => p.path === n.owner);
      await show(owner, "object", false, n.ref);
      return;
    }
    if (n.kind === "templateFile") return await openTemplateFile(n, serial);
    if (n.parent?.kind === "ScheduledJob" && n.path?.endsWith("/Ext/Schedule.xml")) {
      const t = await show(n.parent, "object");
      if (active !== t || !t?.ready || document.querySelector("dialog[open]")) return;
      if (t.doc.schedule?.value) return scheduledJobs.openSchedule(t);
      return await show(n, "xml");
    }
    if (documentKinds.includes(n.kind)) {
      await show(n, n.kind);
      return;
    }
    openingBranch = { serial, n, ready: expand(n) };
    await openingBranch.ready;
    if (serial !== treeRequest) return;
    const mod = n.children.find((x) => (n.kind === "CommonModule" ? isInlineModule(x) : x.kind === "bsl"));
    const sheet = n.children.find((x) => x.kind === "sheet" || x.kind === "dcs" || templateModes.includes(x.kind));
    if (n.kind==="Role") await show(n.children.find(c=>c.kind==="rights"),"rights");
    else if (n.kind === "XDTOPackage" && n.children.some(c => c.kind === "xdto"))
      await show(n.children.find(c => c.kind === "xdto"), "xdto");
    else if (sheet?.kind === "templateFile") await openTemplateFile(sheet, serial);
    else if (sheet) await show(sheet, sheet.kind);
    else if (isForm(n) && n.children.some((c) => c.kind === "xml")) await show(n, "form");
    else if (mod && ["CommonModule", "CommonCommand"].includes(n.kind))
      await show(mod);
    else await show(n, "object");
  } catch (e) {
    status(e.message, true);
  } finally {
    if (openingBranch?.serial === serial) openingBranch = null;
    paint();
  }
}
// Tab activation also calls locate. Only an explicit request may clear the Git filter.
async function showInTree(n, open = false) {
  if (!n) return;
  const project = pathOf(n)[0];
  if (gitTree.filtering() && project.project?.gitRoot && !project.git) {
    const request = ++treeRequest;
    await (project.firstGit ??= Promise.withResolvers()).promise;
    if (request !== treeRequest) return;
  }
  const target = treeSelection(n);
  const clear = gitTree.filtering() && !gitTree.marked(target);
  if (clear) $("changedOnly").click();
  locate(n, !open);
  if (open) await choose(n);
  if (clear && (!open || !$("status").classList.contains("error"))) status(tr('Снят отбор "Только изменённые"'));
}
function locate(n, revealPanel = true) {
  if (!n) return;
  if (subsystemPaths && !pathOf(n).some((p) => subsystemPaths.has(p.path)))
    window.clearSubsystems();
  filter.value = "";
  selected = n;
  if (revealPanel || !panelDock.editorZoomed?.()) {
    $("navigator").hidden = false;
    panelDock.refresh?.("navigator");
  }
  const path = navigatorPath(treeSelection());
  for (const node of path) gitTree.folded.delete(node);
  for (const parent of path.slice(0, -1)) parent.open = true;
  treeSearch.update();
}
const walkTree = (list, fn) => {
  for (const n of list) {
    if (fn(n)) return n;
    if (n.children) {
      const f = walkTree(n.children, fn);
      if (f) return f;
    }
  }
};
window.openReference = async function openReference(path) {
  const n = await resolveFileNode(path);
  if (!n) {
    status(tr("Объект отсутствует в дереве"), true);
    return;
  }
  await showInTree(n, true);
};
window.installTreeActions();
function reveal() {
  const current = treeSelection();
  const i = rows.findIndex((r) => r.n === current);
  if (i < 0) return;
  const top = i * rowHeight;
  const offset=rowHeight*Math.min(2,rows[i].depth);
  if (top < tree.scrollTop + offset) tree.scrollTop = top - offset;
  else if (top + rowHeight > tree.scrollTop + tree.clientHeight)
    tree.scrollTop = top + rowHeight - tree.clientHeight;
  renderTreeRows();
}

const tabBar=window.createTabBar(closeOwners);
function drawTabs(){
  tabBar.draw();
  usageSearch.drafts();
  moduleSearch.drafts();
}
function closeOwners(owners, next, reopening = false){
  const removing = new Set(owners);
  const closed = tabs.filter(t=>removing.has(ownerTab(t)));
  ++treeRequest;
  tabs.splice(0,tabs.length,...tabs.filter(t=>!removing.has(ownerTab(t))));
  for (const t of closed) if (t.mode === "form") formCoreBridge.leave(t);
  for (const t of closed) if (t.dirty) window.objectCheck?.draftChanged(t.path);
  for (const t of closed) if (t.structure && t.originalChildren) {
    refreshChildren(t, t.originalChildren);
    if (t.pendingMetadata) t.n.stamp = "";
  }
  if (active?.mode === "bsl" && !active.objectTab && closed.some(t => t.mode === "object" && t.n === active.n.parent))
    $("objectModes").hidden = true;
  if (!active || removing.has(ownerTab(active))) {
    active=null;
    editor?.setModel(null);
    if (next) activate(next.lastView || next, true).catch(e => notice(e.message));
    else {
      $("objectModes").hidden = $("formModes").hidden = $("bslStatus").hidden = true;
      $("objectPage").replaceChildren();
      for (const id of visualFiles) $(id).hidden = true;
      $("sheetGrid").replaceChildren();
      $("tools").style.visibility = "hidden";
      $("language").textContent = $("position").textContent = "";
      $("outline").replaceChildren();
      $("preview").replaceChildren();
      $("formData").replaceChildren();
      $("palette").replaceChildren();
      notice(tr("Выберите объект в навигаторе"));
      gitTools.showComparison();
      if (!reopening && $("gitDiff").hidden && panelDock.editorZoomed?.()) panelDock.restoreZoom();
      showInspector(false);
      status(tr("Локальная выгрузка"));
    }
  }
  for(const t of closed){
    clearTimeout(t.parseTimer);
    clearTimeout(t.previewTimer);
    cancelAnimationFrame(t.frame);
    t.dcsFrame?.remove();
    t.model?.dispose();
  }
  drawTabs();
  refreshActions();
  if (!reopening) tabBar.persist(ownerTab(active) || next);
}
function getDraft(n, mode) {
  if (projects.replacing(n.workspaceId)) {
    status(tr("Документы этого проекта будут доступны после переключения на новую выгрузку."));
    return;
  }
  const path = mode === "form" && !n.deferred ? n.children.find((c) => c.kind === "xml")?.path : n.path;
  if (!path) {
    status(tr("Нет связанного файла"), true);
    return;
  }
  const key = mode + ":" + n.path;
  let t = tabs.find((x) => x.key === key);
  if (t?.n.deferred && !n.deferred) {
    t.n = n;
    t.path = path;
  }
  if (!t) {
    let title = n.label;
    if (!n.deferred && dataEditors[mode]) title = n.parent.label + " · " + n.label;
    if (mode === "sheet" || mode === "dcs" || templateModes.includes(mode)) title = n.parent?.label || n.label;
    if (mode === "html") title += " · " + path.split("/").pop();
    if (n.kind === "bsl" && n.parent)
      title = n.label === "Модуль" ? n.parent.label : n.label + " · " + n.parent.label;
    if (mode === "xml") title += ".xml";
    if (mode === "form" && n.parent?.parent) title = n.label + " · " + n.parent.parent.label;
    t = {
      key,
      n,
      mode,
      path,
      title: n.deferred?.title || title,
      changes: {},
      orders: {},
      history: [],
      redo: [],
      pages: {},
      collapsed: new Set(),
    };
    if (mode === "form") t.panelClosed = true;
    if (mode === "bsl" && isObjectModule(n)) {
      t.objectTab = getDraft(n.parent, "object");
    } else if (mode === "bsl" && n.parent && isForm(n.parent) && n.parent.children.some(c => c.kind === "xml")) {
      t.formTab = getDraft(n.parent, "form");
      t.formTab.moduleTab = t;
    }
    tabs.push(t);
  }
  return t;
}
async function show(n, mode = n.kind === "bsl" ? "bsl" : "xml", background = false, ref, page = null) {
  const t = getDraft(n, mode);
  if (!t) return;
  if (mode === "object") {
    t.ref = ref;
    t.objectPage = page;
    t.propQuery = "";
    t.outlineQuery = "";
    t.panelClosed = false;
  }
  if (!background) await activate(t);
  else {
    drawTabs();
    tabBar.persist();
  }
  return t;
}
function saveTargets(t) {
  // Переименование элементов формы обновляет ссылки в уже сохранённом модуле.
  if (t?.formTab) return [t, t.formTab];
  if (t?.moduleTab) return [t.moduleTab, t];
  return t ? [t] : [];
}
function refreshActions() {
  const t = $("gitDiff").hidden ? active : null;
  $("formDesign").classList.toggle("changed", !!ownerTab(t)?.dirty);
  $("formModule").classList.toggle("changed", !!ownerTab(t)?.moduleTab?.dirty);
  // An automatic save does not switch the buttons off every few seconds.
  const saving = t?.saving && !t.quiet;
  const targets = saveTargets(t);
  $("save").disabled = !targets.some(tab => tab.dirty && tab.support !== 0) ||
    targets.some(tab => tab.saving && !tab.quiet);
  $("undoDraft").disabled = !t || saving || t.support === 0 || !(t.pendingQuery || t.model?.canUndo() || t.history.length);
  $("redoDraft").disabled = !t || saving || t.support === 0 || !(t.model?.canRedo() || t.redo.length);
  $("panelToggle").disabled = !t || t.mode === "xml" || templateModes.includes(t.mode) || visualFiles.includes(t.mode);
  buttonBar.refresh();
}
function mark(t) {
  const dirty =
    t.model && t.mode !== "xml"
      ? t.model.getAlternativeVersionId() !== t.saved
      : !!(t.pendingQuery || t.pictureDraft || t.scheduleDraft || t.subsystemMemberships || t.structure ||
          t.removed?.length || Object.keys(t.changes).length + Object.keys(t.orders).length);
  if (dirty !== t.dirty) {
    t.dirty = dirty;
    window.objectCheck?.draftChanged(t.path);
    drawTabs();
    if (ownerTab(t) === ownerTab(active)) refreshObjectChanges();
  }
  if (dirty) delete t.borrowWarning;
  else delete t.autosaveError;
  if (active === t) {
    // 文件监视器重读标签页时只恢复提示，不再写入事件日志。
    if (t.borrowWarning) status(borrowWarningText(t.borrowWarning), true, false);
    else status(
      t.dirty
        ? t.outside || t.autosaveError?.reason || t.mcpNotice || tr("Есть изменения · {key}", { key: ideSettings.saveHint() })
        : t.mode === "xml"
          ? tr("Исходный XML · только чтение")
          : t.mcpNotice || supportEditor.label(t.byId?.get(t.ref)?.support ?? t.support) || tr("Локальная выгрузка"),
    );
    refreshActions();
  }
}
window.jumpLine = function jumpLine(line, column = 1, focus = true) {
  editor.setPosition({ lineNumber: line, column });
  editor.revealLineInCenter(line);
  if (focus) editor.focus();
};
function updateMethods(t) {
  if (active !== t || t.mode !== "bsl") return;
  t.methods = bslOutline(t.model).methods;
  serverCalls.paint(t);
  $("methods").hidden = !t.methods.length;
  $("methods").replaceChildren(
    new Option(tr("Структура · {length}", { length: (t.methods.length) + "" }), ""),
    ...t.methods.map((m) => new Option((m.kind === "Область" ? "# " : "") + m.name, m.line)),
  );
  if (!$("inspector").hidden) paintPalette(t);
}
async function loadTab(t) {
  if (["bsl", "xml", "plaintext", "html"].includes(t.mode)) {
    const source = t.mode === "xml";
    const [data] = await Promise.all([
      api(source ? "text" : "document", t.path),
      window.editorReady,
    ]);
    if (!tabs.includes(t)) return;
    t.support = source ? t.n.support : data.support;
    t.supportId = data.supportId || t.n.supportId;
    t.moduleEvents = data.moduleEvents;
    t.model = monaco.editor.createModel(source ? data : data.text, t.mode);
    if (t.mode === "bsl") bslIndents.configure(t);
    else t.model.updateOptions({ tabSize: 4, insertSpaces: false });
    if (!source) {
      t.revision = data.revision;
      t.saved = t.model.getAlternativeVersionId();
      if (t.mode === "bsl") {
        t.savedText = data.text;
        bslContext.attach(t);
        debugTools.attach(t, data.missing);
      }
      t.model.onDidChangeContent(() => {
        delete t.mcpNotice;
        delete t.replacedDraft;
        mark(t);
        if (t.mode !== "bsl") return;
        clearTimeout(t.parseTimer);
        t.parseTimer = setTimeout(() => {
          if (tabs.includes(t)) updateMethods(t);
        }, 180);
      });
    }
  } else {
    const data = await api("document", t.path);
    if (dataEditors[t.mode]) dataEditors[t.mode].prepare(t,data);
    else if (t.mode === "dcs") dcsEditor.prepare(t, data);
    else if (t.mode === "sheet") sheetEditor.prepare(t, data);
    else window.prepareDocument(t, data);
  }
  t.ready = true;
}
function ensureLoaded(t) {
  if (!t.ready) return t.loading ??= loadTab(t).finally(() => (t.loading = null));
}
function updateEditorAccess(t) {
  // The user goes on typing during an automatic save.
  const locked = t.mode === "xml" || (!!t.saving && !t.quiet) || t.support === 0;
  $("bslStatus").hidden = t.mode !== "bsl" || locked;
  editor.updateOptions({ readOnly: locked, domReadOnly: locked });
}
function refreshDocumentAccess(t) {
  refreshActions();
  if (t.model) updateEditorAccess(t);
  else if (dataEditors[t.mode]) dataEditors[t.mode].render(t);
  else if (t.mode === "sheet") sheetEditor.render(t);
  else if (t.doc) paintDocument(t);
}
async function activate(t, fromTabs = false, restoring = false) {
  if (!restoring) panelDock.focusEditor?.(false);
  // Restoring the previous tab must not cancel a selection still waiting for expand().
  if (!restoring) ++treeRequest;
  const request = ++activationRequest;
  // The first click of a double click must not rebuild the form or briefly hide the inspector.
  if (fromTabs && active === t && t.ready && $("gitDiff").hidden) return t;
  if (active?.mode === "dcs" && active !== t && !dcsEditor.flush(active)) return;
  const deferred = t.n.deferred;
  if (deferred) {
    if (!restoring) tabBar.persist(t);
    const stale = () => request !== activationRequest || !tabs.includes(t);
    let view;
    try {
      view = await tabBar.resolve(deferred, stale);
    } catch (e) {
      if (stale()) return;
      if (e.status !== 404) {
        if (!active) notice(e.message);
        return status(e.message, true);
      }
    }
    if (stale()) return;
    if (!view) return tabBar.discard(t);
    t = view;
  }
  if (active?.mode === "predefined" && active.ready) active.scroll = $("preGrid").scrollTop;
  if (active?.mode === "sheet" && active.ready) sheetEditor.remember(active);
  if (active?.mode === "form" && active.ready) {
    if (active !== t) formCoreBridge.leave(active);
    active.scrolls = ["outline", "formData", "preview"].map(id => [id, $(id).scrollLeft, $(id).scrollTop]);
  }
  if (active?.model && active.model === editor?.getModel()) active.view = editor.saveViewState();
  const returningToForm = active?.formTab === t;
  active = t;
  gitTools.showComparison(false);
  projects.focus(t.n);
  bslContext.showServer();
  const parent = ownerTab(t);
  parent.lastView = t;
  if (!restoring) tabBar.persist();
  if (editor && editor.getModel() !== t.model) editor.setModel(null);
  const { mode, n } = t,
    form = mode === "form",
    structured = form || mode === "object",
    visual = structured || visualFiles.includes(mode);
  if (!fromTabs) selected = tabTreeNode(t);
  else if ($("linkWithEditor").ariaPressed === "true") locate(tabTreeNode(t), false);
  window.bslDiagnostics?.selectionChanged();
  drawTabs();
  $("tools").style.visibility = "visible";
  $("crumbs").innerHTML = navigatorPath(n)
    .map((x) => "<span>" + esc(projects.metadataLabel(x)) + "</span>")
    .join(icon("chevron-right"));
  for (const id of visualFiles) $(id).hidden = mode !== id;
  $("editor").hidden = visual;
  $("preview").hidden = !form;
  $("structure").hidden = !structured;
  $("objectPage").hidden = $("objectModes").hidden = true;
  $("objectPage").replaceChildren();
  $("elementsPane").hidden = false;
  $("addField").hidden = true;
  window.setObjectDataMode(false);
  $("splitter").hidden = !form;
  $("layoutToggle").hidden = !form;
  $("work").classList.toggle("withForm", form);
  $("work").classList.toggle("onlyPreview", !!t.onlyPreview);
  const src = n.children?.find((x) => x.kind === "xml");
  $("formModes").hidden = parent.mode !== "form";
  const formCode = parent.n.children?.find(x => x.kind === "bsl");
  $("formDesign").setAttribute("aria-selected", String(form));
  $("formModule").setAttribute("aria-selected", String(!!t.formTab));
  $("formModule").disabled = !formCode;
  $("formModule").title = formCode ? tr("Открыть модуль формы") : tr("В выгрузке отсутствует модуль формы");
  $("formDesign").onclick = () => { if (!form) activate(parent).catch(e => notice(e.message)); };
  $("formPurpose").hidden = $("formEvents").hidden = $("bindCommand").hidden = $("placeFormFields").hidden = true;
  $("formDescriptor").hidden = !form;
  $("formDescriptor").title = tr("Свойства описания формы в отдельном файле");
  $("formDescriptor").onclick = () => show(n, "object");
  $("formModule").onclick = () => { if (form && formCode) show(formCode).catch(e => notice(e.message)); };
  $("raw").hidden = !visual || n.exists === false;
  $("raw").onclick = () => show(form ? src : n, "xml");
  $("methods").hidden = true;
  $("find").hidden = visual;
  $("bslStatus").hidden = mode !== "bsl";
  $("language").textContent = {
    form: tr("Управляемая форма"),
    dcs: tr("Схема компоновки данных"),
    sheet: tr("Макет MXL"),
    plaintext: tr("Текстовый документ"),
    html: "HTML",
    rights: tr("Права роли"), predefined: tr("Предопределённые данные"),
    exchange: tr("Состав плана обмена"),
    xdto: tr("Пакет XDTO"),
    object: tr("Метаданные"),
    bsl: "BSL",
    xml: "XML",
  }[mode];
  $("position").textContent = "";
  $("filterOutline").value = t.outlineQuery || "";
  $("filterProps").value = t.propQuery || "";
  showInspector(false);
  refreshActions();
  notice(tr("Загрузка…"));
  try {
    if (mode === "bsl" && !t.formTab) {
      window.showModuleSections(t).catch(e => {
        if (active === t) status(e.message, true);
      });
    }
    if (!t.ready) await ensureLoaded(t);
    if (active !== t) return;
    notice("");
    if (dataEditors[mode]) dataEditors[mode].render(t);
    else if (mode === "dcs") dcsEditor.render(t);
    else if (mode === "sheet") sheetEditor.render(t);
    else if (structured) {
      showInspector(!t.panelClosed);
      paintDocument(t, false, returningToForm);
      if (form) for (const [id, x, y] of t.scrolls || []) $(id).scrollTo(x, y);
    } else {
      editor.setModel(t.model);
      updateEditorAccess(t);
      showInspector(mode === "bsl" && panelDock.bslInspector());
      editor.layout();
      if (t.view) editor.restoreViewState(t.view);
      codeHistory.opened(t);
      if (mode === "bsl") updateMethods(t);
      const p = editor.getPosition();
      $("position").textContent = tr("Стр {line}   Стлб {column}", { line: p.lineNumber, column: p.column });
    }
    mark(t);
    return t;
  } catch (e) {
    if (active === t) {
      if ((restoring || deferred) && e.status === 404) return tabBar.discard(parent);
      notice(e.message);
      status(e.message, true);
    }
  }
}
$("config").onclick = () => show(configuration, "object");
window.addEventListener("beforeunload", (e) => {
  if (ideLanguage.hasDrafts() || $("replaceProgress") || projects.busy() || supportEditor.dirty() || treeProperties.dirty() || tabs.some((t) => (t.dirty && !ideLanguage.kept(t)) || t.replacedDraft || t.saving)) {
    e.preventDefault();
    e.returnValue = false;
    ideLanguage.cancelReload();
  }
});
document.addEventListener(
  "keydown",
  (e) => {
    const shortcut = e.ctrlKey || e.metaKey;
    if (document.querySelector("dialog[open]")) return;
    let action;
    if (e.key === "Escape" && !e.target.closest(".treeOptions")) $("context").hidden = true;
    if (shortcut && $("gitDiff").hidden) action ??= visualShortcut(active,e);
    if (action) {
      e.preventDefault();
      e.stopPropagation();
      action();
    }
  },
  true,
);
$("methods").onchange = (e) => {
  if (!e.target.value) return;
  const line = Number(e.target.value);
  editor.setPosition({ lineNumber: line, column: 1 });
  editor.revealLineInCenter(line);
  editor.focus();
};
$("find").onclick = () => editor?.getAction("actions.find").run();
$("sidebar").onclick = () => {
  const panel = $("navigator");
  panel.hidden = panelDock.isActive(panel);
  panelDock.refresh?.(panel.id);
};
ideTheme.showMode();
async function init() {
  const [session, layout, breakpoints] = await Promise.all([
    api("session").catch(() => ({ pins: [] })),
    api("layout").catch(() => status(tr("Не удалось загрузить расположение панелей"), true)),
    api("breakpoints").catch(() => status(tr("Не удалось загрузить точки останова. Изменения в них не сохранятся."), true)),
    projects.init(),
  ]);
  // 恢复布局会移动面板，浏览器会把已经获得的焦点退回到 body。
  const focused = document.querySelector(".dock :focus");
  // После переноса кнопок на вторую строку оставляем под курсором тот же объект.
  const top = tree.offsetTop, scroll = tree.scrollTop;
  initPanels(layout);
  if (scroll && tree.clientHeight) tree.scrollTop = scroll + tree.offsetTop - top;
  if (document.activeElement === document.body) focused?.focus({ preventScroll: true });
  debugTools.init(breakpoints);
  window.watchMetadata();
  paint();
  if (!projects.nodes.length) return notice("");
  // 在恢复标签前异步启动语言服务，启动本身不能发起全项目诊断。
  const first = projects.nodes.find(p => p.cfg && !p.data.delivery.locked && !p.data.delivery.error);
  if (first) void bslContext.ensureStarted(first.cfg.path);
  if (await supportEditor.restore()) return;
  const restored = await tabBar.restoreSession(session);
  if (restored || active) return;
  $("tools").style.visibility = "hidden";
  drawTabs();
  refreshActions();
  notice(tr("Выберите объект в навигаторе"));
}
init().finally(ideLanguage.restore).then(() => window.oneCOpenDocument?.(tabBar.openDocument))
  .catch((e) => notice(e.message));
