// Clipboard events belong to the grid. The in-cell editor keeps native text editing.
window.bindSheetClipboard = function({viewport,valid,readOnly,range,selection,extent,checkSelection,
    row,columns,key,model,display,change}) {
  const sheetTsv="application/x-bettertools-sheet-tsv";
  const marker='id="bettertools-sheet-tsv"';
  const needsMarker=text=>text==="" || text.endsWith("\n") ||
    !text.includes("\t") && (text.includes("\n") || text.startsWith('"'));
  const focused=t=>document.activeElement===viewport && valid(t);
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
  // WebKit validates menu commands even though the grid has no editable text selection.
  document.addEventListener("beforecopy",e=>{
    if (focused(active)) e.preventDefault();
  });
  document.addEventListener("beforepaste",e=>{
    if (focused(active) && !readOnly(active)) e.preventDefault();
  });
  document.addEventListener("copy",e=>{
    if (!focused(active) || !e.clipboardData) return;
    e.preventDefault();
    const text=copyRange(active);
    if (text===undefined) return;
    try {
      e.clipboardData.setData("text/plain",text);
      // Disambiguate a single column from unstructured multiline text.
      e.clipboardData.setData(sheetTsv,"1");
      // Clipboard.read() cannot see DataTransfer custom types. Keep a marker with the same copy.
      if (needsMarker(text)) e.clipboardData.setData("text/html",htmlTable(text));
    } catch { status(tr("Не удалось скопировать ячейку"),true); }
  });
  function decodeRange(text,internal,height,width) {
    text=text.replace(/\r\n?/g,"\n");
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
  function htmlTable(text) {
    const cell=value=>"<td>"+esc(value).replaceAll("\n",'<br style="mso-data-placement:same-cell">')+"</td>";
    const rows=decodeRange(text,true,Infinity,Infinity);
    return "<table "+marker+">"+rows.map(values=>"<tr>"+values.map(cell).join("")+"</tr>").join("")+"</table>";
  }
  function paste(t,text,internal) {
    const {r,c}=range(t), gid=row(t,r).grid, updates={};
    const rows=decodeRange(text,internal,t.sheet.viewHeight-r,columns(t,r).viewSize-c);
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
  }
  document.addEventListener("paste",e=>{
    const data=e.clipboardData;
    if (!focused(active) || readOnly(active) || !data) return;
    // GTK can omit the plain text target for an empty cell.
    const text=data.getData("text/plain");
    const internal=data.types.includes(sheetTsv) || needsMarker(text) && data.getData("text/html").includes(marker);
    if (!internal && !data.types.includes("text/plain")) return;
    e.preventDefault();
    paste(active,text,internal);
  });
  // The WebView2 menu has no native Paste command. A late read must not follow the cursor.
  return async function pasteFromClipboard() {
    const t=active;
    if (!focused(t) || readOnly(t)) return;
    const {selection,end,band}=t;
    const current=()=>focused(t) && !readOnly(t) && t.selection===selection && t.end===end && t.band===band;
    for (const item of await navigator.clipboard.read()) {
      const read=async type=>(await item.getType(type)).text();
      const plain=item.types.includes("text/plain");
      const text=plain ? await read("text/plain") : "";
      const internal=item.types.includes(sheetTsv) ||
        needsMarker(text) && item.types.includes("text/html") && (await read("text/html")).includes(marker);
      if (!plain && !internal) continue;
      if (current()) paste(t,text,internal);
      return;
    }
    if (current()) status(tr("Вставка невозможна."));
  };
};
