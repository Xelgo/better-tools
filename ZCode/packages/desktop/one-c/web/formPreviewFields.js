// 1C 的格式化字符串用 </> 逐层结束样式，不是 HTML。预览链接只参与控件选择。
function renderFormattedTitle(caption, text, cssColor, pictures) {
  caption.classList.add("formattedTitle");
  let parent = caption;
  let start = 0;
  const tags =
    /<(\/|b|i|u|font|fontsize|color|bgcolor|link|fontstyle|colorstyle|bgcolorstyle)(?:\s([^<>]*))?>|<img\s+([^<>]+?)\s*\/>/gi;
  for (const match of text.matchAll(tags)) {
    const tag = match[1]?.toLowerCase() || "img";
    const value = (match[2] ?? match[3] ?? "").trim();
    if (match.index > start) parent.append(text.slice(start, match.index));
    start = match.index + match[0].length;
    if (tag === "/") {
      if (parent !== caption) parent = parent.parentElement;
      continue;
    }
    if (tag === "img") {
      const img = document.createElement("img");
      img.dataset.tag = tag;
      img.dataset.value = value;
      img.className = "inlineTitlePicture";
      img.draggable = false;
      img.alt = "";
      const missing = () => {
        img.onerror = null;
        img.title = img.alt = tr("Картинка не найдена");
        img.classList.add("missing");
        img.removeAttribute("src");
      };
      // References are opaque 1C IDs. Never load a URL supplied in the title.
      if (pictures && Object.hasOwn(pictures, value) && pictures[value]) {
        img.onerror = missing;
        img.src = pictures[value];
      } else missing();
      parent.append(img);
      continue;
    }
    // 命名样式引用也占一层，未解析时继承外层样式，避免 </> 提前关闭链接。
    const span = document.createElement("span");
    span.dataset.tag = tag;
    span.dataset.value = value;
    if (tag === "link") {
      span.className = "form-link";
      span.title = value;
    } else if (tag === "font") span.style.fontFamily = value;
    else if (tag === "fontsize" && Number(value) > 0) span.style.fontSize = Number(value) + "pt";
    else if (tag === "color" || tag === "colorstyle")
      span.style.color = cssColor(value) || (tag === "color" ? value : "");
    else if (tag === "bgcolor" || tag === "bgcolorstyle")
      span.style.backgroundColor = cssColor(value) || (tag === "bgcolor" ? value : "");
    else if (tag === "b") span.style.fontWeight = "bold";
    else if (tag === "i") span.style.fontStyle = "italic";
    else if (tag === "u") span.style.textDecoration = "underline";
    parent.append(span);
    parent = span;
  }
  if (start < text.length) parent.append(text.slice(start));
}

