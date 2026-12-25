// The preview uses character widths and row heights, not CSS pixels from the XML.
window.formSizing = (() => {
  const taxi = {
    unit: 10, horizontalGap: 10, verticalGap: 9,
    label: 18, picture: 24, doubleButton: 41,
    multilineRow: 30, multilineOffset: -5,
    tableRow: 29, header: 31, extraHeader: 18, footer: 31,
    tableFrame: 5, formRow: 31, formOffset: -3,
    columnPadding: 17, typedPadding: 39, checkPadding: 16,
    buttonPadding: 29, buttonPicture: 16,
  };
  const positive = (value) => (Number.isFinite(+value) && +value > 0 ? +value : 0);
  function constrain(value, min, max) {
    return Math.max(positive(min), Math.min(positive(value), positive(max) || Infinity));
  }
  function spacing(el, x) {
    const factors = { None: 0, Half: 0.5, Single: 1, OneAndHalf: 1.5, Double: 2 };
    if (Object.hasOwn(factors, x.HorizontalSpacing))
      el.style.columnGap = Math.round(taxi.horizontalGap * factors[x.HorizontalSpacing]) + "px";
    if (Object.hasOwn(factors, x.VerticalSpacing)) {
      const gap = Math.round(taxi.verticalGap * factors[x.VerticalSpacing]);
      el.style.rowGap = gap + "px";
      if (el.classList.contains("paper")) el.style.setProperty("--body-gap", gap + "px");
    }
  }
  function apply(el, x) {
    if (el.classList.contains("field") || x.kind === "CalendarField") return;
    if (el.classList.contains("sharedGrid")) return;
    const width = positive(x.Width),
      min = positive(x.MinWidth),
      max = positive(x.MaxWidth);
    const horizontal = x.HorizontalStretch === "true";
    const height = positive(x.Height);
    const cmd = el.classList.contains("cmd");
    const button = el.classList.contains("usualButton");
    if (button && !width && !height && !horizontal && x.VerticalStretch !== "true")
      el.classList.add("equalButton");
    const offset = cmd && !button ? 12 : 0;
    if (width || min || max || (horizontal && (cmd || x.kind === "LabelDecoration"))) {
      const pixels = (units) => units * taxi.unit + offset + "px";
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
    const maxHeight = positive(x.MaxHeight);
    function heightPixels(rows) {
      if (x.kind === "LabelDecoration") return rows * taxi.label;
      if (x.kind?.includes("Picture")) return rows * taxi.picture;
      if (button && !positive(x.font?.height) && rows === 2) return taxi.doubleButton;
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
  function equalButtons(container, measure) {
    const groups = new Map();
    for (const button of container.querySelectorAll(".equalButton")) {
      if (button.closest(".commandbar,.preview-menu")) continue;
      const parent = button.parentElement;
      if (!groups.has(parent)) groups.set(parent, []);
      groups.get(parent).push(button);
    }
    const font = measure.font;
    for (const buttons of groups.values()) {
      if (buttons.length < 2) continue;
      const widths = buttons.map(button => {
        const { fontStyle, fontWeight, fontSize, fontFamily } = button.style;
        const weight = fontWeight || (button.classList.contains("primary") ? "600" : "normal");
        measure.font = [fontStyle, weight, fontSize || "13px", fontFamily || '"Segoe UI", sans-serif'].join(" ");
        return Math.ceil(measure.measureText(button.textContent).width) + taxi.buttonPadding +
          (button.querySelector("img,.glyph") ? taxi.buttonPicture : 0);
      });
      const width = Math.max(...widths) + "px";
      for (const button of buttons) button.style.width = width;
    }
    measure.font = font;
  }
  function captionWidth(label, measure) {
    // 按显式换行分段。TitleHeight 允许自动换行时，查找能容纳完整单词的最小列宽。
    const lines = label.textContent.split(/\r\n?|\n/);
    const count = Number(label.dataset.lines);
    const width = text => Math.ceil(measure.measureText(text).width);
    let end = Math.max(...lines.map(width));
    if (!(count > lines.length)) return end;
    const parts = lines.map(line => line.split(/ +/));
    let start = Math.max(...parts.flat().map(width));
    while (start < end) {
      const mid = Math.floor((start + end) / 2);
      let rows = lines.length;
      for (const [first, ...words] of parts) {
        let line = first;
        for (const word of words) {
          const next = line + " " + word;
          if (width(next) <= mid) line = next;
          else {
            rows++;
            line = word;
          }
        }
      }
      if (rows <= count) end = mid;
      else start = mid + 1;
    }
    return start;
  }
  function alignFields(container, measure) {
    equalButtons(container, measure);
    // 同一列中的字段共享标签宽度，横排中的后续字段使用自己的标签宽度。
    const groups = new Map();
    for (const field of container.querySelectorAll(
      ".field:not(.stacked,.trailingLabel),.options,.leftCheck,.throughAlign>.autoCheck",
    )) {
      const check = field.classList.contains("check");
      const label = check ? field : field.querySelector(":scope > .fieldLabel,:scope > .radio");
      if (!label) continue;
      let row = field.parentElement;
      const radio = field.classList.contains("options");
      if (row.classList.contains("horizontal")) {
        if (field !== row.firstElementChild || row.matches(".independentLabels,.alignGroupRight")) continue;
        row = row.parentElement;
      }
      if (!row.matches(".vertical,.sheet,.paper")) continue;
      while (!row.classList.contains("independentLabels")) {
        const parent = row.parentElement?.matches(".plainGroup:not(.independentLabels,.collapsible)")
          ? row.parentElement.parentElement : row.parentElement;
        if (!parent?.classList.contains("vertical")) break;
        row = parent;
      }
      // 首列与同一页下方的字段共享起点。独立分组和后续列保留自己的标签宽度。
      const columns = row.parentElement;
      if (columns?.matches(".horizontal:not(.independentLabels)") &&
          columns.firstElementChild === row && !row.classList.contains("independentLabels") &&
          columns.parentElement?.matches(".sheet,.vertical,.paper"))
        row = columns.parentElement;
      const key = radio ? "--option-width" : "--label";
      if (!groups.has(row)) groups.set(row, {});
      const widths = groups.get(row);
      widths[key] = Math.max(
        widths[key] || 0,
        captionWidth(label, measure) + (radio ? 24 : 1),
      );
      label.classList.add("aligned");
      // 输入框达到宽度上限后，外层字段也必须停止伸展，否则后面的控件会被空白挤开。
      if (field.parentElement.classList.contains("horizontal") && !radio && !check) {
        const max = field.querySelector(":scope>.input")?.style.maxWidth;
        const help = field.classList.contains("withTip") ? " + var(--tip-space)" : "";
        if (max) field.style.maxWidth = "calc(var(--label) + var(--label-gap) + " + max + help + ")";
      }
    }
    for (const [row, widths] of groups)
      for (const [key, width] of Object.entries(widths))
        row.style.setProperty(key, Math.min(280, width) + "px");
    // 贯穿对齐的列以标签和字段上限确定宽度，未设上限时继续平分可用空间。
    for (const column of container.querySelectorAll(".horizontal>.vertical.throughAlign")) {
      const inputs = [...column.querySelectorAll(":scope>.field>.input")];
      if (inputs.length && inputs.every((input) => input.style.maxWidth)) {
        const limits = inputs.map(input => input.style.maxWidth);
        column.style.maxWidth = "calc(var(--label) + max(" + limits.join(",") + ") + 6px)";
      }
    }
  }
  // 测量输入区和标题所占的实际空间。固定字段、复选框和按钮不会参与压缩。
  function fieldRange(item) {
    const width = item.getBoundingClientRect().width;
    const input = item.querySelector(":scope > .input");
    if (!input || item.classList.contains("fixed-size")) return { width, min: width, max: width, weight: 0 };
    const style = getComputedStyle(input);
    const editor = input.getBoundingClientRect().width;
    const label = width - editor;
    const buttons = [...input.querySelectorAll(":scope > .chooser")].reduce((sum, el) => sum + el.offsetWidth, 0);
    const limit = style.maxWidth.endsWith("px") ? parseFloat(style.maxWidth) : Infinity;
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
  function fitRows(pane) {
    const groups = [];
    const containers = new Map();
    const levels = [];
    for (const row of pane.querySelectorAll(".horizontal:not(.equalColumns,.weightedColumns,.alignGroupRight)")) {
      const items = [...row.children];
      const adaptive = row.classList.contains("canWrap");
      if (items.length < 2 || (!adaptive && !items.some(el => el.matches(".sizedField")))) continue;
      const fields = items.every(el => el.matches(".field:not(.stacked),.check"));
      if (!fields && !adaptive) continue;
      row.classList.remove("stackGroup", "allocatedRow");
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
  function sizeColumns(group, columns) {
    // 零基准会把不同上限的列强制等分。仅在各列都有宽度约束时，按输入区上限分配剩余空间。
    if (group.Group !== "Horizontal" || columns.length < 2 ||
        (group.ChildItemsWidth && group.ChildItemsWidth !== "Auto")) return;
    if (!columns.every((column) => column.matches(".vertical"))) return;
    const flexible = columns.filter((column) => {
      if (column.style.width || column.style.flex) return false;
      // 同列字符串长度不一时，短字段的自动上限由绑定类型确定，最长字段仍参与伸缩。
      const strings = column.querySelectorAll(":scope > .field > .input[data-auto-length]");
      if (strings.length > 1 && strings.length === column.children.length) {
        const longest = Math.max(...Array.from(strings, input => Number(input.dataset.autoLength)));
        for (const input of strings)
          if (Number(input.dataset.autoLength) < longest)
            input.style.maxWidth = input.style.getPropertyValue("--natural-width");
      }
      if (column.children.length && [...column.children].every((child) => child.matches(".field.fixed-size"))) {
        column.style.flex = "0 1 max-content";
        return false;
      }
      return true;
    });
    if (flexible.length < 2) return;
    const limits = [];
    const bounded = [];
    for (const column of flexible) {
      const inputs = column.querySelectorAll(
        ":scope > .field:not(.fixed-size) > .input, :scope > .horizontal > .field:not(.fixed-size):first-child > .input",
      );
      const widths = Array.from(inputs, input => {
        const width = input.style.maxWidth || input.style.getPropertyValue("--natural-width");
        return width && input.parentElement.classList.contains("withTip")
          ? "calc(" + width + " + var(--tip-space))" : width;
      });
      if (!widths.length || widths.includes("")) return;
      // 标签对齐在插入父组后完成，保留 CSS 变量以便共享最终标签宽度。
      const label = column.querySelector(":scope > .field:not(.stacked) > .fieldLabel") ? "var(--label) + " : "";
      limits.push("calc(" + label + "max(" + widths.join(",") + "))");
      bounded.push([...inputs].every(input => input.parentElement.classList.contains("boundedField")));
    }
    flexible.forEach((column, i) => {
      column.style.flexBasis = limits[i];
      // 有明确上限的列先保留标签、间隔和输入区，较长的自动字符串列只分配剩余空间。
      if (bounded[i] && bounded.includes(false)) {
        column.style.flexGrow = "0";
        column.style.minWidth = "min(calc(" + limits[i] + " + 6px), " + (100 / columns.length) + "%)";
      }
    });
  }
  function fitCommands(pane, helpCaption, borrowed = false) {
    // 按实际按钮宽度把末尾用户命令移入“更多”，保留原节点和树选择映射。
    for (const line of pane.querySelectorAll(".autoFormBar")) {
      const menu = line.querySelector(":scope > .moreCommands > .preview-options");
      if (!menu || !line.clientWidth) continue;
      const priority = el => el.dataset.importance === "Main" ? 1 : el.dataset.importance === "Supplementary" ? -1 : 0;
      const gap = parent => parseFloat(getComputedStyle(parent).columnGap) || 0;
      const extent = el => el.getBoundingClientRect().width + gap(el.parentElement) +
        (el.matches(".commandSection") || (borrowed && el.matches(".buttonGroup"))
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
      if (excess > 0 && hint) {
        hint.textContent = helpCaption;
        menu.append(hint);
      }
      if (overflow.size) menu.prepend(...actions.filter(el => overflow.has(el)));
    }
  }
  return { taxi, constrain, apply, spacing, alignFields, fitRows, alignRows, sizeColumns, fitCommands };
})();
