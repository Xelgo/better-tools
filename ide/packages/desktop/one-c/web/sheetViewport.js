// Geometry and XML extents are independent. Keep only the visible part of
// large grids in the DOM, with a margin for keyboard navigation and dragging.
window.sheetViewport=function({viewport,grid,row,columns,key,valid,element,box,
    geometry,paintCell,paintDrawings,readOnly,sync,remember}) {
  const z=()=>Number(grid.style.zoom)||1;
  const headHeight=23;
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
    if (t.scale!=="fit" && scrollLeft+clientWidth>=scrollWidth-220*z()) {
      const n=Math.ceil(clientWidth/z()/63)+8;
      for (const g of Object.values(s.grids)) {
        const next=Math.min(s.limits.columns,g.viewSize+n);
        if (next!==g.viewSize) changed=true;
        g.viewSize=next;
      }
    }
    return changed;
  }
  function layout(t) {
    if (t.scale!=="whole") {
      const scale=Number(t.scale)/100 || 1;
      const s=t.sheet;
      s.viewHeight=Math.min(s.limits.rows,Math.max(s.viewHeight,Math.ceil(viewport.clientHeight/scale/17)+24));
      if (t.scale!=="fit") for (const g of Object.values(s.grids))
        g.viewSize=Math.min(s.limits.columns,Math.max(g.viewSize,Math.ceil(viewport.clientWidth/scale/63)+8));
    }
    t.geometry=geometry(t);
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
    const head=grid.querySelector(".mxHeading");
    if (!head) return;
    const [left,right]=t.window.cols.get(row(t,r).grid);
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
        for (const x of [left,right]) box(element(frag,"mxEdge vert"),x,y,0,b-y);
        for (const top of [y,b]) box(element(frag,"mxEdge"),left,top,right-left,0);
      }
    }
  }
  function paint(t,force=false) {
    const {sizes,tops,gutter,rail,maxWidth,covered}=t.geometry;
    const x=viewport.scrollLeft/z(),y=viewport.scrollTop/z(),w=viewport.clientWidth/z(),h=viewport.clientHeight/z();
    const last=grid.offsetHeight;
    const full=t.sheet.viewHeight*Math.max(...Array.from(sizes.values(),xs=>xs.length-1))<6000;
    const [start,end]=full?[0,t.sheet.viewHeight]:bounds(tops,y,h,12);
    const cols=new Map();
    for (const [gid,xs] of sizes) cols.set(gid,full?[0,xs.length-1]:bounds(xs,x,w,5));
    if (!force && start===t.window?.start && end===t.window.end &&
        [...cols].every(([id,[a,b]])=>a===t.window.cols.get(id)?.[0] && b===t.window.cols.get(id)?.[1])) return false;
    t.window={start,end,cols};
    const frag=document.createDocumentFragment();
    const head=element(frag,"mxHeading");
    head.style.width=maxWidth+"px";
    const nums=element(frag,"mxNums");
    nums.style.height=Math.max(0,last-tops[0])+"px";
    const origins=new Set();
    for (let r=start;r<end;r++) {
      if (tops[r+1]===tops[r]) continue;
      const gid=row(t,r).grid, xs=sizes.get(gid), [left,right]=cols.get(gid);
      if (!t.noHeaders) {
        const num=box(element(nums,"mxNum",r+1),rail,tops[r]-tops[0],gutter-rail,tops[r+1]-tops[r]);
        num.dataset.row=r;
        if (!readOnly(t)) element(num,"mxGrip");
      }
      for (let c=left;c<right;c++) {
        if (xs[c]===xs[c+1]) continue;
        const m=covered.get(key(r,c));
        if (!m) paintCell(t,frag,r,c,xs);
        else if ((m.r<start || m.c<left) && !origins.has(m)) {
          origins.add(m);
          paintCell(t,frag,m.r,m.c,xs);
        }
      }
    }
    const settings=sheetPrint.options(t);
    for (const i of settings.horizontalPageBreak)
      if (tops[i]!==undefined) box(element(frag,"mxBreak"),gutter,tops[i],maxWidth-gutter,0);
    for (const i of settings.verticalPageBreak) {
      const x=sizes.get("")?.[i];
      if (x!==undefined) box(element(frag,"mxBreak vert"),x,tops[0],0,last-tops[0]);
    }
    paintDrawings(t,frag);
    names(t,head,nums,frag);
    const previous=grid.querySelector(".mxWindow");
    const layer=document.createElement("div");
    layer.className="mxWindow";
    layer.append(frag);
    if (previous) previous.replaceWith(layer);
    else grid.prepend(layer);
    return true;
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
  return {layout,paint,header,ensure,schedule};
};