// Preview controls share the current form's bindings, metadata and selection map.
window.formPreviewFields = function formPreviewFields({
  root, main, attributes, documentForm, catalogForm, controls, sizes,
  make, bind, title, visible, paintColors, paintTitle, picture, toolbar, searchBox, measure,
}) {
  const { modern } = sizes;
  function sizeTable(x, box, mainList, head) {
    const byRows = x.HeightControlVariant === "UseHeightInTableRows" ||
      (!Number(x.Height) && x.HeightControlVariant !== "UseHeightInFormRows" && Number(x.HeightInTableRows) > 0);
    const rows = Number(byRows ? x.HeightInTableRows : x.Height);
    const extra = Math.max(0, (Number(x.HeaderHeight) || 1) - 1) * sizes.extraHeader;
    const next = modern ? sizes.tableRow : sizes.header;
    const header = head.hidden ? 0 : sizes.header + (head.rows.length - 1) * next + extra;
    const footer = box.classList.contains("withFooter") ? sizes.footer : 0;
    box.style.setProperty("--table-row-height", sizes.tableRow + "px");
    box.style.setProperty("--table-header-height", sizes.header + "px");
    box.style.setProperty("--table-footer-height", sizes.footer + "px");
    if (extra) head.style.height = header + "px";
    const rowViewport = count => header + count * sizes.tableRow + footer + (count === 1 ? 3 : sizes.tableFrame);
    const formHeight = count => count * sizes.formRow + sizes.formOffset - (!modern && head.hidden ? 2 : 0);
    const limit = Number(x.MaxRowsCount) > 0 ? rowViewport(Number(x.MaxRowsCount)) : Infinity;
    const max = Math.min(limit, Number(x.MaxHeight) > 0 ? formHeight(Number(x.MaxHeight)) : Infinity);
    if (Number.isFinite(max)) box.style.maxHeight = max + "px";
    if (x.HeightControlVariant === "UseContentHeight") return;
    const height = byRows && rows > 0 ? rowViewport(rows) : formHeight(rows > 0 ? rows : 8);
    box.style.height = height + "px";
    if (x.VerticalStretch !== "false" && !(mainList && byRows))
      formSizing.stretchHeight(box, Math.min(height, max), max);
  }
  function table(x, kids) {
    const el = make("grid");
    const dynamic = attributes.get(x.data)?.dataType === "ДинамическийСписок";
    const mainList = dynamic && main?.name === x.data;
    if (x.title && x.TitleLocation !== "None") {
      const label = make("tableTitle", x.title.replace(/:$/, "") + (modern ? "" : ":"));
      paintTitle(label, x);
      el.append(label);
    }
    if (x.CommandBarLocation !== "Bottom") toolbar(x, el);
    const showSearch = x.SearchStringAddition?.Visible !== "false";
    if (showSearch && x.SearchStringLocation === "Top") el.append(bind(searchBox(), x.SearchStringAddition || {}));
    let status;
    // Ordinary tables also have a ViewStatusAddition in the XML, even without filters.
    const showStatus = dynamic || ["Top", "Bottom"].includes(x.ViewStatusLocation);
    if (showStatus && x.ViewStatusLocation !== "None" && x.ViewStatusAddition?.Visible !== "false") {
      status = bind(make("viewStatus"), x.ViewStatusAddition || {});
      for (const i of [1, 2])
        status.append(make("filterTag", tr("Поле{i}: Значение{i2}", { i: (i) + "", i2: (i) + "" })));
      if (x.ViewStatusLocation !== "Bottom") el.append(status);
    }
    const box = make("cells");
    paintColors(box, x);
    if (x.AutoMarkIncomplete === "true" || (x.AutoMarkIncomplete !== "false" && attributes.get(x.data)?.required))
      box.classList.add("required");
    const section = attributes.get(x.data)?.kind === "TabularSection";
    const tbl = document.createElement("table");
    const head = tbl.createTHead();
    const leaves = [];
    let autoTreeColumn = false;
    const footers = [];
    const switches = new Set();
    const showColumn = (c) => visible(c) && !c.kind.endsWith("Addition") &&
      !(dynamic && (c.userHidden || (c.kind.endsWith("Field") && !c.data)));
    const columnsBox = document.createElement("colgroup");
    tbl.prepend(columnsBox);
    const mark = sizes.compact ? 32 : 40;
    const shareWidth = list => list.some(c => c.AutoWidthInTable === "None" || shareWidth(c.children || []));
    const split = !modern || shareWidth(kids);
    const font = measure.font;
    if (modern) measure.font = (sizes.compact ? "500 12px" : "500 15px") + " Roboto, Arial, sans-serif";
    function column(width, stretch, check) {
      const col = document.createElement("col");
      col.style.width = width + "px";
      if (split) {
        col.dataset.size = width;
        if (stretch) col.dataset.stretch = "";
        if (check) col.dataset.check = "";
      }
      columnsBox.append(col);
    }
    if (modern) column(mark);
    function cellWidth(c, heading = "") {
      const attr = attributes.get(c.data);
      const date = attr?.dataType === "Дата";
      const digits = Number(attr?.digits);
      const length = Number(attr?.length);
      const check = c.kind === "CheckBoxField";
      const title = x.Header !== "false" && heading ? Math.ceil(measure.measureText(heading).width) : 0;
      if (modern) {
        const floor = sizes.compact ? 65 : 80;
        const byData = c.AutoWidthInTable === "ByData";
        const skipType = byData || x.Header === "false" || Number(x.HeaderHeight) > 1 || c.FooterText;
        let width = floor;
        if (!skipType) {
          if (date) width = sizes.compact ? 130 : 160;
          else if (check) width = sizes.compact ? 49 : 60;
          else if (digits) width = Math.min(digits + 3, 10) * sizes.unit + sizes.columnPadding;
          else width = Math.max(floor, Math.min(length || 20, 20) * sizes.unit + sizes.columnPadding);
        }
        return { width: byData ? width : Math.max(width, title + (sizes.compact ? 19 : 24)), stretch: split };
      }
      const max = c.AutoMaxWidth === "false" && Number(c.MaxWidth);
      const units = Number(c.Width);
      let width;
      if (units) width = Math.min(units, max || Infinity) * sizes.unit + sizes.columnPadding;
      else if (date || digits) width = (date ? 9 : digits) * sizes.unit + sizes.typedPadding;
      else if (check) width = 34;
      else if (!c.data) width = 12 * sizes.unit + sizes.columnPadding;
      else width = Math.min(length || 40, max || 40) * sizes.unit + 18;
      const stretch = !date && !digits && !check && !(length > 0 && length <= 10) &&
        c.HorizontalStretch !== "false" && (!dynamic || c.HorizontalStretch === "true");
      return { width: Math.max(width, title + sizes.columnPadding), stretch };
    }
    function columns(list, level) {
      const row = head.rows[level] || head.insertRow();
      const start = leaves.length;
      for (const c of list.filter(showColumn)) {
        if (c.kind === "ColumnGroup" && c.ShowInHeader !== "true") {
          columns(c.children, level);
          continue;
        }
        // 表格顶层的隐藏标题仍占据列宽。组内已有合并标题时由组计算宽度。
        const blank = c.ShowInHeader === "false";
        if (blank && (!section || level || !c.data)) continue;
        const cell = bind(document.createElement("th"), c);
        paintTitle(cell, c);
        cell.textContent = blank || c.TitleLocation === "None" ? "" : title(c);
        if (blank && !attributes.has(c.data) && !Number(c.Width)) {
          column(sizes.columnPadding);
          cell.scope = "col";
          row.append(cell);
          leaves.push(cell);
          footers.push(c.FooterText);
          continue;
        }
        if (["Left", "Center", "Right"].includes(c.HeaderHorizontalAlign))
          cell.style.textAlign = c.HeaderHorizontalAlign.toLowerCase();
        row.append(cell);
        if (
          c.kind === "ColumnGroup" &&
          c.children.some((a) => visible(a) && a.ShowInHeader !== "false")
        ) {
          const size = columns(c.children, level + 1);
          if (!size) cell.remove();
          else {
            cell.colSpan = size;
            cell.scope = "colgroup";
          }
        } else {
          // 共用表头仍包含每个子列自己的边距，不能只对字符总数加一次边距。
          const members = c.kind === "ColumnGroup" ? c.children.filter(showColumn) : [c];
          if (!members.length) {
            cell.remove();
            continue;
          }
          const group = c.kind === "ColumnGroup";
          const spec = cellWidth(c, cell.textContent);
          if (group) {
            if (!Number(c.Width) || modern)
              spec.width = members.reduce((sum, v) => sum + cellWidth(v).width, 0);
            spec.stretch = members.some(v => cellWidth(v).stretch);
            for (const v of members) controls.set(v.ref, cell);
          }
          const gutter = !leaves.length && !modern ? (x.RowPictureDataPath ? 50 : 20) : 0;
          const check = c.kind === "CheckBoxField";
          if (!leaves.length) autoTreeColumn = !modern && x.Representation === "Tree" && !Number(c.Width);
          column(spec.width + gutter, spec.stretch, check);
          if (modern && check) switches.add(cell);
          cell.scope = "col";
          leaves.push(cell);
          footers.push(members.map(v => v.FooterText).filter(Boolean).join(" "));
        }
      }
      return leaves.length - start;
    }
    columns(kids, 0);
    measure.font = font;
    if (leaves.length) {
      tbl.style.tableLayout = "fixed";
      if (autoTreeColumn && leaves.length === 1) columnsBox.firstElementChild.style.width = "100%";
      else if (split) tbl.classList.add("fitColumns");
      else columnsBox.append(document.createElement("col"));
    } else columnsBox.remove();
    if (!leaves.length) head.rows[0].insertCell().textContent = title(x);
    for (const cell of leaves) cell.rowSpan = head.rows.length - cell.parentElement.rowIndex;
    if (x.Header === "false") head.hidden = true;
    const body = tbl.createTBody();
    const empty = body.insertRow().insertCell();
    empty.colSpan = leaves.length || 1;
    if (box.style.backgroundColor) empty.style.backgroundColor = box.style.backgroundColor;
    if (modern && leaves.length) {
      const selection = head.rows[0].insertCell(0);
      selection.className = "rowMark";
      selection.rowSpan = head.rows.length;
      empty.className = "rowMark";
      empty.colSpan = 1;
      for (const cell of leaves) {
        const value = empty.parentElement.insertCell();
        if (switches.has(cell)) value.append(make("switcher"));
      }
      // Свободное место справа не меняет ширину колонок.
      if (!split) {
        head.rows[0].insertCell().rowSpan = head.rows.length;
        empty.parentElement.insertCell();
      }
      if (head.rows.length > 1) box.classList.add("groupedColumns");
    }
    if (x.Footer === "true" && leaves.length) {
      // The empty row takes the height that is left, so the footer stays at the bottom of the table.
      box.classList.add("withFooter");
      const filler = body.insertRow().insertCell();
      filler.colSpan = leaves.length + (modern ? (split ? 1 : 2) : 0);
      const row = tbl.createTFoot().insertRow();
      for (const text of footers) row.insertCell().textContent = text || "";
      if (modern) {
        row.cells[0].colSpan = 2;
        if (!split) row.insertCell();
      }
    }
    sizeTable(x, box, mainList, head);
    if (x.HorizontalScrollBar === "UseAlways") box.style.overflowX = "scroll";
    if (x.HorizontalScrollBar === "DontUse") box.style.overflowX = "hidden";
    box.append(tbl);
    const showNavigation = mainList || x.VerticalScrollBar === "UseAlways" ||
      (x.Header === "false" && x.CommandBarLocation === "None");
    if (section && x.VerticalScrollBar !== "DontUse") {
      // 纵向滚动区独立于表头。横向滚动时保留在视口边缘，不随列移动。
      box.classList.add("rowViewport");
      const strip = make("rowScroll");
      strip.setAttribute("aria-hidden", "true");
      box.append(strip);
    } else if (!modern && showNavigation && x.VerticalScrollBar !== "DontUse") {
      box.classList.add("listViewport");
      const nav = make("listNavigation");
      for (const glyph of ["chevrons-up", "chevron-up", "chevron-down", "chevrons-down"])
        nav.append(picture({}, glyph));
      box.append(nav);
    }
    el.append(box);
    if (status && x.ViewStatusLocation === "Bottom") el.append(status);
    if (showSearch && x.SearchStringLocation === "Bottom") el.append(bind(searchBox(), x.SearchStringAddition || {}));
    if (x.CommandBarLocation === "Bottom") toolbar(x, el);
    return el;
  }

  // A title to the right or below has no colon.
  function titleText(x, label) {
    if (modern && x.TitleLocation !== "Left") return label.replace(/:$/, "");
    return ["Right", "Bottom"].includes(x.TitleLocation) ? label : label.replace(/:$/, "") + ":";
  }
  function paintFont(el, font) {
    if (!font) return;
    if (font.style) el.dataset.font = font.style;
    if (font.faceName) el.style.fontFamily = font.faceName;
    if (Number(font.height) > 0) el.style.fontSize = Number(font.height) + "pt";
    if (font.bold === "true") el.style.fontWeight = "bold";
    if (font.italic === "true") el.style.fontStyle = "italic";
    if (font.underline === "true") el.style.textDecorationLine = "underline";
    if (font.strikeout === "true") el.style.textDecorationLine += " line-through";
  }
  function titledField(x, label, above) {
    const stacked = ["Top", "Bottom"].includes(x.TitleLocation) ||
      (above && (x.TitleLocation || "Auto") === "Auto");
    const el = make("field" + (stacked ? " stacked" : ""));
    if (["Right", "Bottom"].includes(x.TitleLocation)) el.classList.add("trailingLabel");
    if (x.TitleLocation !== "None" && x.ShowTitle !== "false") {
      const caption = make("fieldLabel", titleText(x, label));
      if (!modern) paintTitle(caption, x);
      paintFont(caption, x.titleFont);
      const tall = Number(x.TitleHeight) > 1;
      if (tall) caption.dataset.lines = x.TitleHeight;
      if (tall || /[\n\r]/.test(label)) el.classList.add("tallCaption");
      el.append(caption);
    }
    return el;
  }
  function areaField(x, label) {
    const image = x.kind === "PictureField";
    const el = titledField(x, label, true);
    el.classList.add("areaField", "multiLineField");
    // Use inert surfaces for document fields, including any HTML in the source data.
    const area = make("fieldArea" + (image ? " picture" : ""));
    if (image) {
      if (x.ValuesPicture || x.picture) {
        area.append(picture({picture: x.ValuesPicture || x.picture}, "image"));
        area.dataset.size = x.PictureSize || "RealSize";
      } else area.textContent = x.NonselectedPictureText || "";
      area.dataset.border = x.Border || "Single";
    } else if (x.kind === "TextDocumentField") {
      area.append(make("textMargin"));
    }
    paintColors(area, x);
    paintFont(area, x.font);
    const max = x.AutoMaxWidth === "false" && Number(x.MaxWidth) > 0 ? x.MaxWidth * sizes.unit : Infinity;
    const width = Math.min(max, Number(x.Width) > 0 ? x.Width * sizes.unit : image ? 12 * sizes.unit + 2 : 50 * sizes.unit);
    const row = modern ? sizes.field : 26;
    const limit = x.AutoMaxHeight === "false" && Number(x.MaxHeight) > 0 ? x.MaxHeight * row : Infinity;
    const height = Math.min(limit, (Number(x.Height) || (image ? 5 : 10)) * row);
    area.style.height = height + "px";
    const single = !modern && root.children.length === 1 && root.children[0] === x;
    if (x.VerticalStretch !== "false" && (!single || Number(root.Height)))
      formSizing.stretchHeight(area, height, limit);
    if (x.HorizontalStretch === "false" || (single && !Number(root.Width))) {
      el.fieldWidth = {fixed: width};
      area.style.width = width + "px";
      el.classList.add("fixed-size");
    } else {
      el.fieldWidth = {natural: width, least: Math.min(width, sizes.leastField), limit: max};
      el.classList.add("growAcross");
      if (Number.isFinite(max)) area.style.maxWidth = max + "px";
    }
    el.append(area);
    return el;
  }
  function inputField(x, label) {
    const attribute = attributes.get(x.data);
    const multiline = x.MultiLine === "true" || (x.MultiLine !== "false" && attribute?.multiline);
    // 独立字符串属性的多行输入框在自动布局时将标题放在上方，显式标题位置优先。
    const above = multiline && Number(x.Height) !== 1 &&
      (x.MultiLine !== "true" || attribute?.dataType?.startsWith("Строка"));
    const el = titledField(x, label, above);
    const stacked = el.classList.contains("stacked");
    const type = attribute?.dataType || "";
    const components = type === "Время" ? "T" : type === "Дата и время" ? "DT" :
      type.startsWith("Дата") ? "D" : !type && documentForm && x.data === main.name + ".Date" ? "DT" : "";
    const date = components.includes("D");
    const input = make("input" + (x.ReadOnly === "true" ? " readonly" : ""));
    if (components && !x.InputHint) {
      const format = x.EditFormat || x.Format;
      const dateOnly = components === "DT" && Number(x.Width) > 0 &&
        Number(x.Width) <= formatModel.dateMask("", "D").length;
      input.textContent = formatModel.dateMask(format, dateOnly ? "D" : components);
    }
    const reference =
      /^[А-Яа-яЁё]+Ссылка\./.test(type) || (catalogForm && x.data === main.name + ".Parent");
    const editable = x.ReadOnly !== "true";
    const numeric = type.startsWith("Число") || root.numericTypes?.includes(type);
    const choices = x.DropListButton === "true" || (editable && x.DropListButton !== "false" &&
      (x.ListChoiceMode === "true" || (reference && x.ChoiceButton !== "false")));
    const open = x.OpenButton === "true" ||
      (reference && x.OpenButton !== "false" && !type.startsWith("Перечисление"));
    const choice = x.ChoiceButton !== "false" && x.ChoiceButtonRepresentation !== "ShowInDropList" &&
      (x.ChoiceButton === "true" || (editable && (date || numeric || reference)));
    const separateChoice = x.ChoiceButtonRepresentation === "ShowInInputField" ||
      x.ChoiceButtonRepresentation === "ShowInDropListAndInInputField";
    const buttons = [];
    if (choices && !date) buttons.push(make("chooser", "▾"));
    if (choice && (date || numeric || !choices || separateChoice)) {
      const button = make("chooser");
      if (x.ChoiceButtonPicture) button.append(picture({picture: x.ChoiceButtonPicture}, "image"));
      else {
        if (date || numeric) button.classList.add(date ? "calendarButton" : "calculator");
        button.textContent = date || numeric ? "▦" : "…";
      }
      buttons.push(button);
    }
    if (x.ClearButton === "true") buttons.push(make("chooser", "×"));
    if (open && !modern) buttons.push(make("chooser openRef", "⧉"));
    if (x.CreateButton === "true") buttons.push(make("chooser", "+"));
    if (!modern && x.SpinButton === "true") buttons.push(make("chooser spin", "▴\n▾"));
    if (buttons.length) el.style.setProperty("--buttons", "calc(" + buttons.length + " * var(--chooser-width))");
    const editor = modern && (open || x.SpinButton === "true") ? make("inputLine") : input;
    if (editor !== input) {
      editor.append(input);
      if (x.SpinButton === "true") editor.append(make("spin", "−"), make("spin", "+"));
      if (open) editor.append(make("openRef", "↗"));
    }
    const autoNumber = documentForm && x.data === main.name + ".Number" && root.autoNumber;
    if (autoNumber) input.classList.add("autoNumber");
    const large = !modern && x.font?.style === "LargeTextFont";
    if (!modern) paintFont(input, x.font);
    const unit = large ? 15 : sizes.unit;
    const fieldLimit = large ? 40 * unit + 11 : sizes.fieldLimit;
    const length = Number(numeric ? attribute?.digits : attribute?.length);
    const width = Number(x.Width);
    const code = !autoNumber && documentForm && x.data === main.name + ".Number" && x.HorizontalStretch !== "true";
    let fixed = 0;
    if (!modern) {
      if (date) fixed = components === "DT" ? 14 : 9;
      else if (numeric && length) fixed = length;
      else if (code) fixed = Math.min(length || 11, 40);
      else if (/^Строка( \(\d+\))?$/.test(type) && length <= sizes.shortString) fixed = length;
      else if (x.HorizontalStretch === "false") {
        const units = open ? 15 : 10;
        fixed = reference ? Math.min(Number(x.presentationLength) || units, units) : Math.min(length || 40, 40);
      }
    }
    const free = x.AutoMaxWidth === "false";
    const maximum = free && Number(x.MaxWidth);
    if (fixed || x.HorizontalStretch === "false") {
      const extra = modern ? 0 : buttons.length * sizes.chooser;
      const pixels = Math.min(
        width || fixed ? (width || fixed) * unit + sizes.fieldPadding + extra : fieldLimit,
        maximum ? maximum * unit + 11 + extra : Infinity);
      el.classList.add("fixed-size");
      editor.style.flex = "none";
      editor.style.width = pixels + "px";
      el.fieldWidth = { fixed: pixels };
    } else {
      const implicit = !modern && free && length ? Math.max(40, Math.min(length, 50)) * unit + 11 : fieldLimit;
      const base = width ? width * unit + 11 : implicit;
      const limit = maximum ? maximum * unit + 11 : free ? Infinity : Math.max(base, fieldLimit);
      const natural = maximum && !width ? limit : Math.min(base, limit);
      const least = Math.min(natural, sizes.leastField);
      el.fieldWidth = { natural, least, limit };
      el.classList.add(Number.isFinite(limit) ? "boundedField" : "wideField");
      if (Number.isFinite(limit) && limit !== sizes.fieldLimit) editor.style.setProperty("--input-limit", limit + "px");
      if (least !== sizes.leastField) el.style.setProperty("--input-min-width", least + "px");
    }
    const maxHeight = x.AutoMaxHeight === "false" && Number(x.MaxHeight);
    const height = formSizing.constrain(x.Height, 0, maxHeight);
    const inputHeight = rows => rows * sizes.multilineRow + sizes.multilineOffset;
    if ((multiline && height !== 1) || height > 1) {
      el.classList.add("multiLineField");
      const max = maxHeight ? inputHeight(maxHeight) : Infinity;
      const base = Math.min(inputHeight(height || (modern ? 3 : 2)), max);
      input.style.height = base + "px";
      if (multiline && x.VerticalStretch !== "false") formSizing.stretchHeight(input, base, max);
    }
    if (stacked && !width && Number(x.inputCodeLength) > 0)
      editor.style.setProperty("--input-code", Number(x.inputCodeLength) + "ch");
    if (
      (attribute?.required ||
        x.AutoMarkIncomplete === "true" ||
        (documentForm && x.data === main.name + ".Date")) &&
      x.AutoMarkIncomplete !== "false"
    )
      input.classList.add("required");
    if (x.InputHint) input.prepend(make("inputHint", x.InputHint));
    if (!modern || x.BorderColor) paintColors(input, modern ? { BorderColor: x.BorderColor } : x);
    if (x.BackColor && input.style.backgroundColor) input.classList.add("coloredInput");
    // 增减按钮也用于字符串，只有数值类型才有零值。
    if (numeric && !x.InputHint) {
      const zero = make("zero", "0");
      if (x.HorizontalAlign === "Center") zero.style.marginInline = "auto";
      else if (x.HorizontalAlign === "Left" || (modern && x.HorizontalAlign !== "Right")) zero.style.marginInline = "0 auto";
      if (input.style.color) zero.style.color = "inherit";
      input.prepend(zero);
    }
    if (buttons.length) input.append(...buttons);
    el.append(editor);
    return el;
  }
  function checkBox(x, label) {
    const place = x.TitleLocation || "Auto";
    if (x.CheckBoxType === "Tumbler") return optionField(x, label, [tr("Да"), tr("Нет")], true);
    const el = make("check" + (x.CheckBoxType === "Switcher" ? " switcher" : ""));
    if (place !== "None") el.textContent = titleText(x, label);
    if (place === "Auto" || place === "Left") el.classList.add("leftTitle");
    if (place === "Top" || place === "Bottom") el.classList.add("title" + place);
    return el;
  }
  function radioButtons(x, label) {
    const choices = x.choices?.length ? x.choices :
      [1, 2, 3].map(number => "<" + tr("Значение {number}", { number }) + ">");
    const tumbler = x.RadioButtonType === "Tumbler";
    const el = optionField(x, label, choices, tumbler);
    const list = el.querySelector(".options") || el;
    paintColors(list, tumbler ? x : { ...x, BackColor: "" });
    paintFont(list, x.font);
    return el;
  }
  function options(x, choices, tumbler) {
    const el = make("options" + (tumbler ? " tumbler" : ""));
    for (const choice of choices) el.append(make("radio", choice));
    if (!modern && !tumbler) {
      const columns = Math.min(Number(x.ColumnsCount) || choices.length, choices.length);
      el.style.gridTemplateColumns = "repeat(" + columns + ",max-content)";
    }
    return el;
  }
  function optionField(x, label, choices, tumbler) {
    const place = x.TitleLocation || "Auto";
    if (place === "None") return options(x, choices, tumbler);
    const el = titledField(x, label, Number(x.ColumnsCount) === 1);
    el.classList.add("optionField");
    el.append(options(x, choices, tumbler));
    return el;
  }
  function calendar(x) {
    const now = new Date();
    const el = make("calendar");
    const columns = Math.min(4, Number(x.Width) || 1),
      rows = Math.min(3, Number(x.Height) || 1);
    el.style.gridTemplateColumns = "repeat(" + columns + ", 246px)";
    for (let i = 0; i < columns * rows; i++) {
      const month = new Date(now.getFullYear(), now.getMonth() + i, 1);
      const panel = make("month");
      const header = make("monthHeader");
      const name = month.toLocaleDateString(document.documentElement.lang || "ru-RU", { month: "long" });
      header.append(
        make("", month.getFullYear()),
        make("", name[0].toUpperCase() + name.slice(1)),
        make("", "‹"),
        make("", "›"),
      );
      panel.append(header);
      for (const label of [tr("Пн"), tr("Вт"), tr("Ср"), tr("Чт"), tr("Пт"), tr("Сб"), tr("Вс")]) panel.append(make("", label));
      const day = new Date(month);
      day.setDate(1 - ((day.getDay() + 6) % 7));
      for (let j = 0; j < 42; j++, day.setDate(day.getDate() + 1)) {
        const cell = make(
          day.getMonth() === month.getMonth() ? "" : "otherMonth",
          String(day.getDate()),
        );
        if (day.toDateString() === now.toDateString()) cell.classList.add("today");
        panel.append(cell);
      }
      el.append(panel);
    }
    el.append(
      make(
        "calendarToday",
        tr("Сегодня, {value}",
          { value: (now.toLocaleDateString(document.documentElement.lang || "ru-RU", { day: "numeric", month: "long", year: "numeric" })) + "" }),
      ),
    );
    return el;
  }
  return { table, inputField, areaField, titleText, paintFont, checkBox, radioButtons, calendar, renderFormattedTitle };
};
