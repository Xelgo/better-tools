// Shared by the desktop and stdio. References are valid only at the supplied form revision.
globalThis.formPropertyEditor = (prop) => {
  if (prop.kind === "choice" && prop.key === "ElementKind") return "elementKind";
  if (prop.kind === "text" && prop.key.endsWith("Color")) return "color";
  if (prop.kind === "text" && prop.key === "Shortcut") return "shortcut";
  if (prop.kind === "text" && prop.key.endsWith("Font")) return "font";
  if (["text", "multiline"].includes(prop.kind) && ["Format", "EditFormat", "HeaderFormat"].includes(prop.key)) return "format";
  return prop.kind;
};

globalThis.formFieldPaths = (paths, byId, node) => {
  let parent = byId.get(node.parent);
  while (parent?.kind === "ColumnGroup") parent = byId.get(parent.parent);
  const column = parent?.kind === "Table";
  const table = column ? parent.props.find(p => p.key === "DataPath")?.value : "";
  if (column && !table) return [];
  return Object.entries(paths).filter(([, entry]) =>
    (entry.table || "") === table && Object.hasOwn(entry.kinds || {}, node.kind));
};

// Палитра и MCP используют один порядок строк. Режим ограничивает только
// предложение новых свойств. Уже записанные значения остаются в своём разделе.
globalThis.formControlLayout = (() => {
  const events = {
    InputField: "OnChange StartChoice StartListChoice Clearing Tuning Opening Creating ChoiceProcessing EditTextChange AutoComplete TextEditEnd CommandGenerateProcessing MultipleValuesAdd MultipleValuesDelete MultipleValueOpening MultipleValueURLProcessing",
    LabelField: "OnChange Click URLProcessing",
    RadioButtonField: "OnChange",
    PictureField: "OnChange Click DragStart DragCheck DragEnd Drag",
    HTMLDocumentField: "OnChange DocumentComplete OnClick BeforeWrite AfterWrite BeforePrint",
    TextDocumentField: "OnChange BeforeWrite AfterWrite BeforePrint",
  };
  const groupAlign = "GroupHorizontalAlign GroupVerticalAlign";
  const stretch = "HorizontalStretch VerticalStretch";
  const groupSize = `Width Height ${groupAlign} ${stretch}`;
  const tooltip = "ToolTip ToolTipRepresentation";
  const titleStyle = "TitleTextColor TitleFont";
  const spacing = "HorizontalSpacing VerticalSpacing BackColor";
  const childAlign = "HorizontalAlign VerticalAlign ChildItemsTitleLocation";
  const drag = "EnableStartDrag EnableDrag FileDragMode";
  const server = "OnMainServerUnavalableBehavior";
  const colors = "BackColor TextColor BorderColor Font";
  const group = "Visible UserVisible Enabled ReadOnly EnableContentChange DisplayImportance";
  const groups = {
    UsualGroup: [`${group} Behavior`,
      `Shortcut ${tooltip} ChildrenAlign ShowTitle`, `${titleStyle} ${spacing}`,
      `Width Height ${groupAlign} ${childAlign} ${stretch} ScrollOnCompress`],
    Pages: [`${group} CurrentRowUse AssociatedTableElementId`, `Shortcut ${tooltip} PagesRepresentation`, titleStyle, groupSize],
    Page: [`${group} Group TitleDataPath`, `Shortcut ${tooltip} ShowTitle Picture ChildrenAlign`,
      `${titleStyle} ${spacing}`, `Width Height ${stretch} ${childAlign} ScrollOnCompress`],
    ColumnGroup: [`${group} Group`, tooltip, titleStyle, `Width Height ${stretch}`],
    CommandBar: [`CommandSource ${group}`, `${tooltip} HorizontalLocation`, titleStyle, groupSize],
    Popup: [`CommandSource ${group} Representation`, `${tooltip} Picture`, `${titleStyle} Shape ShapeRepresentation BackColor BorderColor`, `Width Height ${stretch}`],
    ButtonGroup: [`CommandSource Representation ${group}`, tooltip, titleStyle, groupSize],
  };
  const usage = {
    CalendarField: "SelectionMode ShowCurrentDate ShowMonthsPanel CalendarNavigation BeginOfRepresentationPeriod EndOfRepresentationPeriod EnableStartDrag EnableDrag",
    RadioButtonField: "ChoiceList",
    PictureField: `Zoomable NonselectedPictureText ${drag}`,
    HTMLDocumentField: "Output",
    TextDocumentField: "Output",
    FormattedDocumentField: "Output",
    PDFDocumentField: "Output",
    GraphicalSchemaField: "Output Edit",
    GeographicalSchemaField: "Output",
    GanttChartField: "ValuesSelectionMode IntervalsSelectionMode",
    ProgressBarField: "Orientation Representation ShowPercent",
    TrackBarField: "Orientation MarkingAppearance MarkingStep",
    PlannerField: "EnableStartDrag EnableDrag",
    SpreadSheetDocumentField: "Protection ShowGrid ShowHeaders BlackAndWhiteView SelectionShowMode DrawingSelectionShowMode " +
      "Output Edit ShowGroups EnableStartDrag EnableDrag ViewScalingMode ShowCellNames ShowRowAndColumnNames PointerType",
    ChartField: "", DendrogramField: "", PeriodField: "", CheckBoxField: "", InputField: "", LabelField: "",
  };
  const styles = {
    InputField: `Picture ChoiceButtonPicture ${colors}`,
    LabelField: "BackColor TextColor BorderColor Border Font",
    PictureField: "PictureSize TextColor Font BorderColor Border",
    HTMLDocumentField: "BorderColor",
    TextDocumentField: colors,
    FormattedDocumentField: colors,
    PDFDocumentField: "BorderColor",
    SpreadSheetDocumentField: "BorderColor",
    CalendarField: "BorderColor Border Font",
    PeriodField: "BorderColor Border Font",
    GanttChartField: "ShowHorizontalLinesFlag ShowVerticalLinesFlag",
    GraphicalSchemaField: "BorderColor",
    GeographicalSchemaField: "BorderColor",
    ProgressBarField: "BorderColor",
  };
  const limit = (v, dim) => ["AutoMax" + dim, v.get("AutoMax" + dim) === "false" ? "Max" + dim : ""].join(" ");
  const limits = v => `${limit(v, "Width")} ${limit(v, "Height")}`;

  function groupSections(kind, v) {
    const [basic, use, style, size] = groups[kind];
    const result = [["Name Title ElementKind", basic], [use], [style], [size]];
    if (kind === "UsualGroup") {
      const behavior = v.get("Behavior");
      const collapsible = behavior === "Collapsible";
      const controlled = collapsible || behavior === "PopUp";
      if (collapsible) result[0].push("CollapsedRepresentationTitle CollapsedRepresentationItem Collapsed");
      if (controlled) result[0].push("ControlRepresentation");
      result[0].push("Representation Hyperlink", collapsible ? "ShowLeftMargin" : "", "Group United",
        controlled ? "" : "ThroughAlign", "TitleDataPath");
      if (controlled) result[2].push("HiddenStateTitleBackColor");
      if (v.get("ShowAsCard") === "true") result[2].push("BackPicture BackPictureEffect CardRepresentationType");
    }
    if ((kind === "UsualGroup" || kind === "Page") && v.get("TitleDataPath")) result[0].push("Format");
    if (kind === "UsualGroup") result[0].push("CurrentRowUse AssociatedTableElementId");
    if (kind === "ColumnGroup") {
      if (v.get("ShowInHeader") === "true") {
        result[0].push("HeaderDataPath");
        if (v.get("HeaderDataPath")) result[0].push("HeaderFormat");
        result[1].push("ShowTitle");
        result[2].push("HeaderPicture TitleBackColor");
        result[3].push("HeaderHorizontalAlign");
      }
      result[1].push("ShowInHeader FixingInTable");
    }
    return result;
  }

  function fieldTypes(path) {
    const types = (path?.baseTypes ?? path?.types ?? []).map(t => t.split(":").pop());
    const label = path?.dataType || "";
    const primitive = {Строка: "string", Число: "decimal", Дата: "dateTime", Булево: "boolean"};
    if (!types.length && Object.hasOwn(primitive, label)) types.push(primitive[label]);
    const namedRef = /Ссылка\./.test(label) || types.some(t => t.includes("Ref."));
    const unknown = (!types.length && !namedRef) || types.some(t =>
      !t.includes("Ref.") && !["string", "decimal", "dateTime", "boolean", "ValueListType", "TypeDescription"].includes(t));
    const list = types.includes("ValueListType");
    return {types, any: unknown || list, list, unknown, reference: unknown || namedRef};
  }

  function field(kind, node, path, v) {
    const column = node.formColumn || path?.table;
    const {types, any, list, unknown, reference} = fieldTypes(path);
    const string = any || types.includes("string");
    const number = any || types.includes("decimal");
    const input = kind === "InputField", label = kind === "LabelField";
    const radio = kind === "RadioButtonField", check = kind === "CheckBoxField";
    const tumbler = (radio && v.get("RadioButtonType") === "Tumbler") || (check && v.get("CheckBoxType") === "Tumbler");
    const basic = ["Name Title ElementKind DataPath TitleLocation Visible UserVisible Enabled",
      kind === "HTMLDocumentField" ? "" : "ReadOnly", "SkipOnInput DefaultItem DisplayImportance", server];
    const use = ["WarningOnEditRepresentation WarningOnEdit", column ? "EditMode AutoCellHeight FixingInTable" : "", "Shortcut CommandSet"];
    const style = [column ? "HeaderPicture FooterPicture TitleBackColor" : "", titleStyle,
      column ? "FooterBackColor FooterTextColor FooterFont" : ""];
    const size = [column ? "HorizontalAlign HeaderHorizontalAlign FooterHorizontalAlign" : groupAlign,
      !column && (input || label) ? "HorizontalAlign" : "", label || radio || check ? "VerticalAlign" : "", "AutoWidthInTable"];
    if (input) {
      basic.push(string ? "Mask PasswordMode" : "", "MultiLine", string ? "ExtendedEdit" : "",
        list || unknown ? "ExtendedEditMultipleValues" : "", list || unknown || (column && number) ? "Format" : "",
        number || types.includes("boolean") || types.includes("dateTime") ? "EditFormat" : "",
        number ? "MinValue MaxValue" : "");
      use.push("DropListButton ChoiceButton ClearButton SpinButton OpenButton CreateButton ChoiceButtonRepresentation",
        "ListChoiceMode ChooseType ChoiceList", types.includes("TypeDescription") || unknown ? "AvailableTypes TypeDomainEnabled" : "",
        "IncompleteChoiceMode TextEdit EditTextUpdate",
        string ? "Wrap" : "", number ? "MarkNegatives" : "", "AutoMarkIncomplete AutoChoiceIncomplete ChoiceFoldersAndItems",
        reference || list ? "ChoiceParameterLinks ChoiceParameters" : "", "QuickChoice ChoiceHistoryOnInput",
        reference ? "ChoiceForm" : "", "TypeLink AutoShowClearButtonMode AutoShowOpenButtonMode",
        "AutoCorrectionOnTextInput SpellCheckingOnTextInput AutoCapitalizationOnTextInput SpecialTextInputMode AutofillHint OnScreenKeyboardReturnKeyText");
    }
    if (label) {
      basic.push(string ? "PasswordMode" : "", !string || any || types.length > 1 ? "Format" : "", "Hiperlink");
      use.push(number ? "MarkNegatives" : "", "UseCopy");
    }
    if (check && !column) basic.push("CheckBoxType", number ? "ThreeState" : "", tumbler ? "EditFormat" : "");
    if (radio) basic.push("RadioButtonType");
    if (kind === "PictureField") basic.push("ValuesPicture Hyperlink");
    if (column) basic.push("FooterText FooterDataPath");
    use.push(usage[kind], column ? "ShowInHeader ShowInFooter" : "", tooltip);
    if (input && (string || reference || types.includes("boolean") || types.includes("TypeDescription"))) use.push("InputHint");
    use.push("MarkRequiredComplete");
    if (kind === "SpreadSheetDocumentField") use.push("VerticalScrollBar HorizontalScrollBar");
    if (kind === "PDFDocumentField") use.push("ViewStatusLocation");
    if (check && v.get("CheckBoxType") === "Switcher") style.push("BackColor TextColor Font");
    if (tumbler && check) style.push("BackColor BorderColor TextColor Font");
    if (radio) style.push("TextColor BorderColor", tumbler ? "BackColor" : "", "Font");
    if (check && column) style.push("BackColor");
    style.push(styles[kind]);
    if ((list || unknown) && input) {
      const extended = v.get("ExtendedEditMultipleValues") === "true";
      style.push("MultipleValuesBackColor MultipleValuesTextColor MultipleValuesFont",
        extended ? "MultipleValuesHyperlink" : "", "MultipleValuePictureSize MultipleValuePictureShape");
      if (extended) use.push("AllowInputEmptyMultipleValues AllowMultipleValuesDuplicates ShowCheckBoxesInDropList");
    }
    style.push("CellMark", column ? (v.has("CellHyperlinkRepresentation") ? "CellHyperlinkRepresentation" : "CellHyperlink") : "");
    if (radio || check) {
      if (radio) size.push("ColumnsCount");
      if (check && tumbler) size.push("ItemTitleHeight ItemHeight EqualItemsWidth ItemWidth");
      size.push("TitleHeight", radio ? "ItemTitleHeight" : "", radio && tumbler ? "ItemHeight EqualColumnsWidth" : "");
    } else {
      size.push("Width Height", kind === "CalendarField" ? "WidthInMonths HeightInMonths" : "");
      if (kind === "PlannerField") size.push(stretch, "TimeScaleItemHyperlink DimensionItemHyperlink WrappedTimeScaleHeaderHyperlink");
      size.push(limits(v), kind === "PlannerField" ? "" : stretch, kind === "GanttChartField" ? "TableLocation" : "",
        input ? "HeightControlVariant" : "", "TitleHeight", input ? "DropListWidth ChoiceListHeight" : "");
    }
    const data = {ProgressBarField: "MinValue MaxValue", TrackBarField: "MinValue MaxValue Step LargeStep"};
    return [basic, use, style, size, [data[kind]]];
  }

  function table(v, path, key) {
    const settings = [];
    const types = (path?.baseTypes ?? path?.types)?.map(type => type.split(":").pop());
    const dynamic = path?.dynamicList || path?.mainList || types?.includes("DynamicList");
    if (!path || (path.composerParent && key.endsWith(".UserSettings"))) settings.push("ViewMode ComplexSettingsViewMode");
    if (path?.listPart) settings.push("ViewMode");
    if (!path || path.listPart) settings.push("SettingsNamedItemDetailedRepresentation");
    if (!path || dynamic) settings.push("AutoRefresh AutoRefreshPeriod Period ChoiceFoldersAndItems RestoreCurrentRow TopLevelParent",
      "ShowRoot AllowRootChoice AllowGettingCurrentRowURL UpdateOnDataChange UserSettingsGroup");
    if (!path) settings.push("TreeSpecialSearch");
    return [
      ["Name Title DataPath TitleLocation Visible UserVisible Enabled ReadOnly Autofill SkipOnInput DefaultItem ChoiceMode MultipleChoice DisplayImportance", server],
      ["CommandBarLocation ChangeRowSet ChangeRowOrder CommandSet Representation RowInputMode SelectionMode RowSelectionMode RowActionsShowType",
        "Header Footer Output AutoInsertNewRow AutoAddIncomplete AutoMarkIncomplete SearchOnInput Shortcut", drag, tooltip,
        ...settings,
        "RowPictureDataPath RowsPicture HorizontalScrollBar VerticalScrollBar InitialListView InitialTreeView InitialRowActivation",
        "SearchStringLocation ViewStatusLocation SearchControlLocation HierarchyPanelLocation RefreshRequest CurrentRowUse BehaviorOnHorizontalCompression",
        dynamic || types?.includes("ValueTable") ? "" : "RowFilter", "MarkRequiredComplete MobileDeviceTableType"],
      [v.has("HorizontalLinesBWA") ? "HorizontalLinesBWA VerticalLinesBWA UseAlternationRowColorBWA" : "HorizontalLines VerticalLines UseAlternationRowColor",
        colors, titleStyle, "SaveColors IconSaveColorsKey ShapeSaveColorsKey"],
      ["Width", limit(v, "Width"), "HeightControlVariant Height", limit(v, "Height"), "HeightInTableRows", limit(v, "RowsCount"),
        groupAlign, stretch, "HeaderHeight FooterHeight TitleHeight"],
    ];
  }

  function sections(node, path, v) {
    const kind = node.kind;
    if (Object.hasOwn(usage, kind)) return field(kind, node, path, v);
    if (kind === "AutoCommandBar") return [["DisplayImportance Autofill HorizontalAlign"]];
    if (Object.hasOwn(groups, kind)) return groupSections(kind, v);
    if (kind === "Table") return table(v, path, v.get("DataPath"));
    if (kind === "Button") return [
      ["Name Title Type CommandName Visible UserVisible Enabled Representation Picture DefaultButton SkipOnInput DefaultItem",
        "Check RepresentationInContextMenu DisplayImportance LocationInCommandBar CommandUniqueness", server],
      ["ToolTipRepresentation"],
      [colors, "Shape ShapeRepresentation PictureLocation"],
      ["Width Height", limits(v), "TitleHeight", groupAlign, stretch],
    ];
    if (kind === "LabelDecoration" || kind === "PictureDecoration") {
      const picture = kind === "PictureDecoration";
      return [
        ["Name Title TitleFormatted ElementKind Visible UserVisible Enabled SkipOnInput DisplayImportance", server, picture ? "Picture" : "", "Hyperlink"],
        ["Shortcut", tooltip, picture ? `Zoomable NonselectedPictureText ${drag}` : ""],
        ["TextColor Font", picture ? "PictureSize" : "BackColor", "BorderColor Border"],
        ["Width Height", limits(v), groupAlign, "HorizontalAlign VerticalAlign", stretch, "TitleHeight"],
      ];
    }
    if (["SearchStringAddition", "SearchControlAddition", "ViewStatusAddition"].includes(kind)) {
      const status = kind === "ViewStatusAddition";
      const full = node.orderGroup;
      return [
        [full ? "Name Title ElementKind AdditionSource Visible UserVisible Enabled DisplayImportance" : "Title Enabled DisplayImportance"],
        [tooltip], [status ? "BackColor ButtonColor TextColor Font TitleTextColor TitleFont BorderColor Border" :
          "BackColor TextColor BorderColor Font"],
        [full ? groupAlign : "", full && status ? "HorizontalLocation" : "",
          "Width", limit(v, "Width"), "HorizontalStretch", !full && status ? "HorizontalLocation" : ""],
      ];
    }
  }

  function savedSection(key) {
    if (["Collapsed", "CollapsedRepresentationTitle", "CollapsedRepresentationItem", "ControlRepresentation",
      "ShowLeftMargin", "HeaderDataPath", "FooterDataPath", "FooterText", "Mask", "PasswordMode", "ExtendedEdit",
      "ExtendedEditMultipleValues", "EditFormat", "Format", "MinValue", "MaxValue", "ThreeState", "CheckBoxType",
      "ReadOnly"].includes(key)) return 0;
    if (/(Color|Font|Border|Picture|PictureSize|PictureShape|Shape|Mark|Format)$/.test(key) ||
        key.startsWith("CellHyperlink")) return 2;
    if (/(Align|Width|Height|Stretch|Spacing|Location|ColumnsCount)$/.test(key) || key === "MaxRowsCount") return 3;
    return 1;
  }

  function orderedProperties(layout, props) {
    const order = new Map();
    const keys = layout.map(lines => lines.join(" ").split(/ +/).filter(Boolean));
    const listed = new Set(keys.flat());
    for (const p of props) {
      if (p.implicit || listed.has(p.key) || ["ID", "UUID", "Name", "ElementKind", "Event"].includes(p.key)) continue;
      const section = savedSection(p.key);
      (keys[section] ??= []).push(p.key);
      listed.add(p.key);
    }
    for (const section of [0, 4, 1, 2, 3]) {
      for (const key of keys[section] ?? []) order.set(key, {section, index: order.size});
    }
    return order;
  }

  return (node, paths, changes = {}) => {
    if (!node?.elementType) return;
    const values = new Map(node.props.map(p => [p.key, changes[p.id] ?? p.value]));
    const dataPath = values.get("DataPath");
    const path = paths?.[dataPath];
    const layout = sections(node, path, values);
    if (!layout) return;
    const handlers = events[node.kind]?.split(" ");
    return {
      order: orderedProperties(layout, node.props),
      disabled: key => {
        if (key === "FileDragMode") return values.get("EnableDrag") !== "true";
        return key === "Autofill" && node.kind === "Table" && path?.types?.some(t => t.endsWith(":ValueTable")) &&
          !Object.values(paths).some(column => column.table === dataPath);
      },
      events: list => handlers ? list.slice().sort((a, b) => handlers.indexOf(a.event) - handlers.indexOf(b.event)) : list,
    };
  };
})();

