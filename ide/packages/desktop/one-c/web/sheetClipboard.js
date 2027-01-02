// Clipboard events belong to the grid. The in-cell editor keeps native text editing.
window.bindSheetClipboard = function({viewport,valid,readOnly,selection,extent,checkSelection,
    row,key,model,display,change,clear,boundedRange,ensure}) {
  const sheetTsv="application/x-bettertools-sheet-tsv";
  const marker='id="bettertools-sheet-tsv"';
  const needsMarker=text=>text==="" || text.endsWith("\n") ||
    !text.includes("\t") && (text.includes("\n") || text.startsWith('"'));
  const focused=t=>document.activeElement===viewport && valid(t);
  function encodeField(value) {
    return /["\t\n\r]/.test(value) ? '"'+value.replaceAll('"','""')+'"' : value;
  }
  // BSLEdit keeps cell metadata in memory. An opaque clipboard tag ties it to
  // this copy only. Neither external HTML nor a matching TSV can supply XML edits.
  let saved;
  function attributes(t,m) {
    if (m.special) return;
    const props={};
    if (m.type==="Parameter" || m.type==="Template") props.type=m.type;
    if (m.detail) props.detail=m.detail;
    if (m.note) props.note=m.note;
    if (m.formatted) props.formatted=true;
    if (m.numberFormat && m.numberFormat.length<=1024) props.numberFormat=m.numberFormat;
    for (const k of ["bold","italic","underline","strikeout"]) if (m[k]) props[k]=true;
    if (m.face!=="Arial" && m.face.length<=128) props.face=m.face;
    if (m.size!==8 && Number.isInteger(m.size) && m.size>0 && m.size<=200) props.size=m.size;
    if (["Center","Right"].includes(m.align)) props.align=m.align;
    if (["Center","Bottom"].includes(m.vertical)) props.vertical=m.vertical;
    if (["Cut","Wrap"].includes(m.wrap)) props.wrap=m.wrap;
    if (Number.isInteger(m.indent) && m.indent>0 && m.indent<=100) props.indent=m.indent;
    for (const k of ["textColor","backColor"]) {
      const hex=window.oneCColors.css(m[k],t.sheet.styleColors);
      if (hex) props[k]=hex;
    }
    const borders={};
    for (const edge of ["leftBorder","topBorder","rightBorder","bottomBorder"]) {
      const ref=m.fmt[edge] ?? m.fmt.border;
      const line=typeof ref==="object"?ref:t.sheet.lines[ref];
      if (!line) continue;
      const kind=Object.keys(t.sheet.lineKinds).find(k=>{
        const choice=t.sheet.lineKinds[k];
        return line.style===choice.style && line.width===choice.width;
      });
      if (kind) borders[edge]=kind;
    }
    if (Object.keys(borders).length) {
      props.borders=borders;
      const color=window.oneCColors.css(m.fmt.borderColor,t.sheet.styleColors);
      if (color) props.borderColor=color;
    }
    return Object.keys(props).length?props:null;
  }
  function copyRange(t) {
    const a=selection(t), used=extent(t), rows=[], styles=new Map();
    if (!boundedRange(t,a,used)) return;
    const single=!t.end && !t.band;
    if (single) {a.end=a.r; a.right=a.c;}
    if (a.r<0) {
      a.r=0; a.end=used.height-1;
      while (a.r<=a.end && row(t,a.r).grid!==a.grid) a.r++;
      if (a.r>a.end) return;
    }
    if (a.c<0) { a.c=0; a.right=Math.max(0,used.widths.get(row(t,a.r).grid)-1); }
    if (t.band?.axis!=="col") {
      a.grid=row(t,a.r).grid;
      if (!checkSelection(t,a)) return;
    }
    for (let r=a.r;r<=a.end;r++) {
      if (t.band?.axis==="col" && row(t,r).grid!==a.grid) continue;
      const values=[];
      for (let c=a.c;c<=a.right;c++) {
        const id=key(r,c), span=t.geometry.covered.get(id) || t.geometry.merged.get(id);
        if (!single && span && (span.r<a.r || span.r+span.h>a.end || span.c<a.c || span.c+span.w>a.right)) {
          status(tr("Выделите объединённую ячейку целиком"),true);
          return;
        }
        if (t.geometry.covered.has(id)) {values.push("");continue;}
        const cell=model(t,r,c);
        values.push(encodeField(display(cell)));
        const props=attributes(t,cell);
        if (props) styles.set(key(rows.length,c-a.c),props);
      }
      rows.push(values.join("\t"));
    }
    const text=rows.join("\n");
    saved=styles.size?{text,styles,token:crypto.randomUUID()}:null;
    return text;
  }
  // WebKit validates menu commands even though the grid has no editable text selection.
  document.addEventListener("beforecopy",e=>{
    if (focused(active)) e.preventDefault();
  });
  document.addEventListener("beforepaste",e=>{
    if (focused(active) && !readOnly(active)) e.preventDefault();
  });
  document.addEventListener("beforecut",e=>{
    if (focused(active) && !readOnly(active)) e.preventDefault();
  });
  function copy(e) {
    const cut=e.type==="cut";
    if (cut && (!focused(active) || readOnly(active))) return;
    if (!focused(active) || !e.clipboardData) return;
    e.preventDefault();
    const text=copyRange(active);
    if (text===undefined) return;
    try {
      e.clipboardData.setData("text/plain",text);
      // Disambiguate a single column from unstructured multiline text.
      e.clipboardData.setData(sheetTsv,saved?.token || "1");
      // Clipboard.read() cannot see DataTransfer custom types. Keep a marker with the same copy.
      if (saved || needsMarker(text)) e.clipboardData.setData("text/html",htmlTable(text));
      if (cut) clear(active,"all");
    } catch { status(tr("Не удалось скопировать ячейку"),true); }
  }
  document.addEventListener("copy",copy);
  document.addEventListener("cut",copy);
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
    const token=saved?' data-copy="'+saved.token+'"':"";
    return "<table "+marker+token+">"+rows.map(values=>"<tr>"+values.map(cell).join("")+"</tr>").join("")+"</table>";
  }
  function paste(t,text,internal,token,html,mode) {
    const rich=saved && text.replace(/\r\n?/g,"\n")===saved.text &&
      (token===saved.token || html.includes('data-copy="'+saved.token+'"'));
    if (mode && mode!=="text" && !rich) return status(tr("Сначала скопируйте ячейки в этом окне IDE"),true);
    const origin=selection(t);
    let r=Math.max(0,origin.r);
    // A column header belongs to one column set: start at its first row.
    if (origin.r<0) while (r<t.sheet.viewHeight-1 && row(t,r).grid!==origin.grid) r++;
    const c=Math.max(0,origin.c);
    const gid=row(t,r).grid, updates={};
    const rows=decodeRange(text,internal,t.sheet.limits.rows-r,t.sheet.limits.columns-c);
    if (!rows || rows.reduce((n,values)=>n+values.length,0)>t.sheet.limits.cells) return status(tr("Диапазон выходит за границы листа"),true);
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
        const style=rich && mode!=="text"?saved.styles.get(key(dy,dx)):null;
        if (mode && mode!=="text") {
          const patch=Object.fromEntries(Object.entries(style||{}).filter(([k])=>mode==="note"?k==="note":
            mode==="borders"?["borders","borderColor"].includes(k):
            !["note","type","detail","formatted","borders","borderColor"].includes(k)));
          if (Object.keys(patch).length) updates[id]=patch;
          continue;
        }
        const type=style?.type || cell.type;
        const content=type==="Parameter" ? value.replace(/^<([^<>]+)>$/u,"$1") : value;
        if (cell.value===content && !style) continue;
        if ((content.length>131070 || content.length>65535 && [...content].length>65535) ||
            /[^\t\n\u0020-\uD7FF\uE000-\uFFFD\u{10000}-\u{10FFFF}]/u.test(content))
          return status(tr("Недопустимое содержимое ячейки"),true);
        if (type==="Parameter" && !/^[\p{L}_][\p{L}\p{N}_]*$/u.test(content))
          return status(tr("Укажите имя параметра без пробелов и угловых скобок"),true);
        if (style?.borders && spans.some(m=>m.c<=c+dx && m.c+m.w>=c+dx))
          return status(tr("Нельзя менять границы в объединённых колонках"),true);
        updates[id]={value:content,...style};
        if (style?.borders) updates[id].borders={...t.changes[id]?.borders,...style.borders};
      }
    }
    if (Object.keys(updates).length) {
      const right=rows.reduce((max,row)=>Math.max(max,c+row.length-1),c);
      ensure(t,r+rows.length-1,right);
      change(t,updates);
    }
  }
  document.addEventListener("paste",e=>{
    const data=e.clipboardData;
    if (!focused(active) || readOnly(active) || !data) return;
    // GTK can omit the plain text target for an empty cell.
    const text=data.getData("text/plain");
    const html=data.getData("text/html");
    const internal=data.types.includes(sheetTsv) || html.includes(marker);
    if (!internal && !data.types.includes("text/plain")) return;
    e.preventDefault();
    paste(active,text,internal,data.getData(sheetTsv),html);
  });
  // The WebView2 menu has no native Paste command. A late read must not follow the cursor.
  return async function pasteFromClipboard(mode) {
    const t=active;
    if (!focused(t) || readOnly(t)) return;
    const {selection,end,band}=t;
    const current=()=>focused(t) && !readOnly(t) && t.selection===selection && t.end===end && t.band===band;
    for (const item of await navigator.clipboard.read()) {
      const read=async type=>(await item.getType(type)).text();
      const plain=item.types.includes("text/plain");
      const text=plain ? await read("text/plain") : "";
      const html=(saved || needsMarker(text)) && item.types.includes("text/html")?await read("text/html"):"";
      const token=item.types.includes(sheetTsv)?await read(sheetTsv):"";
      const internal=!!token || html.includes(marker);
      if (!plain && !internal) continue;
      if (current()) paste(t,text,internal,token,html,mode);
      return;
    }
    if (current()) status(tr("Вставка невозможна."));
  };
};
