// Settings belong to this preview only. A page is rendered on demand from the editor's draft.
window.sheetPrint=(()=>{
  const mm=96/25.4;
  function column(n) {
    return (n>=26?column(Math.floor(n/26)-1):"")+String.fromCharCode(65+n%26);
  }
  function address(r,c,end,right) {
    return column(c)+(r+1)+":"+column(right)+(end+1);
  }
  function range(value,height,width) {
    if (!value) return [0,0,height,width];
    const parts=/^([A-Z]+)(\d+):([A-Z]+)(\d+)$/.exec(value.toUpperCase());
    if (!parts) return;
    const index=s=>[...s].reduce((n,ch)=>n*26+ch.charCodeAt(0)-64,0);
    const r=+parts[2]-1,c=index(parts[1])-1,end=+parts[4],right=index(parts[3]);
    if (r>=0 && r<end && end<=height && c>=0 && c<right && right<=width) return [r,c,end,right];
  }
  // Coordinates use half-open ranges. An oversized row or column occupies its own clipped page.
  function slices(edges,start,end,limit) {
    const result=[];
    while (start<end) {
      let next=start+1;
      while (next<end && edges[next+1]-edges[start]<=limit) next++;
      result.push({start,next,clipped:edges[next]-edges[start]>limit});
      start=next;
    }
    return result;
  }

  function open(t,selected,used,paintCell) {
    const dialog=$("sheetPrintDialog"),paper=$("printPage"),view=$("printViewport"),content=$("printContent");
    const area=$("printArea"),repeat=$("printRepeat"),zoom=$("printZoom");
    const back=$("printBack"),forward=$("printForward"),position=$("printPosition"),error=$("printError");
    const {tops,sizes,covered}=t.geometry,xs=sizes.get("");
    const width=Math.max(1,used.widths.get("")),height=used.height;
    const picked=address(Math.max(0,selected.r),Math.max(0,selected.c),
      selected.end<0?height-1:selected.end,selected.right<0?width-1:selected.right);
    for (const control of dialog.querySelectorAll("input,select")) {
      if (control.tagName==="SELECT") control.selectedIndex=0;
      else control.value=control.defaultValue;
    }
    area.value=t.end || t.band ? picked : "";
    repeat.value="";
    let page=0,layout;

    function calculate() {
      const requested=area.value.trim();
      const bounds=range(requested,requested?t.sheet.viewHeight:height,requested?xs.length-1:width);
      if (!bounds) throw Error(tr("Укажите область в пределах макета, например A1:G80."));
      const [r,c,end,right]=bounds;
      let first=r;
      if (repeat.value.trim()) {
        const match=/^(\d+)(?:[:–-](\d+))?$/.exec(repeat.value.trim());
        const last=Number(match?.[2] ?? match?.[1]);
        if (!match || Number(match[1])!==r+1 || last>end || last<=r)
          throw Error(tr("Повтор должен начинаться с первой строки области. Укажите строки, например 1:2."));
        first=last;
      }
      const margin=$("printMargin"),scale=$("printScale");
      if (!margin.checkValidity() || !scale.checkValidity())
        throw Error(tr("Укажите поля от 0 до 90 мм и масштаб печати от 25 до 400%."));
      const inset=+margin.value*mm, factor=+scale.value/100;
      const dimensions=$("printPaper").value==="A4"?[210,297]:[297,420];
      if ($("printSide").value==="landscape") dimensions.reverse();
      const [w,h]=dimensions.map(n=>n*mm);
      const innerWidth=(w-2*inset)/factor, innerHeight=(h-2*inset)/factor;
      const header=tops[first]-tops[r];
      if (header>=innerHeight) throw Error(tr("Повторяемые строки не помещаются на странице."));
      const rows=slices(tops,first,end,innerHeight-header), cols=slices(xs,c,right,innerWidth);
      if (!rows.length) rows.push({start:first,next:first});
      return {r,c,first,rows,cols,header,w,h,inset,factor,count:rows.length*cols.length};
    }

    function band(start,end,left,right,offset) {
      if (start===end) return;
      const part=document.createElement("div"), origin=document.createElement("div");
      const factor=layout.factor;
      part.className="printBand";
      Object.assign(part.style,{left:"0",top:offset*factor+"px",width:xs[right]-xs[left]+"px",
        height:tops[end]-tops[start]+"px", transform:"scale("+factor+")"});
      Object.assign(origin.style,{position:"absolute",left:-xs[left]+"px",top:-tops[start]+"px"});
      const drawn=new Set();
      for (let r=start;r<end;r++) for (let c=left;c<right;c++) {
        const span=covered.get(r+":"+c);
        if (!span) paintCell(t,origin,r,c,xs);
        else if (!drawn.has(span) && (span.r<start || span.c<left) && span.r>=layout.r && span.c>=layout.c) {
          drawn.add(span);
          paintCell(t,origin,span.r,span.c,xs);
        }
      }
      part.append(origin);
      content.append(part);
    }

    function magnify() {
      if (layout) paper.style.zoom=zoom.value==="fit"?
        Math.max(.1,(view.clientWidth-34)/layout.w):parseInt(zoom.value,10)/100;
    }
    function show(n) {
      page=n;
      const {rows,cols,count,header,r,first,w,h,inset}=layout;
      const row=rows[Math.floor(n/cols.length)],col=cols[n%cols.length];
      paper.hidden=false;
      error.hidden=true;
      Object.assign(paper.style,{width:w+"px",height:h+"px"});
      content.style.inset=inset+"px";
      content.replaceChildren();
      band(r,first,col.start,col.next,0);
      band(row.start,row.next,col.start,col.next,header);
      back.disabled=n===0;
      forward.disabled=n===count-1;
      position.textContent=tr("Страница {number} из {count}",{number:n+1,count})+" · "+
        address(n<cols.length?r:row.start,col.start,row.next-1,col.next-1)+
        (row.clipped || col.clipped ? tr(" · Часть ячейки обрезана") : "");
      magnify();
      view.scrollTo(0,0);
    }
    function update() {
      try {
        layout=calculate();
        show(0);
      } catch (reason) {
        layout=null;
        paper.hidden=back.disabled=forward.disabled=true;
        position.textContent="";
        error.textContent=reason.message;
        error.hidden=false;
      }
    }

    const observer=new ResizeObserver(magnify);
    observer.observe(view);
    $("printSetup").onchange=update;
    $("printSelection").onclick=()=>{area.value=picked;update();};
    $("sheetPrintClose").onclick=()=>dialog.close();
    back.onclick=()=>show(page-1);
    forward.onclick=()=>show(page+1);
    zoom.onchange=magnify;
    dialog.onclose=()=>{
      observer.disconnect();
      content.replaceChildren();
      $("printSetup").onchange=$("printSelection").onclick=back.onclick=forward.onclick=zoom.onchange=null;
      dialog.onclose=null;
    };
    dialog.showModal();
    update();
  }
  return {open};
})();