globalThis.formControlProperties = (() => {
  const tr = globalThis.tr?.mark ? globalThis.tr : {mark: text => text};
  const sections = [tr.mark("Основные"), tr.mark("Использование"), tr.mark("Оформление"), tr.mark("Расположение"), tr.mark("Данные")];
  const basic = "Name Title ElementKind Type DataPath CommandName TitleLocation Visible UserVisible Enabled ReadOnly SkipOnInput DefaultItem DefaultButton DisplayImportance OnMainServerUnavalableBehavior RadioButtonType CheckBoxType Hyperlink Representation Group".split(" ");
  return function controlProperties(props, layout) {
    if (layout) {
      return props.filter(p => layout.order.has(p.key))
        .sort((a, b) => layout.order.get(a.key).index - layout.order.get(b.key).index)
        .map(p => ({...p, group: sections[layout.order.get(p.key).section],
          disabled: p.disabled || (p.implicit && layout.disabled(p.key))}));
    }
    const main = [], usage = [], style = [], placement = [], internal = [];
    for (const prop of props) {
      const {key} = prop;
      if (basic.includes(key)) main.push(prop);
      else if (prop.group === tr.mark("Служебные")) internal.push(prop);
      else if (/(Color|Font|Border|Picture|PictureSize|PictureShape|Shape|Mark|Format)$/.test(key)) style.push(prop);
      else if (/(Align|Width|Height|Stretch|Spacing|Location|ColumnsCount)$/.test(key) ||
        ["FixingInTable", "AutoMaxRowsCount", "MaxRowsCount", "HeightInTableRows"].includes(key)) placement.push(prop);
      else usage.push(prop);
    }
    main.sort((a, b) => basic.indexOf(a.key) - basic.indexOf(b.key));
    return [main, usage, style, placement].flatMap((list, i) =>
      list.map(prop => ({...prop, group: sections[i]}))).concat(internal);
  };
})();

