// Spreadsheet coordinates are zero-based in Designer XML. The UI uses R1C1.
window.sheetEditor = (() => {
  const viewport=$("sheetViewport"), grid=$("sheetGrid"), field=$("sheetValue");
  const areaPicker=$("sheetArea"), zoom=$("sheetZoom"), search=$("sheetSearch");
  const rowKey=r=>"row:"+r, key=(r,c)=>r+":"+c;
  const rail=116, gutter=158, heading=21;
  const buttonProps={Bold:"bold",Italic:"italic",Underline:"underline"};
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
  const canvas=document.createElement("canvas").getContext("2d");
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
    t.nextArea=0;
    t.selection ??= {r:0,c:0};
    t.scale ??= "fit";
    t.scroll ??= [0,0];
    t.sheetQuery ??= "";
  }
  function remember(t) {
    const z=Number(grid.style.zoom) || 1;
    t.scroll=[viewport.scrollLeft/z,viewport.scrollTop/z];
    t.sheetQuery=search.value;
  }
  function format(t,r,c,saved=false) {
    const s=t.sheet, rec=row(t,r), cell=rec.cells[c], grid=columns(t,r);
    const fmt={};
    for (const i of [s.default,grid.cols[c],rec.f,cell?.f]) {
      const layer=s.formats[i];
      if (layer?.border!==undefined) for (const edge of edges) delete fmt[edge+"Border"];
      Object.assign(fmt,layer);
    }
    if (saved) return fmt;
    for (const [prop,kind] of Object.entries(t.changes[key(r,c)]?.borders || {}))
      fmt[prop]=s.lineKinds[kind];
    return fmt;
  }
  function model(t,r,c) {
    const fmt=format(t,r,c);
    const src=row(t,r).cells[c];
    const font=t.sheet.fonts[fmt.font] || {height:8};
    return {
      value:src?.value || "",type:src?.type || fmt.fillType || "Text",detail:src?.detail || "",
      special:src?.special,align:fmt.horizontalAlignment || "Left",wrap:fmt.textPlacement || "Auto",
      bold:font.bold==="true",italic:font.italic==="true",underline:font.underline==="true",
      size:Math.abs(Number(font.height)) || 10,face:font.faceName || "Arial",fmt,
      ...t.changes[key(r,c)]
    };
  }
  function display(m) {
    return m.type==="Parameter" && m.value ? "<"+m.value+">" : m.value;
  }
  function fontStyle(m) {
    return (m.italic?"italic ":"")+(m.bold?"bold ":"")+m.size+"pt "+JSON.stringify(m.face)+",Arial,sans-serif";
  }
  function width(t,r,c) {
    const g=columns(t,r), s=t.sheet;
    return Number(s.formats[g.cols[c]]?.width || s.formats[s.default]?.width || 72);
  }
  function merges(t) {
    const map=new Map(t.sheet.merges.map(m=>[key(m.r,m.c),m]));
    for (const [id,v] of Object.entries(t.changes)) if (id.startsWith("merge:")) {
      const [,r,c]=id.split(":").map(Number);
      if (v.h || v.w) map.set(key(r,c),{r,c,...v});
      else map.delete(key(r,c));
    }
    return map;
  }
  function geometry(t) {
    const s=t.sheet, tops=[heading], sizes=new Map(), merged=merges(t), covered=new Map();
    const overrides=new Map();
    for (const [id,v] of Object.entries(t.changes)) if (id.startsWith("col:")) {
      const [,r,c]=id.split(":");
      overrides.set(row(t,r).grid+":"+c,v.width);
    }
    let maxWidth=0;
    for (let r=0;r<s.viewHeight;r++) {
      const rec=row(t,r), g=columns(t,r);
      if (!sizes.has(rec.grid)) {
        const xs=[gutter];
        let total=0;
        for (let c=0;c<g.viewSize;c++) {
          const units=overrides.get(rec.grid+":"+c) ?? width(t,r,c);
          total+=Math.max(0,units)*.875;
          xs.push(gutter+Math.round(total));
        }
        sizes.set(rec.grid,xs);
        maxWidth=Math.max(maxWidth,xs.at(-1));
      }
    }
    for (const m of merged.values()) {
      const maxC=sizes.get(row(t,m.r).grid)?.length-2;
      if ((m.h+1)*(m.w+1)>200000) continue;
      for (let r=m.r;r<=Math.min(s.viewHeight-1,m.r+m.h);r++)
        for (let c=m.c;c<=Math.min(maxC,m.c+m.w);c++)
          if (r!==m.r || c!==m.c) covered.set(key(r,c),m);
    }
    for (let r=0;r<s.viewHeight;r++) {
      const rec=row(t,r), xs=sizes.get(rec.grid);
      const height=Number(t.changes[rowKey(r)]?.height ?? s.formats[rec.f]?.height ?? 0);
      let h=height>0 ? Math.round(height/3) : height<0 ? Math.round(-height/5.6) : 17;
      if (height<=0) {
        for (const c of Object.keys(rec.cells).map(Number)) {
          const id=key(r,c), m=merged.get(id);
          if (covered.has(id) || m?.h) continue;
          const cell=model(t,r,c);
          if (!cell.value) continue;
          let lines=display(cell).split("\n").length;
          // 参数名是设计器中的占位符，不能因运行时换行规则撑高整行。
          if (cell.wrap==="Wrap" && cell.type!=="Parameter") {
            const px=xs[c+1+(m?.w||0)]-xs[c]-6;
            if (px>10) {
              canvas.font=fontStyle(cell);
              lines=display(cell).split("\n").reduce((n,line)=>n+Math.max(1,Math.ceil(canvas.measureText(line).width/(px+2))),0);
            }
          }
          h=Math.max(h,Math.ceil(lines*cell.size*1.44+2));
        }
      }
      tops.push(tops[r]+Math.max(3,h));
    }
    return {sizes,tops,maxWidth,merged,covered,overrides};
  }
  function element(parent,cls,text) {
    const el=document.createElement("div");
    el.className=cls;
    if (text!==undefined) el.textContent=text;
    parent.append(el);
    return el;
  }
  function box(el,x,y,w,h) {
    el.style.left=x+"px";
    el.style.top=y+"px";
    if (w!==undefined) el.style.width=w+"px";
    if (h!==undefined) el.style.height=h+"px";
    return el;
  }
  const color = (t, ref) => window.oneCColors.css(ref, t.sheet.styleColors);
  const edges=["left","top","right","bottom"];
  function borders(t,el,m,r,c,span) {
    for (const edge of ["Left","Top","Right","Bottom"]) {
      const outer=span && (edge==="Right" && span.w || edge==="Bottom" && span.h)
        ? format(t,r+(edge==="Bottom"?span.h:0),c+(edge==="Right"?span.w:0)) : m.fmt;
      const prop=edge.toLowerCase()+"Border";
      const ref=outer[prop] ?? outer.border ?? m.fmt[prop] ?? m.fmt.border;
      const line=typeof ref==="object"?ref:t.sheet.lines[ref];
      if (!line || line.style==="None") continue;
      const style=/Double/.test(line.style)?"double":/Dash/.test(line.style)?"dashed":/Dot/.test(line.style)?"dotted":"solid";
      const stroke = color(t, outer.borderColor ?? m.fmt.borderColor) || "#111";
      el.style["border"+edge]=Math.max(style==="double"?3:1,Number(line.width))+"px "+style+" "+stroke;
    }
  }
  function paintCell(t,parent,r,c,xs) {
    const {merged,tops,covered}=t.geometry;
    const id=key(r,c);
    if (covered.has(id)) return;
    const span=merged.get(id), m=model(t,r,c), text=display(m);
    const right=xs[Math.min(xs.length-1,c+1+(span?.w||0))];
    const bottom=tops[Math.min(t.sheet.viewHeight,r+1+(span?.h||0))];
    const el=box(element(parent,"mxCell"),xs[c],tops[r],right-xs[c],bottom-tops[r]);
    el.dataset.cell=id;
    el.setAttribute("role","gridcell");
    if (text) {
      el.classList.add("filled");
      el.classList.toggle("wrap",m.wrap==="Wrap" && m.type!=="Parameter");
      el.classList.toggle("cut",m.wrap==="Cut" || m.type==="Parameter");
      const content=document.createElement("span");
      content.textContent=text;
      el.title=text+(m.detail?tr("\nРасшифровка · {detail}", { detail: (m.detail) + "" }):"");
      el.append(content);
      el.style.font=fontStyle(m);
      el.style.lineHeight="1.08";
      el.style.setProperty("--align",({Right:"flex-end",Center:"center"})[m.align] || "flex-start");
      el.style.justifyContent=({Center:"center",Top:"flex-start"})[m.fmt.verticalAlignment] || "flex-end";
      el.style.textAlign=({Right:"right",Center:"center"})[m.align] || "left";
      if (m.fmt.bySelectedColumns==="true" && !span) {
        let last=c;
        // 只跨同样参与居中的列，否则新增的空白列会把表头文字推到表外。
        while (last+2<xs.length && format(t,r,last+1).bySelectedColumns==="true" &&
               !model(t,r,last+1).value) last++;
        el.style.overflow="visible";
        content.style.width=(xs[last+1]-xs[c]-6)+"px";
        content.style.alignSelf="flex-start";
        content.style.pointerEvents="none";
      }
      if (m.underline) el.style.textDecoration="underline";
      if (m.fmt.textColor) el.style.color=color(t, m.fmt.textColor);
    }
    if (m.fmt.backColor) el.style.backgroundColor=color(t, m.fmt.backColor);
    borders(t,el,m,r,c,span);
    if (el.style.borderTopWidth==="1px") {
      el.style.top=(tops[r]-1)+"px";
      el.style.height=(bottom-tops[r]+1)+"px";
    }
    if (el.style.borderLeftWidth==="1px") {
      el.style.left=(xs[c]-1)+"px";
      el.style.width=(right-xs[c]+1)+"px";
    }
    if (t.changes[id]) el.classList.add("changed");
  }
  function header(t) {
    const {r,c}=t.selection;
    const xs=t.geometry.sizes.get(row(t,r).grid);
    const head=grid.querySelector(".mxHeading");
    if (!head) return;
    head.replaceChildren();
    for (let i=0;i<xs.length-1;i++)
      box(element(head,"mxCol"+(i===c?" sel":""),i+1),xs[i],0,xs[i+1]-xs[i]).dataset.col=i;
    element(head,"mxCorner",row(t,r).grid ? tr("Области") : tr("Макет"));
  }
  function scale(t) {
    // 固定 100% 会让窄模板留白。按实际可用空间计算比例，滚动坐标始终以未缩放的表格为准。
    viewport.dataset.scale=t.scale;
    const width=viewport.clientWidth, height=viewport.clientHeight;
    if (!width || !height) return;
    const byWidth=width/t.geometry.maxWidth;
    const z=t.scale==="fit" ? byWidth : t.scale==="whole"
      ? Math.min(byWidth,height/t.geometry.tops.at(-1)) : Number(t.scale)/100;
    grid.style.zoom=z;
    viewport.scrollTo(t.scroll[0]*z,t.scroll[1]*z);
  }
  function render(t) {
    const s=t.sheet;
    t.geometry=geometry(t);
    const {tops,sizes,maxWidth}=t.geometry;
    const frag=document.createDocumentFragment();
    const head=element(frag,"mxHeading");
    head.style.width=maxWidth+"px";
    const nums=element(frag,"mxNums");
    nums.style.height=(tops.at(-1)-heading)+"px";
    let n=0;
    for (let r=0;r<s.viewHeight;r++) {
      const xs=sizes.get(row(t,r).grid);
      n+=xs.length-1;
      if (n>180000) throw Error(tr("Лист слишком большой для визуального редактора. Откройте XML."));
      const num=box(element(nums,"mxNum",r+1),rail,tops[r]-heading,42,tops[r+1]-tops[r]);
      num.dataset.row=r;
      for (let c=0;c<xs.length-1;c++) paintCell(t,frag,r,c,xs);
    }
    const sorted=areas(t).sort((a,b)=>a.r-b.r || a.c-b.c);
    areaPicker.replaceChildren(new Option(tr("Области · {length}", { length: (sorted.length) + "" }),""));
    for (const a of sorted) {
      const title=a.name;
      areaPicker.add(new Option(title,String(a.index)));
      if (a.r>=0 && a.end>=a.r && a.end<s.viewHeight && a.c<0) {
        const y=tops[a.r], h=tops[a.end+1]-y;
        const tag=box(element(nums,"mxArea",title),0,y-heading,rail,h);
        tag.title=title+" · "+(a.r+1)+"–"+(a.end+1);
        tag.dataset.area=a.index;
        for (const edge of [y,y+h])
          box(element(frag,"mxEdge"),0,edge-1,maxWidth,0);
      } else if (a.c>=0) {
        const xs=sizes.get(a.grid || row(t,Math.max(0,a.r)).grid);
        if (!xs) continue;
        const left=xs[a.c],right=xs[a.right+1];
        const y=tops[Math.max(0,a.r)],b=a.end<0?tops.at(-1):tops[a.end+1];
        if (left!==undefined && right!==undefined) {
          for (const x of [left,right]) box(element(frag,"mxEdge vert"),x,y,0,b-y);
          for (const top of [y,b]) box(element(frag,"mxEdge"),left,top,right-left,0);
        }
      }
    }
    grid.replaceChildren(frag);
    grid.style.width=maxWidth+"px";
    grid.style.height=tops.at(-1)+"px";
    grid.setAttribute("aria-rowcount",s.viewHeight);
    zoom.value=t.scale;
    search.value=t.sheetQuery;
    scale(t);
    sync(t);
  }
  function selectedArea(t) {
    const {r,c}=t.selection;
    const items=areas(t);
    return items.find(a=>a.index===t.areaIndex) || items.find(a=>(a.r<0 || (a.r<=r && r<=a.end)) &&
      (!a.grid || a.grid===row(t,r).grid) &&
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
  function extent(t) {
    const widths=new Map(Object.entries(t.sheet.grids).map(([k,g])=>[k,g.declaredSize ?? g.size]));
    let height=t.sheet.height;
    if (t.band) for (const [id,v] of Object.entries(t.changes)) {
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
    $("sheetMerge").disabled=!!locked || !t.end;
    $("sheetSplit").disabled=!!locked || !t.geometry.merged.has(id);
    header(t);
    grid.querySelectorAll(".picked,.inRange,.mxNum.sel").forEach(e=>e.classList.remove("picked","inRange","sel"));
    grid.querySelector('[data-cell="'+id+'"]')?.classList.add("picked");
    grid.querySelector('[data-row="'+r+'"]')?.classList.add("sel");
    if (t.end || t.band) {
      const a=selection(t), used=extent(t);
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
    $("position").textContent=tr("{value} · {viewHeight} стр.", { value: (address(r,c)) + "", viewHeight: (t.sheet.viewHeight) + "" });
  }
  function select(t,r,c,extend=false,jump="none",band=null,areaIndex=null) {
    if (!valid(t)) return;
    t.band=band;
    t.areaIndex=areaIndex;
    r=Math.max(0,Math.min(t.sheet.viewHeight-1,r));
    c=Math.max(0,Math.min(columns(t,r).viewSize-1,c));
    const base=t.geometry.covered.get(key(r,c));
    if (base) ({r,c}=base);
    if (extend) t.end={r,c};
    else {t.selection={r,c};t.end=null;}
    sync(t);
    if (jump !== "none") {
      const {tops,sizes}=t.geometry, xs=sizes.get(row(t,r).grid);
      const z=Number(grid.style.zoom);
      const x=xs[c]*z, y=tops[r]*z;
      if (y<viewport.scrollTop+heading*z || y+20>viewport.scrollTop+viewport.clientHeight || jump==="area")
        viewport.scrollTop=y-heading*z-2;
      if (x<viewport.scrollLeft+gutter*z || x+60>viewport.scrollLeft+viewport.clientWidth)
        viewport.scrollLeft=x-gutter*z-2;
    }
    viewport.focus({preventScroll:true});
  }
  function change(t,updates,session,keepSelection=false) {
    if (!valid(t) || readOnly(t)) return;
    const prev=t.history.at(-1);
    const h={before:t.changes,after:{...t.changes},selection:t.selection,session};
    for (const [id,patch] of Object.entries(updates)) {
      if (patch===null) delete h.after[id];
      else h.after[id]=patch.remove?patch:{...t.changes[id],...patch};
    }
    if (session && prev?.session===session && !t.redo.length) prev.after=h.after;
    else t.history.push(h);
    t.changes=h.after;
    t.redo=[];
    if (!keepSelection) t.end=t.band=null;
    remember(t);
    if (session) {
      // 输入时只替换当前单元格，保留输入法和光标，避免每个字符都重绘整个表格。
      const {r,c}=t.selection;
      const temp=document.createDocumentFragment();
      paintCell(t,temp,r,c,t.geometry.sizes.get(row(t,r).grid));
      temp.firstChild.classList.add("picked");
      grid.querySelector('[data-cell="'+key(r,c)+'"]').replaceWith(temp);
    } else render(t);
    mark(t);
  }
  function history(t,redo) {
    const h=(redo?t.redo:t.history).pop();
    if (!h) return;
    (redo?t.history:t.redo).push(h);
    t.changes=redo?h.after:h.before;
    t.selection=h.selection;
    t.end=t.band=t.areaIndex=null;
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
    select(t,first,area.c,false,"area",null,area.index);
  }
  let drag;
  grid.onpointerdown=e=>{
    drag=null;
    const id=e.target.closest("[data-cell]")?.dataset.cell;
    if (id && valid(active) && e.button===0 && !e.shiftKey) drag={id,t:active};
  };
  grid.onpointermove=e=>{
    if (!drag || !(e.buttons&1) || !valid(drag.t)) return;
    const id=e.target.closest("[data-cell]")?.dataset.cell;
    if (!id || id===(drag.last || drag.id)) return;
    if (!drag.last) select(drag.t,...drag.id.split(":").map(Number));
    drag.last=id;
    select(drag.t,...id.split(":").map(Number),true);
  };
  grid.onpointercancel=()=>{drag=null;};
  grid.onclick=e=>{
    if (drag?.last) {drag=null;return;}
    drag=null;
    const d=e.target.closest("[data-cell],[data-area],[data-row],[data-col]")?.dataset;
    if (!d || !valid(active)) return;
    if (d.area!==undefined) return moveArea(d.area);
    if (d.cell) return select(active,...d.cell.split(":").map(Number),e.shiftKey);
    const axis=d.row===undefined?"col":"row", end=+d[axis];
    const start=e.shiftKey && active.band?.axis===axis ? active.band.start : end;
    select(active,+(d.row??active.selection.r),+(d.col??0),false,"none",{axis,start,end});
  };
  grid.ondblclick=e=>{
    if (e.target.closest(".mxCell") && !field.disabled) {field.focus();field.select();}
  };
  viewport.onkeydown=e=>{
    if (!valid(active)) return;
    const t=active, {r,c}=(e.shiftKey && t.end) || t.selection, m=t.geometry.merged.get(key(r,c));
    const dest={ArrowDown:[r+1+(m?.h||0),c],ArrowUp:[r-1,c],ArrowRight:[r,c+1+(m?.w||0)],
      ArrowLeft:[r,c-1],Home:[r,0],End:[r,columns(t,r).viewSize-1]}[e.key];
    if (dest) {
      e.preventDefault();
      select(t,...dest,e.shiftKey,"cell");
    } else if (!field.disabled && (e.key==="Delete" || e.key==="Backspace")) {
      e.preventDefault();
      cellChange({value:"",type:"Text"});
    } else if (!field.disabled && (e.key==="F2" || e.key==="Enter" || e.key.length===1 && !e.ctrlKey && !e.metaKey && !e.altKey)) {
      e.preventDefault();
      field.focus();
      field.select();
      if (e.key.length===1) {
        field.value=e.key;
        field.dispatchEvent(new Event("input"));
      }
    }
  };
  let editSession;
  const sheetTsv="application/x-bettertools-sheet-tsv";
  function encodeField(value) {
    return /["\t\n\r]/.test(value) ? '"'+value.replaceAll('"','""')+'"' : value;
  }
  function copyRange(t) {
    if (!t.end && !t.band) return encodeField(display(model(t,t.selection.r,t.selection.c)));
    const a=selection(t), used=extent(t), rows=[];
    if (a.r<0) { a.r=0; a.end=used.height-1; }
    if (a.c<0) { a.c=0; a.right=Math.max(0,used.widths.get(row(t,a.r).grid)-1); }
    a.grid=row(t,a.r).grid;
    if (!checkSelection(t,a)) return;
    for (let r=a.r;r<=a.end;r++) {
      const values=[];
      for (let c=a.c;c<=a.right;c++) {
        const id=key(r,c), span=t.geometry.covered.get(id) || t.geometry.merged.get(id);
        if (span && (span.r<a.r || span.r+span.h>a.end || span.c<a.c || span.c+span.w>a.right)) {
          status(tr("Выделите объединённую ячейку целиком"),true);
          return;
        }
        values.push(t.geometry.covered.has(id)?"":encodeField(display(model(t,r,c))));
      }
      rows.push(values.join("\t"));
    }
    return rows.join("\n");
  }
  document.addEventListener("copy",e=>{
    if (!valid(active) || document.activeElement!==viewport || !e.clipboardData) return;
    e.preventDefault();
    const text=copyRange(active);
    if (text===undefined) return;
    try {
      e.clipboardData.setData("text/plain",text);
      // Disambiguate a single column from unstructured multiline text.
      e.clipboardData.setData(sheetTsv,"1");
    } catch { status(tr("Не удалось скопировать ячейку"),true); }
  });
  function decodeRange(data,height,width) {
    const text=data.getData("text/plain").replace(/\r\n?/g,"\n");
    const internal=data.getData(sheetTsv);
    if (!internal && !text.includes("\t")) return [[text]];
    const rows=[[]], token=/"((?:[^"]|"")*)"(?=\t|\n|$)|[^\t\n]*/y;
    let start=0;
    while (start<=text.length) {
      token.lastIndex=start;
      const match=token.exec(text);
      if (rows.length>height || rows.at(-1).length>=width) return;
      rows.at(-1).push(match[1]===undefined ? match[0] : match[1].replaceAll('""','"'));
      start=token.lastIndex+1;
      if (text[token.lastIndex]==="\n") {
        if (start===text.length && !internal) break;
        rows.push([]);
      }
    }
    return rows;
  }
  viewport.onpaste=e=>{
    const t=active;
    if (!valid(t) || readOnly(t) || e.target!==viewport || !e.clipboardData?.types.includes("text/plain")) return;
    e.preventDefault();
    const {r,c}=range(t), gid=row(t,r).grid, updates={};
    const rows=decodeRange(e.clipboardData,t.sheet.viewHeight-r,columns(t,r).viewSize-c);
    if (!rows) return status(tr("Диапазон выходит за границы листа"),true);
    const single=rows.length===1 && rows[0].length===1;
    const spans=t.sheet.merges.filter(m=>m.r===-1 && m.grid===gid);
    for (const [dy,values] of rows.entries()) {
      if (row(t,r+dy).grid!==gid) return status(tr("Выбраны разные сетки колонок"),true);
      if (!single && spans.some(m=>m.c<c+values.length && m.c+m.w>=c))
        return status(tr("Сначала разделите пересекающиеся объединения"),true);
      for (const [dx,value] of values.entries()) {
        const id=key(r+dy,c+dx), cell=model(t,r+dy,c+dx);
        if (t.geometry.covered.has(id) || (!single && t.geometry.merged.has(id)))
          return status(tr("Сначала разделите пересекающиеся объединения"),true);
        if (cell.special) return status(tr("В выделении есть ячейка только для чтения"),true);
        const content=cell.type==="Parameter" ? value.replace(/^<([^<>]+)>$/u,"$1") : value;
        if (cell.value===content) continue;
        if ((content.length>131070 || content.length>65535 && [...content].length>65535) ||
            /[^\t\n\u0020-\uD7FF\uE000-\uFFFD\u{10000}-\u{10FFFF}]/u.test(content))
          return status(tr("Недопустимое содержимое ячейки"),true);
        if (cell.type==="Parameter" && !/^[\p{L}_][\p{L}\p{N}_]*$/u.test(content))
          return status(tr("Укажите имя параметра без пробелов и угловых скобок"),true);
        updates[id]={value:content};
      }
    }
    if (Object.keys(updates).length) change(t,updates);
  };
  field.onfocus=()=>{editSession={};};
  field.oninput=()=>cellChange({value:field.value},editSession);
  field.onkeydown=e=>{
    if (e.key==="Enter" && !e.shiftKey || e.key==="Escape") {
      e.preventDefault();
      if (e.key==="Escape" && active.history.at(-1)?.session===editSession) history(active,false);
      viewport.focus();
    }
  };
  $("sheetType").onchange=e=>cellChange({type:e.target.value});
  $("sheetSize").onchange=e=>{
    if (e.target.value && e.target.checkValidity()) cellChange({size:+e.target.value});
    else sync(active);
  };
  for (const [suffix,prop] of Object.entries(buttonProps))
    $("sheet"+suffix).onclick=e=>cellChange({[prop]:e.currentTarget.getAttribute("aria-pressed")!=="true"});
  for (const side of aligns) $("sheet"+side).onclick=()=>cellChange({align:side});
  $("sheetWrap").onclick=e=>cellChange({wrap:e.currentTarget.getAttribute("aria-pressed")==="true"?"Cut":"Wrap"});
  $("sheetMerge").onclick=()=>{
    const t=active, a=range(t);
    if (!a.h && !a.w) return;
    for (let y=a.r;y<=a.r+a.h;y++) {
      if (row(t,y).grid!==row(t,a.r).grid) return status(tr("Выбраны разные сетки колонок"),true);
      for (let x=a.c;x<=a.c+a.w;x++) {
        const id=key(y,x);
        if (t.geometry.covered.has(id) || t.geometry.merged.has(id))
          return status(tr("Сначала разделите пересекающиеся объединения"),true);
        if ((y!==a.r || x!==a.c) && model(t,y,x).value)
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
      }
    }
    if (Object.keys(updates).length) change(t,updates,null,true);
  }
  $("sheetBorders").onclick=()=>{
    const t=active, dialog=$("sheetBorderDialog");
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
    const rk=rowKey(r), ck=colKey(r,c);
    const inputs={sheetName:rename?a.name:"",sheetHeight:t.changes[rk]?.height ?? t.sheet.formats[row(t,r).f]?.height,
      sheetWidth:t.geometry.overrides.get(row(t,r).grid+":"+c) ?? width(t,r,c),sheetDetail:model(t,r,c).detail};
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
      input.value=id==="sheetHeight" && !(v>0)?"":v;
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
        if ($("sheetHeight").value && +$("sheetHeight").value!==+inputs.sheetHeight)
          patch[rk]={height:+$("sheetHeight").value};
        if ($("sheetWidth").value && +$("sheetWidth").value!==+inputs.sheetWidth) {
          const existing=Object.keys(t.changes).find(k=>k.startsWith("col:") &&
            row(t,k.split(":")[1]).grid===row(t,r).grid && +k.split(":")[2]===c);
          patch[existing||ck]={width:+$("sheetWidth").value};
        }
        if ($("sheetDetail").value!==inputs.sheetDetail) patch[key(r,c)]={detail:$("sheetDetail").value};
      }
      dialog.close();
      if (Object.keys(patch).length) change(t,patch);
    };
    dialog.showModal();
  }
  $("sheetProps").onclick=()=>properties("cell");
  $("sheetAssign").onclick=()=>properties("assign");
  $("sheetRename").onclick=()=>properties("rename");
  $("sheetRemove").onclick=()=>properties("remove");
  $("sheetCancel").onclick=()=>$("sheetDialog").close();
  areaPicker.onchange=()=>moveArea(areaPicker.value);
  function rescale(t) {
    if (!valid(t) || !t.geometry || !viewport.clientWidth) return;
    remember(t);
    t.scale=zoom.value;
    scale(t);
  }
  zoom.onchange=()=>rescale(active);
  // 首次尺寸通知可能早于 ide.js 声明 active，等页面脚本加载完再观察。
  document.addEventListener("DOMContentLoaded",()=>{
    new ResizeObserver(()=>{
      if (active?.scale==="fit" || active?.scale==="whole") rescale(active);
    }).observe(viewport);
  },{once:true});
  $("sheetNext").onclick=()=>{
    const q=normalized(search.value);
    if (!q) return search.focus();
    const t=active, hits=[];
    for (const el of grid.querySelectorAll(".mxCell.filled")) {
      if (normalized(el.textContent).includes(q)) hits.push(el.dataset.cell);
    }
    if (!hits.length) return status(tr("В макете нет совпадений"),true);
    const i=(hits.indexOf(key(t.selection.r,t.selection.c))+1)%hits.length;
    select(t,...hits[i].split(":").map(Number),false,"cell");
    status(tr("Совпадение {i} из {length}", { i: (i+1) + "", length: (hits.length) + "" }));
    search.focus();
  };
  search.onkeydown=e=>{if (e.key==="Enter") $("sheetNext").click();};
  return {prepare,render,sync,remember,history};
})();
