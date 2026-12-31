// Clipboard events belong to the grid. The in-cell editor keeps native text editing.
window.bindSheetClipboard = function({viewport,valid,readOnly,range,selection,extent,checkSelection,
    row,columns,key,model,display,change}) {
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
};
