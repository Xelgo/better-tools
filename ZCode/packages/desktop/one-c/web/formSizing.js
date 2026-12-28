// The preview uses character widths and row heights, not CSS pixels from the XML.
window.formSizing = (() => {
  const taxi = {
    font: "13px Arial, Helvetica, sans-serif", field: 25, unit: 10, horizontalGap: 10, verticalGap: 9,
    label: 18, picture: 24, doubleButton: 41,
    multilineRow: 30, multilineOffset: -5,
    tableRow: 29, header: 31, extraHeader: 18, footer: 31,
    tableFrame: 5, formRow: 30, formOffset: 3,
    columnPadding: 17, typedPadding: 39,
    buttonPadding: 29, buttonPicture: 16, fieldPadding: 11, fieldLimit: 411, shortString: 10, chooser: 21, leastField: 71, labelGap: 3, titleGap: 5, tip: 16, tintPadding: 5, strongPadding: 10,
  };
  const modern = {
    ...taxi, modern: true, font: '16px Roboto, Arial, sans-serif', field: 40,
    unit: 11, horizontalGap: 16, verticalGap: 16, label: 24, picture: 40,
    multilineRow: 57, multilineOffset: -17,
    tableRow: 40, header: 42, extraHeader: 23, footer: 42,
    tableFrame: 8, formRow: 42, formOffset: 2, columnPadding: 20,
    buttonPadding: 24, buttonPicture: 32, fieldPadding: 29, fieldLimit: 451, leastField: 84,
    labelGap: 7, titleGap: 8, tintPadding: 16, strongPadding: 0,
  };
  const compact = {
    ...modern, compact: true, font: '13px Roboto, Arial, sans-serif', field: 32,
    unit: 9, horizontalGap: 12, verticalGap: 12, buttonPadding: 16,
    multilineRow: 51, multilineOffset: -19, labelGap: 5, titleGap: 6,
    fieldPadding: 23, fieldLimit: 369, tableRow: 31, header: 34, footer: 34, columnPadding: 16,
  };
  const positive = (value) => (Number.isFinite(+value) && +value > 0 ? +value : 0);
  function constrain(value, min, max) {
    return Math.max(positive(min), Math.min(positive(value), positive(max) || Infinity));
  }
  function spacing(el, x, sizes) {
    const factors = { None: 0, Half: 0.5, Single: 1, OneAndHalf: 1.5, Double: 2 };
    if (Object.hasOwn(factors, x.HorizontalSpacing))
      el.style.columnGap = Math.round(sizes.horizontalGap * factors[x.HorizontalSpacing]) + "px";
    if (Object.hasOwn(factors, x.VerticalSpacing)) {
      const gap = Math.round(sizes.verticalGap * factors[x.VerticalSpacing]);
      el.style.rowGap = gap + "px";
      if (el.classList.contains("paper")) el.style.setProperty("--body-gap", gap + "px");
    }
  }
  function apply(el, x, sizes) {
    if (el.classList.contains("field") || x.kind === "CalendarField") return;
    if (el.classList.contains("sharedGrid")) return;
    const width = positive(x.Width);
    const max = x.AutoMaxWidth === "false" ? positive(x.MaxWidth) : 0;
    const horizontal = x.HorizontalStretch === "true";
    const cmd = el.classList.contains("cmd");
    const button = el.classList.contains("usualButton");
    const height = button && sizes.modern ? 0 : positive(x.Height);
    if (button && !width && !height && !horizontal && x.VerticalStretch !== "true")
      el.classList.add("equalButton");
    const offset = cmd && !button ? 12 : 0;
    if (width || max || (horizontal && (cmd || x.kind === "LabelDecoration"))) {
      const pixels = (units) => units * sizes.unit + offset + "px";
      if (max) el.style.maxWidth = pixels(max);
      else if (width || horizontal) el.style.maxWidth = "none";
      if (width) el.style.width = pixels(constrain(width, 0, max));
      if (horizontal) {
        el.classList.add("growAcross");
        if (width) el.style.setProperty("--requested-width", el.style.width);
      } else if (width) {
        el.style.flex = "none";
      }
    }
    if (x.kind === "Table") return;
    if (sizes.modern && x.PictureSize === "Proportionally" && width && height) el.classList.add("fitPicture");
    const maxHeight = button && sizes.modern ? 0 : positive(x.MaxHeight);
    function heightPixels(rows) {
      if (x.kind === "LabelDecoration") return rows * sizes.label;
      if (x.kind?.includes("Picture")) return rows * sizes.picture;
      if (button && !positive(x.font?.height) && rows === 2) return sizes.doubleButton;
      const row = button && positive(x.font?.height) ? Math.round(26 * x.font.height / 9) : 26;
      return rows * row;
    }
    if (height || maxHeight) {
      if (height) el.style.height = heightPixels(constrain(height, 0, maxHeight)) + "px";
      if (maxHeight) el.style.maxHeight = heightPixels(maxHeight) + "px";
      if (height) el.style.flexShrink = "0";
    }
    if (x.VerticalStretch === "true") el.classList.add("growDown");
  }
  // Usual buttons of one group are as wide as the widest of them. The letters are measured without a layout.
  function equalButtons(container, measure, sizes) {
    const groups = new Map();
    for (const button of container.querySelectorAll(".equalButton")) {
      if (button.closest(".commandbar,.preview-menu")) continue;
      const parent = button.parentElement;
      if (sizes.modern && parent.classList.contains("horizontal")) continue;
      if (!groups.has(parent)) groups.set(parent, []);
      groups.get(parent).push(button);
    }
    const font = measure.font;
    let previous = font;
    for (const buttons of groups.values()) {
      if (buttons.length < 2) continue;
      const widths = buttons.map(button => {
        const { fontStyle, fontWeight, fontSize, fontFamily } = button.style;
        const weight = fontWeight || (button.classList.contains("primary") ? "600" : "normal");
        const next = sizes.modern ? "500 " + font : [fontStyle, weight, fontSize || "13px", fontFamily || "Arial, Helvetica, sans-serif"].join(" ");
        if (next !== previous) {
          measure.font = next;
          previous = next;
        }
        return Math.ceil(measure.measureText(button.textContent).width) + sizes.buttonPadding +
          (button.querySelector("img,.glyph") ? sizes.buttonPicture : 0);
      });
      const width = Math.max(...widths) + "px";
      for (const button of buttons) button.style.width = width;
    }
    measure.font = font;
  }
  function captionWidth(text, count, measure) {
    // 按显式换行分段。TitleHeight 允许自动换行时，查找能容纳完整单词的最小列宽。
    if (!(count > 1) && !/[\r\n]/.test(text)) return Math.ceil(measure.measureText(text).width);
    const lines = text.split(/\r\n?|\n/);
    const width = text => Math.ceil(measure.measureText(text).width);
    let end = Math.max(...lines.map(width));
    if (!(count > lines.length)) return end;
    const parts = lines.map(line => line.split(/ +/));
    function wrap(limit) {
      let rows = lines.length, widest = 0;
      for (const [first, ...words] of parts) {
        let line = first;
        for (const word of words) {
          const next = line + " " + word;
          if (width(next) <= limit) line = next;
          else {
            widest = Math.max(widest, width(line));
            rows++;
            line = word;
          }
        }
        widest = Math.max(widest, width(line));
      }
      return { rows, widest };
    }
    let start = Math.max(...parts.flat().map(width));
    while (start < end) {
      const mid = Math.floor((start + end) / 2);
      if (wrap(mid).rows <= count) end = mid;
      else start = mid + 1;
    }
    return start;
  }
  // A title without a location of its own follows ChildItemsTitleLocation of the nearest group that sets it.
  function inheritTitles(parent, modern, outer = "") {
    const own = parent.ChildItemsTitleLocation || "Auto";
    const place = own === "Auto" ? outer : own === "LeftIfPossible" ? "Left" : own;
    for (const x of parent.children) {
      if (x.kind === "Table") continue;
      if ((place || modern) && x.kind.endsWith("Field")) {
        if (place && (x.TitleLocation || "Auto") === "Auto") x.TitleLocation = place;
        if (modern && x.TitleLocation !== "None") {
          const check = x.kind === "CheckBoxField" && x.CheckBoxType !== "Tumbler";
          if (["Left", "LeftIfPossible"].includes(x.TitleLocation)) x.TitleLocation = "Left";
          else x.TitleLocation = check ? "Right" : "Top";
        }
      }
      inheritTitles(x, modern, place);
    }
  }
  function alignChildren(el, x) {
    const align = x.ChildrenAlign || "Auto";
    if (align === "None") el.classList.add("looseTitles");
    if (align.startsWith("ItemsRight")) el.classList.add("fieldsRight");
    if (align.endsWith("TitlesRight")) el.classList.add("titlesRight");
  }
  function alignFields(container, measure, sizes) {
    equalButtons(container, measure, sizes);
    if (sizes.modern) {
      const font = measure.font;
      measure.font = (sizes.compact ? "12px" : "15px") + " Roboto, Arial, sans-serif";
      for (const label of container.querySelectorAll(".stacked>.fieldLabel[data-lines]")) {
        const width = captionWidth(label.textContent, Number(label.dataset.lines), measure);
        label.style.setProperty("--title-width", width + "px");
      }
      measure.font = font;
      // A form with all its titles above the fields has no columns of left titles to measure.
      if (!container.querySelector(".field:not(.stacked,.trailingLabel)>.fieldLabel,.leftTitle,.valueTitle,.options")) return;
    }
    // One pass down the groups. A group without a visible title continues the column of titles of its parent,
    // later elements of a row, pages, collapsible and titled groups start their own columns.
    const columns = [];
    function start(owner) {
      const column = { owner, title: 0, second: 0, option: 0, shifted: [] };
      columns.push(column);
      return column;
    }
    function align(el, column, left) {
      if (el.classList.contains("options")) {
        if (el.classList.contains("tumbler")) return;
        // Options without a title of their own.
        el.firstElementChild.classList.add("aligned");
        column.option = Math.max(column.option, captionWidth(el.firstElementChild.textContent, 1, measure) + 24);
        return;
      }
      const field = el.matches(".field:not(.stacked,.trailingLabel)");
      const label = field ? el.firstElementChild : el;
      if (!label?.matches(".fieldLabel,.leftTitle,.valueTitle")) return;
      const width = captionWidth(label.textContent, Number(label.dataset.lines), measure) + 1 + left;
      if (width > column.title) {
        column.second = column.title;
        column.title = width;
        column.widest = label;
        column.left = left;
      } else column.second = Math.max(column.second, width);
      if (field) {
        label.classList.add("aligned");
        el.titleColumn = column;
        el.titleInset = left;
      }
    }
    function visit(box, column, left) {
      const row = box.classList.contains("horizontal");
      const apart = box.matches(".looseTitles,.alignGroupRight");
      for (const [i, el] of [...box.children].entries()) {
        const own = row && i > 0;
        if (el.matches(".vertical,.horizontal,.framed")) {
          const joins = !own && !el.matches(".independentLabels,.collapsible") &&
            el.matches(".throughAlign,.plainGroup,:not(.framed)");
          const padding = (el.classList.contains("tinted") ? sizes.tintPadding : 0) +
            (el.classList.contains("strongGroup") ? sizes.strongPadding : 0);
          const next = joins ? column : start(el);
          // The padding of a group is taken from its titles, the fields stay on the common line.
          if (joins && padding) next.shifted.push({ el, left: left + padding });
          visit(el.matches(".framed") ? el.lastElementChild : el, next, joins ? left + padding : 0);
        } else if (own || apart) align(el, start(el), 0);
        else align(el, column, left);
      }
    }
    visit(container, start(container), 0);
    for (const column of columns) {
      // A single long caption may stay on one line. In a shared column compare it to the next longest.
      if (column.second && column.title - column.second > 20 * sizes.unit) {
        // A title with a TitleHeight of its own can already be narrower than its two lines.
        const wrapped = captionWidth(column.widest.textContent, 2, measure);
        column.title = Math.max(column.second, Math.min(column.title, wrapped + 1 + column.left));
        column.widest.classList.add("wrappedTitle");
      }
      const { owner, title, option, shifted } = column;
      if (option) owner.style.setProperty("--option-width", option + "px");
      if (!title) continue;
      owner.style.setProperty("--label", title + "px");
      for (const { el, left } of shifted) el.style.setProperty("--label", title - left + "px");
    }
  }
  function alignRows(pane) {
    if (!pane.querySelector(".sharedGrid,.throughAlign")) return;
    // A visible group heading occupies the first track of a shared grid.
    function collect(column, rows) {
      if (column.matches(".independentLabels,.alignBottom,.growDown")) return false;
      if (column.matches(".framed")) {
        rows.push(column.firstElementChild);
        return collect(column.lastElementChild, rows);
      }
      for (const child of column.children) {
        if (child.matches(".vertical")) {
          if (!collect(child, rows)) return false;
        } else if (child.matches(".field,.check") ||
            (child.matches(".horizontal:not(.independentLabels)") &&
             [...child.children].every(el => el.matches(".field,.check,.emptyDecoration")))) {
          rows.push(child);
        } else return false;
      }
      return true;
    }
    const tracks = [];
    for (const group of pane.querySelectorAll(".horizontal:not(.independentLabels,.stackGroup,.alignMiddle)")) {
      const columns = [...group.children].filter(el => el.matches(".vertical:is(.sharedGrid,.throughAlign),.framed:has(>.vertical.sharedGrid)"));
      if (columns.length < 2) continue;
      const lists = columns.map(() => []);
      if (!columns.every((column, i) => collect(column, lists[i]))) continue;
      const count = Math.max(...lists.map(list => list.length));
      for (let i = 0; i < count; i++) {
        const row = lists.filter(list => list[i]).map(list => [list[i], list[i + 1]]);
        if (row.length > 1) tracks.push(row);
      }
    }
    // 跨子组的间隔可能来自不同的父容器。先移除上次的补偿，再按实际相邻边界测量。
    for (const row of tracks) for (const [el] of row) el.style.marginBlock = "";
    const measured = tracks.map(row => row.map(([el, next]) => {
      const rect = el.getBoundingClientRect();
      const title = el.matches(".stacked:not(.multiLineField)") && el.querySelector(":scope>.fieldLabel");
      const inset = title ? title.nextElementSibling.getBoundingClientRect().top - rect.top : 0;
      return { el, inset, height: rect.height, gap: next ? next.getBoundingClientRect().top - rect.bottom : null };
    }));
    for (const row of measured) {
      const height = Math.max(...row.map(cell => cell.height));
      const spacing = Math.max(...row.map(cell => cell.gap ?? 0));
      const inset = Math.max(...row.map(cell => cell.inset));
      // A check mark is in the middle of an ordinary field and at the top of a multiline one.
      const middle = !row.some(cell => cell.el.matches(".multiLineField"));
      for (const cell of row) {
        const extra = height - cell.height;
        const top = middle && cell.el.matches(".check,.horizontal:has(>.check):not(:has(>.field))") ? Math.min(extra, (extra + inset) / 2) : 0;
        const bottom = extra - top + spacing - (cell.gap ?? spacing);
        if (top || bottom) cell.el.style.marginBlock = top + "px " + bottom + "px";
      }
    }
  }
  // Tables and unlimited fields take all the room, and so do the groups around them.
  // An element with a width of its own does not, and a collapsed group needs no room for its contents.
  function markWide(pane) {
    for (const el of pane.querySelectorAll(".wideContent")) el.classList.remove("wideContent");
    for (const wide of pane.querySelectorAll(":is(.grid,.spreadsheet,.wideField,.growAcross,.stretchRow,.fieldsRight,.widePages):not([hidden] *)")) {
      for (let el = wide; el !== pane && !el.matches(".wideContent,.groupOverlay"); el = el.parentElement) {
        if (el.style.width && !(el === wide && el.matches(".growAcross,.stretchRow"))) break;
        el.classList.add("wideContent");
      }
    }
  }
  // A row shares one multiplier. Its labels and fixed controls do not scale.
  // A vertical group contributes only the widest child at this multiplier.
  function widthAt(node, factor) {
    if (!node.parts) {
      if (!node.natural) return node.fixed;
      return node.fixed + Math.min(node.limit, Math.max(node.least, factor * node.natural));
    }
    if (node.width) return node.width;
    let content = 0;
    for (const part of node.parts) {
      const width = widthAt(part, factor);
      content = node.row ? content + width : Math.max(content, width);
    }
    return node.frame + content + (node.row ? node.gaps : 0);
  }
  function measureNode(el, sizes) {
    if (el.fieldWidth) {
      const label = el.titleColumn ? el.titleColumn.title - el.titleInset + sizes.labelGap :
        el.matches(".trailingLabel:not(.stacked)") ? el.firstElementChild.offsetWidth + sizes.titleGap : 0;
      const help = el.classList.contains("withTip") ? sizes.tip : 0;
      const { natural, least, limit, fixed = 0 } = el.fieldWidth;
      return { el, natural, least, limit, fixed: fixed + label + help };
    }
    const width = parseFloat(el.style.width) || 0;
    if (el.matches(".grid,.spreadsheet,.growAcross:not(.horizontal,.vertical,.framed)")) {
      if (width && !el.classList.contains("growAcross")) return { el, fixed: width };
      const least = el.matches(".grid,.spreadsheet") ? 160 : 0;
      return { el, fixed: 0, natural: width || sizes.unit * 40, least, limit: Infinity };
    }
    if (el.matches(".framed") && el.lastElementChild.hidden)
      return { el, fixed: Math.ceil(el.firstElementChild.firstElementChild.getBoundingClientRect().width) };
    // A bar is as wide as its column, so count its commands.
    if (el.matches(":is(.vertical,.sheet)>.commandbar")) {
      const gap = parseFloat(getComputedStyle(el).columnGap) || 0;
      const width = [...el.children].reduce((sum, child) => sum + child.getBoundingClientRect().width + gap, -gap);
      return { el, fixed: Math.max(0, Math.ceil(width)) };
    }
    if (!el.matches(".vertical,.horizontal,.framed,.pages,.sheet"))
      return { el, fixed: el.getBoundingClientRect().width };
    const parts = [];
    for (const child of el.children)
      if (!child.matches(".legend,.pagebar,[hidden]")) parts.push(measureNode(child, sizes));
    if (el.matches(".framed")) {
      // The title can already be wrapped. Its widest measurement is the width of its text.
      // Rounded up: without a part of a pixel the last word goes to the next line.
      const title = el.firstElementChild;
      title.textWidth = Math.max(title.textWidth || 0, Math.ceil(title.getBoundingClientRect().width));
      parts.push({ el: title, fixed: title.textWidth });
    }
    const tabs = el.matches(".pages") && el.querySelector(":scope>.pagebar:not([hidden])");
    if (tabs && !el.matches(".sideTabs")) {
      const width = tabs.lastElementChild.getBoundingClientRect().right - tabs.firstElementChild.getBoundingClientRect().left;
      parts.push({ el: tabs, fixed: Math.ceil(width) });
    }
    let frame = 0;
    if (el.matches(".sheet,.tinted,.indentSection,.sideTabs") || el.parentElement.classList.contains("strongGroup")) {
      const style = getComputedStyle(el);
      frame = [style.paddingLeft, style.paddingRight, style.borderLeftWidth, style.borderRightWidth]
        .reduce((sum, side) => sum + parseFloat(side), tabs && el.matches(".sideTabs") ? tabs.offsetWidth : 0);
    }
    const gap = el.style.columnGap ? parseFloat(el.style.columnGap) : sizes.horizontalGap;
    const gaps = Math.max(0, parts.length - 1) * gap;
    const node = { el, frame, gaps, parts, row: el.classList.contains("horizontal") };
    // Decide from the inside out, against 3/4 of a 1920 px screen, independently of the preview.
    if (node.row && el.classList.contains("canWrap") && widthAt(node, 1) > 1440) node.row = false;
    if (width && !el.classList.contains("stretchRow")) node.width = width;
    return node;
  }
  function allocate(node, room) {
    if (!node.parts) return;
    const { el, parts, row, frame, gaps } = node;
    room = (node.width || room) - frame;
    if (!row || (el.classList.contains("wrapToFit") && widthAt(node, 1) > room + frame + 1)) {
      if (el.classList.contains("horizontal")) {
        el.classList.add("stackGroup");
        for (const part of parts) part.el.style.flexBasis = "";
      }
      for (const part of parts) allocate(part, room);
      return;
    }
    const available = room - gaps;
    let low = 0, high = Math.max(1, available);
    const total = factor => parts.reduce((sum, part) => sum + widthAt(part, factor), 0);
    const fits = total(high) <= available;
    if (fits) low = high;
    else {
      while (high - low > 0.00001) {
        const mid = (low + high) / 2;
        if (total(mid) <= available) low = mid;
        else high = mid;
      }
    }
    const stretch = parts.filter(part => part.el.matches(".wideContent:not(.growAcross)"));
    const extra = stretch.length ? Math.max(0, available - total(low)) / stretch.length : 0;
    for (const part of parts) {
      const size = widthAt(part, low) + (stretch.includes(part) ? extra : 0);
      // The intrinsic width already includes the label and the field limit.
      const basis = fits && !extra ? "" : size.toFixed(2) + "px";
      if (part.el.style.flexBasis !== basis) part.el.style.flexBasis = basis;
      allocate(part, size);
    }
  }
  function fitRows(pane, sizes) {
    // Everything is measured at the natural height, otherwise the shared rows keep the room given before.
    for (const body of pane.querySelectorAll(".stretchHeight")) body.style.height = body.stretch.base + "px";
    markWide(pane);
    // These boxes are as wide as their contents, so their rows have to forget the previous room.
    for (const box of pane.querySelectorAll(":is(.pages,.tinted):not(.wideContent),.alignGroupRight,.groupOverlay"))
      for (const child of box.querySelectorAll(".horizontal>*")) child.style.flexBasis = "";
    const rows = [];
    for (const el of pane.querySelectorAll(".horizontal")) {
      el.classList.remove("stackGroup");
      if (!el.parentElement.closest(".horizontal") && !el.closest("[hidden]")) rows.push(el);
    }
    const groups = rows.map(el => ({ node: measureNode(el, sizes), room: el.getBoundingClientRect().width }));
    for (const { node, room } of groups) if (room) allocate(node, room);
  }
  function stretchHeight(body, base, limit) {
    body.stretch = { base, limit };
    body.classList.add("stretchHeight");
  }
  // Measure the fixed part once. Side-by-side columns and pages share the same vertical space.
  // Returns whether tables and multiline fields have grown.
  function fitHeight(pane, frames = []) {
    const bodies = [...pane.querySelectorAll(".stretchHeight")].filter(body => !body.closest("[hidden],.groupOverlay"));
    const groups = [...pane.querySelectorAll(".growDown:not([hidden] *,.groupOverlay *)")];
    for (const el of pane.querySelectorAll(".heightDivider")) el.classList.remove("heightDivider");
    const scrolling = frames.filter(({ el, sheets }) => el.parentElement === pane &&
      !el.classList.contains("sideTabs") && sheets.some(sheet => sheet.classList.contains("scrollPage")));
    if (!bodies.length && !groups.length && !scrolling.length) return false;
    const containers = new Set();
    for (const body of bodies) {
      for (let el = body.parentElement; el !== pane && !containers.has(el); el = el.parentElement)
        containers.add(el);
    }
    for (const el of containers) {
      if (!el.parentElement.matches(".paper,.vertical,.horizontal,.sheet")) continue;
      if (el.previousElementSibling && !el.previousElementSibling.matches(".formHead,.commandbar"))
        el.classList.add("heightDivider");
      const next = el.nextElementSibling;
      if (next && !next.matches(".check,.radio,.switcher")) next.classList.add("heightDivider");
    }
    for (const group of groups) group.style.minHeight = "";
    const parent = pane.parentElement;
    const style = getComputedStyle(parent);
    const room = parent.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom);
    // A form with a Height of its own shares this height, not only the room below it.
    const least = pane.style.minHeight;
    pane.style.minHeight = "";
    const available = Math.max(room, parseFloat(least) || 0);
    let extra = available - pane.getBoundingClientRect().height;
    // A long scrollable page must not push the other tabs beyond the preview.
    if (extra < 0 && scrolling.length) {
      const heights = scrolling.map(frame => frame.body().offsetHeight);
      scrolling.forEach(({ sheets }, i) => {
        const limit = Math.max(120, heights[i] + extra / scrolling.length);
        for (const sheet of sheets) if (sheet.classList.contains("scrollPage")) sheet.style.maxHeight = limit + "px";
      });
      extra = available - pane.getBoundingClientRect().height;
    }
    pane.style.minHeight = least;
    if (extra <= 0 || (!bodies.length && !groups.length)) return false;
    function growth(el) {
      if (el.stretch) {
        const { base, limit } = el.stretch;
        return factor => Math.min(limit, base * factor) - base;
      }
      const shared = el.matches(".horizontal:not(.stackGroup),.measuringPages");
      const parts = [];
      for (const child of el.children) {
        if (!containers.has(child) && !bodies.includes(child)) continue;
        const grow = growth(child);
        const unused = shared && !el.classList.contains("measuringPages") ? Math.max(0, el.clientHeight - child.offsetHeight) : 0;
        parts.push(factor => Math.max(0, grow(factor) - unused));
      }
      return factor => parts.reduce((sum, grow) => shared ? Math.max(sum, grow(factor)) : sum + grow(factor), 0);
    }
    const added = growth(pane);
    let low = 1, high = Math.max(room, extra);
    while (high - low > 0.00001) {
      const mid = (low + high) / 2;
      if (added(mid) <= extra) low = mid;
      else high = mid;
    }
    const remaining = extra - added(low);
    const heights = groups.map(group => group.offsetHeight + remaining / groups.length);
    for (const body of bodies) body.style.height = Math.min(body.stretch.limit, body.stretch.base * low) + "px";
    if (remaining > 0.5) groups.forEach((group, i) => group.style.minHeight = heights[i] + "px");
    return low > 1;
  }
  // Show all pages of a frame at once when it is visible and its width is new. The outer frames hold the inner ones.
  function openPages(pane, frames, formWidth) {
    const room = frames.some(frame => frame.room) && formWidth();
    const opened = [];
    for (const frame of [...frames].reverse()) {
      const { el, sheets } = frame;
      if ((frame.room && frame.room === room && !frame.elastic) || !pane.contains(el) || el.closest("[hidden]")) continue;
      // In a row the neighbours depend on the largest page, not on the open one.
      frame.elastic ??= Boolean(el.closest(".horizontal")) || sheets.some(sheet =>
        sheet.classList.contains("scrollPage") || sheet.querySelector(".stretchHeight,.growDown"));
      frame.least ??= el.style.minWidth;
      el.style.minWidth = frame.least;
      el.classList.remove("widePages");
      el.classList.add("measuringPages");
      for (const sheet of sheets) {
        sheet.style.minHeight = "";
        if (sheet.classList.contains("scrollPage")) sheet.style.maxHeight = "";
        if (sheet.parentElement !== el) el.append(sheet);
      }
      opened.push(frame);
    }
    return opened;
  }
  function fitTables(pane) {
    const tables = [...pane.querySelectorAll(".cells>table.fitColumns")].map(table => ({
      table, room: table.parentElement.clientWidth - (table.parentElement.classList.contains("rowViewport") ? 13 : 0),
    }));
    for (const { table, room } of tables) {
      if (!room) continue;
      const columns = [...table.firstElementChild.children];
      let fixed = 0, flexible = 0, last;
      for (const col of columns) {
        if ("stretch" in col.dataset) flexible += Number(col.dataset.size);
        else fixed += Number(col.dataset.size);
        if (!("check" in col.dataset)) last = col;
      }
      const ratio = flexible ? Math.max(0.75, (room - fixed) / flexible) : 1;
      let total = 0;
      for (const col of columns) {
        const width = Number(col.dataset.size) * ("stretch" in col.dataset ? ratio : 1);
        const extra = !flexible && col === last ? Math.max(0, room - fixed) : 0;
        col.style.width = width + extra + "px";
        total += width + extra;
      }
      table.style.width = total + "px";
    }
  }
  function fitCommands(pane, helpCaption, borrowed = false) {
    // 按实际按钮宽度把末尾用户命令移入“更多”，保留原节点和树选择映射。
    for (const line of pane.querySelectorAll(".autoFormBar")) {
      const menu = line.querySelector(":scope > .moreCommands > .preview-options");
      if (!menu || !line.clientWidth) continue;
      // The preview became wider: put the commands back before measuring again.
      if (menu.moved && line.clientWidth > menu.room) {
        for (const { el, parent, next } of menu.moved.reverse()) {
          parent.insertBefore(el, next);
          if (el.classList.contains("autoHelp")) el.textContent = "?";
        }
        line.classList.remove("tightCommands");
      }
      if (!menu.moved || line.clientWidth > menu.room) menu.moved = [];
      menu.room = line.clientWidth;
      const priority = el => el.dataset.importance === "Main" ? 1 : el.dataset.importance === "Supplementary" ? -1 : 0;
      const gap = parent => parseFloat(getComputedStyle(parent).columnGap) || 0;
      const extent = el => el.getBoundingClientRect().width + gap(el.parentElement) +
        (line.parentElement.classList.contains("formHead") || el.matches(".commandSection") || (borrowed && el.matches(".buttonGroup"))
          ? parseFloat(getComputedStyle(el).marginLeft) : 0);
      const measure = () => [...line.children].reduce((sum, el) => sum + extent(el), -gap(line)) - line.clientWidth;
      let excess = measure();
      if (excess <= 0) continue;
      // 按钮组是布局容器。整体移动会让可见区空白，即使前几条命令完全放得下。
      const groups = borrowed ? [...line.querySelectorAll(":scope > .buttonGroup[data-control]")] : [];
      if (groups.length) {
        line.classList.add("tightCommands");
        excess = measure();
      }
      const actions = Array.from(line.children).flatMap(el => groups.includes(el) ? [...el.children] : [el])
        .filter(el => el.dataset.control && !el.matches(".primary,.commandSection,.moreCommands,.moreCommands + .cmd"));
      const candidates = [...actions].sort((a, b) => priority(b) - priority(a));
      const overflow = new Set();
      // 标准按钮优先。只有标准按钮自身也放不下时，才将自动帮助移至附加菜单。
      while (excess > 0 && candidates.length) {
        const el = candidates.pop();
        excess -= extent(el);
        overflow.add(el);
      }
      const hint = line.querySelector(":scope > .autoHelp");
      const hidden = actions.filter(el => overflow.has(el));
      for (const el of hidden) menu.moved.push({ el, parent: el.parentElement, next: el.nextSibling });
      if (excess > 0 && hint) {
        menu.moved.push({ el: hint, parent: line, next: hint.nextSibling });
        hint.textContent = helpCaption;
        menu.append(hint);
      }
      if (hidden.length) menu.prepend(...hidden);
    }
  }
  return { taxi, modern, compact, constrain, apply, spacing, inheritTitles, alignChildren, alignFields, fitRows, alignRows, stretchHeight, fitHeight, openPages, fitTables, fitCommands };
})();
