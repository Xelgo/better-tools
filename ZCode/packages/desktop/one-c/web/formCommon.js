// Shared by the desktop and stdio. References are valid only at the supplied form revision.
globalThis.formPropertyEditor = (prop) => {
  if (prop.kind === "choice" && prop.key === "ElementKind") return "elementKind";
  if (prop.kind === "text" && prop.key.endsWith("Color")) return "color";
  if (prop.kind === "text" && prop.key === "Shortcut") return "shortcut";
  if (prop.kind === "text" && prop.key.endsWith("Font")) return "font";
  if (["text", "multiline"].includes(prop.kind) && ["Format", "EditFormat"].includes(prop.key)) return "format";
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

// The six string presentations share sections but have different rows and event order.
// Keep the full schema in the document so switching views never deletes hidden values.
globalThis.stringFieldLayout = (() => {
  const events = {
    InputField: "OnChange StartChoice StartListChoice Clearing Tuning Opening Creating ChoiceProcessing EditTextChange AutoComplete TextEditEnd CommandGenerateProcessing MultipleValuesAdd MultipleValuesDelete MultipleValueOpening MultipleValueURLProcessing",
    LabelField: "OnChange Click URLProcessing",
    RadioButtonField: "OnChange",
    PictureField: "OnChange Click DragStart DragCheck DragEnd Drag",
    HTMLDocumentField: "OnChange DocumentComplete OnClick BeforeWrite AfterWrite BeforePrint",
    TextDocumentField: "OnChange BeforeWrite AfterWrite BeforePrint",
  };
  const basic = {
    InputField: "Mask PasswordMode MultiLine ExtendedEdit",
    LabelField: "PasswordMode Hiperlink",
    RadioButtonField: "RadioButtonType",
    PictureField: "ValuesPicture Hyperlink",
  };
  const usage = {
    InputField: "DropListButton ChoiceButton ClearButton SpinButton OpenButton CreateButton ChoiceButtonRepresentation " +
      "ListChoiceMode ChooseType ChoiceList IncompleteChoiceMode TextEdit EditTextUpdate Wrap AutoMarkIncomplete " +
      "AutoChoiceIncomplete ChoiceFoldersAndItems QuickChoice ChoiceHistoryOnInput TypeLink AutoShowClearButtonMode " +
      "AutoShowOpenButtonMode AutoCorrectionOnTextInput SpellCheckingOnTextInput AutoCapitalizationOnTextInput " +
      "SpecialTextInputMode AutofillHint OnScreenKeyboardReturnKeyText",
    RadioButtonField: "ChoiceList",
    PictureField: "Zoomable NonselectedPictureText EnableStartDrag EnableDrag FileDragMode",
    HTMLDocumentField: "Output",
    TextDocumentField: "Output",
  };
  const style = {
    InputField: "ChoiceButtonPicture BackColor TextColor BorderColor Font",
    LabelField: "BackColor TextColor BorderColor Border Font",
    PictureField: "PictureSize TextColor Font BorderColor Border",
    HTMLDocumentField: "BorderColor",
    TextDocumentField: "BackColor TextColor BorderColor Font",
  };
  return (node, paths, changes = {}) => {
    const kind = node?.kind;
    if (!paths || !Object.hasOwn(events, kind)) return;
    const values = new Map(node.props.map(p => [p.key, changes[p.id] ?? p.value]));
    const path = paths[values.get("DataPath")];
    if (!path || path.table || !(path.types?.length === 1 && path.types[0] === "xs:string" || path.dataType === "Строка")) return;
    const input = kind === "InputField", radio = kind === "RadioButtonField";
    const tumbler = radio && values.get("RadioButtonType") === "Tumbler";
    const align = input ? "HorizontalAlign" : kind === "LabelField" ? "HorizontalAlign VerticalAlign" : "";
    const sizes = [
      align, "Width Height AutoMaxWidth AutoMaxHeight",
      values.get("AutoMaxWidth") === "false" ? "MaxWidth" : "",
      values.get("AutoMaxHeight") === "false" ? "MaxHeight" : "",
      input ? "HeightControlVariant ChoiceListHeight DropListWidth" : "",
      "HorizontalStretch VerticalStretch TitleHeight",
    ];
    const sections = [
      ["Name Title ElementKind DataPath TitleLocation Visible UserVisible Enabled",
        kind === "HTMLDocumentField" ? "" : "ReadOnly",
        "SkipOnInput DefaultItem DisplayImportance OnMainServerUnavalableBehavior", basic[kind]],
      ["WarningOnEditRepresentation WarningOnEdit Shortcut CommandSet", usage[kind],
        "ToolTip ToolTipRepresentation", input ? "InputHint" : ""],
      ["TitleTextColor TitleFont", radio ? (tumbler ? "TextColor BorderColor BackColor Font" : "TextColor BorderColor Font") : style[kind]],
      ["GroupHorizontalAlign GroupVerticalAlign", ...(radio
        ? ["VerticalAlign ColumnsCount TitleHeight", tumbler ? "ItemHeight EqualColumnsWidth" : "ItemTitleHeight"]
        : sizes)],
    ];
    const order = new Map();
    sections.forEach((keys, section) => {
      for (const key of keys.join(" ").trim().split(/ +/)) order.set(key, {section, index: order.size});
    });
    const handlers = events[kind].split(" ");
    return {
      order,
      disabled: key => key === "FileDragMode" && values.get("EnableDrag") !== "true",
      events: list => list.slice().sort((a, b) => handlers.indexOf(a.event) - handlers.indexOf(b.event)),
    };
  };
})();

globalThis.formControlProperties = (() => {
  const tr = globalThis.tr?.mark ? globalThis.tr : {mark: text => text};
  const sections = [tr.mark("Основные"), tr.mark("Использование"), tr.mark("Оформление"), tr.mark("Расположение")];
  const basic = "Name Title ElementKind Type DataPath CommandName TitleLocation Visible UserVisible Enabled ReadOnly SkipOnInput DefaultItem DefaultButton DisplayImportance OnMainServerUnavalableBehavior RadioButtonType CheckBoxType Hyperlink Representation Group".split(" ");
  return function controlProperties(props, layout) {
    if (layout) {
      return props.filter(p => layout.order.has(p.key))
        .sort((a, b) => layout.order.get(a.key).index - layout.order.get(b.key).index)
        .map(p => ({...p, group: sections[layout.order.get(p.key).section],
          disabled: p.disabled || layout.disabled(p.key)}));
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
  const layout = globalThis.stringFieldLayout(node, paths, changes);
  return layout ? {...node, props: globalThis.formControlProperties(node.props, layout)} : node;
};

globalThis.commonFormProperties = (nodes, changes = {}) => {
  if (!nodes.length || nodes.some((n) => !n?.orderGroup || n.support === 0)) return [];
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
