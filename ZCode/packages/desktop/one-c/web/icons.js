// 操作按钮使用符号名。元数据节点、分组和类型选择器统一在这里解析图标和主题色。
function icon(name, cls = "", color = "") {
  if (name && typeof name === "object") return nodeIcon(name, cls);
  const style = color ? ' style="color:var(--' + color + ')"' : "";
  return '<svg class="' + cls + '"' + style +
    ' viewBox="0 0 24 24" aria-hidden="true"><use href="vendor/lucide-static/sprite.svg#' +
    name + '"/></svg>';
}

// The system menu takes only raster icons. One gray is readable on its light and dark background.
async function nativeIcons(items) {
  const response = await fetch("vendor/lucide-static/sprite.svg");
  const sprite = new DOMParser().parseFromString(await response.text(), "image/svg+xml");
  const icons = {};
  for (const {id, icon} of items) {
    const symbol = sprite.getElementById(icon);
    const image = new Image();
    image.src = "data:image/svg+xml," + encodeURIComponent(
      '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 24 24" fill="none" ' +
      'stroke="#808080" stroke-width="2" stroke-linejoin="round" stroke-linecap="round">' + symbol.innerHTML + "</svg>");
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 32;
    canvas.getContext("2d").drawImage(image, 0, 0);
    icons[id] = canvas.toDataURL();
  }
  return icons;
}

window.nodeIcon = (() => {
  const icons = {
    Workspace: ["folder-open"],
    Extension: ["puzzle"],
    ExternalDataProcessor: ["file-code-2"],
    ExternalReport: ["chart-no-axes-column"],
    Configuration: ["boxes"],
    General: ["blocks", "tree-rose"],
    Interface: ["layout-dashboard"],
    Subsystem: ["folder-tree", "tree-purple"],
    CommonModule: ["square-code", "green"],
    SessionParameter: ["variable", "tree-purple"],
    Role: ["shield", "tree-rose"],
    CommonAttribute: ["square-asterisk", "tree-purple"],
    ExchangePlan: ["arrow-left-right", "green"],
    FilterCriterion: ["filter"],
    EventSubscription: ["zap", "tree-rose"],
    ScheduledJob: ["calendar-clock", "tree-rose"],
    FunctionalOption: ["toggle-right", "tree-rose"],
    FunctionalOptionsParameter: ["sliders-horizontal", "tree-purple"],
    DefinedType: ["shapes", "tree-purple"],
    SettingsStorage: ["server-cog"],
    CommonForm: ["panels-top-left"],
    CommonCommand: ["circle-play", "tree-rose"],
    CommandGroup: ["square-menu", "tree-rose"],
    CommonTemplate: ["panels-right-bottom"],
    CommonPicture: ["image", "tree-purple"],
    Style: ["paintbrush", "tree-purple"],
    StyleItem: ["swatch-book", "tree-purple"],
    PaletteColor: ["palette", "tree-purple"],
    XDTOPackage: ["package", "tree-rose"],
    WebService: ["globe"],
    HTTPService: ["server"],
    WSReference: ["link-2"],
    IntegrationService: ["plug", "green"],
    WebSocketClient: ["radio"],
    Bot: ["bot"],
    Queue: ["list-end"],
    Language: ["languages"],

    Constant: ["square-equal", "tree-rose"],
    Catalog: ["book-open", "tree-purple"],
    Document: ["file-text", "green"],
    DocumentNumerator: ["hash", "green"],
    Sequence: ["list-tree", "green"],
    DocumentJournal: ["notebook-tabs", "green"],
    Enum: ["list-ordered", "tree-purple"],
    Report: ["chart-no-axes-column", "green"],
    DataProcessor: ["settings-2", "tree-rose"],
    ChartOfCharacteristicTypes: ["table-properties", "tree-purple"],
    ChartOfAccounts: ["network", "tree-purple"],
    ChartOfCalculationTypes: ["calculator", "tree-purple"],
    InformationRegister: ["database"],
    AccumulationRegister: ["layers"],
    AccountingRegister: ["scale"],
    CalculationRegister: ["square-sigma"],
    BusinessProcess: ["workflow", "tree-rose"],
    Task: ["clipboard-check", "green"],
    ExternalDataSource: ["cable"],

    Attribute: ["square-dot", "tree-purple"],
    StandardAttribute: ["square-dot", "tree-purple"],
    TabularSection: ["table-2", "tree-rose"],
    DimensionTable: ["table-columns-split"],
    Dimension: ["ruler"],
    Resource: ["sigma"],
    EnumValue: ["list", "tree-purple"],
    Form: ["panel-top"],
    Template: ["layout-template"],
    Command: ["square-terminal", "tree-rose"],
    Column: ["columns-3"],
    AddressingAttribute: ["at-sign", "tree-purple"],
    Operation: ["terminal"],
    URLTemplate: ["route"],
    Method: ["braces"],
    Parameter: ["brackets", "tree-purple"],
    IntegrationServiceChannel: ["radio-tower", "green"],
    Recalculation: ["refresh-cw", "tree-rose"],
    Table: ["table"],
    Cube: ["cuboid"],
    Function: ["square-function"],
    Field: ["text-cursor-input"],
    Measure: ["gauge"],
    AccountingFlag: ["flag"],
    ExtDimensionAccountingFlag: ["flag-triangle-right"],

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
    sheetIcon: ["sheet", "green"],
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
    bsl: ["file-code-2", "green"],
    xml: ["file-code"],
    group: ["folder", "tree-rose"],

    Temporary: ["table"],
    VirtualTable: ["table-properties"],
    PredefinedItem: ["square-dot"],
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
    Unknown: ["box"],
  };
  const aliases = {
    sheet: "sheetIcon",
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
