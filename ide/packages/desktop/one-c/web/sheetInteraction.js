// Adapted from BSLEdit 1c-preview-core/browser/template-edit.js (197f485e).
// Copyright (c) 2026 1c-form-viewer contributors. MIT, see licenses/BSLEdit/LICENSE.
// Keep BetterTools' draft and undo stack as the only source of editable state.
window.bindSheetInteraction=function({viewport,grid,field,drawings,valid,readOnly,columns,key,select,
    extent,moveArea,cellChange,history,render,finishInput,remember,resize,clear,shift,widthPx,heightPx,structure,selection,model,change}) {
  let drag,session,beforeRedo;
  const focus=()=>viewport.focus({preventScroll:true});
  const zoom=()=>Number(grid.style.zoom)||1;
  function refresh(t) {
    if (!valid(t) || !t.reflow) return;
    remember(t);
    finishInput(t);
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
    const {r,c}=t.selection;
    if (!grid.querySelector(".picked")) select(t,r,c,false,"cell");
    const cell=grid.querySelector(".picked");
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
    else if (c>=t.sheet.limits.columns && r+1<t.sheet.limits.rows) {r++;c=0;}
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
    else if (mod && e.code==="KeyG") action(t,"go");
    else if (mod && e.code==="KeyM" && !e.altKey) $("sheetMerge").click();
    else if (mod && e.shiftKey && e.code==="KeyN") $("sheetAssign").click();
    else if (mod && e.altKey && e.code==="KeyF") action(t,"rich");
    else if (e.key==="Enter" && e.altKey) $("sheetProps").click();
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
  const titles={
    go:tr("Перейти к ячейке"),insert:tr("Раздвинуть"),delete:tr("Удалить ячейки"),
    split:tr("Разбить ячейку"),note:tr("Примечание"),rich:tr("Форматированная строка")
  };
  function action(t,kind) {
    if (!valid(t) || kind!=="go" && (readOnly(t) || field.disabled)) return;
    const {r,c}=t.selection, cell=model(t,r,c), {r:top,c:left,end,right}=selection(t);
    if (kind==="rich" && cell.type==="Parameter") return;
    const rect={r:top,c:left,end,right};
    const dialog=$("sheetAction"), form=dialog.querySelector("form"), direction=$("sheetDirection");
    const y=$("sheetGoRow"), x=$("sheetGoCol"), note=$("sheetNote"), rich=$("sheetRich");
    const axes={
      insert:[tr("Вправо"),tr("Вниз")],delete:[tr("Влево"),tr("Вверх")],
      split:[tr("По горизонтали · две колонки"),tr("По вертикали · две строки")]
    }[kind];
    $("sheetActionTitle").textContent=titles[kind];
    $("sheetRichTools").hidden=kind!=="rich";
    for (const [input,show] of [[x,kind==="go"],[y,kind==="go"],[direction,!!axes],[note,kind==="note"],[rich,kind==="rich"]])
      input.parentElement.hidden=input.disabled=!show;
    y.max=t.sheet.limits.rows; x.max=t.sheet.limits.columns;
    y.value=r+1; x.value=c+1;
    note.value=cell.note;
    rich.value=cell.value;
    if (axes) direction.replaceChildren(new Option(axes[0],"col"),new Option(axes[1],"row"));
    $("sheetRichTools").onclick=e=>{
      const tag=e.target.closest("[data-tag]")?.dataset.tag;
      if (tag===undefined) return;
      if (!tag) rich.value=rich.value.replace(/<(?:b|u|i|\/)>/gi,"");
      else {
        const a=rich.selectionStart,b=rich.selectionEnd;
        const [start,end]=a===b?[0,rich.value.length]:[a,b];
        rich.setRangeText("<"+tag+">"+rich.value.slice(start,end)+"</>",start,end,"end");
      }
      rich.focus();
    };
    form.onsubmit=e=>{
      e.preventDefault();
      dialog.close();
      if (!valid(t)) return;
      focus();
      if (kind==="go") return select(t,+y.value-1,+x.value-1,false,"cell");
      if (kind==="note" && note.value!==cell.note) cellChange({note:note.value});
      if (kind==="rich" && rich.value!==cell.value)
        cellChange({value:rich.value,formatted:/<(?:b|i|u)>/i.test(rich.value)});
      if (axes) structure(t,{axis:direction.value,action:kind,rect});
    };
    $("sheetActionCancel").onclick=()=>dialog.close();
    dialog.showModal();
    if (kind==="go") y.select();
  }
  $("sheetDivide").onclick=()=>action(active,"split");
  function hide(t,hidden) {
    const {axis,start,end}=t.band, updates={};
    for (let i=Math.min(start,end);i<=Math.max(start,end);i++) {
      const id=axis==="row"?"row:"+i:"col:"+t.selection.r+":"+i;
      const g=columns(t,t.selection.r);
      const fmt=t.sheet.formats[axis==="row"?t.sheet.rows[i]?.f:g.cols[i]];
      const draft=axis==="row"?t.changes[id]:t.geometry.attributes.get((t.sheet.rows[t.selection.r]?.grid||"")+":"+i);
      if ((draft?.hidden ?? (fmt?.hidden==="true"))!==hidden) updates[id]={hidden};
    }
    if (Object.keys(updates).length) change(t,updates,null,true);
    focus();
  }
  function group(t,add) {
    const {axis,start,end}=t.band, lo=Math.min(start,end), hi=Math.max(start,end);
    const id="group:"+axis+":"+lo+":"+hi;
    if (t.geometry.groups.some(g=>g.axis===axis && g.start<=hi && lo<=g.end &&
        !(lo<=g.start && hi>=g.end) && !(g.start<=lo && g.end>=hi)))
      return status(tr("Группы могут быть вложены, но не могут пересекаться"),true);
    change(t,{[id]:{add}},null,true);
    focus();
  }
  function menu(t,e,main=false) {
    const blocked=readOnly(t), locked=field.disabled, band=t.band;
    const more=(title,glyph,items,disabled=false)=>[title,glyph,()=>projects.menuAt(e,items),disabled,"›"];
    const press=(id,label,icon,hint)=>[label,icon,()=>$(id).click(),$(id).disabled,hint];
    const view=(label,prop)=>[label,t[prop]?"":"check",()=>{
      t[prop]=!t[prop];
      remember(t);
      render(t);
      focus();
    }];
    const clipboard=(op)=>{
      focus();
      if (op==="paste" && navigator.clipboard?.read) return sheetEditor.pasteFromClipboard();
      if (!document.execCommand(op)) status(op==="paste"?tr("Вставка невозможна."):tr("Не удалось скопировать ячейку"),true);
    };
    const names=[
      press("sheetAssign",tr("Назначить имя…"),"plus","Ctrl+Shift+N"),
      press("sheetRename",tr("Переименовать область"),"pencil"),
      press("sheetRemove",tr("Убрать имя"),"trash-2"),null,
      view(tr("Имена строк и колонок"),"hideNames"),view(tr("Имена ячеек"),"hideRects")
    ];
    const clearMenu=[
      [tr("Формат"),"remove-formatting",()=>clear(t,"format")],
      [tr("Рамки"),"grid-2x2",()=>clear(t,"borders")],
      [tr("Содержимое"),"eraser",()=>clear(t),false,"Del"],
      [tr("Всё"),"trash-2",()=>clear(t,"all")]
    ];
    const note=model(t,t.selection.r,t.selection.c).note;
    const noteItem=[note?tr("Изменить примечание…"):tr("Вставить примечание…"),"message-square",()=>action(t,"note"),locked];
    const rich=[titles.rich,"text",()=>action(t,"rich"),locked || $("sheetType").value==="Parameter","Ctrl+Alt+F"];
    const props=press("sheetProps",tr("Свойства"),"table-properties","Alt+Enter");
    const go=[titles.go+"…","locate",()=>action(t,"go"),false,"Ctrl+G"];
    const groups=t.geometry.groups;
    const current=band && groups.find(g=>g.axis===band.axis &&
      g.start===Math.min(band.start,band.end) && g.end===Math.max(band.start,band.end));
    const collapse=fold=>{
      t.collapsed=new Set(fold?groups.map(g=>g.id):[]);
      remember(t);
      render(t);
      focus();
    };
    const groupItems=[
      [tr("Объединить в группу"),"plus",()=>group(t,true),blocked || !band || !!current],
      [tr("Исключить из группы"),"minus",()=>group(t,false),blocked || !current],
      [tr("Свернуть все группы"),"chevrons-up",()=>collapse(true),!groups.length],
      [tr("Развернуть все группы"),"chevrons-down",()=>collapse(false),!groups.length]
    ];
    const items=[];
    if (main) {
      items.push(more(tr("Вид"),"eye",[
        view(tr("Отображать заголовки"),"noHeaders"),view(tr("Отображать сетку"),"hideGrid"),
        view(tr("Отображать группы"),"hideGroups"),view(tr("Отображать примечания"),"hideNotes"),view(tr("Панель редактирования"),"hideEntry"),
        [tr("Чёрно-белый просмотр"),t.monochrome?"check":"",()=>{
          t.monochrome=!t.monochrome;
          grid.classList.toggle("monochrome",t.monochrome);
          focus();
        }]
      ]),more(tr("Форматирование"),"type",[
        press("sheetBold",tr("Полужирный"),"bold","Ctrl+B"),press("sheetItalic",tr("Курсив"),"italic","Ctrl+I"),
        press("sheetUnderline",tr("Подчёркнутый"),"underline","Ctrl+U"),rich,
        press("sheetBorders",tr("Границы…"),"grid-2x2"),props
      ]),more(tr("Группы"),"list",groupItems),more(tr("Имена"),"tag",names),
      more(tr("Рисунки"),"image",drawings.commands(t)),
      more(tr("Настройки печати"),"printer",sheetPrint.commands(t,extent(t,true),selection(t),change,blocked)),
      press("sheetPrint",tr("Предварительный просмотр печати"),"printer"),
        noteItem,null,go);
    } else {
      items.push([tr("Вырезать"),"scissors",()=>clipboard("cut"),locked,"Ctrl+X"],
        [tr("Копировать"),"copy",()=>clipboard("copy"),false,"Ctrl+C"],
        [tr("Вставить"),"clipboard-paste",()=>clipboard("paste"),blocked,"Ctrl+V"],
        more(tr("Специальная вставка…"),"clipboard",["text","style","borders","note"].map((mode,i)=>[
          [tr("Текст"),tr("Формат"),tr("Рамки"),tr("Примечание")][i],"clipboard-paste",()=>{
            focus();
            return sheetEditor.pasteFromClipboard(mode);
          }
        ]),blocked || !navigator.clipboard?.read),
        [tr("Выделить всё"),"square-dashed",()=>all(t),false,"Ctrl+A"],null);
    }
    if (band) {
      const labels=band.axis==="row"
        ? [tr("Вставить строки выше"),tr("Вставить строки ниже"),tr("Удалить строки")]
        : [tr("Вставить колонки слева"),tr("Вставить колонки справа"),tr("Удалить колонки")];
      labels.forEach((label,i)=>items.push([
        label,i===2?"trash-2":"plus",()=>shift(t,band,i===1,i===2,label),blocked || !!t.previewing,
      ]));
      if (!main) items.push(more(tr("Группы"),"list",groupItems));
      items.push([tr("Скрыть"),"eye-off",()=>hide(t,true),blocked],[tr("Отобразить"),"eye",()=>hide(t,false),blocked],
        [titles.insert,"plus",()=>shift(t,band,false,false,labels[0]),blocked || !!t.previewing],
        [band.axis==="row"?tr("Высота строк…"):tr("Ширина колонок…"),"ruler",()=>{
          $("sheetProps").click();
          $(band.axis==="row"?"sheetHeight":"sheetWidth").select();
        },locked]);
    } else {
      if (!main) items.push([tr("Редактировать"),"pencil",()=>edit(t),locked,"F2"]);
      items.push(press("sheetMerge",$("sheetSplit").disabled?tr("Объединить ячейки"):tr("Снять объединение"),
        "table-cells-merge","Ctrl+M"),
        [titles.insert+"…","plus",()=>action(t,"insert"),locked || !!t.previewing],
        press("sheetDivide",titles.split+"…","columns-2"),
        [titles.delete+"…","trash-2",()=>action(t,"delete"),locked || !!t.previewing]);
      if (!main) items.push(rich);
    }
    items.push([tr("Очистить содержимое"),"eraser",()=>clear(t),locked,"Del"],
      more(tr("Очистить"),"eraser",clearMenu,locked));
    if (!main) items.push(null,noteItem,press("sheetBorders",tr("Границы…"),"grid-2x2"),names[0],go);
    items.push(props);
    projects.menuAt(e,items);
  }
  $("sheetMenu").onclick=e=>{
    const {bottom,left}=e.currentTarget.getBoundingClientRect();
    menu(active,{clientX:left,clientY:bottom,preventDefault(){}},true);
  };
  grid.oncontextmenu=e=>{
    const t=active, header=e.target.closest("[data-row],[data-col]"), cell=e.target.closest("[data-cell]");
    const label=e.target.closest("[data-area]");
    if (!valid(t) || !header && !cell && !label) return;
    if (label) moveArea(label.dataset.area);
    else if (header) {
      const hit=bandAt(header.dataset);
      if (t.band?.axis!==hit.axis || !includes(t.band,hit.start)) pickBand(t,hit);
    } else if (!cell.matches(".inRange,.picked")) select(t,...cell.dataset.cell.split(":").map(Number));
    menu(t,e);
  };
};
