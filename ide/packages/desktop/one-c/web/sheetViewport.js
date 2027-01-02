// Geometry and XML extents are independent. Keep only the visible part of
// large grids in the DOM, with a margin for keyboard navigation and dragging.
window.sheetViewport=function({viewport,grid,row,columns,key,valid,element,box,
    geometry,appendRows,paintCell,paintDrawings,readOnly,sync,remember}) {
  const z=()=>Number(grid.style.zoom)||1;
  const headHeight=23;
  // One visible sheet. Never retain a detached DOM per open document.
  let current;
  function ensure(t,r,c) {
    const s=t.sheet, g=columns(t,r), limits=s.limits;
    const height=Math.min(limits.rows,Math.max(s.viewHeight,r+1));
    const size=Math.min(limits.columns,Math.max(g.viewSize,c+1));
    if (height===s.viewHeight && size===g.viewSize) return false;
    s.viewHeight=height;
    g.viewSize=size;
    return true;
  }
  function grow(t) {
    if (t.scale==="whole") return false;
    const {scrollTop,scrollLeft,clientWidth,clientHeight,scrollHeight,scrollWidth}=viewport;
    const s=t.sheet;
    let changed=false;
    if (scrollTop+clientHeight>=scrollHeight-120*z())
      changed=ensure(t,s.viewHeight+Math.ceil(clientHeight/z()/17)+24,0);
    let wider=false;
    if (t.scale!=="fit" && scrollLeft+clientWidth>=scrollWidth-220*z()) {
      const n=Math.ceil(clientWidth/z()/63)+8;
      for (const g of Object.values(s.grids)) {
        const next=Math.min(s.limits.columns,g.viewSize+n);
        if (next!==g.viewSize) wider=true;
        g.viewSize=next;
      }
    }
    if (wider) return true;
    if (changed) {
      if (!t.geometry.sizes.has("") || s.merges.some(m=>m.r<0)) return true;
      appendRows(t,t.geometry);
      const tops=t.geometry.tops;
      grid.style.height=tops.at(-1)+"px";
      grid.setAttribute("aria-rowcount",s.viewHeight);
      current.nums.style.height=(tops.at(-1)-tops[0])+"px";
    }
    return false;
  }
  function layout(t) {
    if (t.scale!=="whole") {
      const scale=Number(t.scale)/100 || 1;
      const s=t.sheet;
      s.viewHeight=Math.min(s.limits.rows,Math.max(s.viewHeight,Math.ceil(viewport.clientHeight/scale/17)+24));
      if (t.scale!=="fit") for (const g of Object.values(s.grids))
        g.viewSize=Math.min(s.limits.columns,Math.max(g.viewSize,Math.ceil(viewport.clientWidth/scale/63)+8));
    }
    t.geometry=geometry(t,Number(t.scale)?viewport.clientWidth*100/Number(t.scale)+300:0);
    const {rail,gutter,tops,maxWidth}=t.geometry;
    grid.style.setProperty("--rail",rail+"px");
    grid.style.setProperty("--gutter",gutter+"px");
    grid.style.setProperty("--heading",tops[0]+"px");
    grid.style.width=maxWidth+"px";
    grid.style.height=tops.at(-1)+"px";
    grid.setAttribute("aria-rowcount",t.sheet.viewHeight);
    grid.setAttribute("aria-colcount",columns(t,t.selection.r).viewSize);
  }
  function index(xs,x) {
    let lo=0,hi=xs.length-1;
    while (lo<hi) {
      const mid=(lo+hi)>>1;
      if (xs[mid+1]<=x) lo=mid+1;
      else hi=mid;
    }
    return lo;
  }
  function bounds(xs,offset,span,margin) {
    return [Math.max(0,index(xs,offset)-margin),Math.min(xs.length-1,index(xs,offset+span)+margin+1)];
  }
  function header(t) {
    const {r,c}=t.selection, {sizes,tops}=t.geometry;
    const xs=sizes.get(row(t,r).grid);
    const {head,cols}=current;
    const writable=!readOnly(t);
    if (current.headerXs===xs && current.writable===writable) return;
    current.headerXs=xs;
    current.writable=writable;
    const [left,right]=cols.get(row(t,r).grid);
    head.querySelectorAll(".mxCol,.mxCorner").forEach(el=>el.remove());
    if (!t.noHeaders) for (let i=left;i<right;i++) {
      if (xs[i]===xs[i+1]) continue;
      const col=box(element(head,"mxCol"+(i===c?" sel":""),i+1),xs[i],tops[0]-headHeight,xs[i+1]-xs[i],headHeight);
      col.dataset.col=i;
      if (!readOnly(t)) element(col,"mxGrip");
    }
    element(head,"mxCorner",t.geometry.rail?tr("Области"):"◩").title=tr("Выделить всё");
  }
  function names(t,head,nums,frag) {
    const {tops,sizes,maxWidth,rail,labels}=t.geometry;
    for (const a of labels) {
      if (a.c<0 && a.r>=0 && a.end>=a.r && a.end<t.sheet.viewHeight) {
        const y=tops[a.r], h=tops[a.end+1]-y;
        const tag=box(element(nums,"mxArea",a.name),a.lane*116,y-tops[0],Math.min(116,rail),h);
        tag.title=a.name+" · "+(a.r+1)+"–"+(a.end+1);
        tag.dataset.area=a.index;
        for (const edge of [y,y+h]) box(element(frag,"mxEdge"),0,edge-1,maxWidth,0);
      } else if (a.c>=0) {
        const xs=sizes.get(a.grid || row(t,Math.max(0,a.r)).grid);
        if (!xs) continue;
        const left=xs[a.c],right=xs[a.right+1];
        const y=tops[Math.max(0,a.r)],b=a.end<0?tops.at(-1):tops[a.end+1];
        if (![left,right,y,b].every(Number.isFinite)) continue;
        const tag=box(element(head,"mxTitle",a.name),left,a.lane*21,right-left,21);
        tag.dataset.area=a.index;
        tag.title=a.name+" · "+(a.c+1)+"–"+(a.right+1);
        for (const x of [left,right]) {
          const edge=box(element(frag,"mxEdge vert"),x,y,0,b-y);
          if (a.end<0) edge.style.height="calc(100% - "+y+"px)";
        }
        for (const top of [y,b]) {
          const edge=box(element(frag,"mxEdge"),left,top,right-left,0);
          if (a.end<0 && top===b) edge.style.top="100%";
        }
      }
    }
  }
  function selectedHeader(t,axis,i) {
    const band=t.band;
    if (band?.axis!==axis) return i===(axis==="row"?t.selection.r:t.selection.c);
    return i>=Math.min(band.start,band.end) && i<=Math.max(band.start,band.end);
  }
  function highlightRow(t,r,{cells,num}) {
    num?.classList.toggle("sel",selectedHeader(t,"row",r));
    const {rect:a,used}=current;
    const gid=row(t,r).grid;
    const inRows=(t.end || t.band) && (a.r<0 ? r<used.height && gid===a.grid : a.r<=r && r<=a.end);
    if (!inRows && r!==t.selection.r) return;
    for (const el of cells.children) {
      const id=el.dataset.cell,c=Number(id.slice(id.indexOf(":")+1));
      if (r===t.selection.r && c===t.selection.c) el.classList.add("picked");
      if (inRows && (a.c<0 ? c<used.widths.get(gid) : a.c<=c && c<=a.right)) el.classList.add("inRange");
    }
  }
  function highlight(t,rect,used) {
    header(t);
    current.rect=rect;
    current.used=used;
    for (const el of current.head.querySelectorAll(".mxCol"))
      el.classList.toggle("sel",selectedHeader(t,"col",+el.dataset.col));
    for (const el of current.layer.querySelectorAll(".picked,.inRange")) el.classList.remove("picked","inRange");
    for (const [r,entry] of current.rows) highlightRow(t,r,entry);
  }
  function createLayer(t,cols) {
    const {tops,gutter,maxWidth}=t.geometry;
    const layer=document.createElement("div");
    layer.className="mxWindow";
    const head=element(layer,"mxHeading");
    head.style.width=maxWidth+"px";
    const nums=element(layer,"mxNums");
    nums.style.height=Math.max(0,parseFloat(grid.style.height)-tops[0])+"px";
    const settings=sheetPrint.options(t);
    for (const i of settings.horizontalPageBreak)
      if (tops[i]!==undefined) box(element(layer,"mxBreak"),gutter,tops[i],maxWidth-gutter,0);
    for (const i of settings.verticalPageBreak) {
      const x=t.geometry.sizes.get("")?.[i];
      if (x!==undefined) box(element(layer,"mxBreak vert"),x,tops[0],0).style.bottom="0";
    }
    paintDrawings(t,layer);
    names(t,head,nums,layer);
    return {layer,head,nums,cols,rows:new Map()};
  }
  function makeCells(t,r) {
    const {sizes,covered}=t.geometry;
    const gid=row(t,r).grid, xs=sizes.get(gid), [left,right]=current.cols.get(gid);
    const cells=document.createElement("div");
    cells.className="mxRow";
    cells.setAttribute("role","row");
    cells.setAttribute("aria-rowindex",r+1);
    let first=true;
    for (let c=left;c<right;c++) {
      if (xs[c]===xs[c+1]) continue;
      const m=covered.get(key(r,c));
      if (!m) paintCell(t,cells,r,c,xs);
      else if (first && m.r===r) paintCell(t,cells,r,m.c,xs);
      first=false;
    }
    return cells;
  }
  function refreshRow(t,r) {
    const entry=current.rows.get(r);
    if (!entry) return;
    const cells=makeCells(t,r);
    entry.cells.replaceWith(cells);
    entry.cells=cells;
  }
  function paintRows(t,start,end) {
    const {tops,covered,sizes}=t.geometry;
    const {layer,rows,cols}=current;
    const wanted=new Set();
    let first=start;
    while (first<end && tops[first+1]===tops[first]) first++;
    // A tall merge may begin well above this window. Keep its origin exactly once.
    if (covered.size && first<end) {
      const gid=row(t,first).grid, xs=sizes.get(gid), [left,right]=cols.get(gid);
      for (let c=left;c<right;c++) {
        if (xs[c]===xs[c+1]) continue;
        const m=covered.get(key(first,c));
        if (m && m.r<first) wanted.add(m.r);
      }
    }
    for (let r=first;r<end;r++) if (tops[r+1]!==tops[r]) wanted.add(r);
    for (const [r,entry] of rows) if (!wanted.has(r)) {
      entry.cells.remove();
      entry.num?.remove();
      rows.delete(r);
    }
    const {gutter,rail}=t.geometry;
    let next;
    for (const r of [...wanted].reverse()) {
      let entry=rows.get(r);
      if (!entry) {
        const cells=makeCells(t,r);
        layer.insertBefore(cells,next?.cells || null);
        let num;
        if (!t.noHeaders) {
          num=box(document.createElement("div"),rail,tops[r]-tops[0],gutter-rail,tops[r+1]-tops[r]);
          num.className="mxNum";
          num.textContent=r+1;
          num.dataset.row=r;
          if (!readOnly(t)) element(num,"mxGrip");
          current.nums.insertBefore(num,next?.num || null);
        }
        entry={cells,num};
        rows.set(r,entry);
        if (current.rect) highlightRow(t,r,entry);
      }
      next=entry;
    }
  }
  function paint(t,force=false) {
    const {sizes,tops}=t.geometry;
    const x=viewport.scrollLeft/z(),y=viewport.scrollTop/z(),w=viewport.clientWidth/z(),h=viewport.clientHeight/z();
    const [start,end]=bounds(tops,y,h,12);
    const cols=new Map();
    for (const [gid,xs] of sizes) cols.set(gid,bounds(xs,x,w,5));
    const rebuild=force || !current || [...cols].some(([id,[a,b]])=>
      a!==current.cols.get(id)?.[0] || b!==current.cols.get(id)?.[1]);
    if (!rebuild && start===current.start && end===current.end) return false;
    const previous=current?.layer;
    if (rebuild) current=createLayer(t,cols);
    current.start=start;
    current.end=end;
    paintRows(t,start,end);
    if (rebuild) {
      if (previous?.parentNode===grid) previous.replaceWith(current.layer);
      else grid.prepend(current.layer);
    }
    return rebuild;
  }
  function update(t) {
    if (!valid(t) || !t.geometry || !viewport.clientWidth) return;
    const more=grow(t);
    if (more) {
      const width=grid.style.width;
      layout(t);
      if (t.scale==="fit") grid.style.width=width;
    }
    if (paint(t,more)) sync(t);
    remember(t);
  }
  let frame=0;
  function schedule() {
    if (frame) return;
    frame=requestAnimationFrame(()=>{frame=0;update(active);});
  }
  viewport.addEventListener("scroll",schedule);
  return {layout,paint,refreshRow,highlight,ensure,schedule};
};
