window.xdtoEditor = (() => {
  const host = $("xdto");
  const sections = {
    import: tr("Директивы импорта"), property: tr("Свойства"), valueType: tr("Типы значений"), objectType: tr("Типы объектов"),
  };
  const titles = {
    package: tr("Пакет"), import: tr("Директива импорта"), property: tr("Свойство"), valueType: tr("Тип значения"),
    objectType: tr("Тип объекта"), enumeration: tr("Значение перечисления"), pattern: tr("Шаблон"),
  };
  const keys = {
    package: "targetNamespace elementFormQualified attributeFormQualified",
    import: "namespace",
    property: "name ref type lowerBound upperBound nillable fixed default form localName qualified",
    valueType: "name base variety itemType memberTypes length minLength maxLength whiteSpace minInclusive minExclusive maxInclusive maxExclusive totalDigits fractionDigits",
    objectType: "name base open abstract mixed ordered sequenced",
    enumeration: "value", pattern: "value",
  };
  const labels = {
    name: tr("Имя"), namespace: tr("Пространство имён"), targetNamespace: tr("Пространство имён"),
    elementFormQualified: tr("Квалифицированные элементы"), attributeFormQualified: tr("Квалифицированные атрибуты"),
    ref: tr("Ссылка"), type: tr("Тип"), lowerBound: tr("Минимальное количество"), upperBound: tr("Максимальное количество"),
    nillable: tr("Возможно пустое"), fixed: tr("Фиксированное"), default: tr("По умолчанию"), form: tr("Форма"),
    localName: tr("Локальное имя"), qualified: tr("Квалифицированное"), base: tr("Базовый тип"), variety: tr("Вариант"),
    itemType: tr("Тип элемента"), memberTypes: tr("Типы объединения"), length: tr("Длина"), minLength: tr("Минимальная длина"),
    maxLength: tr("Максимальная длина"), whiteSpace: tr("Пробельные символы"), minInclusive: tr("Минимум включительно"),
    minExclusive: tr("Минимум исключительно"), maxInclusive: tr("Максимум включительно"), maxExclusive: tr("Максимум исключительно"),
    totalDigits: tr("Общее количество цифр"), fractionDigits: tr("Цифр дробной части"), open: tr("Открытый"),
    abstract: tr("Абстрактный"), mixed: tr("Смешанный"), ordered: tr("Упорядоченный"), sequenced: tr("Последовательный"), value: tr("Значение"),
  };
  const options = {
    form: {Element:tr("Элемент"), Attribute:tr("Атрибут"), Text:tr("Текст")},
    variety: {Atomic:tr("Атомарный"), List:tr("Список"), Union:tr("Объединение")},
    whiteSpace: {"":tr("По умолчанию"), preserve:tr("Сохранить"), replace:tr("Заменить"), collapse:tr("Свернуть")},
  };
  const flags = "elementFormQualified attributeFormQualified nillable fixed qualified open abstract mixed ordered sequenced".split(" ");
  const references = ["type", "base", "itemType", "ref"];
  const current = t => t.changes.tree || t.xdto;
  const title = n => n.values.name || n.values.namespace || n.values.ref || n.values.value || titles[n.kind];
  const editable = t => t === active && t.support && !t.saving;
  const node = (t, id = t.xSelection) => t.xNodes.get(id);
  const parent = (t, n) => node(t, t.xParents.get(n.id));
  const inline = (t,n) => ["valueType","objectType"].includes(n.kind) && parent(t,n)?.kind !== "package";
  const childrenOf = (n, k) => n.children.filter(c => c.kind === k);

  function index(t) {
    t.xNodes = new Map();
    t.xParents = new Map();
    function visit(n, p) {
      t.xNodes.set(n.id,n);
      t.xParents.set(n.id,p?.id ?? null);
      for (const c of n.children) visit(c,n);
    }
    visit(current(t));
  }
  function prepare(t, data) {
    const previous = t.xNodes ? [...t.xNodes.keys()].indexOf(t.xSelection) : 0;
    Object.assign(t,data,{changes:{}, history:[], redo:[], xIssues:null, xFold:new Set(), xQuery:"", xRequest:0, xNext:1});
    index(t);
    t.xSelection = [...t.xNodes.keys()][previous] || "0";
    if (t.xNodes.size > 600) {
      for (const n of t.xdto.children) if (n.children.length) t.xFold.add(n.id);
      for (let n = node(t); n; n = parent(t,n)) t.xFold.delete(n.id);
    }
  }
  const snapshot = t => ({changes:t.changes, selected:t.xSelection});
  function history(t, redo) {
    const stack = redo ? t.redo : t.history;
    if (!stack.length || !editable(t)) return;
    (redo ? t.history : t.redo).push(snapshot(t));
    const state = stack.pop();
    t.changes = state.changes;
    index(t);
    t.xIssues = null;
    t.xRequest++;
    select(t,state.selected);
    mark(t);
  }
  // 每次仅复制修改节点到根的路径，历史记录共享未修改的子树。
  function replace(t,n,next,selection,record=true) {
    if (!editable(t)) return;
    if (record) {
      t.history.push(snapshot(t));
      if (t.history.length > 150) t.history.shift();
    }
    t.redo = [];
    t.xIssues = null;
    t.xRequest++;
    const rename = parent(t,n) === current(t) && n.values.name && next.values.name &&
      n.values.name !== next.values.name && !current(t).children.some(c =>
        c !== n && (c.kind === "property") === (n.kind === "property") && c.values.name === n.values.name);
    const oldName = n.values.name, newName = next.values.name, property = n.kind === "property";
    for (let p = parent(t,n); p; p = parent(t,n)) {
      next = {...p,children:p.children.map(c => c === n ? next : c)};
      n = p;
    }
    function renameLinks(row) {
      const values = {...row.values};
      for (const key of property ? ["ref"] : ["base","type","itemType","memberTypes"]) {
        if (values[key]) values[key] = values[key].split(" ").map(v=>v===oldName?newName:v).join(" ");
      }
      return {...row,values,children:row.children.map(renameLinks)};
    }
    t.changes = {tree:rename ? renameLinks(next) : next};
    index(t);
    mark(t);
    if (selection != null) select(t,selection);
    else {
      tree(t);
      messages(t);
    }
  }
  function select(t,id) {
    t.xSelection = node(t,id) ? id : "0";
    t.xQuery = $("xdtoSearch").value = "";
    for (let n = node(t); n; n = parent(t,n)) {
      t.xFold.delete(n.id);
      t.xFold.delete("s"+n.kind);
    }
    tree(t);
    properties(t);
    messages(t);
    $("xdtoTree").querySelector(".chosen")?.scrollIntoView({block:"nearest"});
  }
  function siblings(t,n) {
    const p = parent(t,n);
    if (!p) return [];
    return p.kind === "package" ? childrenOf(p,n.kind) : p.children;
  }
  function move(t,delta) {
    const n = node(t), p = parent(t,n);
    if (!p || !editable(t)) return;
    const children = p.children.slice();
    const other = siblings(t,n);
    const i = children.indexOf(n);
    if (!delta) children.splice(i,1);
    else {
      const j = children.indexOf(other[other.indexOf(n)+delta]);
      if (j < 0) return;
      [children[i],children[j]] = [children[j],children[i]];
    }
    replace(t,p,{...p,children},delta ? n.id : p.id);
  }
  function add(t,kind,nested=false) {
    if (!editable(t)) return;
    let p = node(t);
    if (!nested) {
      if (kind === "property" && p.kind === "property") p = parent(t,p);
      if (kind !== "property" || p.kind !== "objectType") p = current(t);
    }
    const values = {};
    if (!nested && kind !== "import") {
      const names = new Set(p.children.map(c=>c.values.name));
      const prefix = {property:"Свойство",valueType:"ТипЗначения",objectType:"ТипОбъекта"}[kind];
      let i = 1;
      while (names.has(prefix+i)) i++;
      values.name = prefix+i;
    }
    if (kind === "valueType" || kind === "property") values[kind === "property" ? "type" : "base"] = "xs:string";
    if (kind === "import") values.namespace = "";
    const item = {id:"n"+t.xNext++,kind,values,children:[]};
    const next = {...p,values:{...p.values},children:[...p.children,item]};
    if (p.kind === "package") {
      const order = Object.keys(sections);
      next.children.sort((a,b)=>order.indexOf(a.kind)-order.indexOf(b.kind));
    }
    if (p.kind === "property") {
      delete next.values.type;
      delete next.values.ref;
    }
    if (p.kind === "valueType" && p.values.variety !== "Union") {
      delete next.values.base;
      delete next.values.itemType;
    }
    replace(t,p,next,item.id);
    $("xdtoProps").querySelector("input:not(:disabled)")?.select();
  }
  function tree(t) {
    const box = $("xdtoTree"), query = t.xQuery.toLowerCase();
    const bad = new Set(t.xIssues?.map(x=>x.id));
    const top = box.scrollTop;
    function line(id,kind,label,depth,expandable,group=false) {
      const folded = t.xFold.has(id) && !query;
      return '<div class="xdLine" style="--depth:'+depth+'">' +
        (expandable ? '<button data-fold="'+id+'" aria-label="'+(folded?tr("Развернуть"):tr("Свернуть"))+'">'+icon(folded?"chevron-right":"chevron-down")+'</button>' : "<i></i>") +
        '<button class="xdNode '+(group?"category ":"")+(id===t.xSelection?"chosen ":"")+(bad.has(id)?"bad":"")+'" '+
        (group?'data-fold="'+id+'"':'data-id="'+id+'"')+' title="'+esc(label)+'">'+nodeIcon("xd-" + kind)+
        '<span>'+esc(label)+'</span></button></div>';
    }
    function branch(n,depth,all=false) {
      const label = inline(t,n) ? tr("Определение типа · {value}", { value: (titles[n.kind]) + "" }) : title(n);
      const hit = all || [label,...Object.values(n.values)].join(" ").toLowerCase().includes(query);
      const nested = query || !t.xFold.has(n.id) ? n.children.map(c=>branch(c,depth+1,hit)).join("") : "";
      if (!hit && !nested) return "";
      return line(n.id,n.kind,label,depth,!!n.children.length) + nested;
    }
    const root = current(t);
    let html = line("0","package",tr("Пакет ({value})", { value: (root.values.targetNamespace || "…") + "" }),0,true);
    if (query || !t.xFold.has("0")) for (const [kind,label] of Object.entries(sections)) {
      const id = "s"+kind, list = childrenOf(root,kind);
      const rows = !query && t.xFold.has(id) ? "" : list.map(n=>branch(n,2)).join("");
      if (!query || rows) html += line(id,kind,label+" · "+list.length,1,true,true)+rows;
    }
    box.innerHTML = html;
    box.scrollTop = top;
    const n = node(t), list = siblings(t,n), pos = list.indexOf(n);
    $("xdtoUp").disabled = !t.support || pos <= 0;
    $("xdtoDown").disabled = !t.support || pos < 0 || pos === list.length-1;
    $("xdtoRemove").disabled = !t.support || !parent(t,n);
    $("xdtoAdd").disabled = !t.support;
  }
  function suggestions(t,ref) {
    const result = ref ? [] : t.builtins.map(v=>"xs:"+v);
    for (const c of current(t).children) {
      if (c.kind === "import") {
        const ns = c.values.namespace;
        const entries = t.imports[ns]?.[ref?"property":"type"] || {};
        for (const name of Object.keys(entries)) result.push("{"+ns+"}"+name);
      } else if ((c.kind === "property") === ref && c.values.name) result.push(c.values.name);
    }
    return result;
  }
  function properties(t) {
    const box = $("xdtoProps"), n = node(t), a = n.values;
    box.innerHTML = '<div class="xdHeading">'+nodeIcon("xd-" + n.kind)+'<b>'+esc(titles[n.kind])+'</b></div>';
    function list(id,items) {
      const data = document.createElement("datalist");
      data.id = id;
      for (const s of items) data.append(new Option(s,s));
      box.append(data);
    }
    if (n.kind === "import") list("xdNamespaces",t.namespaces);
    if (n.kind === "property" && parent(t,n)?.kind !== "package") list("xdRefs",suggestions(t,true));
    if (["property","objectType","valueType"].includes(n.kind)) list("xdTypes",suggestions(t,false));
    for (const key of keys[n.kind].split(" ")) {
      if (key === "name" && inline(t,n)) continue;
      if (key === "ref" && parent(t,n)?.kind === "package") continue;
      const label = document.createElement("label");
      label.innerHTML = "<span>"+labels[key]+"</span>";
      const opts = options[key] || (flags.includes(key) && {"":tr("Авто"),true:tr("Истина"),false:tr("Ложь")});
      const input = document.createElement(opts?"select":"input");
      input.dataset.key = key;
      input.disabled = !t.support || (n.kind==="property" && n.children.length && ["type","ref"].includes(key));
      if (opts) {
        for (const [v,s] of Object.entries(opts))
          input.add(new Option(v==="" && key!=="qualified" && flags.includes(key) ? tr("Авто ({value})", { value: (key==="ordered"?tr("Истина"):tr("Ложь")) + "" }) : s,v));
      } else {
        if (references.includes(key)) input.setAttribute("list",key==="ref"?"xdRefs":"xdTypes");
        if (key==="namespace") input.setAttribute("list","xdNamespaces");
        input.placeholder = {upperBound:tr("1 · без ограничения: −1"),lowerBound:"1",memberTypes:"xs:string xs:decimal",
          namespace:tr("Выберите или введите URI"),type:tr("Выберите тип"),ref:tr("Глобальное свойство")}[key] || "";
      }
      input.value = a[key] ?? (opts?Object.keys(opts)[0]:"");
      let first = true;
      input.onfocus = () => { first = true; };
      input.oninput = () => {
        // 名称输入中途可能为空或与别的类型重名，引用应始终按本次编辑前的树更新。
        if (key === "name" && !first && t.history.length) {
          t.changes = t.history.at(-1).changes;
          index(t);
        }
        const row = node(t,n.id);
        const values = {...row.values};
        if (input.value || key === "value") values[key] = input.value;
        else delete values[key];
        if (key === "ref" && input.value) delete values.type;
        if (key === "type" && input.value) delete values.ref;
        if (key === "variety") {
          for (const k of ["base","memberTypes","itemType"]) delete values[k];
          values[{Atomic:"base",List:"itemType",Union:"memberTypes"}[input.value]] = "xs:string";
        }
        replace(t,row,{...row,values},null,first || !!opts);
        first = false;
        if (key === "variety") properties(t);
        if (key==="ref" || key==="type") {
          const other = key==="ref"?"type":"ref";
          const counterpart = box.querySelector('[data-key="'+other+'"]');
          if (counterpart) counterpart.value = values[other] || "";
        }
      };
      if (key === "namespace") input.onchange = () => check(t,false,true);
      if (n.kind === "valueType" && ["base","itemType","memberTypes"].includes(key))
        input.disabled ||= key !== ({Atomic:"base",List:"itemType",Union:"memberTypes"}[a.variety||"Atomic"]);
      label.append(input);
      box.append(label);
    }
    function action(k,text) {
      const b = document.createElement("button");
      b.innerHTML = icon("plus")+text;
      b.disabled = !t.support;
      b.onclick = () => add(t,k,n.kind !== "objectType");
      box.append(b);
    }
    if (n.kind==="objectType") action("property",tr("Свойство"));
    if (n.kind==="property" && !n.children.length) {
      action("valueType",tr("Определение типа значения"));
      action("objectType",tr("Определение типа объекта"));
    }
    if (n.kind==="valueType") {
      if (a.variety === "Union" || !childrenOf(n,"valueType").length)
        action("valueType",tr("Вложенный тип значения"));
      action("enumeration",tr("Значение перечисления"));
      action("pattern",tr("Шаблон"));
    }
    box.scrollTop = 0;
  }
  function messages(t) {
    const box = $("xdtoIssues");
    box.replaceChildren();
    box.classList.toggle("errors",!!t.xIssues?.length);
    if (!t.xIssues) box.textContent = t.support ? tr("Проверка выполняется по текущим изменениям") : tr("Только чтение");
    else if (!t.xIssues.length) box.textContent = tr("Ошибок нет");
    else for (const issue of t.xIssues) {
      const b = document.createElement("button"), n = node(t,issue.id);
      b.textContent = (n ? title(n)+" · " : "")+issue.message;
      b.onclick = () => select(t,issue.id);
      box.append(b);
    }
  }
  async function check(t,exp=false,silent=false) {
    const request = ++t.xRequest, revision = t.revision;
    const stale = () => request !== t.xRequest || revision !== t.revision || active !== t;
    try {
      const result = await metadataTools.post("preview",{path:t.path,revision,changes:t.changes,export:exp});
      if (stale()) return;
      t.imports = result.imports;
      if (silent) {
        for (const [id,ref] of [["xdTypes",false],["xdRefs",true]]) {
          if ($(id)) $(id).replaceChildren(...suggestions(t,ref).map(s=>new Option(s,s)));
        }
        return;
      }
      t.xIssues = result.issues;
      tree(t);
      messages(t);
      if (!result.xsd) return;
      const link = document.createElement("a");
      link.href = URL.createObjectURL(new Blob([result.xsd],{type:"application/xml;charset=utf-8"}));
      link.download = t.n.parent.label+".xsd";
      link.click();
      status(tr("Экспорт XSD · {download}{value}", { download: (link.download) + "", value: (childrenOf(current(t),"import").length ?
        tr(" · Схемы импортированных пакетов выгружаются отдельно") : "") + "" }));
      setTimeout(()=>URL.revokeObjectURL(link.href),30000);
    } catch (e) {
      if (!stale() && !silent) {
        t.xIssues = [{id:"0",message:e.message}];
        messages(t);
      }
    }
  }
  function render(t) {
    host.inert = t.saving;
    host.innerHTML = '<div class="xdTools"><button id="xdtoAdd">'+icon("plus")+esc(tr('Добавить'))+icon("chevron-down")+'</button>'+
      '<div id="xdtoMenu" hidden></div>'+
      ["Remove","Up","Down"].map((key,i)=>'<button id="xdto'+key+'" title="'+esc([tr("Удалить"),tr("Вверх"),tr("Вниз")][i])+'">'+icon(["trash-2","arrow-up","arrow-down"][i])+'</button>').join("")+
      `<input id="xdtoSearch" type="search" placeholder="${esc(tr("Найти в пакете"))}" aria-label="${esc(tr("Поиск по пакету"))}">`+
      '<button id="xdtoCheck">'+icon("list-checks")+`${esc(tr("Проверить"))}</button>`+
      '<button id="xdtoExport">'+icon("download")+`${esc(tr("Экспорт схемы XSD"))}</button></div>`+
      '<div class="xdPanes"><div id="xdtoTree" tabindex="0"></div><div id="xdtoProps"></div></div>'+
      '<div id="xdtoIssues" role="status"></div>';
    const menu = $("xdtoMenu");
    for (const k of Object.keys(sections)) {
      const b = document.createElement("button");
      b.dataset.add = k;
      b.innerHTML = nodeIcon("xd-" + k)+esc(titles[k]);
      b.onclick = () => { menu.hidden=true; add(t,k); };
      menu.append(b);
    }
    $("xdtoAdd").onclick = () => { menu.hidden = !menu.hidden; };
    host.onpointerdown = e => { if (!e.target.closest("#xdtoAdd,#xdtoMenu")) menu.hidden=true; };
    host.onkeydown = e => {
      if (e.key==="Escape") menu.hidden = true;
      if (e.target.closest("input,select")) return;
      if (e.key==="Delete") move(t,0);
      if (e.key==="Insert") $("xdtoAdd").click();
    };
    $("xdtoTree").onclick = e => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.dataset.id) select(t,b.dataset.id);
      else {
        const id = b.dataset.fold;
        if (!t.xFold.delete(id)) t.xFold.add(id);
        tree(t);
      }
    };
    $("xdtoSearch").value = t.xQuery;
    $("xdtoSearch").oninput = e => { t.xQuery=e.target.value; tree(t); };
    $("xdtoUp").onclick = ()=>move(t,-1);
    $("xdtoDown").onclick = ()=>move(t,1);
    $("xdtoRemove").onclick = ()=>move(t,0);
    $("xdtoCheck").onclick = ()=>check(t);
    $("xdtoExport").onclick = ()=>check(t,true);
    tree(t);
    properties(t);
    messages(t);
  }
  async function saved(t) {
    const card = tabs.find(s => s.mode === "object" && s.n === t.n.parent);
    if (card && !card.dirty && !card.saving) {
      card.ready = false;
      if (active === card) await activate(card);
    }
    await refreshSourceTabs(t.n.parent.path);
  }
  function cardSaved(t, before, after) {
    // 两个草稿不能互相阻止保存。只推进刚保存的描述文件版本，保留包内容的冲突检测。
    const [descriptor, content] = t.revision.split(":");
    if (descriptor === before) t.revision = after + ":" + content;
  }
  return {prepare,render,history,saved,cardSaved};
})();
