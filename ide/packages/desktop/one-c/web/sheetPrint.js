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
  function slices(edges,start,end,limit,breaks=[]) {
    const stops=new Set(breaks);
    const result=[];
    while (start<end) {
      let next=start+1;
      while (next<end && !stops.has(next) && edges[next+1]-edges[start]<=limit) next++;
      result.push({start,next,clipped:edges[next]-edges[start]>limit});
      start=next;
    }
    return result;
  }

  function options(t) {
    return {...t.sheet.printOptions,...t.changes.printOptions};
  }
  function commands(t,used,selected,change,locked) {
    const current=options(t);
    const save=patch=>change(t,{printOptions:patch},null,true);
    function headers() {
      const dialog=$("sheetHeaders"), form=dialog.querySelector("form");
      const fields=[...form.querySelectorAll("[name]")];
      fields.forEach(el=>el.value=current[el.name]??"");
      $("sheetHeaderCancel").onclick=()=>dialog.close();
      form.onsubmit=e=>{
        e.preventDefault();
        const patch={};
        for (const el of fields) {
          const value=el.type==="number"?+el.value:el.value;
          if (value!==(current[el.name]??"")) patch[el.name]=value;
        }
        dialog.close();
        if (Object.keys(patch).length) save(patch);
      };
      dialog.showModal();
    }
    const rect={r:Math.max(0,selected.r),end:selected.end<0?used.height-1:selected.end,
      c:Math.max(0,selected.c),right:selected.right<0?used.widths.get("")-1:selected.right};
    const col=t.band?.axis==="col", pageBreak=col?"verticalPageBreak":"horizontalPageBreak";
    const pos=col?rect.c:rect.r;
    const duplicate=current[pageBreak].includes(pos);
    const unsupported=locked || Object.keys(t.sheet.grids).length!==1;
    return [
      [tr("Колонтитулы…"),"file-text",headers,locked],
      [tr("Задать область печати"),"square-dashed",()=>save({printArea:rect}),unsupported],
      [tr("Удалить область печати"),"eraser",()=>save({printArea:null}),locked || !current.printArea],
      [tr("Повторять на каждом листе"),"repeat",()=>save(col?
        {repeatColumns:{...rect,r:0,end:0}}:{repeatRows:{...rect,c:0,right:0}}),unsupported || !t.band],
      [tr("Удалить повторение"),"eraser",()=>save({repeatRows:null,repeatColumns:null}),
        locked || !(current.repeatRows || current.repeatColumns)],
      [tr("Вставить разрыв страницы"),"scissors",()=>save({[pageBreak]:[...current[pageBreak],pos]}),
        unsupported || !pos || duplicate],
      [tr("Удалить разрывы страниц"),"eraser",()=>save({horizontalPageBreak:[],verticalPageBreak:[]}),locked]
    ];
  }
  function open(t,selected,used,paintCell) {
    const settings=options(t);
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
    const print=settings.printArea, repeated=settings.repeatRows;
    area.value=print && print.r>=0 && print.c>=0?address(print.r,print.c,print.end,print.right):t.end || t.band ? picked : "";
    repeat.value=repeated && repeated.r>=0?(repeated.r+1)+":"+(repeated.end+1):"";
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
      const columnRepeat=settings.repeatColumns;
      const fixedEnd=columnRepeat?.c===c && columnRepeat.right<right?columnRepeat.right+1:c;
      const fixedWidth=xs[fixedEnd]-xs[c];
      if (fixedWidth>=innerWidth) throw Error(tr("Повторяемые колонки не помещаются на странице."));
      const rows=slices(tops,first,end,innerHeight-header,settings.horizontalPageBreak);
      const cols=slices(xs,fixedEnd,right,innerWidth-fixedWidth,settings.verticalPageBreak);
      if (!cols.length) cols.push({start:fixedEnd,next:fixedEnd});
      if (!rows.length) rows.push({start:first,next:first});
      return {r,c,first,fixedEnd,fixedWidth,rows,cols,header,w,h,inset,factor,count:rows.length*cols.length};
    }

    function band(start,end,left,right,offset,horizontal=0) {
      if (start===end) return;
      const part=document.createElement("div"), origin=document.createElement("div");
      const factor=layout.factor;
      part.className="printBand";
      Object.assign(part.style,{left:horizontal*factor+"px",top:offset*factor+"px",width:xs[right]-xs[left]+"px",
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
      for (const [start,end,offset] of [[r,first,0],[row.start,row.next,header]]) {
        if (layout.fixedEnd>layout.c) band(start,end,layout.c,layout.fixedEnd,offset);
        if (col.start<col.next) band(start,end,col.start,col.next,offset,layout.fixedWidth);
      }
      paper.querySelectorAll(".mxPrintText").forEach(el=>el.remove());
      for (const edge of ["Header","Footer"]) {
        const line=document.createElement("div");
        line.className="mxPrintText";
        line.style[edge==="Header"?"top":"bottom"]="2px";
        line.style.left=line.style.right=inset+"px";
        for (const side of ["left","center","right"]) {
          const text=document.createElement("div");
          text.style.textAlign=side;
          text.textContent=(settings[side+edge]||"").replaceAll("[&НомерСтраницы]",n+settings.firstPageNumber)
            .replaceAll("[&СтраницВсего]",count);
          line.append(text);
        }
        paper.append(line);
      }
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
  return {open,commands,options};
})();
