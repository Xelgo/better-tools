// 1C 的格式化字符串用 </> 逐层结束样式，不是 HTML。预览链接只参与控件选择。
function renderFormattedTitle(caption, text, cssColor) {
  caption.classList.add("formattedTitle");
  let parent = caption;
  let start = 0;
  const tags =
    /<(\/|b|i|u|font|fontsize|color|bgcolor|link|fontstyle|colorstyle|bgcolorstyle)(?:\s([^<>]*))?>/gi;
  for (const match of text.matchAll(tags)) {
    const tag = match[1].toLowerCase();
    const value = match[2]?.trim() || "";
    if (match.index > start) parent.append(text.slice(start, match.index));
    start = match.index + match[0].length;
    if (tag === "/") {
      if (parent !== caption) parent = parent.parentElement;
      continue;
    }
    // 命名样式引用也占一层，未解析时继承外层样式，避免 </> 提前关闭链接。
    const span = document.createElement("span");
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
  function sizeTable(x, el, box, mainList, head) {
    // 表格行数不含表头。未指定行数时让主列表使用扣除工具栏和筛选区后的剩余高度。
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
    const rowViewport = count => header + count * sizes.tableRow + footer + sizes.tableFrame;
    const formHeight = count => count * sizes.formRow + sizes.formOffset;
    const limit = Number(x.MaxRowsCount) > 0 ? rowViewport(Number(x.MaxRowsCount)) : Infinity;
    const max = Math.min(limit, Number(x.MaxHeight) > 0 ? formHeight(Number(x.MaxHeight)) : Infinity);
    if (Number.isFinite(max)) box.style.maxHeight = max + "px";
    if (x.HeightControlVariant === "UseContentHeight") return;
    if (rows > 0) {
      const height = byRows ? rowViewport(rows) : formHeight(rows);
      box.style.height = height + "px";
    } else if (mainList && root.children.includes(x) && x.VerticalStretch !== "false") {
      // 主列表由预览区分配剩余高度，最小尺寸由实际表头、内容和导航栏决定。
      el.classList.add("stretchList");
    } else {
      // 自动高度估算整个视口，表头和滚动条占用视口内部空间。只有显式行数才单独计入表头。
      const defaultHeight = sizes.header + 7 * sizes.tableRow + sizes.tableFrame;
      box.style.height = (head.hidden ? 94 : defaultHeight) + footer + "px";
    }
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
    // Do not insert an extra row of sample filters when the table has no status control.
    const showStatus = dynamic || x.ViewStatusAddition || ["Top", "Bottom"].includes(x.ViewStatusLocation);
    if (showStatus && x.ViewStatusLocation !== "None" && x.ViewStatusAddition?.Visible !== "false") {
      status = bind(make("viewStatus"), x.ViewStatusAddition || {});
      for (const i of [1, 2])
        status.append(make("filterTag", "Поле" + i + ": Значение" + i));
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
    const footers = [];
    const switches = new Set();
    const showColumn = (c) => visible(c) && !c.kind.endsWith("Addition") &&
      !(dynamic && (c.userHidden || (c.kind.endsWith("Field") && !c.data)));
    const columnsBox = document.createElement("colgroup");
    tbl.prepend(columnsBox);
    const mark = sizes.compact ? 32 : 40;
    const split = !modern || kids.some(c => c.AutoWidthInTable === "None");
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
      if (!split) {
        columnsBox.append(document.createElement("col"));
        tbl.style.minWidth = [...columnsBox.children].reduce((sum, col) => sum + parseFloat(col.style.width), 0) + "px";
      } else tbl.classList.add("fitColumns");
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
    sizeTable(x, el, box, mainList, head);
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
  function inputField(x, label) {
    const attribute = attributes.get(x.data);
    const multiline = x.MultiLine === "true" || (x.MultiLine !== "false" && attribute?.multiline);
    // 独立字符串属性的多行输入框在自动布局时将标题放在上方，显式标题位置优先。
    const stacked = ["Top", "Bottom"].includes(x.TitleLocation) ||
      (multiline && Number(x.Height) !== 1 && (x.TitleLocation || "Auto") === "Auto" &&
        (x.MultiLine !== "true" || attribute?.dataType?.startsWith("Строка")));
    const el = make("field" + (stacked ? " stacked" : ""));
    if (["Right", "Bottom"].includes(x.TitleLocation)) el.classList.add("trailingLabel");
    if (x.TitleLocation !== "None" && x.ShowTitle !== "false") {
      const caption = make("fieldLabel", titleText(x, label));
      if (!modern) paintTitle(caption, x);
      if (Number(x.TitleHeight) > 1) caption.dataset.lines = x.TitleHeight;
      if (caption.dataset.lines || /[\n\r]/.test(label)) el.classList.add("tallCaption");
      el.append(caption);
    }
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
    const open = (modern && x.OpenButton === "true") ||
      (reference && x.OpenButton !== "false" && !type.startsWith("Перечисление"));
    const choice = x.ChoiceButton !== "false" && x.ChoiceButtonRepresentation !== "ShowInDropList" &&
      (x.ChoiceButton === "true" || (editable && (date || numeric || reference)));
    const separateChoice = x.ChoiceButtonRepresentation === "ShowInInputField" ||
      x.ChoiceButtonRepresentation === "ShowInDropListAndInInputField";
    const buttons = [];
    if (choices && !date) buttons.push(make("chooser", "▾"));
    if (choice && (date || numeric || !choices || separateChoice))
      buttons.push(date ? make("chooser calendarButton", "▦") : make("chooser" + (numeric ? " calculator" : ""), numeric ? "▦" : "…"));
    if (x.ClearButton === "true") buttons.push(make("chooser", "×"));
    if (open && !modern) buttons.push(make("chooser openRef", "⧉"));
    if (x.CreateButton === "true") buttons.push(make("chooser", "+"));
    if (!modern && x.SpinButton === "true") buttons.push(make("chooser spin", "▴\n▾"));
    const buttonWidth = "calc(" + buttons.length + " * var(--chooser-width))";
    el.style.setProperty("--buttons", buttonWidth);
    const editor = modern && (open || x.SpinButton === "true") ? make("inputLine") : input;
    if (editor !== input) {
      editor.append(input);
      if (x.SpinButton === "true") editor.append(make("spin", "−"), make("spin", "+"));
      if (open) editor.append(make("openRef", "↗"));
    }
    const characters = (units) => units * sizes.unit + sizes.fieldPadding + "px";
    const fieldWidth = (units) => modern ? characters(units) : "calc(" + characters(units) + " + " + buttonWidth + ")";
    const fixedLength = Number(numeric ? attribute?.digits : attribute?.length);
    const autoNumber = documentForm && x.data === main.name + ".Number" && root.autoNumber;
    if (autoNumber) input.classList.add("autoNumber");
    const referenceWidth = open ? 15 : 10;
    const string = type.startsWith("Строка");
    // 字符串的显示宽度小于声明长度时，自动伸缩允许同列较长的值使用剩余空间。
    const stretch = x.HorizontalStretch === "true" ||
      (x.HorizontalStretch !== "false" && string && Number(x.Width) > 0 && fixedLength > Number(x.Width));
    const preferred = modern ? 0 : reference ? referenceWidth : string && fixedLength ? Math.min(fixedLength, 40) : 0;
    if (preferred)
      editor.style.setProperty("--natural-width", fieldWidth(formSizing.constrain(preferred, x.MinWidth, x.MaxWidth)));
    const width =
      (Number(x.Width)>0 ? formSizing.constrain(x.Width,x.MinWidth,x.MaxWidth) : 0) ||
      (modern ? 0 : date
        ? components === "DT" ? 14 : 9
        : numeric && fixedLength
          ? fixedLength
          : x.HorizontalStretch === "false"
          ? reference
            ? Math.min(Number(x.presentationLength) || referenceWidth, referenceWidth)
            : Math.min(fixedLength || 40, 40)
          : string && fixedLength <= sizes.shortString ? fixedLength || 0 : 0);
    if (!modern && documentForm && !autoNumber && x.data === main.name + ".Number" && !Number(x.Width) && x.HorizontalStretch !== "true") {
      editor.style.width = characters(Math.min(fixedLength || 11, 40));
      editor.style.flex = "none";
      el.classList.add("fixed-size");
    } else if (width > 0 && !stretch) {
      editor.style.flex = stacked ? "none" : "0 1 auto";
      editor.style.width = fieldWidth(width);
      el.classList.add("fixed-size");
    }
    // 上下标题使用纵向 flex，输入框的 flex-basis 会变成高度。横向尺寸应交给整列。
    if (width > 0 && stretch) {
      const basis = fieldWidth(width);
      if (stacked) el.style.setProperty("--field-basis", basis);
      else {
        editor.style.flexBasis = basis;
        editor.style.setProperty("--natural-width", basis);
      }
    }
    if (stretch || Number(x.MinWidth) > 0) el.classList.add("sizedField");
    const height = formSizing.constrain(x.Height,0,x.MaxHeight);
    const inputHeight = rows => (rows * sizes.multilineRow + sizes.multilineOffset) + "px";
    if ((multiline && height !== 1) || height > 1) {
      el.classList.add("multiLineField");
      input.style.height = inputHeight(height || 2);
    }
    if (Number(x.MaxHeight) > 0) input.style.maxHeight = inputHeight(Number(x.MaxHeight));
    if (Number(x.MinWidth) > 0)
      editor.style.minWidth = fieldWidth(Number(x.MinWidth));
    else if (stacked && !width && Number(x.inputCodeLength) > 0) {
      const chars = Math.min(Number(x.inputCodeLength), Number(x.MaxWidth) || Infinity);
      editor.style.setProperty("--input-code", chars + "ch");
    }
    // Without a width of its own a field takes the limit. When a row has not enough room, all its fields shrink alike.
    const bound = (limit) => {
      el.classList.add("boundedField");
      editor.style.setProperty("--input-limit", limit);
    };
    if (Number(x.MaxWidth) > 0 && !(reference && x.AutoMaxWidth === "true")) {
      // 日期的字符上限只约束编辑区，日历按钮另占宽度。
      const limit = modern ? Number(x.MaxWidth) * sizes.unit + 11 + "px" : components === "D" ? fieldWidth(Number(x.MaxWidth)) : characters(Number(x.MaxWidth));
      editor.style.maxWidth = limit;
      if (!width && (modern || x.HorizontalStretch !== "true")) bound(limit);
    } else if (!el.classList.contains("fixed-size")) {
      if (x.AutoMaxWidth === "false") el.classList.add("wideField");
      else {
        const limit = Math.max(sizes.fieldLimit, width * sizes.unit + sizes.fieldPadding) + "px";
        if (width) editor.style.maxWidth = limit;
        else bound(limit);
      }
    }
    if (
      (attribute?.required ||
        x.AutoMarkIncomplete === "true" ||
        (documentForm && x.data === main.name + ".Date")) &&
      x.AutoMarkIncomplete !== "false"
    )
      input.classList.add("required");
    if (x.InputHint) input.prepend(make("inputHint", x.InputHint));
    paintColors(input, modern ? { BorderColor: x.BorderColor } : x);
    if (input.style.backgroundColor) input.classList.add("coloredInput");
    // 增减按钮也用于字符串，只有数值类型才有零值。
    if (numeric && !x.InputHint) {
      const zero = make("zero", "0");
      if (input.style.color) zero.style.color = "inherit";
      input.prepend(zero);
    }
    input.append(...buttons);
    el.append(editor);
    return el;
  }
  function checkBox(x, label) {
    const place = x.TitleLocation || "Auto";
    if (x.CheckBoxType === "Tumbler") return optionField(x, label, ["Да", "Нет"], true);
    const el = make("check" + (x.CheckBoxType === "Switcher" ? " switcher" : ""));
    if (place !== "None") el.textContent = titleText(x, label);
    if (place === "Auto" || place === "Left") el.classList.add("leftTitle");
    if (place === "Top" || place === "Bottom") el.classList.add("title" + place);
    return el;
  }
  function radioButtons(x, label) {
    const choices = x.choices?.filter(Boolean);
    const tumbler = x.RadioButtonType === "Tumbler";
    return choices?.length ? optionField(x, label, choices, tumbler) : options(x, [label], tumbler);
  }
  function options(x, choices, tumbler) {
    const el = make("options" + (tumbler ? " tumbler" : ""));
    for (const choice of choices) el.append(make("radio", choice));
    if (!modern && Number(x.ColumnsCount) > 1)
      el.style.gridTemplateColumns = "repeat(" + Number(x.ColumnsCount) + ",max-content)";
    return el;
  }
  function optionField(x, label, choices, tumbler) {
    const place = x.TitleLocation || "Auto";
    if (place === "None") return options(x, choices, tumbler);
    const stacked = place === "Top" || place === "Bottom" || (place === "Auto" && Number(x.ColumnsCount) === 1);
    const el = make("field optionField" + (stacked ? " stacked" : ""));
    if (place === "Right" || place === "Bottom") el.classList.add("trailingLabel");
    const caption = make("fieldLabel", titleText(x, label));
    paintTitle(caption, x);
    el.append(caption, options(x, choices, tumbler));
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
      const name = month.toLocaleDateString("ru-RU", { month: "long" });
      header.append(
        make("", month.getFullYear()),
        make("", name[0].toUpperCase() + name.slice(1)),
        make("", "‹"),
        make("", "›"),
      );
      panel.append(header);
      for (const label of ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]) panel.append(make("", label));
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
        "Сегодня, " +
          now.toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" }),
      ),
    );
    return el;
  }
  return { table, inputField, checkBox, radioButtons, calendar, renderFormattedTitle };
};
