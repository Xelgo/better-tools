// 操作按钮使用符号名。元数据节点、分组和类型选择器统一在这里解析图标和主题色。
function icon(name, cls = "", color = "") {
  if (name && typeof name === "object") return nodeIcon(name, cls);
  const style = color ? ' style="color:var(--' + color + ')"' : "";
  return '<svg class="' + cls + '"' + style +
    ' viewBox="0 0 24 24" aria-hidden="true"><use href="vendor/lucide-static/sprite.svg#' +
    name + '"/></svg>';
}

window.nodeIcon = (() => {
  // Строка — собственный значок из metadata-icons.svg, массив — символ Lucide и цвет темы.
  const icons = {
    Workspace: ["folder-open"],
    Extension: "Extension",
    ExternalDataProcessor: "ExternalDataProcessor",
    ExternalReport: "ExternalReport",
    Configuration: "Configuration",
    General: "General",
    Interface: "Interface",
    Subsystem: "Subsystem",
    CommonModule: "Module",
    SessionParameter: "SessionParameter",
    Role: "Role",
    CommonAttribute: "Attribute",
    ExchangePlan: "ExchangePlan",
    FilterCriterion: "FilterCriterion",
    EventSubscription: "EventSubscription",
    ScheduledJob: "ScheduledJob",
    FunctionalOption: "FunctionalOption",
    FunctionalOptionsParameter: "FunctionalOptionsParameter",
    DefinedType: "DefinedType",
    SettingsStorage: "SettingsStorage",
    CommonForm: "Form",
    CommonCommand: "Command",
    CommandGroup: "CommandGroup",
    CommonTemplate: "Template",
    CommonPicture: "Picture",
    Style: "Style",
    StyleItem: "StyleItem",
    PaletteColor: "PaletteColor",
    XDTOPackage: "XDTOPackage",
    WebService: "WebService",
    HTTPService: "HTTPService",
    WSReference: "WSReference",
    IntegrationService: "IntegrationService",
    WebSocketClient: "WebSocketClient",
    Bot: "Bot",
    Queue: "Queue",
    Language: "Language",

    Constant: "Constant",
    Catalog: "Catalog",
    Document: "Document",
    DocumentNumerator: "DocumentNumerator",
    Sequence: "Sequence",
    DocumentJournal: "DocumentJournal",
    Enum: "Enum",
    Report: "Report",
    DataProcessor: "DataProcessor",
    ChartOfCharacteristicTypes: "ChartOfCharacteristicTypes",
    ChartOfAccounts: "ChartOfAccounts",
    ChartOfCalculationTypes: "ChartOfCalculationTypes",
    InformationRegister: "InformationRegister",
    AccumulationRegister: "AccumulationRegister",
    AccountingRegister: "AccountingRegister",
    CalculationRegister: "CalculationRegister",
    BusinessProcess: "BusinessProcess",
    Task: "Task",
    ExternalDataSource: "ExternalDataSource",

    Attribute: "Attribute",
    StandardAttribute: "StandardAttribute",
    TabularSection: "TabularSection",
    DimensionTable: "DimensionTable",
    Dimension: "Dimension",
    Resource: "Resource",
    EnumValue: "EnumValue",
    Form: "Form",
    Template: "Template",
    Command: "Command",
    Column: "Column",
    AddressingAttribute: "AddressingAttribute",
    Operation: "Operation",
    URLTemplate: "URLTemplate",
    Method: "Method",
    Parameter: "Parameter",
    IntegrationServiceChannel: "IntegrationServiceChannel",
    Recalculation: "Recalculation",
    Table: "Table",
    Cube: "Cube",
    Function: "Function",
    Field: "Field",
    Measure: "Measure",
    AccountingFlag: "AccountingFlag",
    ExtDimensionAccountingFlag: "ExtDimensionAccountingFlag",

    LabelField: ["text-cursor"],
    LabelDecoration: ["type"],
    PictureField: ["image"],
    PictureDecoration: ["image"],
    RadioButtonField: ["circle-dot"],
    CommandBar: ["panel-top-dashed"],
    ContextMenu: ["menu"],
    ExtendedTooltip: ["message-square-text"],
    ColumnGroup: ["columns-3"],
    InputField: ["text-cursor-input", "green"],
    CheckBoxField: ["square-check"],
    Button: ["mouse-pointer-click"],
    UsualGroup: ["group"],
    Pages: ["panels-top-left"],
    Page: ["panel-top"],
    AutoCommandBar: ["panel-top-dashed"],
    Popup: ["menu"],
    sheet: ["sheet", "green"],
    plaintext: ["file-text"],
    html: ["file-code-2", "tree-purple"],
    templateFile: ["file-box"],
    dcs: ["workflow"],
    rights: ["shield-check", "tree-rose"],
    predefined: ["list-checks"],
    exchange: ["list-checks"],
    "xd-import": ["file-input"],
    "xd-property": ["database", "green"],
    "xd-valueType": ["type", "tree-purple"],
    "xd-objectType": ["boxes"],
    "xd-pattern": ["regex"],
    "bsl-region": ["folder"],
    "bsl-procedure": ["braces"],
    "bsl-function": ["square-function", "bsl-function"],
    "bsl-variable": ["variable", "bsl-variable"],
    bsl: "Module",
    xml: ["file-code"],
    group: ["folder", "tree-rose"],

    Temporary: ["table"],
    VirtualTable: ["table-properties"],
    PredefinedItem: "PredefinedItem",
    PredefinedFolder: ["folder", "dirty"],
    OpenPredefinedFolder: ["folder-open", "dirty"],

    decimal: ["binary"],
    string: ["case-sensitive", "green"],
    dateTime: ["calendar-days", "tree-rose"],
    boolean: ["square-check", "green"],
    ValueStorage: ["package", "tree-rose"],
    UUID: ["fingerprint", "tree-purple"],
    AnyIBRef: ["waypoints"],
    SettingsComposer: ["settings-2"],
    FlowchartContextType: ["workflow"],
    GeographicalSchema: ["map"],
    Chart: ["chart-pie"],
    GanttChart: ["chart-gantt"],
    Dendrogram: ["network"],
    Planner: ["calendar-clock"],
    Type: ["shapes"],
    Null: ["circle-slash"],
    TypeDescription: ["braces"],
    Picture: ["image"],
    Color: ["palette"],
    Font: ["type"],
    StandardBeginningDate: ["calendar-days"],
    StandardPeriod: ["calendar-range"],
    FormattedString: ["text-cursor-input"],
    ValueListType: ["list"],
    ValueTable: ["table"],
    ValueTree: ["list-tree"],
    SpreadsheetDocument: ["table-2"],
    Filter: ["filter"],
    Unknown: "Unknown",
  };
  const aliases = {
    xdto: "XDTOPackage",
    "xd-package": "XDTOPackage",
    "xd-enumeration": "EnumValue",
    ColumnAttribute: "Attribute",
    SystemEnums: "Enum",
    ConstantsSet: "Constant",
    GenericReportObject: "Report",
  };
  return (node, cls = "") => {
    const group = node?.kind === "group";
    const key = typeof node === "string" ? node : group ? node.type : node?.kind || node?.type;
    const kind = Object.hasOwn(aliases, key) ? aliases[key] : key;
    const fallback = typeof kind === "string" && kind.includes("Register") ? "InformationRegister" : group ? "group" : "Unknown";
    const type = Object.hasOwn(icons, kind) ? kind : fallback;
    if (typeof icons[type] === "string")
      return '<svg class="metaIcon ' + type + (cls && " " + cls) + '" viewBox="0 0 16 16" aria-hidden="true">' +
        '<use href="metadata-icons.svg#' + icons[type] + '"/></svg>';
    const [name, color = "accent"] = icons[type];
    return icon(name, cls ? type + " " + cls : type, color);
  };
})();

window.borrowedIcon = (image, title) =>
  '<em class="baseFormIcon" title="'+esc(title)+'">'+image+
  '<svg class="baseFormMark" viewBox="0 0 13 13" aria-hidden="true">'+
  '<path d="M1 3h3a2 2 0 1 1 4 0h2v3a2 2 0 1 1 0 4v2H7a2 2 0 1 0-4 0H1V9a2 2 0 1 0 0-4Z"/></svg></em>';

document.querySelectorAll("[data-icon]").forEach((el) => (el.innerHTML = icon(el.dataset.icon)));
document.querySelectorAll("[data-kind-icon]").forEach((el) => (el.innerHTML = nodeIcon(el.dataset.kindIcon)));