// При выборе размещённой колонки путь по ссылке может ещё не быть раскрыт в дереве.
globalThis.formListReference = (node, paths) => {
  const path = node?.props.find(p => p.key === "DataPath")?.value;
  if (typeof path !== "string" || !paths || Object.hasOwn(paths, path)) return;
  const parent = path.slice(0, path.lastIndexOf("."));
  if (paths[parent]?.reference && !paths[parent].loaded) return parent;
};

globalThis.formListColumnKinds = (node, paths) => {
  const path = node?.props.find(p => p.kind === "dataPath")?.value;
  const field = paths?.[path];
  if (!field?.nested || !field.kinds || !Object.hasOwn(field.kinds, node.kind)) return node;
  const props = node.props.map(p => p.key === "ElementKind" && Object.keys(field.kinds).length > 1
    ? { ...p, kind: "choice", choices: field.kinds } : p);
  return { ...node, props };
};

globalThis.formPaletteNode = (node, paths, changes) => {
  node = globalThis.formListColumnKinds(node, paths);
  const layout = globalThis.formControlLayout(node, paths, changes);
  return layout ? {...node, props: globalThis.formControlProperties(node.props, layout)} : node;
};

globalThis.formPropertyDependency = (kind, key) => {
  if (["MaxWidth", "MaxHeight", "MaxRowsCount", "MaxCardHeight"].includes(key)) return "Auto" + key;
  if (key === "FileDragMode") return "EnableDrag";
  if (kind === "RadioButtonField" && ["ItemHeight", "EqualColumnsWidth", "BackColor"].includes(key)) return "RadioButtonType";
  if (kind === "CheckBoxField" && ["ItemHeight", "ItemTitleHeight", "ItemWidth", "EqualItemsWidth",
    "BackColor", "TextColor", "BorderColor", "Font", "EditFormat"].includes(key)) return "CheckBoxType";
  if (kind === "UsualGroup" && (key.startsWith("Collapsed") ||
    ["ShowLeftMargin", "ControlRepresentation", "HiddenStateTitleBackColor", "ThroughAlign"].includes(key))) return "Behavior";
  if (["UsualGroup", "Page"].includes(kind) && key === "Format") return "TitleDataPath";
  if (kind === "UsualGroup" && ["BackPicture", "BackPictureEffect", "CardRepresentationType"].includes(key)) return "ShowAsCard";
  if (kind === "ColumnGroup" && key === "HeaderFormat") return "HeaderDataPath";
  if (kind === "ColumnGroup" && (key.startsWith("Header") || ["TitleBackColor", "ShowTitle"].includes(key))) return "ShowInHeader";
  if (kind === "InputField" && ["AllowInputEmptyMultipleValues", "AllowMultipleValuesDuplicates",
    "ShowCheckBoxesInDropList", "MultipleValuesHyperlink"].includes(key)) return "ExtendedEditMultipleValues";
  return "DataPath";
};

