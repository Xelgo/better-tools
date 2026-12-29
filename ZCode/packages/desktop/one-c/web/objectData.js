// The two metadata trees use the same node identities, draft and inspector as the navigator.
(() => {
  const left = $("outline"), right = $("standardTree"), common = $("commonList");
  const panel = $("objectOtherFields"), area = $("structure");
  const sort = $("sortFields");
  const collator = new Intl.Collator("ru", {numeric:true, sensitivity:"base"});
  const useNames = {Use:tr("Использовать"), DontUse:tr("Не использовать"), Auto:tr("Авто")};
  const standardNames = {LineNumber:"НомерСтроки", DeletionMark:"ПометкаУдаления",
    Posted:"Проведен", IsFolder:"ЭтоГруппа", Predefined:"Предопределенный",
    PredefinedDataName:"ИмяПредопределенныхДанных", RecordType:"ВидДвижения",
    BusinessProcess:"БизнесПроцесс"};
  const label = n => standardNames[n.sourceName] || n.name;
  const standard = n => n.kind === "StandardAttribute";

  window.setObjectDataMode = enabled => {
    area.classList.toggle("objectData", enabled);
    panel.hidden = $("fieldsDivider").hidden = sort.hidden = !enabled;
    $("filterOutline").placeholder = enabled ? tr("Поиск") : tr("Найти в составе");
    $("foldOutline").title = enabled ? tr("Свернуть или развернуть группы") : tr("Свернуть группы");
    if (!enabled) {
      right.replaceChildren();
      common.replaceChildren();
      common.removeAttribute("data-owner");
      left.onkeydown = null;
      left.oncontextmenu = null;
    }
  };

  function commonRows(t) {
    const q = normalized(t.outlineQuery);
    const data = t.commonFields;
    if (!data) return;
    const visible = data.filter(row => !q || normalized([row.name, row.synonym, row.dataType,
      row.condition, useNames[row.use]].join(" ")).includes(q));
    if (t.fieldsAlphabetical) visible.sort((a,b) => collator.compare(a.name,b.name));
    const scroll = common.scrollTop, offset = common.scrollLeft;
    common.innerHTML = `<table><thead><tr><th title="${esc(tr("Общий реквизит"))}">${esc(tr("Общий реквизит"))}</th><th title="${esc(tr("Использование"))}">${esc(tr("Использование"))}</th>` +
      `<th title="${esc(tr("Условное разделение"))}">${esc(tr("Условное разделение"))}</th></tr></thead><tbody>` + visible.map(row => {
        const usage = row.error || useNames[row.use] || row.use;
        const hint = [row.name,row.synonym,row.dataType].filter(Boolean).join("\n");
        const auto = row.use === "Auto" && row.autoUse ? " · " + (useNames[row.autoUse] || row.autoUse) : "";
        const name = row.path ? '<button title="' + esc(hint) + '" data-path="' + esc(row.path) + '">' +
          nodeIcon("CommonAttribute") + '<span>' + esc(row.name) + '</span></button>' : esc(row.name);
        return '<tr><td>' + name + '</td><td title="' + esc(usage+auto) + '">' +
          esc(usage) + '</td><td title="' + esc(row.condition) + '">' + esc(row.condition) + '</td></tr>';
      }).join("") + '</tbody></table>' + (visible.length ? "" :
        '<p>' + (data.length ? tr("Нет совпадений") : tr("Нет общих реквизитов")) + '</p>');
    columnWidths.table(common);
    common.scrollTop = scroll;
    common.scrollLeft = offset;
  }
  common.onclick = e => {
    const path = e.target.closest("[data-path]")?.dataset.path;
    if (path) window.openReference(path).catch(err => status(err.message,true));
  };
  function loadCommon(t) {
    if (common.dataset.owner === t.key) {
      commonRows(t);
      return;
    }
    common.dataset.owner = t.key;
    const loading = document.createElement("p");
    loading.textContent = tr("Загрузка…");
    common.replaceChildren(loading);
    t.commonFields = null;
    api("common-attributes",t.path).then(rows => {
      if (active !== t || !loading.isConnected) return;
      t.commonFields = rows;
      commonRows(t);
    }).catch(err => {
      if (loading.isConnected) loading.textContent = err.message;
    });
  }

  function showParts(t) {
    for (const name of ["standard","common"]) {
      const hidden = !!t[name+"Hidden"];
      $(name+"Toggle").setAttribute("aria-expanded",String(!hidden));
      $(name+"Area").classList.toggle("folded",hidden);
    }
    $("commonDivider").hidden = !!(t.standardHidden || t.commonHidden);
  }
  for (const name of ["standard","common"]) {
    $(name+"Toggle").onclick = () => {
      active[name+"Hidden"] = !active[name+"Hidden"];
      if (active[name+"Hidden"]) active[name==="standard" ? "commonHidden" : "standardHidden"] = false;
      showParts(active);
    };
  }

  sort.onclick = () => {
    active.fieldsAlphabetical = !active.fieldsAlphabetical;
    paintOutline(active,true);
  };
  window.toggleDataGroups = t => {
    const collapse = [...left.querySelectorAll("[data-group]")].some(b => b.ariaExpanded==="true");
    for (const b of left.querySelectorAll("[data-group]")) t.fieldOpen.set(b.dataset.group,!collapse);
    paintOutline(t);
  };

  function bindTree(host,t) {
    const source = e => {
      const button = e.target.closest("button");
      const ref = button?.dataset.ref;
      if (ref) return walkTree(t.n.children || [], n => n.ref === ref);
      const type = metadataTools.groups(t.n.kind).get(button?.dataset.group?.slice(4));
      if (type && host === left) return {kind:"group", type, parent:t.n};
    };
    host.oncontextmenu = e => {
      const n = source(e);
      projects.borrowMenu(e, n, () => {
        if (!n.ref) return;
        if (!memberClipboard.picked(n)) memberClipboard.pick(e,n);
        selectItem(t, n.ref);
      }, memberClipboard.actions(n,t));
    };
    host.onclick = e => {
      const btn = e.target.closest("button");
      if (!btn) return;
      const {group,ref,add,parent} = btn.dataset;
      if (add) {
        if (parent) selectItem(t,parent);
        metadataTools.add(t,add);
        return;
      }
      if (group) {
        t.fieldOpen.set(group,btn.ariaExpanded !== "true");
        paintOutline(t);
        host.querySelector('[data-group="'+ CSS.escape(group) +'"]')?.focus({preventScroll:true});
      } else if (ref) {
        // 首次单击会重建树行，第二次 click 的 detail 仍保留系统双击计数。
        if (e.detail === 2 && metadataTools.editableType(t, t.byId.get(ref))) {
          metadataTools.changeType(t, t.byId.get(ref));
          return;
        }
        const branch = btn.parentElement.querySelector("[data-group]");
        if (branch) t.fieldOpen.set(branch.dataset.group,true);
        const target = memberClipboard.pick(e,source(e));
        selectItem(t,target?.ref || ref);
        memberClipboard.focusRow(t,host);
      }
    };
    host.onkeydown = e => {
      const n = source(e);
      if (memberClipboard.key(e,n,t) || projects.borrowShortcut(e,n)) return;
      const row = e.target.closest(".fieldLine");
      if (!row) return;
      const twist = row.querySelector("[data-group]");
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        if (twist && (twist.ariaExpanded === "true") === (e.key === "ArrowLeft")) twist.click();
      } else if (e.key === "ArrowUp" || e.key === "ArrowDown") {
        const next = e.key === "ArrowUp" ? row.previousElementSibling : row.nextElementSibling;
        (next?.querySelector("[data-ref]") || next?.querySelector("button"))?.focus();
      } else return;
      e.preventDefault();
    };
  }

  function paintTree(t,groups,lineage,focus,isStandard) {
    const host = isStandard ? right : left, root = t.doc.nodes[0];
    const prefix = isStandard ? "standard:" : "own:";
    const origins = new Map();
    if (!isStandard) {
      walkTree(t.n.children || [], child => {
        if (child.owner === t.path && child.ref) origins.set(child.ref, child);
      });
    }
    const q = normalized(t.outlineQuery);
    const lines = [];
    const arrow = expanded => icon(expanded ? "chevron-down" : "chevron-right");
    const open = (key,defaultOpen) => !!q || (t.fieldOpen.get(prefix+key) ?? defaultOpen);
    const match = n => !q || normalized([label(n), n.name, n.sourceName,
      ...n.props.filter(p => p.key==="Synonym" || p.key==="Type").map(p => valueOfProp(t,p))
    ].join(" ")).includes(q);
    function sorted(items) {
      if (t.fieldsAlphabetical) return items.slice().sort((a,b) => collator.compare(label(a),label(b)));
      return items;
    }
    function children(n) {
      return [...(groups.get(n.id)?.values() || [])].flat().filter(c => standard(c) === isStandard);
    }
    function node(n,level,all) {
      const nested = sorted(children(n));
      const includeAll = all || match(n);
      if (!includeAll && !nested.some(match)) return;
      const expanded = open(n.id,false);
      const id = esc(n.id);
      const toggle = nested.length ? '<button class="fieldArrow" aria-label="'+esc(label(n))+
        '" data-group="'+prefix+id+'" aria-expanded="'+expanded+'">'+arrow(expanded)+'</button>' : '<i></i>';
      const selected = n.id === t.ref || memberClipboard.picked(origins.get(n.id));
      const modified = n.id in t.orders || n.props.some(p => p.id in t.changes);
      const hint = [label(n),...n.props.filter(p=>p.key==="Type" || p.key==="Synonym")
        .map(p=>valueOfProp(t,p))].filter(Boolean).join("\n");
      lines.push('<div class="fieldLine" style="--indent:'+level+'">'+toggle+
        '<button class="part'+(selected?' picked':'')+(modified?' modified':'')+'" title="'+esc(hint)+
        '" data-ref="'+id+'">'+projects.metadataIcon(origins.get(n.id), n)+
        (projects.isConfiguration(t.n) ? supportEditor.badge(n.support) : '')+'<span>'+esc(label(n))+'</span></button>'+
        (!isStandard && n.kind==="TabularSection" ? metadataTools.addButton("ColumnAttribute",id) : "")+'</div>');
      if (expanded) for (const child of nested) node(child,level+1,includeAll);
    }
    const rootGroups = groups.get(root.id) || new Map();
    const available=metadataTools.groups(root.kind);
    const titles = isStandard ? [tr.mark("Стандартные реквизиты")] :
      [...new Set([...available.keys(),...rootGroups.keys()])].filter(g=>!["Стандартные реквизиты","Табличные части"].includes(g));
    if (rootGroups.has("Табличные части") || available.has("Табличные части")) titles.push("Табличные части");
    for (const title of titles) {
      const tables = title === "Табличные части";
      const items = rootGroups.get(title) || [];
      const all = !q || normalized(title).includes(q) || normalized(tr(title)).includes(q);
      if (!all && !items.some(n=>match(n) || children(n).some(match))) continue;
      if (focus && standard(t.byId.get(t.ref)) === isStandard && items.some(n=>lineage.has(n.id))) {
        t.fieldOpen.set(prefix+title,true);
        for (const n of items) if (lineage.has(n.id) && n.id !== t.ref) t.fieldOpen.set(prefix+n.id,true);
      }
      const expanded = open(title,true);
      lines.push('<div class="fieldLine fieldGroup"><button data-group="'+prefix+esc(title)+
        '" aria-expanded="'+expanded+'">'+arrow(expanded)+
        nodeIcon(available.get(title) || items[0]?.kind || (isStandard ? "StandardAttribute" : "group"))+'<span>'+esc(tr(title))+'</span></button>'+
        (isStandard ? "" : metadataTools.addButton(available.get(title)))+'</div>');
      if (!expanded) continue;
      const list = isStandard && !tables && !t.fieldsAlphabetical ? items.slice().reverse() : sorted(items);
      for (const n of list) node(n,1,all);
      if (!items.length) lines.push(`<div class="fieldEmpty">${esc(tr("Нет элементов"))}</div>`);
    }
    const scroll = host.scrollTop;
    host.innerHTML = lines.join("") || `<p>${esc(tr("Нет совпадений"))}</p>`;
    host.scrollTop = scroll;
    bindTree(host,t);
    if (focus && standard(t.byId.get(t.ref)) === isStandard)
      host.querySelector(".picked")?.scrollIntoView({block:"nearest",inline:"nearest"});
  }

  window.paintObjectData = (t,groups,lineage,focus) => {
    t.fieldOpen ??= new Map();
    if (focus && standard(t.byId.get(t.ref))) t.standardHidden = false;
    $("outlineTitle").textContent = tr("Реквизиты");
    sort.setAttribute("aria-pressed",String(!!t.fieldsAlphabetical));
    sort.title = t.fieldsAlphabetical ? tr("В порядке конфигурации") : tr("По алфавиту");
    if (t.fieldsAlphabetical || normalized(t.outlineQuery)) $("moveUp").disabled = $("moveDown").disabled = true;
    showParts(t);
    paintTree(t,groups,lineage,focus,false);
    paintTree(t,groups,lineage,focus,true);
    loadCommon(t);
  };
})();
