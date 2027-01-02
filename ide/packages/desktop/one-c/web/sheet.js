// Spreadsheet coordinates are zero-based in Designer XML. The UI uses R1C1.
window.sheetEditor = (() => {
  const viewport=$("sheetViewport"), grid=$("sheetGrid"), field=$("sheetValue");
  const areaPicker=$("sheetArea"), zoom=$("sheetZoom"), search=$("sheetSearch");
  const rowKey=r=>"row:"+r, key=(r,c)=>r+":"+c;
  const verticals={Top:"Top",Middle:"Center",Bottom:"Bottom"};
  const buttonProps={Bold:"bold",Italic:"italic",Underline:"underline",Strikeout:"strikeout"};
  const aligns=["Left","Center","Right"];
  const row=(t,r)=>t.sheet.rows[r] || {grid:"",cells:{}};
  const columns=(t,r)=>t.sheet.grids[row(t,r).grid] || t.sheet.grids[""];
  const colKey=(r,c)=>"col:"+r+":"+c;
  function areas(t) {
    const items=t.sheet.areas.map(a=>({...a,...t.changes["area:"+a.index]})).filter(a=>!a.remove);
    for (const [id,v] of Object.entries(t.changes))
      if (id.startsWith("area:new")) items.push({index:id.slice(5),...v});
    return items;
  }
  const readOnly=t=>!t.support || !t.sheet.writable || t.saving;
  const address=(r,c)=>"R"+(r+1)+"C"+(c+1);
  const valid=t=>t?.mode==="sheet" && t.ready && active===t;
  function prepare(t,data) {
    t.sheet=data.sheet;
    t.support=data.support;
    t.supportId=data.supportId;
    t.revision=data.revision;
    t.changes={};
    t.history=[];
    t.redo=[];
    t.areaIndex=t.band=t.end=null;
    t.collapsed ??= new Set();
    t.object=null;
    t.nextArea=0;
    t.selection ??= {r:0,c:0};
    t.scale ??= "100";
    if (t.scale==="whole" || t.scale==="fit") trimView(t);
    t.scroll ??= [0,0];
    t.sheetQuery ??= "";
  }
  function remember(t) {
    const z=Number(grid.style.zoom) || 1;
    t.scroll=[viewport.scrollLeft/z,viewport.scrollTop/z];
    t.sheetQuery=search.value;
  }
  const {widthPx,heightPx,edges,format,model,display,width,geometry,element,box,color,paintCell,paintDrawings}=
    window.sheetLayout({row,columns,areas,key,rowKey});
  const view=window.sheetViewport({viewport,grid,row,columns,key,valid,element,box,
    geometry,paintCell,paintDrawings,readOnly,sync,remember});
  function trimView(t) {
    const s=t.sheet, used=extent(t,true);
    for (const [id,g] of Object.entries(s.grids))
      g.viewSize=Math.min(s.limits.columns,Math.max(1,g.size,used.widths.get(id))+2);
  }
  function scale(t) {
    // 固定 100% 会让窄模板留白。按实际可用空间计算比例，滚动坐标始终以未缩放的表格为准。
    viewport.dataset.scale=t.scale;
    const width=viewport.clientWidth, height=viewport.clientHeight;
    if (!width || !height) return;
    const used=extent(t,true);
    let fitWidth=0;
    for (const [gid,xs] of t.geometry.sizes) {
      const last=Math.min(xs.length-1,Math.max(1,used.widths.get(gid))+2);
      fitWidth=Math.max(fitWidth,xs[last]);
    }
    // Avoid rendering millions of cells when fitting a distant sparse edit.
    const byWidth=width/Math.max(1,fitWidth);
    if ((t.scale==="whole" || t.scale==="fit") && byWidth<.15 ||
        t.scale==="whole" && height/t.geometry.tops[used.height]<.15) {
      t.scale=zoom.value=viewport.dataset.scale="100";
      status(tr("Большой макет открыт в масштабе 100%"),true);
    }
    grid.style.width=(t.scale==="fit" || t.scale==="whole"?fitWidth:t.geometry.maxWidth)+"px";
    const last=t.scale==="whole"?Math.min(t.sheet.viewHeight,
      Math.max(extent(t,true).height+2,t.selection.r+1,(t.end?.r??0)+1)):t.sheet.viewHeight;
    const z=t.scale==="fit" ? byWidth : t.scale==="whole"
      ? Math.min(byWidth,height/t.geometry.tops[last]) : Number(t.scale)/100;
    grid.style.height=t.geometry.tops[last]+"px";
    grid.style.zoom=z;
    if (t.scale==="whole") viewport.scrollTo(0,0);
    else viewport.scrollTo(t.scroll[0]*z,t.scroll[1]*z);
  }
  function render(t) {
    const s=t.sheet;
    $("sheetEntry").hidden=!!t.hideEntry;
    grid.classList.toggle("monochrome",!!t.monochrome);
    t.reflow=false;
    view.layout(t);
    const first=Math.min(t.selection.r,s.viewHeight-1);
    $("sheetGroups").hidden=t.hideGroups || !t.geometry.groups.length;
    $("sheetGroups").replaceChildren();
    for (const g of t.geometry.groups) {
      const button=document.createElement("button");
      button.textContent=(t.collapsed.has(g.id)?"+ ":"− ")+(g.axis==="row"?"R":"C")+(g.start+1)+"–"+(g.end+1);
      button.title=t.collapsed.has(g.id)?tr("Развернуть группу"):tr("Свернуть группу");
      button.onclick=()=>{
        if (t.collapsed.has(g.id)) t.collapsed.delete(g.id);
        else t.collapsed.add(g.id);
        remember(t);
        render(t);
        viewport.focus({preventScroll:true});
      };
      $("sheetGroups").append(button);
    }
    const col=Math.min(t.selection.c,columns(t,first).viewSize-1);
    const origin=t.geometry.covered.get(key(first,col));
    t.selection=origin?{r:origin.r,c:origin.c}:{r:first,c:col};
    grid.replaceChildren();
    grid.classList.toggle("noGrid",!!t.hideGrid);
    $("sheetGridLines").setAttribute("aria-pressed",String(!t.hideGrid));
    const sorted=areas(t).sort((a,b)=>a.r-b.r || a.c-b.c);
    areaPicker.replaceChildren(new Option(tr("Области · {length}", { length: String(sorted.length) }),""));
    for (const a of sorted) areaPicker.add(new Option(a.name,String(a.index)));
    zoom.value=t.scale;
    search.value=t.sheetQuery;
    scale(t);
    view.paint(t,true);
    sync(t);
  }
  function selectedArea(t) {
    const {r,c}=t.selection;
    const items=areas(t);
    return items.find(a=>a.index===t.areaIndex) || items.find(a=>(a.r<0 || (a.r<=r && r<=a.end)) &&
      (a.c<0 || a.grid===row(t,r).grid) &&
      (a.c<0 || (a.c<=c && c<=a.right)));
  }
  function range(t) {
    const {r,c}=t.selection, end=t.end || t.selection;
    return {r:Math.min(r,end.r),c:Math.min(c,end.c),h:Math.abs(end.r-r),w:Math.abs(end.c-c)};
  }
  function selection(t) {
    const a=range(t), gid=row(t,a.r).grid;
    if (t.band) {
      const {axis,start,end}=t.band, lo=Math.min(start,end), hi=Math.max(start,end);
      return axis==="row" ? {r:lo,end:hi,c:-1,right:-1,grid:""} : {r:-1,end:-1,c:lo,right:hi,grid:gid};
    }
    const rect={r:a.r,c:a.c,end:a.r+a.h,right:a.c+a.w,grid:gid};
    for (const cell of [t.selection,t.end]) {
      if (!cell) continue;
      const m=t.geometry.merged.get(key(cell.r,cell.c));
      if (m) {
        rect.end=Math.max(rect.end,m.r+m.h);
        rect.right=Math.max(rect.right,m.c+m.w);
      }
    }
    return rect;
  }
  // Include edited spare cells on the other axis, even before the first save.
  function extent(t,includeDraft=t.band) {
    const widths=new Map(Object.entries(t.sheet.grids).map(([k,g])=>[k,g.declaredSize ?? g.size]));
    let height=t.sheet.height;
    if (includeDraft) for (const [id,v] of Object.entries(t.changes)) {
      if (id.startsWith("area:") && v.name && !v.remove && v.grid!==undefined) {
        height=Math.max(height,v.end+1);
        widths.set(v.grid,Math.max(widths.get(v.grid),v.right+1));
      }
      const m=/^(?:(row|col|merge):)?(\d+)(?::(\d+))?$/.exec(id);
      if (!m) continue;
      const gid=row(t,m[2]).grid;
      if (m[1]!=="col") height=Math.max(height,+m[2]+(v.h||0)+1);
      if (m[3]) widths.set(gid,Math.max(widths.get(gid),+m[3]+(v.w||0)+1));
    }
    return {height,widths};
  }
  function checkSelection(t,a) {
    if (a.r<0 || a.c<0) return true;
    for (let y=a.r;y<=a.end;y++) {
      if (row(t,y).grid!==a.grid) {
        status(tr("Выбраны разные сетки колонок"),true);
        return false;
      }
    }
    return true;
  }
  function sync(t) {
    if (!valid(t)) return;
    const {r,c}=t.selection, id=key(r,c), m=model(t,r,c);
    const blocked=readOnly(t), locked=blocked||m.special;
    const area=selectedArea(t);
    areaPicker.value=area ? String(area.index) : "";
    $("sheetRename").disabled=$("sheetRemove").disabled=blocked || !area;
    $("sheetAssign").disabled=!!blocked;
    $("sheetBorders").disabled=!!locked;
    $("sheetAddress").textContent=address(r,c);
    $("sheetType").value=m.type;
    $("sheetSize").value=m.size;
    $("sheetFace").value=m.face;
    for (const [id,value,fallback] of [["sheetTextColor",m.textColor,"#000000"],["sheetBackColor",m.backColor,"#ffffff"]]) {
      $(id).value=color(t,value)||fallback;
      $(id).parentElement.style.setProperty("--sample",$(id).value);
      $(id).disabled=!!locked;
    }
    $("sheetFace").disabled=!!locked;
    for (const [suffix,alignment] of Object.entries(verticals)) {
      $("sheet"+suffix).disabled=!!locked;
      $("sheet"+suffix).setAttribute("aria-pressed",String(m.vertical===alignment));
    }
    const rect=selection(t), used=extent(t,true);
    let rows=rect.end-rect.r+1;
    if (rect.r<0) {
      rows=0;
      for (let y=0;y<used.height;y++) if (row(t,y).grid===rect.grid) rows++;
    }
    const cols=rect.c<0?used.widths.get(row(t,r).grid):rect.right-rect.c+1;
    $("sheetSelection").textContent=t.end || t.band ? rows+" × "+cols : "";
    for (const tag of grid.querySelectorAll(".mxArea,.mxTitle"))
      tag.classList.toggle("sel",tag.dataset.area===String(area?.index));
    $("sheetLock").hidden=!!t.support && t.sheet.writable && !m.special;
    $("sheetLock").innerHTML=icon("lock") + " " + esc(tr("Только чтение"));
    $("sheetLock").title=t.sheet.writable?"":tr("Этот вид XML редактор не записывает");
    field.value=m.value;
    field.disabled=$("sheetType").disabled=$("sheetSize").disabled=!!locked;
    for (const [suffix,prop] of Object.entries(buttonProps)) {
      const b=$("sheet"+suffix);
      b.disabled=!!locked;
      b.setAttribute("aria-pressed",String(!!m[prop]));
    }
    for (const side of aligns) {
      $("sheet"+side).disabled=!!locked;
      $("sheet"+side).setAttribute("aria-pressed",String(m.align===side));
    }
    $("sheetWrap").disabled=!!locked;
    $("sheetWrap").setAttribute("aria-pressed",String(m.wrap==="Wrap"));
    $("sheetProps").disabled=!!locked;
    $("sheetDivide").disabled=!!locked || !!t.band || !!t.end || t.geometry.merged.has(id);
    $("sheetMerge").disabled=!!locked || (!t.end && (!t.geometry.merged.has(id) || !!t.geometry.merged.get(id)?.column));
    $("sheetSplit").disabled=!!locked || !t.geometry.merged.has(id) || !!t.geometry.merged.get(id)?.column;
    drawings.sync(t);
    view.header(t);
    grid.querySelectorAll(".picked,.inRange,.mxNum.sel").forEach(e=>e.classList.remove("picked","inRange","sel"));
    grid.querySelector('[data-cell="'+id+'"]')?.classList.add("picked");
    grid.querySelector('[data-row="'+r+'"]')?.classList.add("sel");
    if (t.end || t.band) {
      const a=rect;
      if (t.band) {
        const {axis,start,end}=t.band;
        for (const el of grid.querySelectorAll("[data-"+axis+"]"))
          el.classList.toggle("sel",+el.dataset[axis]>=Math.min(start,end) && +el.dataset[axis]<=Math.max(start,end));
      }
      for (const el of grid.querySelectorAll(".mxCell")) {
        const [y,x]=el.dataset.cell.split(":").map(Number);
        if ((a.r<0 ? y<used.height && row(t,y).grid===a.grid : a.r<=y && y<=a.end) &&
            (a.c<0 ? x<used.widths.get(row(t,y).grid) : a.c<=x && x<=a.right)) el.classList.add("inRange");
      }
    }
    $("position").textContent=tr("{value} · {viewHeight} стр.", { value: (address(r,c)) + "", viewHeight: used.height + "" });
  }
  function select(t,r,c,extend=false,jump="none",band=null,areaIndex=null) {
    if (!valid(t)) return;
    t.band=band;
    t.areaIndex=areaIndex;
    if (c>=columns(t,Math.max(0,r)).viewSize && (t.scale==="fit" || t.scale==="whole"))
      t.scale=zoom.value="100";
    if (view.ensure(t,Math.max(0,r),Math.max(0,c))) {
      remember(t);
      view.layout(t);
      scale(t);
      view.paint(t,true);
    }
    r=Math.max(0,Math.min(t.sheet.viewHeight-1,r));
    c=Math.max(0,Math.min(columns(t,r).viewSize-1,c));
    const {tops,sizes}=t.geometry;
    const advance=(xs,i,back)=>{
      const target=i;
      while (i>=0 && i<xs.length-1 && xs[i]===xs[i+1]) i+=back?-1:1;
      if (i<0 || i>=xs.length-1) {
        i=target;
        while (i>=0 && i<xs.length-1 && xs[i]===xs[i+1]) i+=back?1:-1;
      }
      return i>=0 && i<xs.length-1?i:target;
    };
    r=advance(tops,r,r<t.selection.r);
    c=advance(sizes.get(row(t,r).grid),c,c<t.selection.c);
    const base=t.geometry.covered.get(key(r,c));
    if (base) ({r,c}=base);
    if (extend) t.end={r,c};
    else {t.selection={r,c};t.end=null;}
    sync(t);
    if (jump !== "none") {
      const {tops,sizes,gutter}=t.geometry, heading=tops[0], xs=sizes.get(row(t,r).grid);
      if (t.scale==="whole" && tops[r+1]>grid.offsetHeight) scale(t);
      const z=Number(grid.style.zoom)||1, span=t.geometry.merged.get(key(r,c));
      const x=xs[c]*z, y=tops[r]*z;
      const bottom=tops[r+1+(span?.h||0)]*z, right=xs[c+1+(span?.w||0)]*z;
      if (y<viewport.scrollTop+heading*z) viewport.scrollTop=y-heading*z;
      else if (bottom>viewport.scrollTop+viewport.clientHeight)
        viewport.scrollTop=jump==="area"?y-heading*z:Math.min(y-heading*z,bottom-viewport.clientHeight);
      if (x<viewport.scrollLeft+gutter*z) viewport.scrollLeft=x-gutter*z;
      else if (right>viewport.scrollLeft+viewport.clientWidth)
        viewport.scrollLeft=Math.min(x-gutter*z,right-viewport.clientWidth);
    }
    if (view.paint(t)) sync(t);
    viewport.focus({preventScroll:true});
  }
  function change(t,updates,session,keepSelection=false) {
    if (!valid(t) || readOnly(t)) return;
    const prev=t.history.at(-1);
    const h={before:t.changes,after:{...t.changes},selection:t.selection,session,
      end:keepSelection?t.end:null,band:keepSelection?t.band:null};
    for (const [id,patch] of Object.entries(updates)) {
      if (patch===null) delete h.after[id];
      else {
        let base=t.changes[id];
        if (patch.resetFormat && base) base=Object.fromEntries(Object.entries(base).filter(([k])=>
          ["type","value","detail","formatted","note","borders","borderColor"].includes(k)));
        h.after[id]=patch.remove?patch:{...base,...patch};
        if (/^\d+:\d+$/.test(id)) {
          const [y,x]=id.split(":");
          const after=h.after[id];
          if (!row(t,y).cells[x] && !after.value && !after.detail && !after.note &&
              (!after.type || after.type==="Text") && !after.formatted &&
              Object.keys(after).every(k=>["type","value","note","detail","formatted","resetFormat"].includes(k) ||
                k==="borders" && Object.values(after.borders).every(v=>v==="none") && after.resetFormat))
            delete h.after[id];
        }
      }
    }
    if (session && prev?.session===session && !t.redo.length) prev.after=h.after;
    else t.history.push(h);
    t.changes=h.after;
    t.redo=[];
    if (!keepSelection) {
      if (session && (t.end || t.band)) {
        grid.querySelectorAll(".inRange,.mxNum.sel,.mxCol.sel").forEach(el=>el.classList.remove("inRange","sel"));
        $("sheetSelection").textContent="";
      }
      t.end=t.band=null;
    }
    remember(t);
    if (session) {
      t.reflow=true;
      // 输入时只替换当前单元格，保留输入法和光标，避免每个字符都重绘整个表格。
      const {r,c}=t.selection;
      const temp=document.createDocumentFragment();
      paintCell(t,temp,r,c,t.geometry.sizes.get(row(t,r).grid));
      temp.firstChild.classList.add("picked");
      grid.querySelector('[data-cell="'+key(r,c)+'"]')?.replaceWith(temp);
    } else render(t);
    mark(t);
  }
  function history(t,redo) {
    const h=(redo?t.redo:t.history).pop();
    if (!h) return;
    (redo?t.history:t.redo).push(h);
    t.changes=redo?h.after:h.before;
    if (h.sheet) t.sheet=redo?h.nextSheet:h.sheet;
    t.selection=redo && h.nextSelection ? h.nextSelection : h.selection;
    t.end=redo && h.sheet?null:h.end;
    t.band=redo && h.sheet?null:h.band;
    t.areaIndex=null;
    remember(t);
    render(t);
    mark(t);
  }
  function cellChange(patch,session) {
    const t=active;
    if (!valid(t) || field.disabled) return;
    const {r,c}=t.selection, id=key(r,c);
    if (patch.value==="" && (r>=t.sheet.height || c>=columns(t,r).size)) {
      if (!t.changes[id]) return;
      if (Object.keys(t.changes[id]).every(k=>k==="value")) patch=null;
    }
    change(t,{[id]:patch},session);
  }
  function moveArea(i) {
    const t=active, area=areas(t).find(a=>String(a.index)===i);
    if (!area) return;
    let first=area.r;
    if (first<0) {
      // 空标识表示默认列网格，XML 中省略的空行也使用它。
      first=0;
      while (first<t.sheet.viewHeight && row(t,first).grid!==area.grid) first++;
      if (first===t.sheet.viewHeight) return;
    }
    const band=area.c<0?{axis:"row",start:first,end:area.end}:
      area.r<0?{axis:"col",start:area.c,end:area.right}:null;
    select(t,first,area.c,false,"area",band,area.index);
    if (!band && (first!==area.end || area.c!==area.right))
      select(t,area.end,area.right,true,"none",null,area.index);
  }
  async function shift(t,band,after,remove,label) {
    if (!valid(t) || readOnly(t) || t.previewing || t.band!==band) return;
    const {axis,start,end}=band;
    const at=after?Math.max(start,end)+1:Math.min(start,end), count=Math.abs(start-end)+1;
    const before=t.changes, sheet=t.sheet;
    const current=()=>valid(t) && !readOnly(t) && t.band===band && t.changes===before && t.sheet===sheet;
    if (remove && !await ask(tr("Удалить диапазон {from}–{to} вместе с содержимым?",{
      from:at+1,to:at+count
    }),{title:label,yes:tr("Удалить"),danger:true})) return;
    if (!current()) return;
    await structure(t,{axis,at,count,remove});
  }
  async function structure(t,step) {
    if (!valid(t) || readOnly(t) || t.previewing) return;
    const {axis,at,rect}=step;
    const {changes:before,sheet,selection:origin,end,band}=t;
    const current=()=>valid(t) && !readOnly(t) && t.selection===origin && t.end===end &&
      t.band===band && t.changes===before && t.sheet===sheet;
    const {shifts=[],...edits}=before;
    const changes={shifts:[...shifts,{...step,edits}]};
    try {
      t.previewing=metadataTools.post("preview",{path:t.path,revision:t.revision,changes});
      const {sheet:nextSheet}=await t.previewing;
      if (!current()) return;
      const nextSelection=rect?{r:rect.r,c:rect.c}:axis==="row" ? {r:Math.min(at,nextSheet.height-1),c:0}
        : {r:0,c:Math.min(at,nextSheet.grids[""].size-1)};
      t.history.push({before,after:changes,selection:t.selection,nextSelection,sheet,nextSheet,end,band});
      t.redo=[];
      t.changes=changes;
      t.sheet=nextSheet;
      t.selection=nextSelection;
      view.ensure(t,nextSelection.r,nextSelection.c);
      t.end=t.band=t.areaIndex=null;
      remember(t);
      render(t);
      mark(t);
      viewport.focus({preventScroll:true});
    } catch (error) {
      if (valid(t)) status(error.message,true);
    } finally {
      t.previewing=null;
      refreshActions();
    }
  }
  // Check the whole selection before creating a single undo step. Merged cells
  // have one editable origin, including when a whole row or column is selected.
  function boundedRange(t,a,used) {
    const rows=a.r<0?used.height:a.end-a.r+1;
    const cols=a.c<0?Math.max(...used.widths.values()):a.right-a.c+1;
    if (rows*cols<=t.sheet.limits.cells) return true;
    status(tr("Слишком большой диапазон. Выберите меньше ячеек."),true);
    return false;
  }
  function cellUpdates(t,patch) {
    const a=selection(t), used=extent(t), updates={};
    if (!checkSelection(t,a)) return;
    const start=Math.max(0,a.r), end=a.r<0?used.height-1:a.end;
    if (!boundedRange(t,a,used)) return;
    for (let r=start;r<=end;r++) {
      if (a.r<0 && row(t,r).grid!==a.grid) continue;
      const left=Math.max(0,a.c), right=a.c<0?used.widths.get(row(t,r).grid)-1:a.right;
      for (let c=left;c<=right;c++) {
        const id=key(r,c), m=t.geometry.covered.get(id) || t.geometry.merged.get(id);
        if (m && (m.r<start || m.r+m.h>end || m.c<left || m.c+m.w>right)) {
          status(tr("Выделите объединённую ячейку целиком"),true);
          return;
        }
        if (t.geometry.covered.has(id) && !patch.resetFormat) continue;
        const cell=model(t,r,c);
        if (cell.special) {
          status(tr("В выделении есть ячейка только для чтения"),true);
          return;
        }
        if (!t.changes[id] && !row(t,r).cells[c] && (patch.resetFormat || patch.value==="")) continue;
        if (patch.resetFormat && patch.borders && m?.column) {
          status(tr("Нельзя менять границы в объединённых колонках"),true);
          return;
        }
        const changes=Object.fromEntries(Object.entries(patch).filter(([name,v])=>v!==cell[name] || name==="resetFormat"));
        if (patch.resetFormat && patch.borders) changes.borders=patch.borders;
        if (Object.keys(changes).length) updates[id]=changes;
      }
    }
    return updates;
  }
  function apply(t,patch) {
    if (!valid(t) || readOnly(t)) return;
    const updates=cellUpdates(t,patch);
    if (updates && Object.keys(updates).length) change(t,updates,null,true);
    else sync(t);
    viewport.focus({preventScroll:true});
  }
  function clear(t,mode="content") {
    if (mode==="borders") return applyBorders(t,"none");
    const patch=mode==="format"?{}:{value:"",type:"Text",detail:"",formatted:false};
    if (mode!=="content") patch.resetFormat=true;
    if (mode==="all") {
      patch.note="";
      patch.borders=Object.fromEntries(edges.map(edge=>[edge+"Border","none"]));
    }
    apply(t,patch);
  }
  function dimensions(t,axis,start,end,value) {
    const updates={},r=t.selection.r,gid=row(t,r).grid;
    const ids=new Map();
    if (axis==="col") for (const id of Object.keys(t.changes)) {
      if (!id.startsWith("col:")) continue;
      const [,y,x]=id.split(":");
      if (row(t,y).grid===gid) ids.set(+x,id);
    }
    for (let i=Math.min(start,end);i<=Math.max(start,end);i++) {
      if (axis==="row") {
        const current=t.changes[rowKey(i)]?.height ?? Number(t.sheet.formats[row(t,i).f]?.height || 0);
        if (current!==value) updates[rowKey(i)]={height:value};
      } else {
        const current=t.geometry.overrides.get(gid+":"+i) ?? width(t,r,i);
        if (current!==value) updates[ids.get(i)||colKey(r,i)]={width:value};
      }
    }
    return updates;
  }
  function resize(t,{axis,start,end},value) {
    const patch=dimensions(t,axis,start,end,value);
    if (Object.keys(patch).length) change(t,patch,null,true);
  }
  const drawings=sheetDrawings.bind({grid,viewport,change,render,remember,valid,readOnly});
  window.bindSheetInteraction({viewport,grid,field,drawings,valid,readOnly,columns,key,select,extent,moveArea,
    cellChange,history,render,remember,resize,clear,shift,widthPx,heightPx,structure,selection,model,change});
  const pasteFromClipboard=window.bindSheetClipboard({viewport,valid,readOnly,selection,extent,checkSelection,
    row,key,model,display,change,clear,boundedRange,ensure:view.ensure});
  $("sheetGridLines").onclick=()=>{
    active.hideGrid=!active.hideGrid;
    grid.classList.toggle("noGrid",active.hideGrid);
    $("sheetGridLines").setAttribute("aria-pressed",String(!active.hideGrid));
    viewport.focus({preventScroll:true});
  };
  $("sheetType").onchange=e=>{
    cellChange({type:e.target.value});
    viewport.focus({preventScroll:true});
  };
  $("sheetSize").onchange=e=>{
    if (e.target.value && e.target.checkValidity()) apply(active,{size:+e.target.value});
    else sync(active);
  };
  $("sheetFace").onchange=e=>{
    const face=e.target.value.trim();
    if (face) apply(active,{face});
    else sync(active);
  };
  $("sheetTextColor").onchange=e=>apply(active,{textColor:e.target.value.toUpperCase()});
  $("sheetBackColor").onchange=e=>apply(active,{backColor:e.target.value.toUpperCase()});
  for (const [suffix,prop] of Object.entries(buttonProps))
    $("sheet"+suffix).onclick=e=>apply(active,{[prop]:e.currentTarget.getAttribute("aria-pressed")!=="true"});
  for (const side of aligns) $("sheet"+side).onclick=()=>apply(active,{align:side});
  for (const [suffix,vertical] of Object.entries(verticals))
    $("sheet"+suffix).onclick=()=>apply(active,{vertical});
  $("sheetWrap").onclick=e=>apply(active,{wrap:e.currentTarget.getAttribute("aria-pressed")==="true"?"Cut":"Wrap"});
  $("sheetMerge").onclick=()=>{
    const t=active, a=range(t);
    if (!a.h && !a.w) return $("sheetSplit").click();
    if (!boundedRange(t,selection(t),extent(t))) return;
    for (let y=a.r;y<=a.r+a.h;y++) {
      if (row(t,y).grid!==row(t,a.r).grid) return status(tr("Выбраны разные сетки колонок"),true);
      for (let x=a.c;x<=a.c+a.w;x++) {
        const id=key(y,x);
        if (t.geometry.covered.has(id) || t.geometry.merged.has(id))
          return status(tr("Сначала разделите пересекающиеся объединения"),true);
        if ((y!==a.r || x!==a.c) && (model(t,y,x).value || model(t,y,x).note || model(t,y,x).special))
          return status(tr("Объединение скроет заполненные ячейки"),true);
      }
    }
    t.selection={r:a.r,c:a.c};
    change(t,{["merge:"+key(a.r,a.c)]:{w:a.w,h:a.h}});
  };
  $("sheetSplit").onclick=()=>{
    const t=active,{r,c}=t.selection;
    change(t,{["merge:"+key(r,c)]:{w:0,h:0}});
  };
  function applyBorders(t,side) {
    const a=selection(t), updates={}, kind=side==="none"?"none":$("sheetLine").value;
    if (!checkSelection(t,a)) return;
    const rows=[], used=extent(t);
    if (!boundedRange(t,a,used)) return;
    const columnMerges=t.sheet.merges.filter(m=>m.r===-1);
    for (let r=Math.max(0,a.r);r<=(a.r<0?used.height-1:a.end);r++)
      if (a.r>=0 || row(t,r).grid===a.grid) rows.push(r);
    for (const r of rows) {
      const left=Math.max(0,a.c), right=a.c<0?used.widths.get(row(t,r).grid)-1:a.right;
      if (columnMerges.some(m=>m.grid===row(t,r).grid && m.c<=right && m.c+m.w>=left))
        return status(tr("Нельзя менять границы в объединённых колонках"),true);
      for (let c=left;c<=right;c++) {
        const id=key(r,c), m=t.geometry.covered.get(id) || t.geometry.merged.get(id);
        if (m && (m.r<rows[0] || m.r+m.h>rows.at(-1) || m.c<left || m.c+m.w>right))
          return status(tr("Выделите объединённую ячейку целиком"),true);
        const outer={left:c===left,right:c===right,top:r===rows[0],bottom:r===rows.at(-1)};
        const visible=m && {left:c===m.c,right:c===m.c+m.w,top:r===m.r,bottom:r===m.r+m.h};
        const patch={};
        for (const edge of edges) {
          const selected=side==="all" || (outer[edge] ? side==="outside" || side===edge : side==="inside");
          if (side==="none" || (selected && (!m || visible[edge])))
            patch[edge+"Border"]=kind;
        }
        if (!Object.keys(patch).length) continue;
        if (row(t,r).cells[c]?.special) return status(tr("В выделении есть ячейка только для чтения"),true);
        if (side==="none") {
          const fmt=format(t,r,c,true);
          if (fmt.border===undefined && !edges.some(edge=>fmt[edge+"Border"]!==undefined)) {
            if (!t.changes[id]?.borders) continue;
            if (Object.keys(t.changes[id]).length===1) {
              updates[id]=null;
              continue;
            }
          }
        }
        updates[id]={borders:{...t.changes[id]?.borders,...patch}};
        if (side!=="none" && $("sheetBorderColor").dataset.changed)
          updates[id].borderColor=$("sheetBorderColor").value.toUpperCase();
      }
    }
    if (Object.keys(updates).length) change(t,updates,null,true);
  }
  $("sheetBorders").onclick=()=>{
    const t=active, dialog=$("sheetBorderDialog"), picker=$("sheetBorderColor");
    picker.value=color(t,model(t,t.selection.r,t.selection.c).fmt.borderColor)||"#000000";
    delete picker.dataset.changed;
    picker.oninput=()=>picker.dataset.changed="1";
    dialog.onclick=e=>{
      if (!e.target.dataset.border) return;
      dialog.close();
      applyBorders(t,e.target.dataset.border);
    };
    dialog.showModal();
  };
  function properties(action) {
    const t=active,{r,c}=t.selection,a=selectedArea(t);
    const assign=action==="assign", rename=action==="rename", remove=action==="remove";
    if (assign && !checkSelection(t,selection(t))) return;
    const dialog=$("sheetDialog"), form=$("sheetProperties");
    const rk=rowKey(r), cell=model(t,r,c), gid=row(t,r).grid;
    const own=t.sheet.formats[columns(t,r).cols[c]];
    const prop=t.geometry.attributes.get(gid+":"+c);
    const stretch=prop?.stretch ?? own?.autoWidthCalculation==="true";
    const weight=prop?.weight ?? Number(own?.widthWeightFactor || 1);
    const stretchBox=$("sheetStretch");
    stretchBox.checked=stretch;
    stretchBox.parentElement.hidden=stretchBox.disabled=assign || rename || remove;
    const inputs={sheetName:rename?a.name:"",sheetHeight:t.changes[rk]?.height ?? t.sheet.formats[row(t,r).f]?.height,
      sheetWidth:t.geometry.overrides.get(row(t,r).grid+":"+c) ?? width(t,r,c),sheetDetail:cell.detail,
      sheetIndent:cell.indent,sheetNumberFormat:cell.numberFormat,sheetContent:cell.value,
      sheetPlacement:cell.wrap,sheetFill:cell.type,sheetComment:cell.note,sheetWeight:weight};
    $("sheetHeading").textContent=({assign:tr("Назначить имя"),rename:tr("Переименовать область"),
      remove:tr("Удалить имя \"{value}\"?", { value: (a?.name) + "" })}[action] || tr("Свойства · {value}", { value: (address(r,c)) + "" }));
    $("sheetWarning").hidden = !(rename || remove);
    form.querySelector("button[type=submit]").textContent=remove?tr("Удалить"):tr("Применить");
    const inputName=$("sheetName");
    inputName.setCustomValidity("");
    inputName.oninput=()=>inputName.setCustomValidity("");
    for (const [id,v] of Object.entries(inputs)) {
      const input=$(id);
      input.parentElement.hidden=input.disabled=remove || (id==="sheetName")!==(rename || assign);
      input.value=(id==="sheetHeight" || id==="sheetWidth") && !(v>0)?"":v;
    }
    form.onsubmit=e=>{
      e.preventDefault();
      const patch={};
      if (assign || rename) {
        const name=inputName.value, same=n=>n.toLowerCase()===name.toLowerCase();
        if (/^(?:R\d+(?:C\d+)?|C\d+)$/i.test(name)) {
          inputName.setCustomValidity(tr("Имя области не должно совпадать с адресом"));
          inputName.reportValidity();
          return;
        }
        if (t.sheet.otherNames.some(same) || areas(t).some(b=>(assign || b.index!==a.index) && same(b.name))) {
          inputName.setCustomValidity(tr("Такое имя уже есть в макете"));
          inputName.reportValidity();
          return;
        }
        t.areaIndex=assign?"new"+(++t.nextArea):a.index;
        patch["area:"+t.areaIndex]=assign?{name,...selection(t)}:{name};
      } else if (remove) {
        patch["area:"+a.index]=typeof a.index==="string"?null:{remove:true};
        t.areaIndex=null;
      } else {
        const rect=selection(t);
        const height=+$("sheetHeight").value;
        if (height!==(Number(inputs.sheetHeight)>0?Number(inputs.sheetHeight):0)) {
          Object.assign(patch,dimensions(t,"row",rect.r<0?r:rect.r,rect.end<0?r:rect.end,height));
        }
        const widthValue=+$("sheetWidth").value;
        if (widthValue!==inputs.sheetWidth) {
          if (!checkSelection(t,rect)) return;
          Object.assign(patch,dimensions(t,"col",rect.c<0?c:rect.c,rect.right<0?c:rect.right,widthValue));
        }
        if (stretchBox.checked!==stretch || +$("sheetWeight").value!==weight) {
          if (!checkSelection(t,rect)) return;
          for (let x=rect.c<0?c:rect.c;x<=(rect.right<0?c:rect.right);x++) {
            const id=colKey(r,x);
            patch[id]={...patch[id],stretch:stretchBox.checked,weight:+$("sheetWeight").value};
          }
        }
        const style={};
        for (const [input,prop] of [["sheetContent","value"],["sheetFill","type"],["sheetPlacement","wrap"],["sheetComment","note"]]) {
          if ($(input).value!==inputs[input]) style[prop]=$(input).value;
        }
        if (+$("sheetIndent").value!==inputs.sheetIndent) style.indent=+$("sheetIndent").value;
        if ($("sheetNumberFormat").value!==inputs.sheetNumberFormat) style.numberFormat=$("sheetNumberFormat").value;
        if (Object.keys(style).length) {
          const updates=cellUpdates(t,style);
          if (!updates) return;
          Object.assign(patch,updates);
        }
        if ($("sheetDetail").value!==inputs.sheetDetail)
          patch[key(r,c)]={...patch[key(r,c)],detail:$("sheetDetail").value};
      }
      dialog.close();
      if (Object.keys(patch).length) change(t,patch,null,true);
      viewport.focus({preventScroll:true});
    };
    dialog.showModal();
  }
  $("sheetProps").onclick=()=>properties("cell");
  $("sheetPrint").onclick=()=>{
    const t=active;
    if (!valid(t)) return;
    if (Object.keys(t.sheet.grids).length!==1 || t.sheet.drawings>t.sheet.drawingItems.length || sheetDrawings.items(t).length)
      return status(tr("Просмотр печати доступен для одной сетки колонок без рисунков."),true);
    const used=extent(t,true);
    sheetPrint.open({...t,geometry:geometry(t)},selection(t),used,paintCell);
  };
  $("sheetAssign").onclick=()=>properties("assign");
  $("sheetRename").onclick=()=>properties("rename");
  $("sheetRemove").onclick=()=>properties("remove");
  $("sheetCancel").onclick=()=>$("sheetDialog").close();
  areaPicker.onchange=()=>moveArea(areaPicker.value);
  function rescale(t) {
    if (!valid(t) || !t.geometry || !viewport.clientWidth) return;
    remember(t);
    t.scale=zoom.value;
    if (t.scale==="whole" || t.scale==="fit") trimView(t);
    view.layout(t);
    scale(t);
    view.paint(t,true);
    sync(t);
  }
  zoom.onchange=()=>rescale(active);
  // 首次尺寸通知可能早于 ide.js 声明 active，等页面脚本加载完再观察。
  document.addEventListener("DOMContentLoaded",()=>{
    new ResizeObserver(()=>{
      if (active?.scale==="fit" || active?.scale==="whole") rescale(active);
      else view.schedule();
    }).observe(viewport);
  },{once:true});
  $("sheetNext").onclick=()=>{
    const q=normalized(search.value);
    if (!q) return search.focus();
    const t=active, hits=[];
    const ids=new Set(Object.keys(t.changes).filter(id=>/^\d+:\d+$/.test(id)));
    for (const [r,rec] of Object.entries(t.sheet.rows)) for (const c of Object.keys(rec.cells)) ids.add(key(r,c));
    for (const id of ids) {
      const [r,c]=id.split(":").map(Number);
      if (!t.geometry.covered.has(id) && normalized(display(model(t,r,c))).includes(q)) hits.push(id);
    }
    hits.sort((a,b)=>{const [r,c]=a.split(":");const [y,x]=b.split(":");return r-y || c-x;});
    if (!hits.length) return status(tr("В макете нет совпадений"),true);
    const i=(hits.indexOf(key(t.selection.r,t.selection.c))+1)%hits.length;
    select(t,...hits[i].split(":").map(Number),false,"cell");
    status(tr("Совпадение {i} из {length}", { i: (i+1) + "", length: (hits.length) + "" }));
    search.focus();
  };
  search.onkeydown=e=>{if (e.key==="Enter") $("sheetNext").click();};
  return {prepare,render,sync,remember,history,pasteFromClipboard};
})();
