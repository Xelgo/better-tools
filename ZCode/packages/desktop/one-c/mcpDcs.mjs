// Data composition schemas for MCP. The core of the schema editor makes the edits: each one replaces a range
// of the source text, so the rest keeps its bytes. It stays free of the SDK, so tests run it with Node.js alone.
import { readFileSync } from "node:fs";
import { createContext, runInContext } from "node:vm";
import { findProject } from "./mcpCheck.mjs";

const ROWS = 100;
const TEXT_PAGE = 20000;
const LONG = 300;
const LISTS = ["groupFields", "selection", "filter", "order", "appearance", "outputParameters", "dataParameters", "userFields"];
const TEXTS = ["query", "expression", "presentationExpression", "sourceExpression", "destinationExpression",
  "startExpression", "linkConditionExpression"];
const RESTRICTIONS = ["field", "condition", "group", "order"];
const PROPS = [...TEXTS, "name", "title", "presentation", "dataPath", "field", "objectName", "type", "value", "use",
  "autoFillFields", "useQueryGroupIfPossible", ...RESTRICTIONS.map((key) => "restrict." + key),
  ...RESTRICTIONS.map((key) => "attrRestrict." + key), "role", "orderExpression", "availableValue", "appearance",
  "inputParameters", "outputParameters", "useRestriction", "availableAsField", "denyIncompleteValues", "groups",
  "sourceDataSet", "destinationDataSet", "parameter", "parameterListAllowed", "required", "orderType", "comparisonType",
  "right", "groupType", "filterGroup", "placement", "periodAdditionType", "periodAdditionBegin", "periodAdditionEnd",
  "userSetting", "fields", "conditions", "areas", "detail", "total"];
const ADD = {
  set: ["name", "kind"], field: ["dataPath", "field", "title", "kind"], calc: ["dataPath", "expression"],
  total: ["dataPath", "expression"], param: ["name", "type"],
  link: ["source", "dest", "sourceExpression", "destinationExpression"], variant: ["name", "presentation"],
  group: ["field", "kind", "axis", "object"], groupFields: ["field"], selection: ["field"],
  selectionFolder: ["title", "placement"], filter: ["field", "comparisonType", "value"], filterGroup: ["groupType"],
  order: ["field", "orderType"], appearance: ["fields", "conditions", "appearance", "presentation"],
  userField: ["title", "dataPath", "detail", "total"],
};
const KINDS = { set: ["query", "object", "union"], field: ["field", "folder", "nested"], group: ["group", "table", "chart", "nested"] };
const ROLE = ["dimension", "periodNumber", "balance", "periodType", "balanceGroupName", "account", "parentDimension",
  "balanceType", "accountTypeExpression", "accountingBalanceType", "accountField", "ignoreNullValues", "required"];
const VIEW_MODES = ["Auto", "Normal", "QuickAccess", "Inaccessible"];
const USER_SETTING = ["viewMode", "userSettingID", "userSettingPresentation"];
const AREAS = ["useInGroup", "useInHierarchicalGroup", "useInOverall", "useInFieldsHeader", "useInHeader", "useInParameters",
  "useInFilter", "useInResourceFieldsHeader", "useInOverallHeader", "useInOverallResourceFieldsHeader"];

