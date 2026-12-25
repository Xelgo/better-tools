const tree = $("tree"),
  filter = $("filter"),
  tabs = [];
let selected,
  active,
  rows = [];
const esc = (v) =>
  String(v ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
async function api(op, path = "") {
  const r = await fetch("/api/" + op + "?path=" + encodeURIComponent(path));
  const data = await r.json();
  if (!r.ok) throw Object.assign(Error(data.error), { status: r.status });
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
  const items = n.type === "Document" ? n.children.filter(c => c.kind === "Document") : n.children;
  return subsystemPaths && (n.parent?.project || isSubgroup(n)) ? items.filter(available).length : items.length;
}
function paint() {
  window.bslDiagnostics?.selectionChanged();
  const q = treeSearch.query;
  rows = [];
  const drafts = new Map(tabs.filter(t => t.mode === "object" && Object.keys(t.orders).length)
    .map(t => [t.path, t]));
  function append(n, depth, match) {
    if (isInlineModule(n)) return;
    if (subsystemPaths && (n.top || isSubgroup(n)) && !available(n)) return;
    const hit = treeSearch.hit(n);
    const filtering = q && !match && !hit;
    if (filtering && !n.children?.length) return;
    const pos = rows.length;
    const row = { n, depth, filtering, open: !!(n.open || filtering) };
    rows.push(row);
    if (row.open && n.cfg?.kind === "Configuration" && !subsystemPaths) append(n.cfg,depth+1,match || hit);
    if (row.open && n.children) {
      const draft = n.kind === "group" && drafts.get(n.children[0]?.owner);
      const children = draft ? ordered(draft, n.children, "ref") : n.children;
      children.forEach(c => append(c, depth + 1, match || hit));
    }
    if (filtering && rows.length === pos + 1) rows.pop();
    else if (filtering && n.foldQuery === q) {
      rows.length = pos + 1;
      row.open = false;
    }
  }
  projects.nodes.filter(available).forEach((n) => append(n, 0, false));
  renderTreeRows(true);
}

const rowHeight = 27;
tree.style.setProperty("--tree-row-height", rowHeight + "px");
let windowStart, windowEnd;
function renderTreeRows(force = false) {
  // 常用单字可能命中上万行。只创建可视区及缓冲行，否则后台检索后仍会阻塞输入。
  const first = Math.floor(tree.scrollTop / rowHeight);
  const last = first + Math.ceil(tree.clientHeight / rowHeight) + 1;
  if (!force && first >= windowStart && (last <= windowEnd || windowEnd === rows.length)) return;
  const start = Math.max(0, Math.min(first, rows.length) - 16);
  const end = Math.min(rows.length, last + 16);
  windowStart = start;
  windowEnd = end;
  function rowHtml(i) {
    const { n, depth, open } = rows[i];
    const group = n.kind === "group";
    const detail = treeSearch.detailHtml(n);
    const support = projects.isConfiguration(n) ? n.support : undefined;
    const version = n.kind === "Configuration" && n.parent.data.version;
    return (
      '<div role="treeitem" aria-level="' +
      (depth + 1) +
      '" ' +
      (branch(n) ? 'aria-expanded="' + open + '" ' : "") +
      'data-i="' +
      i +
      '" class="row ' +
      (treeSelection() === n ? "selected " : "") +
      (depth === 0 ? "root projectRow" : depth===1 && group ? "projectSection" : "") +
      '" style="--depth:' +
      depth +
      '" title="' +
      esc(projects.metadataTitle(n, support)) +
      '"><span class="arrow">' +
      (branch(n) ? icon(open ? "chevron-down" : "chevron-right") : "") +
      "</span>" +
      projects.metadataIcon(n) +
      supportEditor.badge(support) +
      '<span class="label">' +
      treeSearch.labelHtml(n) +
      "</span>" +
      (version ? '<small class="configVersion">' + esc(version) + "</small>" : "") +
      (n.project ? projects.detail(n) : group
        ? "<small>" + groupCount(n) + "</small>"
        : detail
          ? '<small class="typeLabel">' + detail + "</small>"
          : "") +
      (n.project ? '<button class="removeProject" title="Удалить проект…" aria-label="Удалить проект «' +
        esc(n.label) + '»">' + icon("trash-2") + "</button>" : "") +
      (n.path?.endsWith(".xml") && n.kind !== "xml" && n.exists !== false
        ? '<button class="source" title="Посмотреть XML">' + nodeIcon("xml") + "</button>"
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
  tree.innerHTML = rows.length ? html + spacer(rows.length - end) : "<p>Объекты не найдены</p>";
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
  if (active?.ready && active.mode === "form" && active.n.parent?.parent === t.n)
    paintOutline(active);
}
async function expand(n) {
  await bslContext.expandMetadata(n);
  n.open = true;
}
async function resolveFileNode(path) {
  const project=projects.forPath(path);
  if (!project) return;
  let node = path === project.cfg?.path ? project.cfg : walkTree(project.children, (c) => c.path === path);
  while (!node) {
    const parent = walkTree(project.children, (c) =>
      !c.children && c.path?.endsWith(".xml") && path.startsWith(c.path.slice(0, -4) + "/"));
    if (!parent) break;
    await expand(parent);
    node = walkTree(parent.children, (c) => c.path === path);
  }
  return node;
}
let treeRequest = 0, activationRequest = 0;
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
      if (rows.find((r) => r.n === n)?.filtering) {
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
    await expand(n);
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
    paint();
  }
}
function locate(n) {
  if (!n) return;
  if (subsystemPaths && !pathOf(n).some((p) => subsystemPaths.has(p.path)))
    window.clearSubsystems();
  filter.value = "";
  selected = n;
  $("navigator").hidden = false;
  panelDock.refresh?.("navigator");
  pathOf(treeSelection())
    .slice(0, -1)
    .forEach((p) => (p.open = true));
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
    status("Объект отсутствует в дереве", true);
    return;
  }
  locate(n);
  await choose(n);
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
}
function closeOwners(owners, next, reopening = false){
  const removing = new Set(owners);
  const closed = tabs.filter(t=>removing.has(ownerTab(t)));
  ++treeRequest;
  tabs.splice(0,tabs.length,...tabs.filter(t=>!removing.has(ownerTab(t))));
  for (const t of closed) if (t.structure && t.originalChildren) {
    refreshChildren(t, t.originalChildren);
    if (t.pendingMetadata) t.n.stamp = "";
  }
  if (active?.mode === "bsl" && !active.objectTab && closed.some(t => t.mode === "object" && t.n === active.n.parent))
    $("objectModes").hidden = true;
  if (!active || removing.has(ownerTab(active))) {
    active=null;
    editor?.setModel(null);
    if (next) activate(next.lastView || next).catch(e => notice(e.message));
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
      notice("Выберите объект в навигаторе");
      gitTools.showComparison();
      showInspector(false);
      status("Локальная выгрузка");
    }
  }
  for(const t of closed){
    clearTimeout(t.parseTimer);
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
    status("Документы этого проекта будут доступны после переключения на новую выгрузку.");
    return;
  }
  const path = mode === "form" && !n.deferred ? n.children.find((c) => c.kind === "xml")?.path : n.path;
  if (!path) {
    status("Нет связанного файла", true);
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
async function show(n, mode = n.kind === "bsl" ? "bsl" : "xml", background = false, ref) {
  const t = getDraft(n, mode);
  if (!t) return;
  if (mode === "object") {
    t.ref = ref;
    t.objectPage = null;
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
function refreshActions() {
  const t = $("gitDiff").hidden ? active : null;
  $("formDesign").classList.toggle("changed", !!ownerTab(t)?.dirty);
  $("formModule").classList.toggle("changed", !!ownerTab(t)?.moduleTab?.dirty);
  // An automatic save does not switch the buttons off every few seconds.
  const saving = t?.saving && !t.quiet;
  $("save").disabled = !t?.dirty || saving || t.support === 0;
  $("undoDraft").disabled = !t || saving || t.support === 0 || !(t.pendingQuery || t.model?.canUndo() || t.history.length);
  $("redoDraft").disabled = !t || saving || t.support === 0 || !(t.model?.canRedo() || t.redo.length);
  $("panelToggle").disabled = !t || t.mode === "xml" || templateModes.includes(t.mode) || visualFiles.includes(t.mode);
  buttonBar.refresh();
}
function mark(t) {
  const dirty =
    t.model && t.mode !== "xml"
      ? t.model.getAlternativeVersionId() !== t.saved
      : !!(t.pendingQuery || t.pictureDraft || t.scheduleDraft || t.structure || t.removed?.length || Object.keys(t.changes).length + Object.keys(t.orders).length);
  if (dirty !== t.dirty) {
    t.dirty = dirty;
    drawTabs();
    if (ownerTab(t) === ownerTab(active)) refreshObjectChanges();
  }
  if (!t.dirty) delete t.autosaveError;
  if (active === t) {
    status(
      t.dirty
        ? t.outside || t.autosaveError?.reason || "Есть изменения · " + ideSettings.saveHint()
        : t.mode === "xml"
          ? "Исходный XML · только чтение"
          : supportEditor.label(t.byId?.get(t.ref)?.support ?? t.support) || "Локальная выгрузка",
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
  $("methods").hidden = !t.methods.length;
  $("methods").replaceChildren(
    new Option("Структура · " + t.methods.length, ""),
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
    t.model.updateOptions({ tabSize: 4, insertSpaces: false });
    if (!source) {
      t.revision = data.revision;
      t.saved = t.model.getAlternativeVersionId();
      if (t.mode === "bsl") {
        bslContext.attach(t);
        debugTools.attach(t, data.missing);
      }
      t.model.onDidChangeContent(() => {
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
async function activate(t, jump = false, restoring = false) {
  ++treeRequest;
  const request = ++activationRequest;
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
    active.scrolls = ["outline", "formData", "preview"].map(id => [id, $(id).scrollLeft, $(id).scrollTop]);
  }
  if (active?.model && active.model === editor?.getModel()) active.view = editor.saveViewState();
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
  selected = t.ref && n.children ? walkTree(n.children, (x) => x.ref === t.ref) || n : n;
  window.bslDiagnostics?.selectionChanged();
  if (jump) locate(selected);
  drawTabs();
  $("tools").style.visibility = "visible";
  $("crumbs").innerHTML = pathOf(n)
    .map((x) => "<span>" + esc(x.label) + "</span>")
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
  $("formModule").title = formCode ? "Открыть модуль формы" : "В выгрузке отсутствует модуль формы";
  $("formDesign").onclick = () => { if (!form) activate(parent).catch(e => notice(e.message)); };
  $("formPurpose").hidden = $("formEvents").hidden = $("bindCommand").hidden = $("placeFormFields").hidden = true;
  $("formDescriptor").hidden = !form;
  $("formDescriptor").title = "Свойства описания формы в отдельном файле";
  $("formDescriptor").onclick = () => show(n, "object");
  $("formModule").onclick = () => { if (form && formCode) show(formCode).catch(e => notice(e.message)); };
  $("raw").hidden = !visual || n.exists === false;
  $("raw").onclick = () => show(form ? src : n, "xml");
  $("methods").hidden = true;
  $("find").hidden = visual;
  $("bslStatus").hidden = mode !== "bsl";
  $("language").textContent = {
    form: "Управляемая форма",
    dcs: "Схема компоновки данных",
    sheet: "Макет MXL",
    plaintext: "Текстовый документ",
    html: "HTML",
    rights: "Права роли", predefined: "Предопределённые данные",
    exchange: "Состав плана обмена",
    xdto: "Пакет XDTO",
    object: "Метаданные",
    bsl: "BSL",
    xml: "XML",
  }[mode];
  $("position").textContent = "";
  $("filterOutline").value = t.outlineQuery || "";
  $("filterProps").value = t.propQuery || "";
  showInspector(false);
  refreshActions();
  notice("Загрузка…");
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
      paintDocument(t);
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
      $("position").textContent = "Стр " + p.lineNumber + "   Стлб " + p.column;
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
async function saveActive() {
  const t = active;
  if (t?.previewing) {
    try { await t.previewing; } catch { return; }
    if (active !== t) return;
  }
  // The command given during an automatic save waits for it.
  if (t?.quiet) await t.saving;
  if (t) await saveTab(t);
}
/** Save one tab and return the reason of a failure. A quiet save leaves the editor alone and reports nothing. */
async function saveTab(t, quiet = false) {
  if (t.mode === "dcs" && !dcsEditor.flush(t)) return;
  if (!t.ready || !t.dirty || t.saving || t.support === 0) return;
  const conflict = linkedSaveError(t);
  if (conflict) {
    status(conflict, true);
    return conflict;
  }
  const body = { path: t.path, revision: t.revision };
  if (t.pictureDraft) body.picture = t.pictureDraft;
  if (t.scheduleDraft) body.schedule = {revision: t.doc.schedule.revision, value: t.scheduleDraft};
  if (t.model) body.text = t.model.getValue();
  else Object.assign(body, { changes: t.changes, orders: t.orders, structure: t.structure, removeFormItems: t.removed?.length ? t.removed : undefined });
  const version = t.model?.getAlternativeVersionId();
  const saving = Promise.withResolvers();
  t.saving = saving.promise;
  t.quiet = quiet;
  if (t.dcsFrame) t.dcsFrame.inert = true;
  refreshActions();
  if (t === active && dataEditors[t.mode]) $(t.mode).inert = true;
  if (t === active && t.mode === "sheet") sheetEditor.sync(t);
  if (t === active && t.mode === "predefined") predefinedEditor.sync(t);
  if (t === active && t.model && !quiet) editor.updateOptions({ readOnly: true, domReadOnly: true });
  if (!quiet) status("Сохранение…");
  try {
    const r = await fetch("/api/save", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-1C-Editor": "1" },
      body: JSON.stringify(body),
    });
    const data = await r.json();
    if (!r.ok) throw Error(data.error);
    if (t.mode === "object") subsystemEditor.saved(t);
    if (t.model) {
      t.revision = data.revision;
      // An automatic save does not lock the editor: the text may have changed since it was sent.
      t.saved = version;
      debugTools.saved(t, body.text, version);
    } else {
      const moved = Object.keys(t.orders).length > 0;
      if (dataEditors[t.mode]) {
        dataEditors[t.mode].prepare(t,data);
        if (t.mode === "xdto") await xdtoEditor.saved(t);
        paint();
      } else if (t.mode === "dcs") {
        dcsEditor.prepare(t, data);
      } else if (t.mode === "sheet") {
        if (active === t) sheetEditor.remember(t);
        sheetEditor.prepare(t,data);
      } else window.prepareDocument(t, data, true);
      if (t.mode === "object" && t.n.kind !== "Configuration") {
        const refreshed = data.children;
        delete data.children;
        refreshChildren(t, refreshed);
        const related = tabs.find(s => dataEditors[s.mode] && s.n.parent === t.n);
        if (related?.mode === "xdto" && related.dirty) xdtoEditor.cardSaved(related, body.revision, data.revision);
        if (related && !related.dirty && !related.loading && !related.saving) {
          related.ready = false;
          if (active === related) await activate(related);
        }
        paint();
      }
      const project = projects.forPath(t.path);
      if (t.n === project?.cfg) window.refreshProjectTitle(project, data);
      if (t === active) {
        refreshDocumentAccess(t);
        if (moved) reveal();
      }
      mark(t);
      await refreshSourceTabs(t.path);
      if (body.schedule) await refreshSourceTabs(t.path.slice(0, -4) + "/Ext/Schedule.xml");
    }
    delete t.autosaveError;
    mark(t);
    if (data.build) projects.progress(data.build);
    else if (!quiet) status("Сохранено · " + t.title + moduleEvents.serviceSaveNote(t));
  } catch (e) {
    if (!quiet) status(e.message, true);
    return e.message;
  } finally {
    t.saving = t.quiet = false;
    saving.resolve();
    if (t.dcsFrame) t.dcsFrame.inert = false;
    if (t === active && dataEditors[t.mode]) $(t.mode).inert = false;
    if (t === active && t.mode === "sheet") sheetEditor.sync(t);
    if (t === active && t.mode === "predefined") predefinedEditor.sync(t);
    if (t === active && t.model) updateEditorAccess(t);
    refreshActions();
  }
}
$("save").onclick = saveActive;

// Changed modules are saved every few seconds when the setting asks for it. At 0 nothing is scheduled.
let autosaveSeconds = 0, autosaveTimer;
function setAutosave(seconds) {
  if (seconds === autosaveSeconds) return;
  autosaveSeconds = seconds;
  clearInterval(autosaveTimer);
  for (const t of tabs) delete t.autosaveError;
  if (seconds) autosaveTimer = setInterval(autosave, seconds * 1000);
}
async function autosave() {
  const failures = [];
  for (const t of tabs.filter(t => t.mode === "bsl" && t.dirty)) {
    // A window may be about this module, the platform may be reading the files, another save may be running.
    if (document.querySelector("dialog[open]") || projects.busy() || tabs.some(other => other.saving)) break;
    if (!tabs.includes(t)) continue;
    // A text that has failed is not sent again until it changes, and its reason is not repeated.
    const version = t.model.getAlternativeVersionId(), known = t.autosaveError;
    if (known?.version === version) continue;
    const reason = await saveTab(t, true);
    if (!reason) continue;
    t.autosaveError = { version, reason };
    if (reason !== known?.reason) failures.push(draftName(t) + ": " + reason);
  }
  if (failures.length) status("Не удалось сохранить автоматически. " + failures.join(" "), true);
}

/** The module of a form shares the tab of the form, so its own title does not name the owner. */
const draftName = t => t.formTab ? "Модуль · " + t.formTab.title : t.title;
/** The documents of these projects with unsaved changes. */
const unsavedTabs = ids => tabs.filter(t => (t.dirty || t.saving) && ids.includes(t.n.workspaceId));
/** Their list for a window, with the project when several projects are updated. */
function unsavedList(list, ids) {
  if (!list.length) return "";
  const project = t => ids.length > 1 ? " <small>" + esc(projects.forPath(t.path).project.label) + "</small>" : "";
  return '<p>Не сохранены изменения:</p><ul class="wsUnsaved">' +
    list.map(t => "<li>" + esc(draftName(t)) + project(t) + "</li>").join("") + "</ul>";
}
/** Save the listed documents one after another before an update. The first failure stops. */
async function saveTabs(list) {
  const left = [...list];
  while (left.length) {
    // A role goes after its rights and a package after its card: the order that the save command accepts.
    const [t] = left.splice(Math.max(0, left.findIndex(t => !linkedSaveError(t))), 1);
    await t.saving;
    await t.previewing;
    const reason = await saveTab(t);
    if (t.dirty) throw Error("База не обновлялась, не удалось сохранить " + draftName(t) + ". " +
      (reason || "Проверьте эту вкладку."));
  }
}
$("config").onclick = () => show(configuration, "object");
function locateActive() {
  if (!active) return;
  const n = active.n;
  const nested =
    active.mode === "object" && walkTree(n.children || [], (c) => c.ref === active.ref);
  locate(nested || n);
}
$("locate").onclick = locateActive;
window.addEventListener("beforeunload", (e) => {
  if (projects.busy() || supportEditor.dirty() || tabs.some((t) => t.dirty || t.saving)) {
    e.preventDefault();
    e.returnValue = false;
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
    api("layout").catch(() => status("Не удалось загрузить расположение панелей", true)),
    api("breakpoints").catch(() => status("Не удалось загрузить точки останова. Изменения в них не сохранятся.", true)),
    projects.init(),
  ]);
  initPanels(layout);
  debugTools.init(breakpoints);
  window.watchMetadata();
  paint();
  if (!projects.nodes.length) return notice("");
  // 在恢复标签前异步启动语言服务，启动本身不能发起全项目诊断。
  const first = projects.nodes.find(p => p.cfg && !p.data.delivery.locked && !p.data.delivery.error);
  if (first) void bslContext.ensureStarted(first.cfg.path);
  if (await supportEditor.restore()) return;
  if (await tabBar.restoreSession(session) || active) return;
  $("tools").style.visibility = "hidden";
  drawTabs();
  refreshActions();
  notice("Выберите объект в навигаторе");
}
init().catch((e) => notice(e.message));