// Встроенные элементы имеют собственную палитру, хотя не перемещаются в дереве.
globalThis.hasFormPalette = node => Boolean(node?.orderGroup || (node?.elementType &&
  ["AutoCommandBar", "SearchStringAddition", "SearchControlAddition", "ViewStatusAddition"].includes(node.kind)));

globalThis.commonFormProperties = (nodes, changes = {}) => {
  if (!nodes.length || nodes.some((n) => !globalThis.hasFormPalette(n) || n.support === 0)) return [];
  const value = (p) => changes[p.id] ?? p.value;
  const groupKey = (p) => p.key + ":" + (p.language ?? "ru");
  const indexes = nodes.map((n) => new Map(n.props.map((p) => [groupKey(p), p])));
  const result = [];
  const formatted = nodes.some(n => n.props.some(p => p.key === "TitleFormatted" && value(p) === "true"));
  for (const first of nodes[0].props) {
    if (
      first.key === "TitleFormatted" || first.newTranslation || (formatted && first.key === "Title") ||
      first.disabled || !["bool", "number", "text", "multiline", "choice", "picture"].includes(first.kind) ||
      (first.key === "ElementKind" && nodes.length > 1) ||
      ["Name", "DataPath", "CommandName", "Action", "ID", "UUID", "Handler", "Event"].includes(
        first.key,
      )
    )
      continue;
    const group = indexes.map((index) => index.get(groupKey(first)));
    if (group.some((p) => !p || p.newTranslation || p.disabled || p.kind !== first.kind)) continue;
    const prop = {
      ...first,
      ids: group.map((p) => p.id),
      mixed: group.some((p) => value(p) !== value(first)),
      value: value(first),
    };
    if (group.some((p) => p.default !== first.default)) delete prop.default;
    if (prop.kind === "number") prop.max = Math.min(...group.map((p) => p.max ?? 9999));
    if (prop.kind === "choice") {
      prop.choices = Object.fromEntries(
        Object.entries(first.choices).filter(([key, label]) =>
          group.every((p) => p.choices[key] === label),
        ),
      );
      if (!Object.keys(prop.choices).length) continue;
    }
    result.push(prop);
  }
  return result;
};


