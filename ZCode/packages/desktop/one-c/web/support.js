window.supportEditor = (() => {
  const dialog = $("supportDialog"), list = $("supportRows");
  const search = $("supportSearch"), filter = $("supportFilter"), batch = $("supportBatch");
  const labels = [tr("Не редактируется"), tr("Редактируется с сохранением поддержки"), tr("Без поддержки")];
  const padlock = `<g class="padlock">
    <path d="M12.5 11V9a2.5 2.5 0 0 1 5 0v2" stroke="var(--bg)" stroke-width="3.6"/>
    <path d="M12.5 11V9a2.5 2.5 0 0 1 5 0v2" stroke="var(--lock)" stroke-width="1.8"/>
    <rect x="10.5" y="10.5" width="9" height="8" rx="1.8" fill="var(--lock)" stroke="var(--bg)"/>
    <path d="M15 13.5v2" stroke="var(--bg)" stroke-width="1.7"/>
  </g>`;
  const cubes = labels.map((text, mode) => `<svg class="supportIcon rule${mode}" role="img"
      aria-label="${text}" viewBox="0 0 20 20">
    <path fill="var(--top-face)" d="M10 1 18 5v10l-8 4-8-4V5Z"/>
    <path fill="var(--left-face)" d="M2 5 10 9v10l-8-4Z"/>
    <path fill="var(--right-face)" d="M18 5 10 9v10l8-4Z"/>
    <path d="M2 5 10 9l8-4M10 9v10" stroke="#fff" opacity=".45"/>
    <path d="M10 1 18 5v10l-8 4-8-4V5Z" stroke="var(--edge)"/>
    ${mode === 0 ? padlock : ""}
  </svg>`);
  const supplier = {0:tr("Изменения разрешены"), 1:tr("Изменения не рекомендуются"),
    2:tr("Изменения запрещены"), "-1":tr("По умолчанию не включается")};
  const label = mode => labels[mode] || "";
  const badge = mode => cubes[mode] || "";
  const count = n => n.toLocaleString(document.documentElement.lang);
  const pageSize = 100;
  let delivery, target, rows, groups, shown, matching, page, saving, timer, history, pending;
  const dirty = () => dialog.open && (saving || !!pending?.size);
  const note = text => { $("supportNote").textContent = text; };
  function init(data) {
    delivery = data.delivery;
    $("config").title = tr("Свойства конфигурации · {value}", { value: (label(data.support)) + "" });
  }

  function makeGroup(key, title, parent, row) {
    const group = {key, title, parent, row, children:[], expanded:false};
    groups.set(key,group);
    parent?.children.push(group);
    return group;
  }
  function build(data) {
    groups = new Map();
    const root = makeGroup("", "", null);
    rows = data.rows.map(([uid,name,original,policy,parentId]) => {
      const parts = name.split(".");
      const path = parts.map((s,i) => i%2 ? s : data.labels[s] || s).join(" › ") || uid;
      return {uid, name, path, original, mode:original, policy, parentId,
        key:normalized([path,name,uid,parentId].filter(Boolean).join(" "))};
    });
    for (const r of rows) {
      const parts = r.name.split(".");
      let parent = root;
      if (!r.name.startsWith("Configuration.")) {
        for (let i=0; i<parts.length-1; i++) {
          const key = parts.slice(0,i+1).join(".");
          parent = groups.get(key) || makeGroup(key, i%2 ? parts[i] : data.labels[parts[i]] || parts[i],parent);
        }
      }
      const key = r.name || r.uid;
      const item = groups.get(key) || makeGroup(key,parts.at(-1) || r.uid,parent);
      item.row = r;
      r.item = item;
    }
    root.children.sort((a,b) => Number(!a.row)-Number(!b.row) || a.title.localeCompare(b.title,"ru"));
    for (const group of groups.values()) {
      if (group.children.length > 1 && group !== root)
        group.children.sort((a,b) => a.title.localeCompare(b.title,"ru"));
    }
  }
  function effective(r, snapshot=delivery) {
    return snapshot.locked || r.policy === 2 ? 0 : r.mode;
  }
  function lockedOwner(r) {
    if (!r || !effective(r)) return;
    let item = r.item;
    while (item?.parent && !["Form","Template","Subsystem","Command"].includes(item.parent.key.split(".").at(-1))) {
      item = item.parent.parent;
      if (!item?.row) break;
      if (!effective(item.row)) return item.row;
    }
  }
  function descendants(item, out=[]) {
    if (item.row) out.push(item.row);
    for (const child of item.children) descendants(child,out);
    return out;
  }
  function set(r,mode) {
    r.mode = mode;
    if (mode === r.original) pending.delete(r.uid);
    else pending.set(r.uid,mode);
  }
  function change(targets, mode) {
    if (delivery.locked) return;
    const previous = [];
    for (const r of targets) {
      if (r.policy === null || r.policy === 2 || r.mode === mode) continue;
      previous.push([r,r.mode]);
      set(r,mode);
    }
    if (previous.length) history.push(previous);
    refresh();
    note(tr("Изменено правил за действие · {value}{value2}",
      { value: (count(previous.length)) + "", value2: (targets.length > previous.length ? tr(". Остальные уже совпадают или недоступны.") : "") + "" }));
  }
  function options(select, current, placeholder) {
    if (placeholder) select.add(new Option(placeholder,""));
    labels.forEach((text,i) => select.add(new Option(text,String(i))));
    select.value = current;
  }
  function line({item,depth,flat}) {
    const r = item.row, el = document.createElement("div");
    const branch = !flat && item.children.length;
    el.className = "supportLine" + (r && pending.has(r.uid) ? " edited" : "");
    const title = document.createElement("button");
    title.style.paddingLeft = (depth * 15 + 6) + "px";
    title.title = r ? r.path + "\n" + r.uid : item.title;
    if (r?.parentId) title.title += tr("\nUUID поставщика · {parentId}", { parentId: (r.parentId) + "" });
    if (branch) {
      title.innerHTML = icon(item.expanded ? "chevron-down" : "chevron-right");
      title.setAttribute("aria-expanded",String(item.expanded));
      title.onclick = () => {item.expanded = !item.expanded; refresh();};
    } else {
      title.className = "leaf";
      title.onclick = () => el.querySelector("select").focus();
    }
    const owner = lockedOwner(r);
    const parts = item.key.split(".");
    const kind = parts.at(parts.length % 2 ? -1 : -2);
    title.insertAdjacentHTML("beforeend", nodeIcon(kind) +
      (r && projects.isConfiguration(configuration) ? badge(owner ? 0 : effective(r)) : ""));
    const span = document.createElement("span");
    span.textContent = flat ? r.path : item.title;
    title.append(span);
    const policy = document.createElement("span");
    policy.textContent = r ? supplier[r.policy] || tr("Нет в поставке") : "";
    if (r && r.policy !== 0) policy.className = "advisory";
    const choice = document.createElement("select");
    choice.setAttribute("aria-label",tr("Поддержка · {value}", { value: (r?.path || item.title) + "" }));
    choice.disabled = delivery.locked || r?.policy === 2 || r?.policy === null;
    options(choice,r ? String(r.mode) : "",r ? "" : tr("Для всей группы…"));
    if (r && r.mode !== effective(r)) choice.title = tr("Действует запрет изменения. Показано записанное правило объекта.");
    if (r && pending.has(r.uid)) choice.title = tr("Было · {value}", { value: (label(r.original)) + "" });
    if (owner) {
      const hint = tr("Правило вступит в силу после снятия замка с объекта «{path}»", { path: (owner.path) + "" });
      title.title += "\n"+hint;
      choice.title = hint;
      choice.onfocus = () => note(hint);
    }
    choice.onchange = () => {
      if (!choice.value) return;
      const targets = !r || $("supportChildren").checked ? descendants(item) : [r];
      change(targets,Number(choice.value));
    };
    el.append(title,policy,choice);
    return el;
  }
  function paintPage(reset) {
    page = Math.max(0,Math.min(page,Math.ceil(shown.length/pageSize)-1));
    const start = page * pageSize;
    const top = reset ? 0 : list.scrollTop;
    list.replaceChildren(...shown.slice(start,start+pageSize).map(line));
    if (!shown.length) list.textContent = tr("Объекты не найдены");
    list.scrollTop = top;
    $("supportPrev").disabled = !page;
    $("supportNext").disabled = start+pageSize >= shown.length;
    $("supportPage").textContent = shown.length ?
      tr("{value}–{value2} из {value3}", { value: (count(start+1)) + "", value2: (count(Math.min(shown.length,start+pageSize))) + "", value3: (count(shown.length)) + "" }) : "0";
  }
  function refresh(reset=false) {
    if (!rows) return;
    const q = normalized(search.value);
    const selected = filter.value;
    const counts = [0,0,0];
    matching = [];
    for (const r of rows) {
      const mode = r.mode;
      counts[mode]++;
      if ((!q || r.key.includes(q)) && (!selected ||
          (selected === "changed" ? pending.has(r.uid) : String(mode) === selected))) matching.push(r);
    }
    filter.replaceChildren(new Option(tr("Все правила · {value}", { value: (count(rows.length)) + "" }),""));
    labels.forEach((text,i) => filter.add(new Option(text+" · "+count(counts[i]),String(i))));
    filter.add(new Option(tr("Изменённые · {value}", { value: (count(pending.size)) + "" }),"changed"));
    filter.value = selected;
    shown = [];
    function visit(item,depth) {
      shown.push({item,depth});
      if (item.expanded) for (const child of item.children) visit(child,depth+1);
    }
    if (q || selected) shown = matching.map(r=>({item:r.item,flat:true,depth:0}));
    else for (const group of groups.get("").children) visit(group,0);
    if (reset) page=0;
    paintPage(reset);
    $("supportChanges").textContent = tr("Изменено · {value}", { value: (count(pending.size)) + "" });
    $("supportChanges").disabled = !pending.size;
    $("supportSave").disabled = !dirty() || saving;
    $("supportUndo").disabled = !history.length;
    $("supportReset").disabled = !dirty();
    batch.replaceChildren();
    options(batch,"",tr("Для всех найденных ({value})…", { value: (count(matching.length)) + "" }));
    batch.disabled = delivery.locked || !matching.length;
    $("supportChildren").disabled = delivery.locked;
    note(delivery.locked ? tr("Сейчас действует общий запрет. Правило для объектов поставки можно выбрать при включении изменений.") :
      tr("Правило конфигурации действует на её свойства и корневые модули. Замок объекта закрывает его реквизиты."));
  }
  function showSource(data) {
    const state = $("supportState"), source = $("supplierSource");
    const normal = data.fileState === "Normal";
    state.textContent = normal ? tr("Обычная конфигурация") : tr("Дистрибутив поставщика");
    if (data.locked) state.textContent += tr(" · Только чтение");
    $("supportEnable").hidden = !data.locked || $("supplierCompare").hidden;
    state.title = tr("{fileState} · UUID поставки {parentId}\nUUID версии {versionId}", { fileState: (data.fileState) + "", parentId: (data.parentId) + "", versionId: (data.versionId) + "" });
    source.hidden = false;
    source.classList.toggle("missing", data.storeMode === "File" && !data.sourceFound);
    if (data.storeMode === "Self") {
      source.textContent = tr("Self · Конфигурация сама служит источником поставки. Отдельного оригинала в файле правил нет.");
    } else {
      source.textContent = data.sourceFound ? tr("File · Найден файл поставщика") :
        tr("File · Файл поставщика не найден. Для сравнения выберите папку оригинала или коммит.");
      if (data.sourcePath) source.textContent += "  " + data.sourcePath;
    }
  }
  async function open(uid) {
    if (dialog.open) return;
    target=projects.forPath(configuration.path);
    pending=new Map();
    history=[];
    saving=false;
    search.value=filter.value="";
    $("supportChildren").checked=false;
    $("supportContent").hidden=true;
    $("supplierName").textContent=delivery.name || configuration.label;
    $("supplierInfo").textContent=[delivery.vendor,delivery.version].filter(Boolean).join(" · ");
    $("supplierSource").hidden=true;
    $("supportEnable").hidden=true;
    $("supplierCompare").hidden=projects.forPath(configuration.path)?.project.kind!=="configuration";
    $("supplierCompare").onclick=()=>{
      if (dirty()) return note(tr("Сначала сохраните или сбросьте изменения правил поддержки."));
      dialog.close();
      projects.compareSupplier();
    };
    $("supportState").textContent="";
    for (const id of ["supportSave","supportUndo","supportReset","supportChanges"]) $(id).disabled=true;
    $("supportChanges").textContent="";
    dialog.showModal();
    if (!delivery.present) {
      note(delivery.error || tr("В выгрузке нет поставки. Объекты редактируются без поддержки."));
      return;
    }
    note(tr("Чтение правил поддержки…"));
    const request=pending;
    try {
      const data=await api("support",configuration.path);
      if (!dialog.open || request!==pending) return;
      if (data.revision!==delivery.revision) throw Error(tr("Правила изменились. Перечитайте выгрузку."));
      build(data);
      if (uid) search.value=uid;
      showSource(data);
      $("supportContent").hidden=false;
      refresh(true);
      search.focus();
      search.select();
    } catch(e) { if (request===pending) note(e.message); }
  }
  $("supportUndo").onclick=()=>{
    const last=history.pop();
    for (const [r,mode] of last) set(r,mode);
    refresh();
  };
  $("supportReset").onclick=()=>{
    for (const r of rows) r.mode=r.original;
    pending.clear();
    history=[];
    filter.value="";
    refresh(true);
  };
  $("supportChanges").onclick=()=>{
    filter.value="changed";
    search.value="";
    refresh(true);
  };
  batch.onchange=async()=>{
    if (!batch.value) return;
    const found=matching, mode=+batch.value;
    const accepted=await ask(tr("Применить «{value}» ко всем найденным объектам ({value2}), включая другие страницы?", { value: (label(mode)) + "", value2: (count(found.length)) + "" }),
      {title:tr("Правила поддержки"),yes:tr("Применить")});
    // The window may have been closed or the list rebuilt while the question was open.
    if (accepted && dialog.open && matching===found) change(found,mode);
    batch.value="";
  };
  search.oninput=()=>{
    clearTimeout(timer);
    batch.disabled=true;
    timer=setTimeout(()=>refresh(true),160);
  };
  filter.onchange=()=>refresh(true);
  $("supportPrev").onclick=()=>{page--;paintPage(true);};
  $("supportNext").onclick=()=>{page++;paintPage(true);};
  async function cancel() {
    if (saving) return;
    if (dirty()) {
      const opened=rows;
      const accepted=await ask(tr("Сбросить несохранённые правила поддержки?"),
        {title:tr("Поддержка конфигурации"),yes:tr("Сбросить"),danger:true});
      if (!accepted || saving || rows!==opened) return;
    }
    dialog.close();
  }
  $("supportClose").onclick=$("supportCancel").onclick=cancel;
  dialog.oncancel=e=>{e.preventDefault();void cancel();};
  dialog.onclose=()=>{
    // The event comes later than the closing: the window may be open again by now.
    if (dialog.open) return;
    clearTimeout(timer);
    target=rows=groups=shown=matching=history=pending=null;
    list.replaceChildren();
  };
  function applyRules(project, snapshot, editableModes) {
    // 读端已校验原版本并原子写入整个批次。只更新权限，重载页面会丢失未保存的文档和撤销栈。
    const modes=new Map();
    // 启用编辑后，不能复用旧的可编辑规则。服务端只返回解锁项，其他已映射对象仍为只读。
    for (const r of rows) if (r.policy !== null)
      modes.set(r.uid,editableModes ? editableModes[r.uid] ?? 0 : effective(r,snapshot));
    const mode=uid=>uid ? modes.get(uid) ?? 2 : 0;
    const inline=(uid,parent)=>parent && (modes.get(uid) ?? parent);
    function updateTree(nodes,parent) {
      for (const n of nodes) {
        if (n.kind!=="group") {
          // 独立描述文件（例如表单）有自己的规则，内嵌字段受父节点限制，模块随所属对象。
          n.support=documentKinds.includes(n.kind) ? parent :
            n.owner ? inline(n.supportId,parent) : mode(n.supportId);
        }
        if (n.children) updateTree(n.children,n.support ?? parent);
      }
    }
    const {cfg,data,schema}=project;
    data.delivery=snapshot;
    cfg.support=data.support=schema.support=mode(cfg.supportId);
    updateTree(project.children,cfg.support);
    if (configuration===cfg) init(data);

    const seen=new Set();
    function updateDocument(doc,permission) {
      if (!doc || seen.has(doc)) return;
      seen.add(doc);
      doc.support=permission;
      const parents=new Map();
      for (const n of doc.nodes) {
        n.support=inline(n.supportId,parents.get(n.parent) ?? permission);
        parents.set(n.id,n.support);
      }
      if (doc.draftChildren) updateTree(doc.draftChildren,permission);
    }
    window.bslDiagnostics?.forgetProject(project.workspaceId,true);
    for (const t of tabs) {
      if (t.n.workspaceId!==project.workspaceId || !t.ready) continue;
      const previous=t.support;
      t.support=mode(t.supportId ?? t.n.supportId);
      if (t.doc) {
        updateDocument(t.doc,t.support);
        // 结构撤销会恢复原来的节点及树快照，不能同时恢复旧权限。
        for (const change of [...t.history,...t.redo]) if (change.structure) {
          updateDocument(change.before.doc,t.support);
          updateDocument(change.after.doc,t.support);
        }
      }
      if (!!previous!==!!t.support) {
        if (t.mode==="bsl") bslContext.attach(t);
        if (t.mode==="dcs") dcsEditor.refreshSupport(t);
      }
    }
    paint();
    tabBar.refreshSigns(project);
    if (active?.ready && active.n.workspaceId===project.workspaceId) refreshDocumentAccess(active);
  }
  $("supportSave").onclick=()=>submit(false);
  $("supportEnable").onclick=()=>submit(true);
  async function submit(enable) {
    if (saving || !rows || (enable ? !delivery.locked : delivery.locked || !dirty())) return;
    const project=target, opened=rows, revision=delivery.revision;
    const moved=()=>project.cfg!==configuration || projects.forPath(project.cfg.path)!==project;
    const changed=tr("Проект изменился. Откройте правила поддержки заново.");
    if (moved()) return note(changed);
    const unsupported=enable ? 0 : rows.filter(r=>r.original!==2 && r.mode===2).length;
    const self=delivery.storeMode==="Self";
    const question=enable ?
      tr(
        "Включить возможность изменения «{name}» с сохранением поддержки?\n\n{value}\nКорень конфигурации и его модули откроются для правки. Для остальных объектов поставки выберите правило ниже. Позже его можно сменить в этом же окне.\nЕсли разрешить редактирование, откроются и объекты с пометкой \"Изменения не рекомендуются\". Запреты поставщика сохранятся.\nРабочая база останется без изменений. Для большой конфигурации потребуется время и свободное место на диске.",
        { name: (delivery.name) + "",
          value: (self ? tr("1С сохранит текущую выгрузку как поставку в Ext/ParentConfigurations/{name}.cf. Убедитесь, что в выгрузке нет сторонних правок.", { name: (delivery.name) + "" }) :
        tr("1С проверит приложенный файл поставщика.")) + "" }
      ) :
      tr("Записать правила в Ext/ParentConfigurations.bin? Изменено объектов — {value}. Без поддержки станут — {value2}. Режим и источник поставки сохранятся.",
        { value: (count(pending.size)) + "", value2: (count(unsupported)) + "" });
    const accepted=await ask(tr("{question}\n\nКопия правил сохранится в архиве поддержки рабочей области. Дерево обновится автоматически. Черновики останутся во вкладках.", { question: (question) + "" }),
      {title:tr("Поддержка конфигурации"),yes:enable ? tr("Включить изменения") : tr("Записать правила"),danger:unsupported>0,
        ...(enable && {choice:{label:tr("Остальные объекты поставки"),
          options:[tr("Не редактируются"),tr("Редактируются с сохранением поддержки")]}})});
    // Polling went on while the question was open: write only what it described.
    if (!accepted || saving || rows!==opened) return;
    if (moved() || delivery.revision!==revision) return note(changed);
    clearTimeout(timer);
    saving=true;
    dialog.inert=true;
    const enableButton=$("supportEnable"), caption=enableButton.textContent;
    const started=performance.now();
    function elapsed() {
      const seconds=Math.floor((performance.now()-started)/1000);
      enableButton.textContent=tr("Выполняется · {value}:{value2}", { value: (Math.floor(seconds/60)) + "", value2: (String(seconds%60).padStart(2,"0")) + "" });
    }
    if (enable) {
      elapsed();
      timer=setInterval(elapsed,1000);
    }
    note(enable ? (self ? tr("1С создаёт и проверяет файл поставщика во временной базе. Дождитесь завершения…") :
      tr("1С проверяет файл поставщика во временной базе…")) : tr("Проверка и запись правил…"));
    let result;
    try {
      // 等待本项目已发出的文档请求，避免旧响应覆盖刚更新的权限。
      await Promise.allSettled(tabs.filter(t=>t.n.workspaceId===project.workspaceId)
        .flatMap(t=>[t.loading,t.previewing,t.saving]));
      const response=await fetch("/api/support",{method:"POST",
        headers:{"Content-Type":"application/json","X-1C-Editor":"1"},
        body:JSON.stringify({path:project.cfg.path,revision,
          ...(enable ? {action:"enableEditing",objects:Number(accepted)} : {changes:Object.fromEntries(pending)})})});
      result=await response.json();
      if (!response.ok) throw Error(result.error);
    } catch(e) {
      note(e.message);
      return;
    } finally {
      saving=false;
      dialog.inert=false;
      clearInterval(timer);
      enableButton.textContent=caption;
    }
    const {backup,editableModes,...snapshot}=result;
    try {
      if (projects.forPath(project.cfg.path)===project) applyRules(project,snapshot,editableModes);
      status(tr("{value} · Резервная копия {backup}",
        { value: (!enable ? tr("Правила сохранены") : accepted==="1" ? tr("Объекты поставки редактируются с сохранением поддержки") :
        tr("Открыт только корень конфигурации. Правила других объектов меняются в окне \"Поддержка\"")) + "", backup: (backup) + "" }));
    } catch(e) {
      status(tr("Правила сохранены, но не удалось обновить интерфейс. {message}", { message: (e.message) + "" }),true);
    } finally {
      dialog.close();
    }
  }
  // 合并文件后仍需恢复标签页。仅修改支持规则不触发页面导航。
  const restoreKey="oneC.support.tabs";
  async function restore(snapshot) {
    if (!snapshot) {
      const saved=sessionStorage.getItem(restoreKey);
      if (!saved) return false;
      sessionStorage.removeItem(restoreKey);
      snapshot=JSON.parse(saved);
    }
    const {views,backup,message}=snapshot;
    let current;
    for (const v of views) {
      const t=await tabBar.resolve(v);
      if (!t) continue;
      t.ref=v.ref;
      if (v.module) ownerTab(t).lastView=t;
      if (v.pinned) ownerTab(t).pinned=true;
      if (v.active) current=t;
    }
    if (!tabs.length) {
      if (message) status(message);
      return false;
    }
    if (!active) await activate(current || tabs[0],true);
    else {
      drawTabs();
      tabBar.persist();
    }
    if (message || backup) status(message || tr("Правила сохранены · Резервная копия {backup}", { backup: (backup) + "" }));
    return true;
  }
  const blocked = () => delivery?.locked || !!delivery?.error;
  return {init,label,badge,open,dirty,restore,blocked};
})();
