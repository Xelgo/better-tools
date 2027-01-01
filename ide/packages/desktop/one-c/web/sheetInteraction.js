// Adapted from BSLEdit 1c-preview-core/browser/template-edit.js (197f485e).
// Copyright (c) 2026 1c-form-viewer contributors. MIT, see licenses/BSLEdit/LICENSE.
// Keep BetterTools' draft and undo stack as the only source of editable state.
window.bindSheetInteraction=function({viewport,grid,field,valid,readOnly,columns,key,select,
    extent,moveArea,cellChange,history,render,remember,resize,clear,shift,widthPx,heightPx}) {
  let drag,session,beforeRedo;
  const focus=()=>viewport.focus({preventScroll:true});
  const zoom=()=>Number(grid.style.zoom)||1;
  function refresh(t) {
    if (!valid(t) || !t.reflow) return;
    remember(t);
    render(t);
  }
  function finish(e,t) {
    if (e.isComposing || e.key==="Enter" && (e.altKey || e.shiftKey)) return;
    const isTab=(e.key==="Tab" || e.code==="Tab") && !e.ctrlKey && !e.metaKey && !e.altKey;
    if (!isTab && e.key!=="Enter" && e.key!=="Escape") return;
    e.preventDefault();
    e.stopPropagation();
    if (e.key==="Escape" && session && t.history.at(-1)?.session===session) {
      history(t,false);
      t.redo=beforeRedo;
      refreshActions();
    }
    focus();
    refresh(t);
    if (isTab) tab(t,e.shiftKey);
  }
  function edit(t,initial) {
    if (!valid(t) || field.disabled || grid.querySelector(".mxInput")) return;
    const {r,c}=t.selection, cell=grid.querySelector(".picked");
    if (!cell) return;
    const input=document.createElement("textarea");
    input.className="mxInput";
    input.setAttribute("aria-label",tr("Значение ячейки"));
    input.rows=1;
    input.spellcheck=false;
    input.value=field.value;
    const style=getComputedStyle(cell);
    const cellHeight=cell.offsetHeight;
    Object.assign(input.style,{left:cell.offsetLeft+"px",top:cell.offsetTop+"px",
      width:Math.max(cell.offsetWidth,Math.min(120,grid.offsetWidth-cell.offsetLeft))+"px",
      font:style.font,textAlign:style.textAlign});
    grid.append(input);
    session={};
    beforeRedo=t.redo;
    const fit=()=>{
      input.style.height="auto";
      input.style.height=Math.max(cellHeight,input.scrollHeight)+"px";
    };
    input.onkeydown=e=>finish(e,t);
    input.oninput=()=>{
      if (!input.isConnected || !valid(t) || t.selection.r!==r || t.selection.c!==c) return;
      field.value=input.value;
      cellChange({value:input.value},session);
      fit();
    };
    input.onblur=()=>input.remove();
    input.focus({preventScroll:true});
    input.select();
    if (initial!==undefined) {
      // The first keystroke also belongs to the textarea's undo history.
      if (document.execCommand("insertText",false,initial)) return;
      input.value=initial;
      input.setSelectionRange(initial.length,initial.length);
      input.oninput();
    } else fit();
  }
  field.onfocus=()=>{session={};beforeRedo=active.redo;};
  field.oninput=()=>cellChange({value:field.value},session);
  field.onkeydown=e=>finish(e,active);

  function tab(t,back) {
    let {r,c}=t.selection;
    c+=back?-1:1+(t.geometry.merged.get(key(r,c))?.w||0);
    if (c<0 && r>0) {r--;c=columns(t,r).viewSize-1;}
    else if (c>=columns(t,r).viewSize && r+1<t.sheet.viewHeight) {r++;c=0;}
    select(t,r,c,false,"cell");
  }
  function all(t) {
    const used=extent(t,true);
    select(t,0,0,false,"none",{axis:"row",start:0,end:used.height-1});
  }
  viewport.onkeydown=e=>{
    if (e.target!==viewport || !valid(active) || e.isComposing || e.defaultPrevented) return;
    const t=active, {r,c}=(e.shiftKey && t.end) || t.selection, m=t.geometry.merged.get(key(r,c));
    const mod=e.ctrlKey || e.metaKey;
    const format={KeyB:"sheetBold",KeyI:"sheetItalic",KeyU:"sheetUnderline"}[e.code];
    const lastRow=mod && e.key==="End"?extent(t,true).height-1:r;
    const dest={ArrowDown:[r+1+(m?.h||0),c],ArrowUp:[r-1,c],ArrowRight:[r,c+1+(m?.w||0)],
      ArrowLeft:[r,c-1],Home:[mod?0:r,0],End:[lastRow,mod?columns(t,lastRow).size-1:columns(t,r).viewSize-1]}[e.key];
    if (dest) select(t,...dest,e.shiftKey,"cell");
    else if ((e.key==="Tab" || e.code==="Tab") && !mod && !e.altKey) tab(t,e.shiftKey);
    else if (mod && e.code==="KeyA") all(t);
    else if (mod && format) $(format).click();
    else if (e.key==="Escape" && drag) cancel();
    else if (e.key==="Escape") select(t,t.selection.r,t.selection.c);
    else if (!field.disabled && (e.key==="Delete" || e.key==="Backspace")) clear(t);
    else if (!field.disabled && (e.key==="F2" || e.key==="Enter")) edit(t);
    else if (!field.disabled && e.key.length===1 && !mod && !e.altKey) edit(t,e.key);
    else return;
    e.preventDefault();
    e.stopPropagation();
  };
  function bandAt(d) {
    const axis=d.row===undefined?"col":"row";
    return {axis,start:+d[axis],end:+d[axis]};
  }
  function pickBand(t,band) {
    select(t,band.axis==="row"?band.start:t.selection.r,band.axis==="col"?band.start:0,false,"none",band);
  }
  function includes(band,index) {
    return index>=Math.min(band.start,band.end) && index<=Math.max(band.start,band.end);
  }
  function startResize(e,header,t) {
    e.preventDefault();
    focus();
    const band=bandAt(header.dataset), col=band.axis==="col", index=band.start;
    const bounds=header.getBoundingClientRect();
    const guide=document.createElement("div");
    guide.className="mxGuide";
    guide.append(document.createElement("span"));
    const at=col?header.offsetLeft:header.offsetTop+t.geometry.tops[0];
    const start=col?e.clientX:e.clientY;
    drag={t,guide,col,at,start,px:col?bounds.width:bounds.height,
      band:t.band?.axis===band.axis && includes(t.band,index)?t.band:band};
    grid.setPointerCapture(e.pointerId);
  }
  function preview(e) {
    const {guide,col,at,start,px}=drag, z=zoom();
    const moved=(col?e.clientX:e.clientY)-start;
    if (Math.abs(moved)<2 && !drag.moved) return;
    drag.moved=true;
    const per=col?widthPx:heightPx;
    drag.value=Math.min(6000,Math.max(1,Math.round((px+moved)/z/per)));
    const edge=(at+drag.value*per)+"px";
    Object.assign(guide.style,col?{left:edge,top:"0",height:"100%",width:"1px"}:
      {top:edge,left:"0",width:"100%",height:"1px"});
    Object.assign(guide.firstChild.style,{top:(col?viewport.scrollTop/z+4:2)+"px",
      left:(col?2:viewport.scrollLeft/z+4)+"px"});
    guide.firstChild.textContent=drag.value;
    if (!guide.isConnected) grid.append(guide);
  }
  function cancel() {
    drag?.guide?.remove();
    drag=null;
  }
  grid.onpointerdown=e=>{
    cancel();
    if (e.button!==0 || !valid(active)) return;
    const node=e.target.closest("[data-cell],[data-row],[data-col]");
    if (!node) return;
    if (e.target.closest(".mxGrip") && !readOnly(active)) return startResize(e,node,active);
    const d=node.dataset;
    drag={t:active,cell:d.cell,band:d.cell?null:bandAt(d),shift:e.shiftKey};
  };
  grid.onpointermove=e=>{
    if (!drag || !(e.buttons&1) || !valid(drag.t)) return;
    if (drag.guide) return preview(e);
    const {t,band,cell}=drag;
    if (band) {
      const header=e.target.closest("[data-"+band.axis+"]");
      if (!header) return;
      const end=+header.dataset[band.axis];
      if (end===band.end) return;
      band.end=end;
      pickBand(t,{...band});
    } else {
      const id=e.target.closest("[data-cell]")?.dataset.cell;
      if (!id || id===(drag.last || cell)) return;
      if (!drag.moved && !drag.shift) select(t,...cell.split(":").map(Number));
      drag.last=id;
      select(t,...id.split(":").map(Number),true);
    }
    drag.moved=true;
  };
  grid.onpointercancel=cancel;
  grid.onpointerup=()=>{
    if (!drag?.guide) return;
    const {t,moved,band,value}=drag;
    cancel();
    if (moved && valid(t) && !readOnly(t)) resize(t,band,value);
  };
  grid.onclick=e=>{
    const moved=drag?.moved;
    cancel();
    if (moved || !valid(active) || e.target.closest(".mxGrip")) return;
    if (e.target.closest(".mxCorner")) return all(active);
    const d=e.target.closest("[data-cell],[data-area],[data-row],[data-col]")?.dataset;
    if (!d) return;
    refresh(active);
    if (d.area!==undefined) return moveArea(d.area);
    if (d.cell) return select(active,...d.cell.split(":").map(Number),e.shiftKey);
    const band=bandAt(d);
    if (e.shiftKey && active.band?.axis===band.axis) band.start=active.band.start;
    pickBand(active,band);
  };
  grid.ondblclick=e=>{
    if (e.target.closest(".mxCell")) edit(active);
  };
  grid.oncontextmenu=e=>{
    const t=active, header=e.target.closest("[data-row],[data-col]"), cell=e.target.closest("[data-cell]");
    if (!valid(t) || !header && !cell) return;
    const items=[];
    if (header) {
      const hit=bandAt(header.dataset);
      if (t.band?.axis!==hit.axis || !includes(t.band,hit.start)) pickBand(t,hit);
      const band=t.band;
      const labels=band.axis==="row"
        ? [tr("Вставить строки выше"),tr("Вставить строки ниже"),tr("Удалить строки")]
        : [tr("Вставить колонки слева"),tr("Вставить колонки справа"),tr("Удалить колонки")];
      labels.forEach((label,i)=>items.push([
        label,i===2?"trash-2":"plus",()=>shift(t,band,i===1,i===2,label),readOnly(t) || !!t.previewing,
      ]));
    } else {
      if (!cell.matches(".inRange,.picked")) select(t,...cell.dataset.cell.split(":").map(Number));
      items.push([tr("Редактировать"),"pencil",()=>edit(t),field.disabled,"F2"],
        [tr("Объединить ячейки"),"table-cells-merge",()=>$("sheetMerge").click(),$("sheetMerge").disabled],
        [tr("Разделить ячейки"),"table-cells-split",()=>$("sheetSplit").click(),$("sheetSplit").disabled]);
    }
    projects.menuAt(e,[...items,null,
      [tr("Копировать"),"copy",()=>{
        focus();
        if (!document.execCommand("copy")) status(tr("Не удалось скопировать ячейку"),true);
      }],
      [tr("Вставить"),"clipboard-paste",async()=>{
        focus();
        if (navigator.clipboard?.read) await sheetEditor.pasteFromClipboard();
        else if (!document.execCommand("paste")) status(tr("Вставка невозможна."),true);
      },readOnly(t)],
      [tr("Очистить содержимое"),"eraser",()=>clear(t),field.disabled,"Del"],
      [tr("Границы…"),"grid-2x2",()=>$("sheetBorders").click(),field.disabled],
      [tr("Назначить имя…"),"plus",()=>$("sheetAssign").click(),readOnly(t)],
      [tr("Свойства"),"table-properties",()=>$("sheetProps").click(),field.disabled]]);
  };
};