// The editor and MCP may refer to a control by its XML position or by its name.
globalThis.checkFormSource = (doc, { refs = [], controls = [], command, attribute }) => {
  if (!doc.extensionForm?.minimal) return;
  if (refs.some(id => id?.startsWith("source-"))) throw Error(globalThis.formSourceHint);
  const selected = new Set(refs);
  const same = (a, b) => b && a.toLowerCase() === b.trim().toLowerCase();
  if (doc.baseFormAttributes.some(n => same(n.name, attribute)) ||
      doc.baseFormMembers.some(n => n.kind === "Command" && same(n.name, command)) ||
      doc.nodes.some(n => n.extensionOrigin === "source" &&
        (selected.has(n.id) || controls.some(name => same(n.name, name)))))
    throw Error(globalThis.formSourceHint);
};

// The same suggested procedure name in the editor and MCP. The reader supplies the target and its events.
globalThis.formHandler = (() => {
  const tr = globalThis.tr || (text => text);
  globalThis.formSourceHint = tr("Элементы основной формы доступны только для чтения. Чтобы добавить разметку, обновите форму или вызовите refresh_form. Чтобы добавить и используемые поля, нажмите \"Добавить разметку\" или вызовите borrow_metadata с mainAttribute=Form.");
  const calls = {before:"Перед", after:"После", instead:"Вместо"};
  const contexts = {client:"НаКлиенте", serverNoContext:"НаСервереБезКонтекста", server:"НаСервере"};
  function generated(info, { elementRef = "0", event, generation = "client", callType }) {
    const target = info.eventTargets[elementRef];
    const rows = elementRef === "0" ? info.events : info.eventTypes[target?.type];
    const row = rows?.find((e) => e.event === event);
    if (!row) throw Error(tr("Событие недоступно для этой формы"));
    const borrowed = elementRef === "0" ? info.borrowed : target.borrowed;
    const suffix = row.name + (borrowed ? calls[callType ?? "after"] : "");
    const prefix = (borrowed ? info.extensionPrefix || "" : "") + (target?.name || "");
    const reserve = row.context === contexts.client && generation !== "client" ? contexts[generation].length : 0;
    const limit = 80 - reserve - suffix.length;
    if (prefix.length <= limit) return prefix + suffix;
    const bindings = target ? target.bindings[event] : row.bindings;
    const current = bindings?.find(b => !borrowed || b.callType === (callType ?? "after"));
    if (current?.handler) return current.handler;
    const taken = new Set(info.methods.map(m => m.name.toLowerCase()));
    let name = prefix.slice(0, limit) + suffix;
    for (let i = 2; taken.has(name.toLowerCase()); i++) {
      const number = String(i);
      name = prefix.slice(0, limit - number.length) + suffix + number;
    }
    return name;
  }
  return { calls, contexts, generated };
})();
