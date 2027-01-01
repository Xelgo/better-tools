// Copyright (c) 2026 1c-form-viewer contributors. MIT, see licenses/BSLEdit/LICENSE.
window.sheetLayout=function({row,columns,areas,key,rowKey}) {
  // Layout adapted from BSLEdit 1c-preview-core/template-preview.js (MIT, licenses/BSLEdit).
  const heading=23, widthPx=7/8, heightPx=1/3;
  const canvas=document.createElement("canvas").getContext("2d");
  function format(t,r,c,saved=false) {
    const s=t.sheet, rec=row(t,r), cell=rec.cells[c], grid=columns(t,r);
    const fmt={};
    for (const i of [s.default,grid.f,grid.cols[c],rec.f,cell?.f]) {
      const layer=s.formats[i];
      if (layer?.border!==undefined) for (const edge of edges) delete fmt[edge+"Border"];
      Object.assign(fmt,layer);
    }
    if (saved) return fmt;
    const draft=t.changes[key(r,c)];
    if (draft?.borderColor) fmt.borderColor=draft.borderColor;
    for (const [prop,kind] of Object.entries(draft?.borders || {}))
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
      vertical:fmt.verticalAlignment || "Top",strikeout:font.strikeout==="true",
      textColor:fmt.textColor,backColor:fmt.backColor,indent:Number(fmt.indent)||0,numberFormat:fmt.format||"",
      scale:(Number(font.scale)||100)/100,
      bold:font.bold==="true",italic:font.italic==="true",underline:font.underline==="true",
      size:Math.abs(Number(font.height)) || 10,face:font.faceName || "Arial",fmt,
      ...t.changes[key(r,c)]
    };
  }
  function display(m) {
    return m.type==="Parameter" && m.value ? "<"+m.value+">" : m.value;
  }
  function fontStyle(m) {
    return (m.italic?"italic ":"")+(m.bold?"bold ":"")+m.size*m.scale+"pt "+JSON.stringify(m.face)+",Arial,sans-serif";
  }
  function width(t,r,c) {
    const g=columns(t,r), s=t.sheet;
    return Number(s.formats[g.cols[c]]?.width || s.formats[g.f]?.width || s.formats[s.default]?.width || 72);
  }
  function merges(t) {
    const map=new Map();
    const skipped=new Map();
    for (const m of t.sheet.unmerges) {
      if (!skipped.has(m.r)) skipped.set(m.r,[]);
      skipped.get(m.r).push(m);
    }
    for (const m of t.sheet.merges) {
      if (m.r>=0) map.set(key(m.r,m.c),m);
      else for (let r=0;r<t.sheet.viewHeight;r++) {
        if (row(t,r).grid!==m.grid || skipped.get(r)?.some(u=>u.c<=m.c+m.w && u.c+u.w>=m.c)) continue;
        map.set(key(r,m.c),{...m,r,h:0,column:true});
      }
    }
    for (const [id,v] of Object.entries(t.changes)) if (id.startsWith("merge:")) {
      const [,r,c]=id.split(":").map(Number);
      if (v.h || v.w) map.set(key(r,c),{r,c,...v});
      else map.delete(key(r,c));
    }
    return map;
  }
  function geometry(t) {
    const s=t.sheet, tops=[heading], sizes=new Map(), merged=merges(t), covered=new Map();
    const rail=areas(t).some(a=>a.c<0)?116:0, gutter=rail+42;
    const overrides=new Map(), added=new Map();
    for (const [id,v] of Object.entries(t.changes)) if (id.startsWith("col:")) {
      const [,r,c]=id.split(":");
      overrides.set(row(t,r).grid+":"+c,v.width);
    } else if (/^\d+:\d+$/.test(id)) {
      const [r,c]=id.split(":").map(Number);
      if (!row(t,r).cells[c]) {
        if (!added.has(r)) added.set(r,[]);
        added.get(r).push(c);
      }
    }
    let maxWidth=0;
    for (let r=0;r<s.viewHeight;r++) {
      const rec=row(t,r), g=columns(t,r);
      if (!sizes.has(rec.grid)) {
        const xs=[gutter];
        let total=0;
        for (let c=0;c<g.viewSize;c++) {
          const units=overrides.get(rec.grid+":"+c) ?? width(t,r,c);
          total+=Math.max(0,units)*widthPx;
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
      const height=Number(t.changes[rowKey(r)]?.height ?? s.formats[rec.f]?.height ??
        s.formats[columns(t,r).f]?.height ?? s.formats[s.default]?.height ?? 0);
      let h=height>0 ? Math.round(height*heightPx) : 17;
      if (height<=0) {
        const cells=Object.keys(rec.cells).map(Number);
        if (added.has(r)) cells.push(...added.get(r));
        for (const c of cells) {
          const id=key(r,c), m=merged.get(id);
          if (covered.has(id) || m?.h) continue;
          const cell=model(t,r,c);
          const em=Math.round(cell.size*cell.scale*4/3);
          const lineHeight=Math.round(em*4/3);
          h=Math.max(h,lineHeight);
          if (!cell.value) continue;
          let lines=display(cell).split("\n").length;
          // Parameter names are placeholders, not the wrapped runtime value.
          if (cell.wrap==="Wrap" && cell.type!=="Parameter") {
            const px=xs[c+1+(m?.w||0)]-xs[c]-6-cell.indent*7;
            if (px>10) {
              canvas.font=fontStyle(cell);
              lines=display(cell).split("\n").reduce((n,line)=>n+Math.max(1,Math.ceil(canvas.measureText(line).width/(px+2))),0);
            }
          }
          h=Math.max(h,lines*lineHeight+2);
        }
      }
      if (height<0) h=Math.min(h,Math.round(-height*heightPx));
      tops.push(tops[r]+Math.max(3,h));
    }
    return {sizes,tops,maxWidth,merged,covered,overrides,rail,gutter};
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
      el.style.justifyContent=({Center:"center",Bottom:"flex-end"})[m.vertical] || "flex-start";
      if (m.indent && m.align!=="Center")
        el.style[m.align==="Right"?"paddingRight":"paddingLeft"]=(3+m.indent*7)+"px";
      el.style.textAlign=({Right:"right",Center:"center"})[m.align] || "left";
      if (m.fmt.bySelectedColumns==="true" && !span) {
        let last=c;
        // Spare columns must not shift a centred heading.
        while (last+2<xs.length && format(t,r,last+1).bySelectedColumns==="true" &&
               !model(t,r,last+1).value) last++;
        el.style.overflow="visible";
        content.style.width=(xs[last+1]-xs[c]-6)+"px";
        content.style.alignSelf="flex-start";
        content.style.pointerEvents="none";
      } else if (m.wrap==="Auto" && m.type!=="Parameter" && !span) {
        // A label may spill only into empty neighbours. Centred labels need equal space on both sides.
        const free=x=>!covered.has(key(r,x)) && !merged.has(key(r,x)) && !model(t,r,x).value;
        let lo=c,hi=c;
        while (m.align!=="Left" && lo>0 && free(lo-1)) lo--;
        while (m.align!=="Right" && hi+2<xs.length && free(hi+1)) hi++;
        const left=xs[c]-xs[lo], after=xs[hi+1]-right;
        const extra=m.align==="Center"?2*Math.min(left,after):left+after;
        content.classList.add("mxSpill");
        content.style.maxWidth="calc(100% + "+extra+"px)";
      } else if (span) el.classList.add("cut");
      el.style.textDecoration=[m.underline?"underline":"",m.strikeout?"line-through":""].join(" ");
      if (m.textColor) el.style.color=color(t,m.textColor);
    }
    if (m.backColor) el.style.backgroundColor=color(t,m.backColor);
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
  function paintDrawings(t,parent) {
    const {tops,sizes}=t.geometry;
    for (const d of t.sheet.drawingItems) {
      const xs=sizes.get(row(t,d.beginRow).grid);
      const x=xs[d.beginColumn]+d.beginColumnOffset*heightPx, y=tops[d.beginRow]+d.beginRowOffset*heightPx;
      const w=xs[d.endColumn]+d.endColumnOffset*heightPx-x, h=tops[d.endRow]+d.endRowOffset*heightPx-y;
      if (![x,y,w,h].every(Number.isFinite)) continue;
      const boxEl=box(element(parent,"mxDrawing"),x,y,w>0?w:60,h>0?h:20);
      const fmt=t.sheet.formats[d.formatIndex] || {}, font=t.sheet.fonts[fmt.font];
      const url=d.pictureIndex && (t.sheet.pictures[d.pictureIndex] || t.sheet.pictures[d.pictureIndex-1]);
      if (url) {
        const image=new Image();
        image.src=url;
        image.alt=d.text;
        image.style.objectFit=({Stretch:"fill",RealSize:"none"})[d.size] || "contain";
        boxEl.append(image);
      } else {
        boxEl.textContent=d.text;
        if (font) boxEl.style.font=fontStyle({size:Number(font.height)||8,face:font.faceName||"Arial",scale:1,
          bold:font.bold==="true",italic:font.italic==="true"});
        if (d.kind==="Text" || d.kind==="Rectangle") boxEl.style.border="1px solid "+(color(t,fmt.borderColor)||"#111");
      }
      boxEl.style.backgroundColor=color(t,fmt.backColor);
      boxEl.style.color=color(t,fmt.textColor);
    }
  }
  return {heading,widthPx,heightPx,edges,format,model,display,width,geometry,element,box,color,paintCell,paintDrawings};
};
