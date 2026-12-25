// The preview uses character widths and row heights, not CSS pixels from the XML.
window.formSizing = (() => {
  const taxi = {
    font: '13px "Segoe UI", sans-serif', field: 25, unit: 10, horizontalGap: 10, verticalGap: 9,
    label: 18, picture: 24, doubleButton: 41,
    multilineRow: 30, multilineOffset: -5,
    tableRow: 29, header: 31, extraHeader: 18, footer: 31,
    tableFrame: 5, formRow: 31, formOffset: -3,
    columnPadding: 17, typedPadding: 39,
    buttonPadding: 29, buttonPicture: 16, fieldPadding: 11, fieldLimit: 411, shortString: 5, titleLimit: 300, leastField: 40, titleGap: 5, tip: 16, tintPadding: 5, strongPadding: 10,
  };
  const modern = {
    ...taxi, modern: true, font: '16px Roboto, Arial, sans-serif', field: 40,
    unit: 11, horizontalGap: 16, verticalGap: 16, label: 24, picture: 40,
    multilineRow: 57, multilineOffset: -17,
    tableRow: 40, header: 42, extraHeader: 23, footer: 42,
    tableFrame: 8, formRow: 42, formOffset: 2, columnPadding: 20,
    buttonPadding: 24, buttonPicture: 32, fieldPadding: 29, fieldLimit: 451,
    titleGap: 8, tintPadding: 16, strongPadding: 0,
  };
  const compact = {
    ...modern, compact: true, font: '13px Roboto, Arial, sans-serif', field: 32,
    unit: 9, horizontalGap: 12, verticalGap: 12, buttonPadding: 16,
    fieldPadding: 27, fieldLimit: 369, tableRow: 31, header: 34, footer: 34, columnPadding: 16,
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
    const width = positive(x.Width),
      min = positive(x.MinWidth),
      max = positive(x.MaxWidth);
    const horizontal = x.HorizontalStretch === "true";
    const cmd = el.classList.contains("cmd");
    const button = el.classList.contains("usualButton");
    const height = button && sizes.modern ? 0 : positive(x.Height);
    if (button && !width && !height && !horizontal && x.VerticalStretch !== "true")
      el.classList.add("equalButton");
    const offset = cmd && !button ? 12 : 0;
    if (width || min || max || (horizontal && (cmd || x.kind === "LabelDecoration"))) {
      const pixels = (units) => units * sizes.unit + offset + "px";
      if (min) el.style.minWidth = pixels(min);
      if (max) el.style.maxWidth = pixels(max);
      else if (width || min || horizontal) el.style.maxWidth = "none";
      if (width) el.style.width = pixels(constrain(width, min, max));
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
        const next = sizes.modern ? "500 " + font : [fontStyle, weight, fontSize || "13px", fontFamily || '"Segoe UI", sans-serif'].join(" ");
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
    const lines = text.split(/\r\n?|\n/);
    const width = text => Math.ceil(measure.measureText(text).width);
    let end = Math.max(...lines.map(width));
    if (end <= taxi.titleLimit && !(count > lines.length)) return end;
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
    // A longer title is wrapped, its longest line sets the column.
    if (end > taxi.titleLimit) end = Math.min(taxi.titleLimit, wrap(taxi.titleLimit).widest);
    if (!(count > lines.length)) return end;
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
    }
    // One pass down the groups. A group without a visible title continues the column of titles of its parent,
    // later elements of a row, pages, collapsible and titled groups start their own columns.
    const columns = [];
    function start(owner) {
      const column = { owner, title: 0, option: 0, shifted: [] };
      columns.push(column);
      return column;
    }
    function align(el, column, left) {
      if (el.classList.contains("options")) {
        // Options without a title of their own.
        el.firstElementChild.classList.add("aligned");
        column.option = Math.max(column.option, captionWidth(el.firstElementChild.textContent, 1, measure) + 24);
        return;
      }
      const field = el.matches(".field:not(.stacked,.trailingLabel)");
      const label = field ? el.firstElementChild : el;
      if (!label?.matches(".fieldLabel,.leftTitle,.valueTitle")) return;
      column.title = Math.max(column.title, captionWidth(label.textContent, Number(label.dataset.lines), measure) + 1 + left);
      if (field) label.classList.add("aligned");
    }
    function visit(box, column, left) {
      const row = box.classList.contains("horizontal");
      const apart = box.matches(".looseTitles,.alignGroupRight");
      for (const [i, el] of [...box.children].entries()) {
        const own = row && i > 0;
        if (el.matches(".vertical,.horizontal,.framed")) {
          const joins = !own && !el.matches(".independentLabels,.collapsible") &&
            el.matches(".throughAlign,:not(.framed)");
          const padding = (el.classList.contains("tinted") ? sizes.tintPadding : 0) +
            (el.classList.contains("strongGroup") ? sizes.strongPadding : 0);
          const next = joins ? column : start(el);
          // The padding of a group is taken from its titles, the fields stay on the common line.
          if (joins && padding) next.shifted.push({ el, left: left + padding });
          visit(el.matches(".framed") ? el.lastElementChild : el, next, joins ? left + padding : 0);
        } else if (own || apart) align(el, start(el), 0);
        else align(el, column, left);
        // 输入框达到宽度上限后，外层字段也必须停止伸展，否则后面的控件会被空白挤开。
        if (row && el.matches(".sizedField:not(.boundedField):has(>.aligned)")) {
          const max = el.querySelector(":scope>.input")?.style.maxWidth;
          const help = el.classList.contains("withTip") ? " + var(--tip-space)" : "";
          if (max) el.style.maxWidth = "calc(var(--label) + var(--label-gap) + " + max + help + ")";
        }
      }
    }
    visit(container, start(container), 0);
    for (const { owner, title, option, shifted } of columns) {
      if (option) owner.style.setProperty("--option-width", option + "px");
      if (!title) continue;
      owner.style.setProperty("--label", title + "px");
      for (const { el, left } of shifted) el.style.setProperty("--label", title - left + "px");
    }
  }
  // 测量输入区和标题所占的实际空间。固定字段、复选框和按钮不会参与压缩。
  function fieldRange(item) {
    const width = item.getBoundingClientRect().width;
    const input = item.querySelector(":scope > .input,:scope > .inputLine");
    if (!input || item.classList.contains("fixed-size")) return { width, min: width, max: width, weight: 0 };
    const style = getComputedStyle(input);
    const editor = input.getBoundingClientRect().width;
    const label = width - editor;
    const buttons = [...input.querySelectorAll(":scope > .chooser")].reduce((sum, el) => sum + el.offsetWidth, 0);
    const limit = item.classList.contains("boundedField") ? editor
      : style.maxWidth.endsWith("px") ? parseFloat(style.maxWidth) : Infinity;
    const minimum = Math.max(parseFloat(style.minWidth) || 0, buttons + 1);
    const min = Math.min(width, label + minimum);
    return { width, min, max: label + Math.max(minimum, limit), weight: editor };
  }
  function distribute(ranges, room) {
    const sizes = ranges.map(r => r.width);
    let free = room - sizes.reduce((sum, width) => sum + width, 0);
    if (free < 0) {
      const capacity = ranges.reduce((sum, r) => sum + r.width - r.min, 0);
      const ratio = capacity ? Math.min(1, -free / capacity) : 0;
      return ranges.map(r => r.width - (r.width - r.min) * ratio);
    }
    // 达到上限的输入框退出下一轮，剩余空间按未饱和输入区的首选宽度分配。
    for (let pass = 0; pass < ranges.length && free > 0.01; pass++) {
      const total = ranges.reduce((sum, r, i) => sum + (sizes[i] < r.max ? r.weight : 0), 0);
      if (!total) break;
      const share = free / total;
      for (const [i, r] of ranges.entries()) {
        const gain = Math.min(r.max - sizes[i], r.weight * share);
        sizes[i] += gain;
        free -= gain;
      }
    }
    return sizes;
  }
  function fitRows(pane, sizes) {
    markWide(pane);
    fitColumns(pane, sizes);
    const groups = [];
    const containers = new Map();
    const levels = [];
    for (const row of pane.querySelectorAll(".horizontal:not(.equalColumns,.weightedColumns,.alignGroupRight,.columnRow,.stackGroup)")) {
      const items = [...row.children];
      const adaptive = row.classList.contains("canWrap");
      if (items.length < 2 || (!adaptive && !items.some(el => el.matches(".sizedField")))) continue;
      const fields = items.every(el => el.matches(".field:not(.stacked),.check"));
      if (!fields && !adaptive) continue;
      if (fields) {
        groups.push({ row, items, adaptive });
        continue;
      }
      let parent = row.parentElement;
      while (parent !== pane && !containers.has(parent)) parent = parent.parentElement;
      const depth = containers.get(parent) ?? 0;
      containers.set(row, depth + 1);
      (levels[depth] ??= []).push({ row, items });
    }
    // 父组换为单列会改变子组可用宽度，先逐层确定外部布局，再测量字段。
    for (const level of levels) {
      const stacked = level.filter(({ row, items }) => {
        const style = getComputedStyle(row);
        if (style.display !== "flex" || style.flexWrap !== "wrap") return false;
        const rects = items.map(el => el.getBoundingClientRect()).filter(r => r.width);
        return rects.some((r, i) => i && r.left < rects[i - 1].right - 0.5);
      });
      for (const { row } of stacked) row.classList.add("stackGroup");
    }
    // 一次读取完成后再改写 DOM，避免测量结果受到上一轮分配或换行影响。
    for (const { row } of groups) row.classList.add("measureRow");
    for (const group of groups) {
      const { row, items, adaptive } = group;
      if (!row.clientWidth) continue;
      const style = getComputedStyle(row);
      const room = row.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) -
        (items.length - 1) * parseFloat(style.columnGap);
      const ranges = items.map(fieldRange);
      if (adaptive && ranges.reduce((sum, r) => sum + r.min, 0) > room + 0.5) group.stack = true;
      else group.sizes = distribute(ranges, room);
    }
    for (const { row, items, sizes, stack } of groups) {
      row.classList.remove("measureRow");
      if (stack) row.classList.add("stackGroup");
      if (!sizes) continue;
      row.classList.add("allocatedRow");
      items.forEach((el, i) => el.style.setProperty("--allocated-width", sizes[i] + "px"));
    }
  }
  function alignRows(pane) {
    // 无标题的纵向子组共享行序。遇到独立布局、表格或带边框的组时保留原来的排版。
    function collect(column, rows) {
      if (column.matches(".independentLabels,.alignBottom,.growDown")) return false;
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
    for (const group of pane.querySelectorAll(".horizontal:not(.independentLabels,.canWrap,.alignMiddle)")) {
      const columns = [...group.children].filter(el => el.matches(".vertical:is(.sharedGrid,.throughAlign)"));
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
      return { el, height: rect.height, gap: next ? next.getBoundingClientRect().top - rect.bottom : null };
    }));
    for (const row of measured) {
      const height = Math.max(...row.map(cell => cell.height));
      const spacing = Math.max(...row.map(cell => cell.gap ?? 0));
      for (const cell of row) {
        const extra = height - cell.height;
        const top = cell.el.matches(".check,.horizontal:has(>.check):not(:has(>.field))") ? extra / 2 : 0;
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
  const boxes = ".vertical,.horizontal,.framed,.pages,.sheet,.commandbar";
  // "300px" or "min(300px, 100%)".
  function leastWidth(el) {
    return parseFloat(getComputedStyle(el).minWidth.match(/[\d.]+(?=px)/)?.[0]) || 0;
  }
  // A wide element keeps its own smallest width and the smallest widths of the fields directly in it.
  function leastWide(el) {
    const { left } = el.getBoundingClientRect();
    const inputs = [...el.querySelectorAll(":scope.sizedField>:is(.input,.inputLine),:scope>.sizedField>:is(.input,.inputLine)")];
    return Math.max(leastWidth(el), ...inputs.map(input => input.getBoundingClientRect().left - left + leastWidth(input)));
  }
  // The width of an element as a function of the common width of the fields in all columns of a row.
  function measureNode(el) {
    if (el.classList.contains("wideContent")) return { wide: true, least: leastWide(el) };
    if (el.matches(boxes) && !el.style.width && !el.lastElementChild?.hidden) return measureGroup(el);
    const box = el.getBoundingClientRect();
    const body = el.classList.contains("field") && el.querySelector(".inputLine,.input,.options");
    if (!body) return { rest: box.width, field: 0 };
    // Elements are stretched to their column, so the parts are added up.
    const inner = body.getBoundingClientRect();
    const after = el.matches(".trailingLabel:not(.stacked)") ? el.firstElementChild.offsetWidth + taxi.titleGap : 0;
    const rest = inner.left - box.left + after + (el.classList.contains("withTip") ? taxi.tip : 0);
    if (!el.classList.contains("boundedField")) return { rest: rest + inner.width, field: 0 };
    return { rest, field: inner.width, least: el.classList.contains("sizedField") ? leastWidth(body) : 0 };
  }
  // Borders, paddings and the gaps between the elements of a row.
  function frameWidth(el, count) {
    const style = getComputedStyle(el);
    const sides = [style.paddingLeft, style.paddingRight, style.borderLeftWidth, style.borderRightWidth];
    return sides.reduce((sum, side) => sum + parseFloat(side), (count - 1) * (parseFloat(style.columnGap) || 0));
  }
  function measureGroup(el) {
    const parts = [...el.children].filter(child => !child.matches(".legend,.pagebar"));
    const row = el.matches(".horizontal:not(.stackGroup),.commandbar");
    let rest = frameWidth(el, row ? parts.length : 1);
    if (el.classList.contains("sideTabs")) rest += el.querySelector(":scope>.pagebar").offsetWidth;
    return { el, rest, row, equal: el.classList.contains("equalColumns"), parts: parts.map(measureNode),
      least: el.style.minWidth ? leastWidth(el) : 0,
      adaptive: row && parts.length > 1 && el.matches(".canWrap:not(.equalColumns,.weightedColumns,.alignGroupRight)") };
  }
  function widthAt(node, level) {
    if (node.wide) return Math.max(level, node.least);
    if (!node.parts) return node.rest + Math.min(node.field, Math.max(level, node.least || 0));
    let widest = 0, total = 0;
    for (const part of node.parts) {
      const size = widthAt(part, level);
      widest = Math.max(widest, size);
      total += size;
    }
    const width = !node.row ? widest : node.equal ? widest * node.parts.length : total;
    return Math.max(node.least, node.rest + width);
  }
  // The rows "horizontal if possible" of a measured row, the outer ones first.
  function adaptiveRows(node) {
    return [...(node.adaptive ? [node] : []), ...(node.parts || []).flatMap(adaptiveRows)];
  }
  function fitColumns(pane, sizes) {
    // Every column is as wide as its content. When a row has not enough room, its fields get one common width.
    const rows = new Map();
    for (const row of pane.querySelectorAll(".horizontal")) {
      row.style.removeProperty("--level");
      row.classList.remove("columnRow", "stackGroup", "allocatedRow");
      const items = [...row.children];
      if (items.length < 2 || row.matches(".equalColumns,.weightedColumns.wideContent")) continue;
      if (items.some(el => el.matches(".growAcross"))) continue;
      if (!(sizes.modern && items.some(el => el.matches(".stacked.boundedField"))) &&
          !items.some(el => el.matches(".vertical,.horizontal,.framed,.pages,.grid,.spreadsheet")) &&
          (row.matches(".canWrap") || items.some(el => el.matches(".sizedField")))) continue;
      const outer = rows.get(row.parentElement.closest(".columnRow"));
      row.classList.add("columnRow");
      rows.set(row, { row, items, depth: outer ? outer.depth + 1 : 0 });
    }
    const depths = [];
    for (const item of rows.values()) (depths[item.depth] ??= []).push(item);
    // The outer rows first: a narrower column changes the room of the rows inside it.
    for (const level of depths) {
      const tight = level.filter(({ row, items }) => {
        if (!row.classList.contains("columnRow")) return false;
        const wide = items.filter(el => el.classList.contains("wideContent"));
        if (wide.length) return wide.some(el => el.offsetWidth < sizes.fieldLimit || el.offsetWidth < leastWide(el));
        const width = items.reduce((sum, el) => sum + el.getBoundingClientRect().width, frameWidth(row, items.length));
        return width > row.getBoundingClientRect().width + 0.5;
      });
      for (const item of tight) {
        const room = item.row.getBoundingClientRect().width;
        item.stacked = [];
        if (!room) continue;
        const node = measureGroup(item.row);
        // Even the narrowest fields do not fit: put the rows that allow it in a column until they do.
        for (const part of adaptiveRows(node)) {
          if (widthAt(node, sizes.leastField) <= room + 0.5) break;
          part.row = false;
          part.rest = frameWidth(part.el, 1);
          item.stacked.push(part.el);
          if (part === node) break;
        }
        if (item.stacked[0] === item.row) continue;
        let low = sizes.leastField, high = Math.max(low, room);
        while (high - low > 0.1) {
          const middle = (low + high) / 2;
          if (widthAt(node, middle) <= room) low = middle;
          else high = middle;
        }
        item.level = low.toFixed(2) + "px";
      }
      for (const { row, stacked, level: width } of tight) {
        for (const el of stacked) {
          el.classList.remove("columnRow");
          el.classList.add("stackGroup");
        }
        if (width) row.style.setProperty("--level", width);
      }
    }
  }
  // Show all pages of a frame at once when it is visible and its width is new. The outer frames hold the inner ones.
  function openPages(pane, frames, formWidth) {
    const room = frames.some(frame => frame.room) && formWidth();
    const opened = [];
    for (const frame of [...frames].reverse()) {
      const { el, sheets } = frame;
      if ((frame.room && frame.room === room) || !pane.contains(el) || el.closest("[hidden]")) continue;
      frame.least ??= el.style.minWidth;
      el.style.minWidth = frame.least;
      el.classList.remove("widePages");
      el.classList.add("measuringPages");
      for (const sheet of sheets) {
        sheet.style.minHeight = "";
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
  return { taxi, modern, compact, constrain, apply, spacing, inheritTitles, alignFields, fitRows, alignRows, openPages, fitTables, fitCommands };
})();