const TOKEN = /<!--[\s\S]*?-->|<\?[\s\S]*?\?>|<!\[CDATA\[([\s\S]*?)\]\]>|<(\/?)([^\s>/]+)((?:[^>"']|"[^"]*"|'[^']*')*?)(\/?)>|[^<]+/g;
const ENTITIES = { lt: "<", gt: ">", amp: "&", quot: '"', apos: "'" };
const lines = (text) => text.replace(/\r\n?/g, "\n");
const decode = (text) =>
  text.replace(/&(?:#x([\da-fA-F]+)|#(\d+)|(\w+));/g, (whole, hex, number, name) =>
    name ? (ENTITIES[name] ?? whole) : String.fromCodePoint(hex ? parseInt(hex, 16) : Number(number)));

// The part of the DOM that the core reads. Python has already checked the XML.
class Element {
  children = [];
  parts = [];
  constructor(tagName, attributes) {
    this.tagName = tagName;
    this.localName = tagName.slice(tagName.indexOf(":") + 1);
    this.source = attributes;
  }
  getAttribute(name) {
    for (const [, key, value] of this.source.matchAll(/([^\s=]+)\s*=\s*("[^"]*"|'[^']*')/g))
      if (key === name) return decode(value.slice(1, -1));
    return null;
  }
  get textContent() {
    return this.parts.map((part) => (typeof part === "string" ? part : part.textContent)).join("");
  }
}
class DOMParser {
  parseFromString(xml) {
    const open = [new Element("", "")];
    for (const [token, cdata, closing, name, attributes, empty] of xml.matchAll(TOKEN)) {
      if (closing) open.pop();
      else if (name) {
        const element = new Element(name, attributes);
        open.at(-1).children.push(element);
        open.at(-1).parts.push(element);
        if (!empty) open.push(element);
      } else if (cdata !== undefined) open.at(-1).parts.push(lines(cdata));
      else if (token[0] !== "<") open.at(-1).parts.push(decode(lines(token)));
    }
    return { documentElement: open[0].children[0] };
  }
}

let loaded;
function core() {
  if (loaded) return loaded;
  // The bundle also holds the pages of the editor, which watch a document. There is none here.
  const context = createContext({
    DOMParser, MutationObserver: class { observe() {} }, document: {}, navigator: { language: "ru" }, crypto,
  });
  runInContext("var window = globalThis", context);
  for (const filename of ["core.min.js", "query-core.js"])
    runInContext(readFileSync(new URL("web/dcs/" + filename, import.meta.url), "utf8"), context, { filename });
  return (loaded = { ...context.DcsPreview, parseSdbl: context.BslQueryBuilderCore.parseSdbl });
}

const child = (el, name) => el?.children.find((c) => c.localName === name);
const childrenOf = (el, name) => el?.children.filter((c) => c.localName === name) ?? [];

/** Every addressable part of the schema by its id. */
function open(source) {
  const { model: root, error } = core().parse(source);
  if (!root) throw Error(error);
  const entries = new Map();
  const add = (model, item, parent, top = true, list = false) =>
    entries.set(item.id, { id: item.id, item, model, parent, top, list, repeated: entries.has(item.id) });
  const walk = (model) => {
    const set = (item, parent) => {
      add(model, item, parent);
      item.fields.forEach((field) => add(model, field, item.id, false));
      item.items.forEach((inner) => set(inner, item.id));
    };
    const node = (item, parent) => {
      add(model, item, parent);
      for (const key of LISTS) {
        const id = item.id + "|" + key;
        if (model.source.owners[id]) add(model, { id }, item.id, false, true);
        item[key].forEach((row) => add(model, row, item.id, false));
      }
      item.children.forEach((inner) => node(inner, item.id));
    };
    model.sets.forEach((item) => set(item));
    for (const key of ["links", "calculated", "totals", "parameters", "templates"])
      model[key].forEach((item) => add(model, item));
    for (const item of model.nested) {
      add(model, item);
      if (item.schema) walk(item.schema);
    }
    for (const item of model.variants) {
      add(model, item);
      if (item.root) node(item.root, item.id);
    }
  };
  walk(root);
  return { root, entries };
}
function find(schema, id) {
  const entry = schema.entries.get(id);
  if (!entry) throw Error(`Нет элемента ${id}. Идентификаторы возвращает read_dcs.`);
  return entry;
}
const ownerOf = ({ model, id }) => model.source.owners[id];

// The settings of a node keep the output parameters in a list of their own.
const holder = (id, prop) => (prop === "outputParameters" && !id.includes("|") ? id + "|" + prop : id);
const parameters = (prop) => ({ model, id }) => core().parameterRows(model, holder(id, prop), prop);
const COMPLEX = {
  name: (entry) => (ownerOf(entry).kind === "set" ? child(ownerOf(entry).el, "name")?.textContent ?? null : null),
  type: (entry) => {
    const { kind } = ownerOf(entry);
    return kind === "param" || kind === "calc" || (kind === "field" && entry.item.kind === "field") ? entry.item.type : null;
  },
  value: ({ model, id }) => core().paramValueOf(model, id),
  groups: ({ model, id }) => core().totalGroups(model, id),
  orderExpression: ({ model, id }) => core().orderList(model, id),
  availableValue: ({ model, id }) => core().availableList(model, id),
  role: ({ model, id }) => core().roleOf(model, id),
  appearance: parameters("appearance"),
  inputParameters: parameters("inputParameters"),
  outputParameters: parameters("outputParameters"),
  userSetting: ({ model, id }) => core().userSettingOf(model, id),
};
/** The value of a property, null when the element does not have it. */
function valueOf(entry, prop) {
  const { model, id } = entry;
  if (!ownerOf(entry)) return null;
  const { el } = ownerOf(entry);
  const value = core().settingsValue(model, id, prop) ?? core().propertyValue(model, id, prop);
  // The core reads the raw source here, so CDATA would come with its marks.
  if (value !== null) return TEXTS.includes(prop) ? child(el, prop)?.textContent ?? value : value;
  return (Object.hasOwn(COMPLEX, prop) ? COMPLEX[prop](entry) : null) ??
    core().appearanceItemOf(model, id)?.[prop] ?? core().userFieldOf(model, id)?.[prop] ?? null;
}
// "keep" and "sig" hold the source of a value for the core.
const visible = (value) =>
  JSON.parse(JSON.stringify(value, (key, v) => (["keep", "sig", "xml"].includes(key) ? undefined : v)));

const DEFAULT_TRUE = ["use", "autoFill", "useQueryGroup", "availableAsField"];
const HIDDEN = ["line", "fields", "items", "query", "schema", "root", "children", "area", "depth", ...LISTS];
const short = (value) => (typeof value === "string" && value.length > LONG ? { length: value.length } : value);
function brief({ item }) {
  const result = {};
  for (const [key, value] of Object.entries(item)) {
    if (HIDDEN.includes(key) && typeof value !== "string") continue;
    const shown = value && typeof value === "object" && !Array.isArray(value)
      ? Object.keys(value).filter((name) => value[name]) : short(value);
    if (shown === null || shown === "" || shown?.length === 0 || shown === DEFAULT_TRUE.includes(key)) continue;
    result[key] = shown;
  }
  if (Array.isArray(item.fields)) result.fields = item.fields.length;
  if (item.query) result.queryLength = item.query.text.length;
  for (const key of LISTS) if (Array.isArray(item[key]) && item[key].length) result[key] = item[key].length;
  return result;
}

async function load(api, projectName, fqn) {
  const { prefix, kind, entry } = await findProject(api, projectName);
  const [type, name, tag, template, ...rest] = fqn.split(".");
  const common = type === "CommonTemplate" && !tag && kind !== "external";
  if (rest.length || (!common && (tag !== "Template" || !template)))
    throw Error("Укажите схему: Report.Имя.Template.ИмяМакета или CommonTemplate.Имя.");
  let base;
  if (kind === "external") {
    const [own] = (await api("document", prefix + entry)).nodes;
    if (own.kind !== type || own.name !== name)
      throw Error(`Объект не найден: ${type}.${name}. В проекте есть ${own.kind}.${own.name}.`);
    base = entry.slice(0, -4);
  } else {
    const { fileFolders } = await api("metadata", prefix + "Configuration.xml");
    if (!Object.hasOwn(fileFolders, type)) throw Error("Неизвестный вид объекта: " + type);
    base = fileFolders[type] + "/" + name;
  }
  const path = prefix + base + (common ? "" : "/Templates/" + template) + "/Ext/Template.xml";
  const doc = await api("document", path).catch((error) => {
    throw /\[(?:Errno 2|WinError [23])\]/.test(error.message) ? Error("Макет не найден: " + fqn) : error;
  });
  if (typeof doc.schema !== "string") throw Error("Макет не является схемой компоновки данных: " + fqn);
  return { path, doc };
}
function page(list, offset, limit) {
  const end = offset + limit;
  return { total: list.length, items: list.slice(offset, end), nextOffset: end < list.length ? end : null };
}
function textPage(text, offset, limit) {
  const inside = (at) => /[\uD800-\uDBFF]/.test(text[at - 1] ?? "") && /[\uDC00-\uDFFF]/.test(text[at] ?? "");
  if (inside(offset)) throw Error("Неверный offset: передайте nextOffset из прошлого ответа.");
  let end = Math.min(text.length, offset + limit);
  if (inside(end)) end++;
  return { text: text.slice(offset, end), offset, length: text.length, nextOffset: end < text.length ? end : null };
}

export async function readDcs(api, { projectName, fqn, id, prop, offset = 0, limit }) {
  const { doc } = await load(api, projectName, fqn);
  const schema = open(doc.schema);
  const head = { fqn, revision: doc.revision, editable: !!doc.support };
  const list = [...schema.entries.values()];
  if (!id) {
    if (prop) throw Error("Для prop нужен id.");
    return { ...head, sources: schema.root.sources, ...page(list.filter((e) => e.top).map(brief), offset, limit ?? ROWS) };
  }
  const entry = find(schema, id);
  if (prop) {
    const value = readable(entry, prop);
    if (typeof value === "string") return { ...head, id, prop, ...textPage(value, offset, limit ?? TEXT_PAGE) };
    return { ...head, id, prop, value: visible(value) };
  }
  const props = {};
  for (const name of PROPS) {
    const value = valueOf(entry, name);
    if (value !== null) props[name] = short(visible(value));
  }
  const inner = list.filter((e) => !e.list && (entry.list ? e.id.startsWith(id + ":") : e.parent === id));
  return { ...head, item: brief(entry), props, ...page(inner.map(brief), offset, limit ?? ROWS) };
}

function readable(entry, prop) {
  const value = PROPS.includes(prop) ? valueOf(entry, prop) : null;
  // A data set can lack the element, but still take a query.
  if (value === null && prop === "query" && entry.item.kind === "DataSetQuery") return "";
  if (value === null)
    throw Error(`У ${entry.id} нет изменяемого свойства ${prop}. Есть: ` +
      (PROPS.filter((name) => valueOf(entry, name) !== null).join(", ") || "нет") + ".");
  return value;
}
function only(value, names, what) {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw Error(`${what}: нужен объект с полями ${names.join(", ")}.`);
  const extra = Object.keys(value).filter((key) => !names.includes(key));
  if (extra.length) throw Error(`${what}: неизвестные поля ${extra.join(", ")}. Допустимы ${names.join(", ")}.`);
  return value;
}
function array(value, what) {
  if (!Array.isArray(value)) throw Error(what + ": нужен массив.");
  return value;
}
/** The core writes these elements anew. Refuse when that would lose a part it does not know. */
function known(el, names) {
  const lost = el?.children.find((c) => !names.includes(c.localName));
  if (lost) throw Error(`Правка потеряла бы неизвестный элемент ${lost.localName}. Измените это место в Конфигураторе.`);
}
function oneLanguage(el, name) {
  if (childrenOf(child(el, name), "item").length > 1)
    throw Error("Текст задан на нескольких языках. Измените его в Конфигураторе.");
}
const scalar = (value) => (typeof value === "boolean" ? (value ? "Да" : "Нет") : value == null ? "" : String(value));
const SCALARS = ["string", "number", "boolean"];
// The core skips a row without a field.
const fieldName = (field) => {
  if (typeof field !== "string" || !field.trim()) throw Error("Укажите field.");
  return field;
};
const fieldsOf = (value) => array(value, "fields").map((row) => ({ field: fieldName(row?.field ?? row) }));
const conditionsOf = (value) =>
  array(value, "conditions").map((row) => {
    const { use = true, field, comparisonType = "Equal", value: right } =
      only(row, ["use", "field", "comparisonType", "value"], "conditions");
    return { use, field: fieldName(field), comparisonType, value: scalar(right) };
  });

/** Change the listed parameters and keep the others. A null value removes a parameter. */
function mergeRows(entry, rows, value, prop) {
  const { kind, el: owner } = ownerOf(entry);
  const items = childrenOf(kind === "slist" ? owner : child(owner, prop), "item");
  const result = [...rows];
  for (const row of array(value, prop)) {
    const { parameter } = only(row, ["parameter", "value", "list", "use"], prop);
    if (typeof parameter !== "string" || !parameter) throw Error(prop + ": укажите parameter.");
    const index = result.findIndex((r) => r.parameter === parameter);
    if (row.value === null) {
      if (index < 0) throw Error("Нет параметра " + parameter);
      result.splice(index, 1);
      continue;
    }
    if (index >= 0) known(items.find((el) => child(el, "parameter")?.textContent === parameter), ["use", "parameter", "value"]);
    const next = { use: true, value: "", list: null, ...result[index], ...row };
    if (index < 0) result.push(next);
    else result[index] = next;
  }
  return result;
}

/** The operation of the core for a new value of one property. */
function setter(entry, prop, value) {
  const { id, model } = entry;
  const now = readable(entry, prop);
  const { kind, el } = ownerOf(entry);
  const simple = (core().settingsValue(model, id, prop) ?? core().propertyValue(model, id, prop)) !== null || prop === "query";
  if (simple) {
    const allowed = typeof now === "boolean" ? ["boolean"] : TEXTS.includes(prop) ? ["string"] : SCALARS;
    if (!allowed.includes(typeof value))
      throw Error(`${prop}: нужно ${typeof now === "boolean" ? "true или false" : "строковое значение"}.`);
    return { op: "set", id, prop, value: typeof value === "string" || typeof now === "boolean" ? value : scalar(value) };
  }
  if (["name", "type"].includes(prop) && typeof value !== "string") throw Error(prop + ": нужна строка.");
  switch (prop) {
    case "name": return { op: "renameSet", id, name: value };
    case "type": return { op: "type", id, text: value };
    case "groups": return { op: "groups", id, groups: array(value, prop) };
    case "orderExpression":
      childrenOf(el, prop).forEach((c) => known(c, ["expression", "orderType", "autoOrder"]));
      return { op: "order", id, list: array(value, prop).map((row) => {
        const { orderType = "Asc", ...rest } = only(row, ["expression", "orderType", "autoOrder"], prop);
        if (!["Asc", "Desc"].includes(orderType)) throw Error("orderType: Asc или Desc.");
        return { ...rest, orderType };
      }) };
    case "availableValue": {
      childrenOf(el, prop).forEach((c) => known(c, ["value", "presentation"]));
      return { op: "available", id, list: array(value, prop).map((row) => {
        const next = only(row, ["value", "presentation"], prop), text = scalar(next.value);
        const same = now.find((v) => v.value === text);
        if (!same && /Ссылка/.test(entry.item.type)) throw Error("Значение ссылочного типа добавьте в Конфигураторе.");
        const presentation = next.presentation ?? same?.presentation;
        // The core drops the other languages of a changed text.
        if (same && presentation !== same.presentation) oneLanguage(childrenOf(el, prop)[now.indexOf(same)], "presentation");
        return { value: text, presentation, keep: same?.keep };
      }) };
    }
    case "role": {
      known(child(el, "role"), ROLE);
      return { op: "role", id, role: { ...now, ...only(value, ROLE, prop) } };
    }
    case "appearance": case "inputParameters": case "outputParameters":
      return { op: "parameters", id: holder(id, prop), list: prop, rows: mergeRows(entry, now, value, prop) };
    case "userSetting": {
      const next = only(value, ["include", "viewMode", "presentation"], prop);
      if (next.viewMode !== undefined && !VIEW_MODES.includes(next.viewMode)) throw Error("viewMode: " + VIEW_MODES.join(", ") + ".");
      if (next.presentation !== undefined && next.presentation !== now.presentation) oneLanguage(el, "userSettingPresentation");
      return { op: "userSetting", id, data: { ...now, ...next } };
    }
    case "value": {
      if (now.kind !== "values")
        return { op: "paramValue", id, data: { ...now, ...only(value, ["variant", "start", "end", "date"], prop) } };
      const values = Array.isArray(value) ? value : [value];
      if (values.some((v) => v !== null && !SCALARS.includes(typeof v))) throw Error("value: нужно значение или массив значений.");
      return { op: "paramValue", id, data: { ...now, values: values.map((v, i) => {
        const text = scalar(v);
        return now.values[i]?.value === text ? now.values[i] : { value: text };
      }) } };
    }
  }
  if (kind === "sitem" && ["fields", "conditions", "areas", "presentation"].includes(prop)) {
    const item = core().appearanceItemOf(model, id);
    known(el, ["use", "selection", "filter", "appearance", "presentation", ...USER_SETTING, ...AREAS]);
    if (prop === "fields") childrenOf(child(el, "selection"), "item").forEach((c) => known(c, ["field"]));
    if (prop === "presentation") oneLanguage(el, prop);
    if (prop === "conditions") {
      if (!item.flat) throw Error("Отбор содержит группы. Измените его в Конфигураторе.");
      known(child(el, "filter"), ["item"]);
      childrenOf(child(el, "filter"), "item").forEach((c) => known(c, ["use", "left", "comparisonType", "right"]));
    }
    const next = prop === "fields" ? fieldsOf(value) : prop === "conditions" ? conditionsOf(value)
      : prop === "areas" ? { ...now, ...only(value, AREAS, prop) } : scalar(value);
    return { op: "appearanceItem", id, data: { ...item, [prop]: next } };
  }
  if (typeof value !== "string") throw Error(prop + ": нужна строка.");
  known(el, ["dataPath", "lwsTitle", "detailExpression", "detailExpressionPresentation", "totalExpression",
    "totalExpressionPresentation", "cases"]);
  if (prop === "title") oneLanguage(el, "lwsTitle");
  return { op: "userField", id, data: { ...core().userFieldOf(model, id), [prop]: value } };
}

function adder({ what, id: target, value = {} }) {
  if (!Object.hasOwn(ADD, what)) throw Error("what: " + Object.keys(ADD).join(", ") + ".");
  const values = { ...only(value, ADD[what], "value") };
  if (values.kind !== undefined && !KINDS[what].includes(values.kind)) throw Error("kind: " + KINDS[what].join(", ") + ".");
  if (what !== "appearance" && what !== "userField") {
    if (what === "filter") values.value = scalar(values.value);
    return { op: "add", what, target, values };
  }
  const list = what === "appearance" ? "|appearance" : "|userFields";
  if (!target?.endsWith(list)) throw Error(`Для ${what} укажите id списка: узел${list}.`);
  if (what === "userField") return { op: "userField", id: target, data: { kind: "expression", ...values } };
  const { fields = [], conditions = [], appearance = [], presentation = "" } = values;
  return { op: "appearanceItem", id: target, data: {
    use: true, flat: true, fields: fieldsOf(fields), conditions: conditionsOf(conditions), presentation,
    appearance: array(appearance, "appearance").map((row) =>
      ({ use: true, value: "", list: null, ...only(row, ["parameter", "value", "list", "use"], "appearance") })),
  } };
}

// The core replaces an unknown word with its default. Compare the written value instead of repeating its lists.
function confirm(schema, id, prop, wanted) {
  const entry = find(schema, id);
  const fail = (name, value) => { throw Error(`Недопустимое значение ${name}: ${JSON.stringify(value)}.`); };
  if (TEXTS.includes(prop) && wanted.trim() && valueOf(entry, prop) !== wanted) throw Error("Текст записался бы не полностью: " + prop);
  if (prop === "role") {
    const role = valueOf(entry, prop);
    for (const [key, value] of Object.entries(wanted))
      if (value !== false && value !== "" && value != null && String(role[key] ?? "") !== String(value))
        throw Error(`Роль не сохранит ${key}: ${JSON.stringify(value)}. Исправьте его или очистите пустой строкой.`);
  }
  if (["appearance", "inputParameters", "outputParameters"].includes(prop)) {
    const rows = valueOf(entry, prop);
    for (const { parameter, value } of wanted) {
      const row = rows.find((r) => r.parameter === parameter);
      if (typeof row?.value === "boolean" && value !== undefined && row.value !== value) fail(parameter, value);
    }
  }
  if (prop === "conditions")
    valueOf(entry, prop).forEach((row, i) => row.comparisonType === wanted[i].comparisonType || fail("comparisonType", wanted[i].comparisonType));
}

/** Line ends as in XML. A character that XML cannot hold is refused before anything is written. */
const clean = (operation) =>
  JSON.parse(JSON.stringify(operation, (key, value) => {
    if (typeof value !== "string") return value;
    if (!value.isWellFormed() || /[\0-\x08\x0B\x0C\x0E-\x1F\uFFFE\uFFFF]/.test(value)) throw Error("В тексте есть символ, недопустимый в XML.");
    return lines(value);
  }));

function apply(source, operation) {
  const { op, id, what, prop, value } = clean(operation);
  const schema = open(source);
  let entry = id && find(schema, id);
  if (entry?.repeated) throw Error(`Элемент ${id} встречается в схеме несколько раз, правка по нему невозможна.`);
  if (!entry && op !== "add") throw Error("Укажите id.");
  let model = entry?.model ?? schema.root, request;
  if (op === "set") {
    request = setter(entry, prop, value);
  } else if (op === "add") {
    if (entry && ownerOf(entry)?.kind === "nested") {
      if (!entry.item.schema) throw Error("У вложенной схемы нет содержимого.");
      model = entry.item.schema;
      entry = undefined;
    }
    request = adder({ what, id: entry?.id, value });
  } else if (op === "move") {
    if (!["up", "down"].includes(value)) throw Error("Для move передайте value: up или down.");
    request = { op, id, dir: value === "up" ? -1 : 1 };
  } else request = { op, id };

  const edit = op === "autofill" ? core().autoFillEdit(model, id, { removeMissing: value === true }) : core().schemaEdit(model, request);
  if (edit?.error) throw Error(edit.error);
  if (!edit && op === "autofill")
    throw Error("Поля заполняются у набора с запросом, который разбирает ядро, и с включённым autoFillFields.");
  if (!edit && op === "move") throw Error("Дальше двигать некуда.");
  if (!edit && op !== "set") throw Error(`Операция ${op} ${what ?? ""} неприменима к ${id ?? "схеме"}.`);
  const answer = {};
  if (op === "autofill") {
    const { added, removed, absent, parameters: created = [] } = edit;
    Object.assign(answer, { autofill: { id, added, removed, absent, parameters: created } });
  }
  const wanted = request.role ?? (prop === "conditions" ? conditionsOf(value) : value);
  // No edit of a property means that its value is the same.
  if (!edit || edit.none) {
    if (op === "set") confirm(schema, id, prop, wanted);
    return { source, id, ...answer };
  }

  const next = source.slice(0, edit.start) + edit.text + source.slice(edit.end);
  let newId = op === "remove" ? null : (edit.id ?? id);
  if (op === "set" && ((prop === "dataPath" && entry.id.startsWith("field:")) || (prop === "name" && entry.id.startsWith("nested:"))))
    newId = id.slice(0, id.length - valueOf(entry, prop).length) + value.trim();
  const changed = open(next);
  if (newId) {
    if (op === "set") confirm(changed, newId, prop, wanted);
    else if (what === "appearance") {
      confirm(changed, newId, "conditions", request.data.conditions);
      confirm(changed, newId, "appearance", request.data.appearance);
    } else if (op === "add")
      for (const key of ["comparisonType", "orderType", "placement", "groupType"]) {
        const word = request.values?.[key];
        if (word !== undefined && valueOf(find(changed, newId), what === "filterGroup" ? "filterGroup" : key) !== word)
          throw Error(`Недопустимое значение ${key}: ${JSON.stringify(word)}.`);
      }
  }
  return { source: next, id: newId, ...answer };
}

const queriesOf = ({ entries }) =>
  [...entries.values()].filter((e) => e.item.kind === "DataSetQuery").map((e) => ({ id: e.id, text: valueOf(e, "query") ?? "" }));
/** Syntax by the grammar of the query builder. Tables and fields are not checked. */
function checkQuery({ id, text }) {
  if (!text.trim()) return { id, syntax: "empty" };
  try {
    core().parseSdbl(text);
    return { id, syntax: "ok" };
  } catch (error) {
    // These words of the platform are not in the grammar.
    if (!error.sdblParse || /ДОБАВИТЬ|УНИКАЛЬНО|ГРУППИРУЮЩИМ/iu.test(text))
      return { id, syntax: "unknown", message: "Ядро не смогло разобрать этот запрос. Проверьте его в 1С." };
    return { id, syntax: "error", message: error.message, line: error.sdblLine, column: error.sdblColumn };
  }
}

export async function editDcs(api, { projectName, fqn, revision, operations }) {
  const { path, doc } = await load(api, projectName, fqn);
  if (doc.revision !== revision)
    throw Error("Схема изменена на диске, правка не записана. Прочитайте схему заново и повторите с новой revision.");
  // The refusal of the reader names the reason.
  if (!doc.support) await api("save", path, { revision, changes: { schema: doc.schema } });
  let source = doc.schema;
  const ids = [], autofill = [];
  operations.forEach((operation, i) => {
    try {
      const result = apply(source, operation);
      source = result.source;
      ids.push(result.id);
      if (result.autofill) autofill.push(result.autofill);
    } catch (error) {
      throw Error(`Ничего не записано. Операция ${i + 1} (${operation.op}): ${error.message}`);
    }
  });
  const before = new Set(queriesOf(open(doc.schema)).map((q) => q.text));
  const queries = queriesOf(open(source)).filter((q) => !before.has(q.text)).map(checkQuery);
  const saved = source === doc.schema ? doc : await api("save", path, { revision, changes: { schema: source } });
  return { fqn, revision: saved.revision, changed: saved !== doc, ids,
    ...(queries.length && { queries }), ...(autofill.length && { autofill }) };
}
