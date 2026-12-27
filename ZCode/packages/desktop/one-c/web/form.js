const knownPictures = {
  MoveUp: "arrow-up",
  MoveDown: "arrow-down",
  Write: "save",
  Post: "file-check",
  Refresh: "refresh-cw",
  DataHistory: "data-history",
  ShowInList: "show-in-list",
  Print: "printer",
  OpenFile: "folder-open",
  InputFieldCalendar: "calendar-days",
  InputFieldSelect: "ellipsis",
  SendMessage: "send",
  ChooseValue: "list-check",
  CreateFolder: "folder-plus",
  SaveFile: "save",
  ReportSettings: "settings",
  InputOnBasis: "files",
  CreateListItem: "circle-plus",
  Change: "pencil",
  InputFieldOpen: "copy",
  GotoExternalURL: "globe",
  Add: "circle-plus",
  Report: "file-chart-column",
};

window.renderForm = function renderForm(root, n, state = {}, fields = [], look = "taxi") {
  const modern = look === "light" || look === "dark";
  const metrics = !modern ? formSizing.taxi : root.ScaleVariant === "Compact" ? formSizing.compact : formSizing.modern;
  state.pages ??= {};
  state.openMenus ??= {};
  const pageSelectors = new Map();
  const controls = new Map();
  const owner = n.kind === "Form" ? n.parent?.parent : n;
  const captions = {
    Number: tr("Номер"),
    Date: tr("Дата"),
    Description: tr("Наименование"),
    Code: tr("Код"),
    Ref: tr("Ссылка"),
    Presentation: tr("Представление"),
    LineNumber: "N",
    DeletionMark: tr("Пометка удаления"),
    Posted: tr("Проведён"),
    Parent: tr("Родитель"),
    Owner: tr("Владелец"),
    Add: tr("Добавить"),
    Create: tr("Создать"),
    Change: tr("Изменить"),
    Delete: tr("Удалить"),
    MoveUp: tr("Вверх"),
    MoveDown: tr("Вниз"),
    Copy: tr("Скопировать"),
    Refresh: tr("Обновить"),
    Find: tr("Найти"),
    Close: tr("Закрыть"),
    Select: tr("Выбрать"),
    WriteAndClose: tr("Записать и закрыть"),
    Cancel: tr("Отмена"),
    Help: tr("Справка"),
    ShowInList: tr("Показать в списке"),
    PostAndClose: tr("Провести и закрыть"),
    Post: tr("Провести"),
    Save: tr("Записать"),
    Write: tr("Записать"),
    SaveAndClose: tr("Записать и закрыть"),
  };
  const attributes = new Map();
  function indexAttributes(parent, prefix) {
    for (const section of parent?.children || []) {
      if (!["Attribute", "TabularSection", "Resource", "Dimension", "StandardAttribute"].includes(section.type))
        continue;
      for (const field of section.children) {
        const key = prefix + "." + (field.dataName || field.label);
        attributes.set(key, field);
        if (field.kind === "TabularSection") {
          attributes.set(key + ".LineNumber", { synonym: captions.LineNumber });
          indexAttributes(field, key);
        }
      }
    }
  }
  const main = fields.find((field) => field.main);
  for (const field of fields) {
    if (field.owner) indexAttributes(field.owner, field.name);
  }
  if (main?.owner) {
    for (const [key, field] of Object.entries(root.standard || {}))
      attributes.set(main.name + "." + key, {...attributes.get(main.name + "." + key), ...field});
  }
  for (const [key, synonym] of Object.entries(root.columnTitles || {}))
    attributes.set(key, { synonym });
  for (const [key, type] of Object.entries(root.columnTypes || {}))
    attributes.set(key, { ...attributes.get(key), ...type });
  state.sections ??= {};
  for (const field of fields) attributes.set(field.name, field);
  const documentForm = main?.dataType?.startsWith("ДокументОбъект.");
  const catalogForm = main?.dataType?.startsWith("СправочникОбъект.");
  const cssColor = ref => window.oneCColors.css(ref, root.styleColors, modern);
  function paintColors(el, x) {
    if (x.BackColor) el.style.background = cssColor(x.BackColor);
    if (x.TextColor) el.style.color = cssColor(x.TextColor);
    if (x.BorderColor) el.style.borderColor = cssColor(x.BorderColor);
  }
  function paintTitle(el, x) {
    const text = cssColor(x.TitleTextColor);
    const back = cssColor(x.TitleBackColor);
    if (text) el.style.color = text;
    if (back) el.style.background = back;
  }
  function paintCaption(el, x) {
    if (modern && el.classList.contains("cmd")) {
      if (x.BackColor) el.style.background = cssColor(x.BackColor);
      return;
    }
    paintColors(el, x);
    paintTitle(el, x);
  }
  function bind(el, x) {
    if (x.ref) {
      controls.set(x.ref, el);
      el.dataset.control = x.ref;
      if (active?.mode === "form" && active.byId?.get(x.ref)?.orderGroup) el.draggable = true;
    }
    el.title = [x.name, x.data].filter(Boolean).join(" · ");
    if (x.Enabled === "false") el.classList.add("disabled-control");
    // In a borrowed form the command of a source button is stored in the main configuration.
    if (x.kind === "Button" && x.CommandName === "0" && active?.byId?.get(x.ref)?.extensionOrigin !== "borrowed") {
      el.classList.add("noCommand");
      el.title += tr(" · Нет команды, 1С не покажет эту кнопку");
    }
    return el;
  }
  const make = (cls, text) => {
    const e = document.createElement("div");
    e.className = cls;
    if (text) e.textContent = text;
    return e;
  };
  function words(s) {
    return s
      .replace(/([а-яёa-z0-9])([А-ЯЁA-Z])(?=[а-яёa-z])/g, (_, a, b) => a + " " + b.toLowerCase())
      .replace(/([а-яёa-z0-9])([А-ЯЁA-Z])/g, "$1 $2")
      .replace(/([А-ЯЁA-Z]+)([А-ЯЁA-Z][а-яёa-z])/g, "$1 $2");
  }
  function title(x) {
    if (x.title) return x.title;
    if (x.kind === "Button")
      return standardCommand(x) && Object.hasOwn(captions, x.cmd) ? captions[x.cmd] : words(x.cmd && x.cmd !== "0" ? x.cmd : x.name);
    const field = attributes.get(x.data);
    if (field?.synonym) return field.synonym;
    const key = x.data?.split(".").pop();
    if (main?.owner && x.data === main.name + "." + key &&
        (Object.hasOwn(root.standard || {}, key) || ["Code", "Description", "Date", "Number", "Ref", "Parent", "Owner", "Posted", "DeletionMark"].includes(key)))
      return captions[key] || words(key);
    return words(key || x.name);
  }
  const visible = (x) => x.Visible !== "false";
  formSizing.inheritTitles(root, modern);
  function compose(list, inMenu = false, inline = false) {
    return list
      .filter(visible)
      .map((item) => render(item, inMenu, inline))
      .filter(Boolean);
  }
  function picture(x, fallback) {
    const source = root.pictures?.[x.picture];
    if (source) {
      const img = document.createElement("img");
      img.alt = "";
      img.src = source;
      return img;
    }
    const glyph = x.picture?.startsWith("StdPicture.") && Object.hasOwn(knownPictures, x.picture.split(".").pop())
      ? knownPictures[x.picture.split(".").pop()]
      : fallback;
    if (!glyph) return;
    const glyphBox = make("glyph");
    if (glyph === "arrow-up" || glyph === "arrow-down") {
      glyphBox.classList.add("moveArrow", glyph);
      if (modern) glyphBox.innerHTML = icon("arrow-up");
      else glyphBox.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8 8 2.5 13 8H10V13.5H6V8Z" fill="#43b5ed" stroke="#307bb4" stroke-linejoin="round"/><path d="M5 7.5 8 4.2 11 7.5M7 8V13" fill="none" stroke="#88d6fb"/></svg>';
      return glyphBox;
    }
    if (Object.hasOwn(documentPictures, glyph)) {
      glyphBox.dataset.picture = glyph;
      glyphBox.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true">' + documentPictures[glyph] + '</svg>';
    } else glyphBox.innerHTML = icon(glyph);
    return glyphBox;
  }
  const documentPictures = {
    "show-in-list": '<rect x="3.5" y="1.5" width="9" height="13" rx=".7" stroke="#7997ae" fill="#e7f2fc"/><path d="M4 4h8M4 7h8M4 10h8M4 13h8" stroke="#86a9c6"/>',
    "data-history": '<path d="M2 12l1-4 7-7 3 3-7 7Z" fill="#339969" stroke="#236247"/><path d="M2 12l1-4 3 3Z" fill="#ffdc9e"/><circle cx="11.5" cy="11.5" r="3.7" fill="white" stroke="#4c6682"/><path d="M11.5 9v2.5h2" stroke="#4c6682" fill="none"/>',
    save: '<path fill="#76a3d5" stroke="#456d96" d="M1.5 1.5H13L14.5 3v11.5h-13Z"/><path fill="white" d="M4 2h8v5H4zM3 9h10v5H3z"/><path stroke="#a6c1dc" d="M5 3.5h6M5 5.5h6"/><path fill="#536778" d="M9 10h2v4H9z"/>',
    "file-check": '<path fill="#fff" stroke="#8496a4" d="M1.5.5h8l3 3v11h-11Z"/><path stroke="#91b4d1" d="M3 4.5h4M3 6.5h5M3 8.5h4M3 10.5h6"/><path fill="#35c580" stroke="#159857" d="M6 1h4l2 3 2-1-1 5-5-1 2-1Z"/><path fill="#ffd664" stroke="#aa8a42" d="M8.5 11.5h6v3h-6z"/>',
  };
  // 自定义命令可能与标准命令同名，只有平台命令使用内置图标。
  const standardCommand = (x) => x.CommandName?.includes(".StandardCommand.");
  const commandIcons = {
    ShowInList: knownPictures.ShowInList,
    MoveUp: knownPictures.MoveUp,
    MoveDown: knownPictures.MoveDown,
    Help: "circle-help",
    Find: "search",
    FindNext: "search-check",
    ExpandAllGroups: "list-start",
    CollapseAllGroups: "list-end",
    Print: "printer",
    Preview: "file-search",
    SaveVariant: "save",
    Close: "x",
    Create: "circle-plus",
    Choose: "list-check",
    Copy: "copy-plus",
    Change: "pencil",
    Refresh: "refresh-cw",
  };
  function command(label, glyph, primary = false) {
    const el = make("cmd" + (primary ? " primary" : ""), glyph ? "" : label);
    if (glyph) {
      el.append(picture({}, glyph));
      el.title = label;
      el.setAttribute("aria-label", label);
    }
    return el;
  }
  function button(x, menu = false) {
    const label = title(x);
    const mode =
      x.Representation && x.Representation !== "Auto" ? x.Representation : x.commandRepresentation;
    const glyph = standardCommand(x) && Object.hasOwn(commandIcons, x.cmd) ? commandIcons[x.cmd] : null;
    const showImage =
      mode !== "Text" &&
      (x.picture ||
        mode === "Picture" ||
        (glyph && !["Choose", "Create", "Close"].includes(x.cmd)));
    const img = showImage && picture(x, glyph || "image");
    const text =
      menu ||
      !img ||
      ["PictureAndText", "TextPicture"].includes(mode) ||
      (x.kind === "Popup" && mode !== "Picture");
    const el = command(text ? label : "", null, x.DefaultButton === "true");
    paintCaption(el, x);
    if (x.ButtonImportance) el.dataset.importance = x.ButtonImportance;
    if (x.Type?.endsWith("Hyperlink")) el.classList.add("form-link");
    if (standardCommand(x) && x.cmd === "Help" && !menu && !x.picture && (!mode || mode === "Auto"))
      el.textContent = "?";
    else if (img) el.prepend(img);
    if (x.kind === "Popup") el.append(" ▾");
    el.setAttribute("aria-label", label);
    return el;
  }
  function dropdown(x, entries, more = false, inMenu = false) {
    const el = document.createElement("details");
    el.className = "preview-menu" + (more ? " moreCommands" : "");
    const summary = document.createElement("summary");
    summary.className = "cmd";
    if (more) {
      summary.textContent = modern ? "⋮" : tr("Еще ▾");
      summary.setAttribute("aria-label", tr("Ещё"));
    }
    else {
      summary.append(...button(x, inMenu).childNodes);
      paintCaption(summary, x);
      summary.setAttribute("aria-label", title(x));
    }
    const menu = make("preview-options");
    menu.append(...entries);
    el.append(summary, menu);
    if (x.ref) {
      el.open = !!state.openMenus[x.ref];
      el.ontoggle = () => {
        if (pane.contains(el)) state.openMenus[x.ref] = el.open;
      };
    }
    return el;
  }
  function searchBox(inBar = false) {
    const box = make(modern && inBar ? "cmd search-placeholder" : "input search-placeholder");
    if (modern && inBar) box.append(picture({}, "search"), tr("Поиск"));
    else box.append(make("inputHint", tr("Поиск (Ctrl+F)")), make("chooser", "×"));
    return box;
  }
  function commandLine(items, source, auto = false, host = {}) {
    const line = make("commandbar");
    const isForm = source === "Form";
    const listSource = source === "list" && root.listSources?.[host.data];
    const documentList = listSource?.kind === "Document" && !!listSource.source;
    const extra = [], existing = new Set(host.excluded || []);
    let help, search, searchControl, formGroup, rowGroup, globalGroup;
    const basisButton = (item) => item.canCreateBasedOn && !existing.has("InputOnBasis") &&
      !existing.has("CreateBasedOn") && command(tr("Создать на основании ▾"));
    const importantButtons = () => {
      const actions = source === "list" ? listSource?.globalCommands : root.globalCommands;
      return (actions || []).filter((action) => !existing.has(action.CommandName)).map((action) => button(action));
    };
    const onlyExtra = (x) =>
      x.LocationInCommandBar === "InAdditionalSubmenu" ||
      (["Popup", "ButtonGroup"].includes(x.kind) && x.children.some(visible) &&
        x.children.filter(visible).every(onlyExtra));
    function addItem(x, target) {
      if (!visible(x) || x.RepresentationInContextMenu === "OnlyInContextMenu") return;
      if (x.kind === "ButtonGroup") {
        const group = bind(make(x.Representation === "Compact" ? "compact" : "buttonGroup"), x);
        // 自动填充关闭时，组仍可独立指定命令来源。先收集显式命令，再补全缺项。
        if (x.CommandSource === "FormCommandPanelGlobalCommands" && !globalGroup) {
          globalGroup = group;
          if (!x.children.length) group.append(...importantButtons());
        }
        if (x.CommandSource === "Form") formGroup ??= group;
        if (x.CommandSource === "Item." + host.name) rowGroup ??= group;
        for (const child of x.children) addItem(child, group);
        if (group.children.length || group === formGroup || group === rowGroup) target.append(group);
        return;
      }
      if (x.kind === "SearchStringAddition") {
        search = bind(searchBox(true), x);
        return;
      }
      if (x.kind === "SearchControlAddition") {
        searchControl = x;
        return;
      }
      if (x.kind === "Popup" && !x.children.some(visible)) return;
      const additional =
        onlyExtra(x) ||
        ((!x.LocationInCommandBar || x.LocationInCommandBar === "Auto") &&
          standardCommand(x) && (["CustomizeForm", "OutputList"].includes(x.cmd) ||
            (source === "table" && x.cmd === "Delete")));
      const el = render(x, additional);
      if (!el) return;
      // 列表中没有可见命令的占位菜单不应挤占自动命令的空间。
      if (source === "list" && el.classList.contains("iconMenu")) return;
      if (standardCommand(x)) existing.add(x.cmd);
      if (additional) extra.push(el);
      else if (standardCommand(x) && x.cmd === "Help") help = el;
      else target.append(el);
      if (x.kind === "Button" && x.LocationInCommandBar === "InCommandBarAndInAdditionalSubmenu") {
        const copy = button(x, true);
        copy.dataset.control = x.ref;
        extra.push(copy);
      }
    }
    for (const x of items) addItem(x, line);
    // 显式的图片菜单可以是动态填充的空组。平台将自动命令放在这些菜单之前。
    const dynamicMenu = [...line.children].find((el) => el.matches(".preview-menu.iconMenu"));
    const formTarget = formGroup || (isForm && (auto || host.kind === "CommandBar") && line);
    if (formTarget && (documentForm || catalogForm)) {
      if (isForm && formGroup && !globalGroup) {
        formGroup.append(...importantButtons());
        if (dynamicMenu && formGroup.parentElement === line &&
            (dynamicMenu.compareDocumentPosition(formGroup) & Node.DOCUMENT_POSITION_FOLLOWING))
          dynamicMenu.before(formGroup);
      }
      const post = documentForm && (root.posting ?? n.posting);
      const ops = [post ? "PostAndClose" : "WriteAndClose", "Write", ...(post ? ["Post"] : [])];
      const basis = documentForm && basisButton(root);
      if (basis) {
        if (dynamicMenu && formTarget === line) {
          if (globalGroup?.parentElement === line) dynamicMenu.before(globalGroup);
          dynamicMenu.before(basis);
        } else if (globalGroup && formTarget.contains(globalGroup)) globalGroup.before(basis);
        else if (formTarget === line) formTarget.prepend(basis);
        else formTarget.append(basis);
      }
      if (isForm && auto && !formGroup && !globalGroup) {
        // 平台图片操作跟随标准命令，其余全局命令放在创建命令后面。
        const icons = [], actions = [];
        for (const action of root.globalCommands || []) {
          if (existing.has(action.CommandName)) continue;
          (action.Representation === "Picture" ? icons : actions).push(button(action));
        }
        if (basis) basis.after(...actions);
        else formTarget.prepend(...actions);
        formTarget.prepend(...icons);
      }
      // 隐藏的显式按钮也代表作者已安排该命令，自动填充不能重新显示它。
      const declaresList = items => items.some(item =>
        item.CommandName === "Form.StandardCommand.ShowInList" || (item.children?.length && declaresList(item.children)));
      if (isForm && auto && root.hasDefaultList && !existing.has("ShowInList") && !declaresList(items)) {
        const list = command(captions.ShowInList, commandIcons.ShowInList);
        list.classList.add("commandSection");
        formTarget.prepend(list);
      }
      formTarget.prepend(...ops.filter((k) => !existing.has(k)).map((k) => {
        const action = command(captions[k], null, k === ops[0]);
        if (k === "Post") action.classList.add("commandSection");
        return action;
      }));
    }
    if (host.kind === "Table" && host.ReadOnly !== "true") {
      const list = source === "list";
      // 表格的自动命令由自身的 CommandSet 决定，与对象的全局标准命令开关无关。
      const standard = [];
      if (auto && host.ChangeRowSet !== "false" && !existing.has("Add") && !existing.has("Create")) {
        const add = command(list ? tr("Создать") : tr("Добавить"), documentList ? "file-plus" : null, list && !documentList);
        if (modern && !list) add.prepend(picture({}, "plus"));
        standard.push(add);
      }
      const basis = auto && documentList && host.ChoiceMode !== "true" && basisButton(listSource);
      if (basis) {
        if (globalGroup?.parentElement === line) globalGroup.after(basis);
        else standard.push(basis);
      }
      if (!list && host.ChangeRowOrder !== "false" && (auto || rowGroup)) {
        const moves = make("compact");
        for (const key of ["MoveUp", "MoveDown"]) if (!existing.has(key)) moves.append(command(captions[key], commandIcons[key]));
        if (moves.children.length && rowGroup) rowGroup.prepend(moves);
        else if (moves.children.length) standard.push(moves);
      }
      // 自动填充的标准操作排在用户按钮之前。显式命令源保留其分组位置。
      line.prepend(...standard);
    }
    if (auto && documentList && !existing.has("SetDateInterval")) {
      const period = command(tr("Установить период"), "calendar-days");
      period.append(" ▾");
      line.append(period);
    }
    for (const group of [formGroup, rowGroup]) if (group && !group.children.length) group.remove();
    if (
      host.kind === "Table" && host.SearchStringAddition?.Visible !== "false" &&
      (host.SearchStringLocation === "CommandBar" ||
        (auto && (host.SearchStringLocation || "Auto") === "Auto"))
    )
      search ??= bind(searchBox(true), host.SearchStringAddition || {});
    if (search) line.append(search);
    if (host.SearchControlLocation === "CommandBar" || (source === "list" && search && host.SearchControlLocation !== "None"))
      searchControl ??= host.SearchControlAddition || (host.SearchControlLocation === "CommandBar" && {});
    if (searchControl && visible(searchControl) && !existing.has("Find")) {
      const control = command(tr("Управление поиском"), "search");
      control.append(" ▾");
      line.append(bind(control, searchControl));
    }
    if (!line.children.length && !extra.length && !help) {
      if (modern || host !== root || !auto || owner?.kind !== "ExternalDataProcessor") return null;
      line.append(dropdown({ ref: host.ref && host.ref + "-more" }, [], true));
      return line;
    }
    if (extra.length || auto || source || help) line.append(dropdown({ ref: host.ref && host.ref + "-more" }, extra, true));
    if (help) line.append(help);
    else if (!modern && isForm && auto && !existing.has("Help")) {
      const hint = command("?");
      hint.classList.add("autoHelp");
      line.append(hint);
    }
    if (isForm && (auto || (modern && host === root))) line.classList.add("autoFormBar");
    return line;
  }
  function toolbar(x, host) {
    if (x.CommandBarLocation === "None" || !x.barRef || (!x.bar.length && !x.autofill)) return;
    const list = attributes.get(x.data)?.dataType === "ДинамическийСписок";
    const source = x === root ? "Form" : list ? "list" : "table";
    const tools = commandLine(x.bar, source, x.autofill, x);
    if (tools) host.append(bind(tools, { ref: x.barRef }));
  }
  // Pages sized by the largest of them. `room` is the width of the form at the last measurement, 0 - not measured.
  const pageFrames = [];
  let paperWidth = 0;
  const formWidth = () => pane.style.minWidth ? paperWidth : (paperWidth = pane.clientWidth);
  // The room of the last calculation. A scroll bar changes the size of the preview, but not this room.
  let fitted = "";
  const formRoom = () => formWidth() + " " + pane.parentElement?.clientHeight;
  function fitPages(resized = false) {
    const overlay = pane.querySelector(".groupOverlay,details[open]");
    const least = pane.style.minWidth;
    if (!overlay) pane.style.minWidth = "";
    if (resized && !overlay && formRoom() === fitted) {
      // A table wider than its new room had scroll bars of its own, and they took a part of that room.
      formSizing.fitTables(pane);
      pane.style.minWidth = least;
      return;
    }
    const frames = formSizing.openPages(pane, pageFrames, formWidth);
    formSizing.fitCommands(pane, captions.Help, !!root.previewAttributes);
    formSizing.fitRows(pane, metrics);
    formSizing.fitTables(pane);
    formSizing.alignRows(pane);
    if (formSizing.fitHeight(pane, frames)) formSizing.alignRows(pane);
    // 在同一网格单元中测量所有页，侧边页签不会分走多份宽度。先批量读取再写入，避免重复布局。
    fitted = overlay ? "" : formRoom();
    const room = frames.length && formWidth();
    const sizes = frames.map(frame =>
      ({ frame, body: frame.body(), width: frame.el.offsetWidth, height: frame.body().offsetHeight }));
    for (const { frame, body, width, height } of sizes) {
      const { el, sheets } = frame;
      frame.room = width ? room : 0;
      // The frame has the size of the largest page, not of the open one.
      if (el.classList.contains("wideContent")) el.classList.add("widePages");
      else if (width) el.style.minWidth = "min(" + width + "px,100%)";
      el.classList.remove("measuringPages");
      for (const sheet of sheets) {
        if (width) sheet.style.minHeight = height + "px";
        if (sheet !== body) sheet.remove();
      }
    }
    // Fields of a fixed width do not shrink: the sheet grows with them and the preview scrolls.
    const excess = overlay ? 0 : pane.scrollWidth - pane.clientWidth;
    if (excess > 0) pane.style.minWidth = pane.offsetWidth + excess + parseFloat(getComputedStyle(pane).paddingRight) + "px";
  }
  function pages(x, kids) {
    if (!kids.length) return;
    const el = make("pages");
    const nav = make("pagebar");
    const tabless = x.PagesRepresentation === "None";
    const autoSize = kids.length > 1 && !tabless && !Number(x.Height);
    const sheets = [];
    let body;
    nav.hidden = tabless;
    const selected = kids.find((p) => p.ref === state.pages[x.ref]) || kids[0];
    kids.forEach((p) => {
      const tab = bind(document.createElement("button"), p);
      paintTitle(tab, p);
      tab.textContent = title(p);
      if (p.picture) tab.prepend(picture(p, "image"));
      const sheet = make(tabless ? "sheet tabless" : "sheet");
      paintColors(sheet, p);
      const fill = () => {
        appendBody(sheet, p);
        alignFields(sheet);
      };
      if (autoSize || p === selected) fill();
      if (autoSize && !modern && p.ScrollOnCompress === "true") sheet.classList.add("scrollPage");
      if (autoSize) sheets.push(sheet);
      if (p === selected) {
        body = sheet;
        tab.classList.add("current");
        state.pages[x.ref] = p.ref;
      }
      const select = () => {
        if (tab.classList.contains("current")) return false;
        nav.querySelector(".current")?.classList.remove("current");
        tab.classList.add("current");
        state.pages[x.ref] = p.ref;
        if (!autoSize && !sheet.hasChildNodes()) fill();
        body.replaceWith(sheet);
        body = sheet;
        return true;
      };
      pageSelectors.set(p.ref, select);
      tab.onclick = () => select() && fitPages();
      nav.append(tab);
    });
    if (["TabsOnLeftHorizontal", "TabsOnRightHorizontal"].includes(x.PagesRepresentation))
      el.classList.add("sideTabs");
    if (!modern && ["TabsOnBottom", "TabsOnRightHorizontal"].includes(x.PagesRepresentation))
      el.append(body, nav);
    else el.append(nav, body);
    if (autoSize) {
      el.classList.add("measuringPages");
      for (const sheet of sheets) if (sheet !== body) el.append(sheet);
      pageFrames.push({ el, sheets, body: () => body, room: 0 });
    }
    return el;
  }

  const measure = document.createElement("canvas").getContext("2d");
  measure.font = metrics.font;
  const { table, inputField, areaField, titleText, paintFont, checkBox, radioButtons, calendar, renderFormattedTitle } = window.formPreviewFields({
    root, main, attributes, documentForm, catalogForm, controls, sizes: metrics,
    make, bind, title, visible, paintColors, paintTitle, picture, toolbar, searchBox,
    measure,
  });
  function hasTip(x) {
    return x.ToolTipRepresentation === "Button" && (x.hasExtendedTooltip || x.ToolTip?.trim());
  }
  // 页签和窗口的标题不参与内容区的分组或间隔计算。
  function appendBody(container, x) {
    if (x.Group?.includes("Horizontal")) {
      const content = group({
        Group: x.Group,
        HorizontalSpacing: x.HorizontalSpacing, VerticalSpacing: x.VerticalSpacing,
        HorizontalAlign: x.HorizontalAlign, VerticalAlign: x.VerticalAlign, ChildrenAlign: x.ChildrenAlign,
      }, x.children.filter(visible));
      if (content) container.append(content);
    } else {
      formSizing.spacing(container, x, metrics);
      formSizing.alignChildren(container, x);
      container.append(...compose(x.children));
    }
  }
  function group(x, kids) {
    if (x.Behavior === "PopUp") return popupGroup(x, kids);
    const horizontal = x.Group !== "Vertical";
    const items = compose(kids, false, horizontal && kids.length > 1);
    const collapsible = x.Behavior === "Collapsible";
    const strong = ["StrongSeparation", "GroupBox"].includes(x.Representation);
    // Representation 只控制分隔方式，标题可独立显示。空占位组不占布局空间。
    const heading = x.ShowTitle !== "false" && x.title;
    if (!items.length && !x.BackColor) return;
    const content = make(horizontal ? "horizontal" : "vertical");
    formSizing.spacing(content, x, metrics);
    formSizing.alignChildren(content, x);
    if (x.HorizontalStretch === "true") content.classList.add("stretchRow");
    // 非联合组保留自己的选择和拖放节点，布局尺寸由父网格统一分配。
    if (x.United === "false" && !collapsible && !strong)
      content.classList.add("sharedGrid");
    content.append(...items);
    if (horizontal) {
      if (x.Group !== "AlwaysHorizontal") content.classList.add("canWrap");
      if (!modern && x.Group === "HorizontalIfPossible" && !Number(x.Width))
        content.classList.add("wrapToFit");
      if (x.HorizontalAlign === "Right") content.classList.add("alignEnd");
      if (x.HorizontalAlign === "Center") content.classList.add("alignCenter");
      // 静态文字与按钮先按内容排版，避免旁边的弹性间隔把它们压成多行。
      if (x.HorizontalStretch !== "true" && items.every((i) =>
        i.matches(".picture,.caption,.cmd") && !i.classList.contains("growAcross")))
        content.classList.add("legendRow");
    }
    let result = content;
    if (heading) {
      result = make("framed");
      if (["NormalSeparation", "StrongSeparation", "Line", "Margin"].includes(x.Representation)) result.classList.add("separated");
      if (modern && ["WeakSeparation", "Line"].includes(x.Representation)) result.classList.add("weakGroup");
      if (x.Representation === "None") result.classList.add("plainGroup");
      const label = make("legend", x.title);
      if (collapsible) {
        const toggle = document.createElement("button");
        paintTitle(toggle, x);
        toggle.className = "sectionToggle";
        toggle.textContent = x.title;
        // Returns whether the visibility changed, then the caller fits the form once.
        result.expandSection = (open) => {
          if (content.isConnected) state.sections[x.ref] = open;
          toggle.setAttribute("aria-expanded", String(open));
          result.classList.toggle("separated", open);
          if (content.hidden !== open) return false;
          content.hidden = !open;
          for (const frame of pageFrames) frame.room = 0;
          return true;
        };
        toggle.onclick = () => result.expandSection(content.hidden) && fitPages();
        // В Такси редактор раскрывает все группы. В 8.5 начальное состояние задаёт форма.
        result.expandSection(state.sections[x.ref] ?? !(modern && x.Collapsed === "true"));
        label.replaceChildren(toggle);
        result.classList.add("collapsible");
        if (x.ShowLeftMargin !== "false") content.classList.add("indentSection");
      }
      paintTitle(label, x);
      if (hasTip(x)) label.classList.add("withTip");
      result.append(label, content);
    }
    if (x.BackColor) result.classList.add("tinted");
    paintColors(result, x);
    if (strong) result.classList.add("strongGroup");
    if (x.ThroughAlign === "DontUse") result.classList.add("independentLabels");
    if (x.ThroughAlign === "Use") result.classList.add("throughAlign");
    if (x.VerticalAlign === "Bottom" && !horizontal) content.classList.add("alignBottom");
    if (x.VerticalAlign === "Center" && horizontal) content.classList.add("alignMiddle");
    return result;
  }
  function render(x, inMenu = false, inline = false) {
    const kids = x.children.filter(visible),
      kind = x.kind,
      label = title(x);
    let el;
    if (kind === "Pages") {
      el = pages(x, kids);
    } else if (kind === "Table") {
      el = table(x, kids);
    } else if (kind === "Popup" && kids.length) {
      const entries = compose(kids, true);
      if (!entries.length && x.Representation !== "Picture") return;
      el = dropdown(x, entries, false, inMenu);
      if (!entries.length) el.classList.add("iconMenu");
    } else if (["Button", "Popup", "Hyperlink"].includes(kind)) {
      el = button(x, inMenu);
    } else if (kind === "CommandBar") {
      el = commandLine(kids, x.CommandSource, false, x);
      if (el) paintColors(el, x);
    } else if (kind === "ButtonGroup") {
      if (!kids.length) return;
      el = make("buttonGroup");
      el.append(...compose(kids, inMenu));
    } else if (kind === "SpreadSheetDocumentField") {
      el = make("spreadsheet");
      paintColors(el, x);
      const height = Number(x.Height) || 12;
      el.style.height = height * metrics.field + metrics.verticalGap + "px";
      if (Number(x.Width) > 0 && x.HorizontalStretch === "false")
        el.style.width = Number(x.Width) * metrics.unit + "px";
      const sheet = make("sheetArea");
      if (x.VerticalScrollBar === "true") sheet.style.height = "125%";
      if (x.HorizontalScrollBar === "true") sheet.style.width = "110%";
      sheet.append(make("sheetCursor"));
      el.append(sheet);
    } else if (kind === "CalendarField") {
      el = calendar(x);
      paintColors(el, x);
    } else if (kind === "UsualGroup" || kind === "Page" || kids.length) {
      el = group(x, kids);
    } else if (kind === "LabelDecoration" || kind === "LabelField") {
      // 横排中的空装饰即使没有指定宽度，也会保留相邻控件之间的间隔。
      if (!inline && kind === "LabelDecoration" && !x.title && !Number(x.Width) && !Number(x.Height) &&
          !Number(x.MinWidth) && x.HorizontalStretch !== "true" && x.VerticalStretch !== "true") return;
      el = make("caption");
      paintCaption(el, x);
      if (modern && x.BackColor) el.classList.add("filledCaption");
      if (modern && x.HorizontalAlign === "Center") el.style.justifyContent = "center";
      if (kind === "LabelField") {
        if (x.Border) el.dataset.border = x.Border;
        const digits = Number(attributes.get(x.data)?.digits);
        if (digits && !Number(x.Width)) {
          el.style.setProperty("--value-width", digits * metrics.unit + (modern ? 11 : 2) + "px");
          el.classList.add("numericValue");
        }
        if (x.TitleLocation !== "None") {
          if (modern && x.TitleLocation === "Top") el.classList.add("valueAbove");
          el.textContent = titleText(x, label);
          if (["Auto", "Left"].includes(x.TitleLocation || "Auto")) el.classList.add("valueTitle");
        } else {
          el.classList.add("valueOnly");
          // 设计时绑定值为空。定长字符串按字符数占位，引用和可变文本使用剩余宽度。
          const field = attributes.get(x.data);
          const length = Number(field?.length);
          if (digits) el.style.width = "var(--value-width)";
          else if (!Number(x.Width) && x.HorizontalStretch !== "true" && (length || x.HorizontalStretch === "false"))
            el.style.width = formSizing.constrain(length || x.MaxWidth, 0, x.AutoMaxWidth === "false" && x.MaxWidth) * metrics.unit + "px";
          else if (!Number(x.Width) || x.HorizontalStretch === "true")
            el.classList.add("growAcross");
          if (field?.dataType === "ФорматированнаяСтрока" && x.HorizontalStretch !== "false")
            el.classList.add("formattedValue");
          if (x.Hiperlink === "true") el.classList.add("form-link");
        }
      }
      else if (!x.title) el.classList.add("emptyDecoration");
      else if (x.formattedTitle) {
        renderFormattedTitle(el, label, cssColor, root.pictures);
        if (Number(x.Width) > 0 && x.HorizontalStretch !== "true")
          el.style.width = Number(x.Width) * metrics.unit + 4 + "px";
      } else el.textContent = label;
    } else if (["PictureField", "TextDocumentField", "HTMLDocumentField"].includes(kind)) {
      el = areaField(x, label);
    } else if (kind.includes("Picture")) {
      el = make("picture", x.NonselectedPictureText);
      paintColors(el, x);
      if (x.picture || (kind === "PictureDecoration" && state.newPictures?.has(x.name))) el.append(picture(x, "image"));
      if (Number(x.Width)) el.style.width = Number(x.Width) * metrics.unit + "px";
      if (x.NonselectedPictureText) el.classList.add("photo");
    } else if (kind === "CheckBoxField") {
      el = checkBox(x, label);
      paintCaption(el, x);
    } else if (kind === "RadioButtonField") {
      el = radioButtons(x, label);
    } else if (kind === "SearchStringAddition") {
      el = make("input search-placeholder", tr("Поиск"));
    } else if (kind === "ViewStatusAddition") {
      el = make("viewStatus");
      el.append(make("filterTag", tr("Состояние просмотра")));
    } else if (kind.endsWith("Addition")) {
      el = make("cmd", kind === "SearchControlAddition" ? tr("Управление поиском ▾") : label);
      paintCaption(el, x);
    } else {
      el = inputField(x, label);
    }
    if (!el) return;
    if ((!modern && kind === "Button") || kind === "LabelDecoration" || kind === "LabelField")
      paintFont(el, kind === "LabelField" && x.TitleLocation !== "None" ? x.titleFont || x.font : x.font);
    if (kind === "Button" && x.Type === "UsualButton") el.classList.add("usualButton");
    if (hasTip(x) && !el.classList.contains("framed"))
      el.classList.add("withTip");
    if (x.HorizontalLocation === "Right" && !(modern && kind === "CommandBar")) el.classList.add("rightDock");
    if (x.GroupHorizontalAlign === "Right") el.classList.add("alignGroupRight");
    if (x.Hyperlink === "true") el.classList.add("form-link");
    formSizing.apply(el, x, metrics);
    return bind(el, x);
  }
  const alignFields = container => formSizing.alignFields(container, measure, metrics);
  const pane = make(modern ? "paper modern" : "paper");
  pane.style.setProperty("--input-limit", metrics.fieldLimit + "px");
  if (modern) pane.dataset.look = look;
  if (metrics.compact) pane.classList.add("smallScale");
  paintColors(pane, root);
  pane.fitPages = fitPages;
  const { popupGroup, dismissGroups } = window.formPopupGroups({
    pane, make, title, paintTitle, group, alignFields, fitPages,
  });
  const head = bind(make("formHead"), root);
  paintTitle(head, root);
  head.title = root.title || words(owner?.label || n.label);
  if (modern) {
    head.append(make("formTitle", head.title));
    toolbar(root, head);
  } else if (root.title) head.textContent = root.title;
  pane.append(head);
  if (!modern && root.CommandBarLocation !== "Bottom") toolbar(root, pane);
  appendBody(pane, root);
  if (!modern && root.CommandBarLocation === "Bottom") toolbar(root, pane);
  alignFields(pane);
  if (Number(root.Height)>0) pane.style.minHeight=Number(root.Height) * (modern ? metrics.field : 26)+"px";
  if (Number(root.Width) > 0)
    pane.style.setProperty("--design-width", Math.max(240, Number(root.Width) * metrics.unit + (modern ? 50 : 35)) + "px");
  else if (!modern && root.children.length === 1 && pane.querySelector(":scope > :is(.areaField,.optionField)"))
    pane.style.setProperty("--design-width", "max-content");
  if (pane.children.length === 1) pane.append(make("caption", tr("В форме нет видимых элементов.")));
  pane.revealControl = (ref, fromOutline) => {
    // A lazy page can itself contain tabs. Activate its ancestors outside-in.
    let key = "", changed = false;
    for (const index of String(ref).split(".")) {
      key += (key ? "." : "") + index;
      if (pageSelectors.get(key)?.()) changed = true;
      const ancestor = controls.get(key);
      if (ancestor?.showGroup && pane.contains(ancestor) && (key !== ref || fromOutline)) {
        // The place of the popup is counted from its title.
        if (changed) fitPages();
        changed = false;
        ancestor.showGroup();
      }
      if (key !== ref && ancestor?.expandSection?.(true)) changed = true;
    }
    if (changed) fitPages();
    const match = controls.get(ref);
    dismissGroups(match);
    if (!match || !pane.contains(match)) return null;
    for (let p = match.parentElement; p && p !== pane; p = p.parentElement)
      if (p.tagName === "DETAILS") p.open = true;
    return match;
  };
  return pane;
};
