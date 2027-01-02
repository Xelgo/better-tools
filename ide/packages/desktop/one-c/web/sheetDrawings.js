// The PNG stays in the tab draft until the usual revision-checked save.
window.sheetDrawings=(()=>{
  const kinds={Text:tr("Текст"),Rectangle:tr("Прямоугольник"),Ellipse:tr("Овал"),Line:tr("Прямая"),Picture:tr("Картинка")};
  function items(t) {
    const list=t.sheet.drawingItems.map(d=>({...d,...t.changes["drawing:"+d.index]}));
    for (const [id,v] of Object.entries(t.changes))
      if (id.startsWith("drawing:new")) list.push({...v,index:id.slice(8)});
    return list.filter(d=>!d.remove).sort((a,b)=>a.zOrder-b.zOrder);
  }
  function bind({grid,viewport,change,render,remember,valid,readOnly}) {
    const list=$("sheetObjectList"), bar=$("sheetObjects");
    const selected=t=>items(t).find(d=>d.index===t.object);
    const current=()=>grid.querySelector(".mxDrawing.selected");
    function refresh(t) {
      remember(t);
      render(t);
      viewport.focus({preventScroll:true});
    }
    function sync(t) {
      const drawings=items(t);
      const d=drawings.find(d=>d.index===t.object);
      bar.hidden=!d;
      grid.classList.toggle("objects",!!d);
      for (const el of grid.querySelectorAll(".mxDrawing")) el.classList.toggle("selected",el.dataset.object===d?.index);
      if (!d) return;
      list.replaceChildren(...drawings.map((item,i)=>new Option(kinds[item.kind]+" "+(i+1),item.index)));
      list.value=d.index;
      const el=current();
      $("sheetObjectW").value=el?.offsetWidth??"";
      $("sheetObjectH").value=el?.offsetHeight??"";
      $("sheetObjectText").hidden=d.kind!=="Text";
      $("sheetObjectText").value=d.text||"";
      $("sheetObjectReplace").hidden=$("sheetObjectSize").hidden=d.kind!=="Picture";
      $("sheetObjectSize").value=d.size||"Proportionally";
      for (const field of bar.querySelectorAll("button,input,select"))
        if (field!==list && field.id!=="sheetObjectsDone") field.disabled=!!(d.locked || readOnly(t));
      $("sheetObjectDelete").disabled ||= !!d.named;
    }
    function update(t,patch) {
      const d=selected(t);
      if (!d || d.locked || readOnly(t)) return;
      const id="drawing:"+d.index;
      if (patch.remove) {
        if (d.named) return status(tr("Нельзя удалить именованный рисунок"),true);
        t.object=null;
        if (d.index.startsWith("new")) patch=null;
      }
      change(t,{[id]:patch},null,true);
      viewport.focus({preventScroll:true});
    }
    function add(t,kind,png,width=120,height=56) {
      const {r,c}=t.selection;
      const index="new"+(t.nextDrawing=(t.nextDrawing||0)+1);
      const d={kind,beginRow:r,endRow:r,beginColumn:c,endColumn:c,
        beginRowOffset:0,beginColumnOffset:0,endRowOffset:height*3,endColumnOffset:width*3,
        size:"Proportionally",zOrder:(items(t).at(-1)?.zOrder||0)+1};
      if (kind==="Text") d.text=kinds.Text;
      if (png) d.png=png;
      t.object=index;
      change(t,{["drawing:"+index]:d},null,true);
      viewport.focus({preventScroll:true});
      if (kind==="Text") $("sheetObjectText").select();
    }
    async function load(t,file,replace) {
      const {selection,object,changes}=t;
      if (!file || !file.size || file.size>16*1024*1024 || file.type!=="image/png")
        return status(tr("Выберите файл PNG до 16 МБ"),true);
      const png=await new Promise((resolve,reject)=>{
        const reader=new FileReader();
        reader.onload=()=>resolve(reader.result);
        reader.onerror=reject;
        reader.readAsDataURL(file);
      });
      const image=new Image();
      image.src=png;
      try { await image.decode(); }
      catch { return status(tr("Не удалось прочитать PNG"),true); }
      if (!valid(t) || readOnly(t) || t.selection!==selection || t.object!==object || t.changes!==changes) return;
      if (replace) return update(t,{png,size:"Proportionally"});
      const scale=Math.min(1,320/image.naturalWidth,200/image.naturalHeight);
      add(t,"Picture",png,Math.max(1,Math.round(image.naturalWidth*scale)),Math.max(1,Math.round(image.naturalHeight*scale)));
    }
    function chooseFile(t,replace) {
      const input=document.createElement("input");
      input.type="file";
      input.accept="image/png";
      input.onchange=()=>load(t,input.files[0],replace).catch(()=>status(tr("Не удалось прочитать PNG"),true));
      input.click();
    }
    function choose(t,index) {
      t.object=index;
      sync(t);
      current()?.scrollIntoView({block:"nearest",inline:"nearest"});
      viewport.focus({preventScroll:true});
    }
    $("sheetObjectsDone").onclick=()=>choose(active,null);
    $("sheetObjectDelete").onclick=()=>update(active,{remove:true});
    $("sheetObjectReplace").onclick=()=>chooseFile(active,true);
    $("sheetObjectFront").onclick=()=>update(active,{zOrder:items(active).at(-1).zOrder+1});
    $("sheetObjectBack").onclick=()=>{
      const t=active, patch={};
      items(t).forEach((d,i)=>{
        if (!d.locked) patch["drawing:"+d.index]={zOrder:d.index===t.object?0:i+1};
      });
      change(t,patch,null,true);
    };
    $("sheetObjectSize").onchange=e=>update(active,{size:e.target.value});
    $("sheetObjectText").onchange=e=>update(active,{text:e.target.value});
    list.onchange=()=>choose(active,list.value);
    function size(t,w,h) {
      const d=selected(t);
      if (!d) return;
      update(t,{endRow:d.beginRow,endColumn:d.beginColumn,
        endRowOffset:d.beginRowOffset+Math.round(h*3),endColumnOffset:d.beginColumnOffset+Math.round(w*3)});
    }
    $("sheetObjectW").onchange=$("sheetObjectH").onchange=()=>{
      const w=$("sheetObjectW"), h=$("sheetObjectH");
      if (+w.value && +h.value && w.checkValidity() && h.checkValidity()) size(active,+w.value,+h.value);
    };
    grid.addEventListener("pointerdown",e=>{
      const t=active, el=e.target.closest(".mxDrawing");
      if (!valid(t) || !t.object || e.button!==0) return;
      if (!el) { choose(t,null); return; }
      e.preventDefault();
      choose(t,el.dataset.object);
      const d=selected(t);
      if (!d || readOnly(t) || d.locked) return;
      const resize=e.target.classList.contains("mxHandle"), zoom=Number(grid.style.zoom)||1;
      const x=el.offsetLeft,y=el.offsetTop,w=el.offsetWidth,h=el.offsetHeight;
      let dx=0,dy=0;
      el.setPointerCapture(e.pointerId);
      el.onpointermove=event=>{
        dx=(event.clientX-e.clientX)/zoom;
        dy=(event.clientY-e.clientY)/zoom;
        if (resize) {
          el.style.width=Math.max(5,w+dx)+"px";
          el.style.height=Math.max(5,h+dy)+"px";
        } else {
          el.style.left=x+dx+"px";
          el.style.top=y+dy+"px";
        }
      };
      el.onpointercancel=()=>refresh(t);
      el.onpointerup=()=>{
        el.onpointermove=el.onpointerup=null;
        if (!valid(t) || (!dx && !dy)) return;
        if (resize) return size(t,el.offsetWidth,el.offsetHeight);
        const {tops,sizes}=t.geometry, xs=sizes.get(t.sheet.rows[d.beginRow]?.grid||"");
        const col=Math.max(0,xs.findLastIndex(v=>v<=x+dx)), r=Math.max(0,tops.findLastIndex(v=>v<=y+dy));
        if (col>=xs.length-1 || r>=tops.length-1 || x+dx<xs[0] || y+dy<tops[0]) return refresh(t);
        const cx=Math.round((x+dx-xs[col])*3),cy=Math.round((y+dy-tops[r])*3);
        update(t,{beginColumn:col,endColumn:col,beginRow:r,endRow:r,beginColumnOffset:cx,
          beginRowOffset:cy,endColumnOffset:cx+w*3,endRowOffset:cy+h*3});
      };
    });
    viewport.addEventListener("keydown",e=>{
      if (e.target!==viewport || !active.object) return;
      if (e.key==="Delete") update(active,{remove:true});
      else if (e.key==="Escape") choose(active,null);
      else return;
      e.preventDefault();
      e.stopImmediatePropagation();
    },true);
    viewport.addEventListener("paste",e=>{
      const data=e.clipboardData;
      if (!valid(active) || readOnly(active) || e.target!==viewport || !data || data.types.includes("text/plain")) return;
      const file=Array.from(data.files).find(f=>f.type==="image/png");
      if (!file) return;
      e.preventDefault();
      load(active,file,false).catch(()=>status(tr("Не удалось прочитать PNG"),true));
    });
    function commands(t) {
      const drawings=items(t);
      return [...Object.entries(kinds).map(([kind,title])=>[title+(kind==="Picture"?"…":""),"image",()=>{
        if (kind==="Picture") chooseFile(t,false);
        else add(t,kind);
      },readOnly(t)]),null,[tr("Выделение рисованных объектов"),"mouse-pointer",()=>choose(t,drawings.at(-1).index),!drawings.length]];
    }
    return {commands,sync};
  }
  return {bind,items};
})();
