// Data composition schemas for MCP. The core of the schema editor makes the edits: each one replaces a range
// of the source text, so the rest keeps its bytes. It stays free of the SDK, so tests run it with Node.js alone.
import { readFileSync } from "node:fs";
import { isDeepStrictEqual } from "node:util";
import { createContext, runInContext } from "node:vm";
import { findProject } from "./mcpCheck.mjs";
import {
  lines,
  DOMParser,
  piece,
  forget,
  print,
  missing,
  compare,
  child,
  childrenOf,
  kindOf,
  only,
  fieldName,
  TEXT,
  known,
  local,
  escaped,
  typeOf,
  valueLines,
  join,
  writes,
  valueFrom,
  valuesFrom,
  incomplete,
  textFrom,
  textValue,
  typeLines,
  typeFrom,
  fits,
  comparisonLines,
  comparisonFrom,
  row,
} from "./mcpDcsXml.mjs";

const ROWS = 100;
const TEXT_PAGE = 20000;
const LONG = 300;
const LISTS = ["groupFields", "selection", "filter", "order", "appearance", "outputParameters", "dataParameters", "userFields"];
const TEXTS = [
  "query",
  "expression",
  "presentationExpression",
  "sourceExpression",
  "destinationExpression",
  "startExpression",
  "linkConditionExpression",
];
const RESTRICTIONS = ["field", "condition", "group", "order"];
const PROPS = [
  ...TEXTS,
  "name",
  "title",
  "presentation",
  "dataPath",
  "field",
  "objectName",
  "type",
  "value",
  "use",
  "autoFillFields",
  "useQueryGroupIfPossible",
  ...RESTRICTIONS.map((key) => "restrict." + key),
  ...RESTRICTIONS.map((key) => "attrRestrict." + key),
  "role",
  "orderExpression",
  "availableValue",
  "appearance",
  "inputParameters",
  "outputParameters",
  "useRestriction",
  "availableAsField",
  "denyIncompleteValues",
  "groups",
  "sourceDataSet",
  "destinationDataSet",
  "parameter",
  "parameterListAllowed",
  "required",
  "orderType",
  "comparisonType",
  "right",
  "groupType",
  "filterGroup",
  "placement",
  "periodAdditionType",
  "periodAdditionBegin",
  "periodAdditionEnd",
  "userSetting",
  "fields",
  "conditions",
  "areas",
  "detail",
  "total",
];
const ADD = {
  set: ["name", "kind"],
  field: ["dataPath", "field", "title", "kind"],
  calc: ["dataPath", "expression"],
  total: ["dataPath", "expression"],
  param: ["name", "type"],
  link: ["source", "dest", "sourceExpression", "destinationExpression"],
  variant: ["name", "presentation"],
  group: ["field", "kind", "axis", "object"],
  groupFields: ["field"],
  selection: ["field"],
  selectionFolder: ["title", "placement"],
  filter: ["field", "comparisonType", "value"],
  filterGroup: ["groupType"],
  order: ["field", "orderType"],
  appearance: ["fields", "conditions", "appearance", "presentation"],
  userField: ["title", "dataPath", "detail", "total"],
};
const KINDS = {
  set: ["query", "object", "union"],
  field: ["field", "folder", "nested"],
  group: ["group", "table", "chart", "nested"],
};
const ROLE = [
  "dimension",
  "periodNumber",
  "balance",
  "periodType",
  "balanceGroupName",
  "account",
  "parentDimension",
  "balanceType",
  "accountTypeExpression",
  "accountingBalanceType",
  "accountField",
  "ignoreNullValues",
  "required",
];
// A kind that is not here takes every property that the core knows for it.
const ONLY = {
  DataSetObject: ["name", "objectName"],
  DataSetUnion: ["name"],
  DataSetFieldFolder: ["dataPath", "title", ...RESTRICTIONS.map((key) => "restrict." + key)],
  DataSetFieldNestedDataSet: ["dataPath", "field", "title"],
  StructureItemNestedObject: ["userSetting"],
};
// The order in which 1C writes a link. The core has another one.
const LINK = [
  "sourceDataSet",
  "destinationDataSet",
  "sourceExpression",
  "destinationExpression",
  "parameter",
  "parameterListAllowed",
  "linkConditionExpression",
  "startExpression",
  "required",
];
const VIEW_MODES = ["Auto", "Normal", "QuickAccess", "Inaccessible"];
const USER_SETTING = ["viewMode", "userSettingID", "userSettingPresentation"];
const AREAS = [
  "useInGroup",
  "useInHierarchicalGroup",
  "useInOverall",
  "useInFieldsHeader",
  "useInHeader",
  "useInParameters",
  "useInFilter",
  "useInResourceFieldsHeader",
  "useInOverallHeader",
  "useInOverallResourceFieldsHeader",
];

let loaded;
function core() {
  if (loaded) return loaded;
  // The bundle also holds the pages of the editor, which watch a document. There is none here.
  const context = createContext({
    DOMParser,
    MutationObserver: class {
      observe() {}
    },
    document: {},
    navigator: { language: "ru" },
    crypto,
  });
  runInContext("var window = globalThis", context);
  for (const filename of ["core.min.js", "query-core.js"])
    runInContext(readFileSync(new URL("web/dcs/" + filename, import.meta.url), "utf8"), context, { filename });
  return (loaded = { ...context.DcsPreview, parseSdbl: context.BslQueryBuilderCore.parseSdbl });
}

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
  return { source, root, entries };
}
const rootOf = ({ root }) => Object.values(root.source.owners).find((owner) => owner.kind === "schema").el;
function find(schema, id) {
  const entry = schema.entries.get(id);
  if (!entry) throw Error(`Нет элемента ${id}. Идентификаторы возвращает read_dcs.`);
  return entry;
}
const ownerOf = ({ model, id }) => model.source.owners[id];

// The settings of a node keep the output parameters in a list of their own.
const holder = (id, prop) => (prop === "outputParameters" && !id.includes("|") ? id + "|" + prop : id);
const PARAMETER_LISTS = ["appearance", "inputParameters", "outputParameters"];
/** The item that the core writes for a parameter by its catalog of types, or the reason why it cannot. */
function itemByCatalog({ model, id }, prop, { use = true, parameter, value = "", list = null }) {
  const owner = ownerOf({ model, id: holder(id, prop) });
  const edit = core().schemaEdit(model, {
    op: "parameters",
    id: holder(id, prop),
    list: prop,
    rows: [{ use, parameter, value: typeof value === "number" ? String(value) : value, list }],
  });
  if (!edit || edit.error) return { error: edit?.error ?? "Параметр не записывается: " + parameter };
  const find = (el) =>
    el.localName === "item" && child(el, "parameter")?.textContent === parameter ? el : el.children.map(find).find(Boolean);
  return { item: find(piece(edit.text, owner.el ?? owner.parent)) };
}
/** Rows of a parameter list: the answer, the row of the core and the element. */
function parameterRows(entry, prop) {
  const { model, id } = entry,
    { kind, el } = ownerOf(entry);
  const rows = core().parameterRows(model, holder(id, prop), prop);
  if (!rows) return undefined;
  const items = childrenOf(kind === "slist" ? el : child(el, prop), "item");
  return rows.map((source, i) => {
    const valueEl = child(items[i], "value"),
      value = valueEl && valueFrom(valueEl);
    const result = { use: source.use, parameter: source.parameter };
    if (value === null || typeof value !== "object") Object.assign(result, valueEl && { value });
    else {
      const { item } = itemByCatalog(entry, prop, source);
      if (item && print(child(item, "value")) === print(valueEl))
        Object.assign(result, source.list ? { list: source.list } : { value: source.value });
      else result.value = value;
    }
    return {
      source,
      el: items[i],
      result: incomplete(result.value) ? { ...result, incomplete: true } : row(items[i], ["use", "parameter", "value"], result),
    };
  });
}
const parameters = (prop) => (entry) => parameterRows(entry, prop)?.map(({ result }) => result);
const isComparison = (el) => kindOf(el) === "FilterItemComparison";
/** 1C leaves out QuickAccess of a filter item. For other elements the default is not known, so it is not named. */
function userSetting({ el }, { model, id }) {
  const setting = core().userSettingOf(model, id);
  if (!setting) return undefined;
  const viewMode = child(el, "viewMode")?.textContent ?? (isComparison(el) ? "QuickAccess" : undefined);
  return { include: setting.include, ...(viewMode && { viewMode }), presentation: setting.presentation };
}
/** Properties that the core reads or writes with losses are read here from the elements. */
const COMPLEX = {
  name: ({ kind, el }) => (kind === "set" ? child(el, "name")?.textContent : undefined),
  type: ({ kind, el }, { item }) =>
    kind === "param" || kind === "calc" || (kind === "field" && item.kind === "field")
      ? typeFrom(child(el, "valueType"))
      : undefined,
  value: ({ kind, el }) =>
    kind === "param" || kindOf(el) === "SettingsParameterValue" ? valuesFrom(childrenOf(el, "value")) : undefined,
  right: ({ el }) => (isComparison(el) ? valuesFrom(childrenOf(el, "right")) : undefined),
  periodAdditionBegin: ({ el }) => child(el, "periodAdditionBegin") && valueFrom(child(el, "periodAdditionBegin")),
  periodAdditionEnd: ({ el }) => child(el, "periodAdditionEnd") && valueFrom(child(el, "periodAdditionEnd")),
  groups: (_, { model, id }) => core().totalGroups(model, id) ?? undefined,
  orderExpression: (_, { model, id }) => core().orderList(model, id) ?? undefined,
  availableValue: ({ el }, { model, id }) =>
    core().availableList(model, id)
      ? childrenOf(el, "availableValue").map((c) =>
          row(c, ["value", "presentation"], {
            value: valuesFrom(childrenOf(c, "value")),
            ...(child(c, "presentation") && { presentation: textFrom(child(c, "presentation")) }),
          }),
        )
      : undefined,
  role: (_, { model, id }) => core().roleOf(model, id) ?? undefined,
  appearance: (_, entry) => parameters("appearance")(entry),
  inputParameters: (_, entry) => parameters("inputParameters")(entry),
  outputParameters: (_, entry) => parameters("outputParameters")(entry),
  userSetting,
  // The core takes a missing element for false, and 1C for true.
  required: ({ kind, el }) => (kind === "link" ? child(el, "required")?.textContent.trim() !== "false" : undefined),
  fields: ({ el, list }) =>
    list === "appearance"
      ? childrenOf(child(el, "selection"), "item").map((c) => row(c, ["field"], { field: child(c, "field")?.textContent ?? "" }))
      : undefined,
  conditions: ({ el, list }) =>
    list === "appearance"
      ? childrenOf(child(el, "filter"), "item").map((c) =>
          isComparison(c) ? comparisonFrom(c) : { type: kindOf(c), incomplete: true },
        )
      : undefined,
};
/** The value of a property, undefined when the element does not have it. */
function valueOf(entry, prop) {
  const { model, id } = entry,
    owner = ownerOf(entry);
  if (!owner) return undefined;
  const allowed = ONLY[kindOf(owner.el)];
  if (allowed && !allowed.includes(prop)) return undefined;
  const complex = Object.hasOwn(COMPLEX, prop) ? COMPLEX[prop](owner, entry) : undefined;
  if (complex !== undefined) return complex;
  const value = core().settingsValue(model, id, prop) ?? core().propertyValue(model, id, prop);
  // The core reads the raw source here, so CDATA would come with its marks.
  if (value !== null) return TEXTS.includes(prop) ? (child(owner.el, prop)?.textContent ?? value) : value;
  return core().appearanceItemOf(model, id)?.[prop] ?? core().userFieldOf(model, id)?.[prop] ?? undefined;
}
const DEFAULT_TRUE = ["use", "autoFill", "useQueryGroup", "availableAsField"];
const HIDDEN = ["line", "fields", "items", "query", "schema", "root", "children", "area", "depth", ...LISTS];
const short = (value) => (typeof value === "string" && value.length > LONG ? { length: value.length } : value);
function brief(entry) {
  const { item } = entry,
    result = {};
  for (const [key, value] of Object.entries(item)) {
    if (key === "simpleValue" || (HIDDEN.includes(key) && typeof value !== "string")) continue;
    // The core shortens a type and a value for the eye.
    const exact =
      key === "type" ? valueOf(entry, key) : key === "value" ? (valueOf(entry, "right") ?? valueOf(entry, key)) : undefined;
    const shown =
      exact !== undefined
        ? short(exact)
        : value && typeof value === "object" && !Array.isArray(value)
          ? Object.keys(value).filter((name) => value[name])
          : short(value);
    if (shown === null || shown === "" || shown?.length === 0 || shown === DEFAULT_TRUE.includes(key)) continue;
    result[key] = shown;
  }
  if (item.required !== undefined) result.required = valueOf(entry, "required");
  if (Array.isArray(item.fields)) result.fields = item.fields.length;
  if (item.query) result.queryLength = item.query.text.length;
  for (const key of LISTS) if (Array.isArray(item[key]) && item[key].length) result[key] = item[key].length;
  return result;
}
/** Languages that a property given as a string does not show. */
function otherLanguages(entry) {
  const names = { title: "title", lwsTitle: "title", presentation: "presentation", userSettingPresentation: "userSetting" },
    result = {};
  for (const c of ownerOf(entry)?.el?.children ?? []) {
    const languages = foreign([c]).map((el) => child(el, "lang")?.textContent);
    if (Object.hasOwn(names, c.localName) && languages.length) result[names[c.localName]] = languages;
  }
  return Object.keys(result).length ? { otherLanguages: result } : {};
}
const foreign = (list) =>
  list.flatMap((el) => childrenOf(el, "item")).filter((el) => (child(el, "lang")?.textContent ?? "ru") !== "ru");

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
  forget();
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
    if (typeof value === "string" && !["value", "right"].includes(prop))
      return { ...head, id, prop, ...textPage(value, offset, limit ?? TEXT_PAGE) };
    return { ...head, id, prop, value };
  }
  const props = {};
  for (const name of PROPS) {
    const value = valueOf(entry, name);
    if (value !== undefined) props[name] = short(value);
  }
  const inner = list.filter((e) => !e.list && (entry.list ? e.id.startsWith(id + ":") : e.parent === id));
  return { ...head, item: brief(entry), props, ...otherLanguages(entry), ...page(inner.map(brief), offset, limit ?? ROWS) };
}

function readable(entry, prop) {
  const value = PROPS.includes(prop) ? valueOf(entry, prop) : undefined;
  // A data set can lack the element, but still take a query.
  if (value === undefined && prop === "query" && entry.item.kind === "DataSetQuery") return "";
  if (value === undefined)
    throw Error(
      `У ${entry.id} нет изменяемого свойства ${prop}. Есть: ` +
        (PROPS.filter((name) => valueOf(entry, name) !== undefined).join(", ") || "нет") +
        ".",
    );
  return value;
}
function array(value, what) {
  if (!Array.isArray(value)) throw Error(what + ": нужен массив.");
  return value;
}
const LOST =
  "Значение прочитано не полностью (incomplete): его можно оставить как есть, но не изменить. Измените это место в Конфигураторе.";

// Edits of the source. An edit is a range and the text for it.
const indentAt = (source, at) => /[ \t]*$/.exec(source.slice(Math.max(0, at - 200), at))[0];
function replace(schema, el, rows) {
  const { pos, eol } = schema.root.source,
    { start, close } = pos.rec(el);
  return { start, end: close, text: join(rows, indentAt(schema.source, start), eol) };
}
function erase(schema, el) {
  const { start, close } = schema.root.source.pos.rec(el);
  return { start: schema.source.slice(0, start).trimEnd().length, end: close, text: "" };
}
/** One edit for several places. */
function together(schema, edits) {
  const sorted = [...edits].sort((a, b) => a.start - b.start),
    start = sorted[0].start;
  let text = "",
    at = start;
  for (const edit of sorted) {
    text += schema.source.slice(at, edit.start) + edit.text;
    at = edit.end;
  }
  return { start, end: at, text };
}
const sourceOf = (schema, el) => {
  const { start, close } = schema.root.source.pos.rec(el);
  return schema.source.slice(start, close);
};
/** Rows of a list: a row that stays keeps its source, a row that was not read completely cannot change or leave. */
function keepRows(schema, elements, now, wanted, make) {
  const left = now.map((value, i) => ({ value, el: elements[i] }));
  const result = wanted.map((value) => {
    const same = left.findIndex((old) => isDeepStrictEqual(old.value, value));
    if (same >= 0) return [[0, sourceOf(schema, left.splice(same, 1)[0].el)]];
    if (value?.incomplete) throw Error(LOST);
    return make(value);
  });
  if (left.some(({ value }) => value?.incomplete)) throw Error(LOST);
  return result;
}
const nested = (rows) => rows.map(([depth, text]) => [depth + 1, text]);
const lone = (value) => (Array.isArray(value) && value.length === 1 ? value[0] : value);

/** Rows for the core: it writes a row whose "sig" is right with the given source. */
function parameterEdit(schema, entry, prop, value) {
  const { model, id } = entry,
    { el } = ownerOf(entry);
  const rows = parameterRows(entry, prop);
  for (const given of array(value, prop)) {
    const { parameter, list } = only(given, ["parameter", "value", "list", "use", "incomplete"], prop);
    if (typeof parameter !== "string" || !parameter) throw Error(prop + ": укажите parameter.");
    const index = rows.findIndex(({ source }) => source.parameter === parameter),
      old = rows[index]?.result;
    if (given.value === null) {
      if (index < 0) throw Error("Нет параметра " + parameter);
      rows.splice(index, 1);
      continue;
    }
    const use = given.use ?? old?.use ?? true,
      next = { source: { ...rows[index]?.source, use } };
    const same = old && covers({ ...given, use: undefined }, old);
    if (!same) {
      if (old?.incomplete || given.incomplete) throw Error(`${parameter}: ${LOST}`);
      if (given.value === undefined && !list) throw Error(`${parameter}: укажите value.`);
      const languages = old?.value?.type === TEXT && Object.keys(old.value.value ?? {}).some((key) => key !== "ru");
      if (languages && typeof given.value === "string")
        throw Error(
          `${parameter}: текст задан на нескольких языках. Передайте value целиком: {"type":"${TEXT}","value":{"ru":"…","en":"…"}}.`,
        );
      if (list || typeof given.value !== "object") {
        const { item, error } = itemByCatalog(entry, prop, given);
        const typed = (c) => c && known(child(c, "value")?.getAttribute("xsi:type"), c.scope),
          type = typed(rows[index]?.el);
        if (item && (!type || list || typed(item) === type))
          next.source = {
            use,
            parameter,
            value: typeof given.value === "number" ? String(given.value) : (given.value ?? ""),
            list: list ?? null,
          };
        else if (type ? type === typeOf(given.value) : typeof given.value !== "string" && !list) next.own = given.value;
        else
          throw Error(
            type
              ? `${parameter}: сейчас значение типа ${type}. Передайте его в том же виде или с type.`
              : error + `. Укажите тип: {"type":"…","value":"…"}.`,
          );
      } else next.own = given.value;
      if (next.own !== undefined) {
        const { scope, depth } = el ?? ownerOf(entry).parent,
          place = { scope, depth: depth + 2 };
        const tag = local("dcscor:item", place)[0],
          prefix = tag.slice(0, -4);
        const type = prop === "inputParameters" ? "" : ` xsi:type="${local("dcsset:SettingsParameterValue", place)[0]}"`;
        const xml = join(
          [
            [0, `<${tag}${type}>`],
            ...(use ? [] : [[1, `<${prefix}use>false</${prefix}use>`]]),
            [1, `<${prefix}parameter>${escaped(parameter)}</${prefix}parameter>`],
            ...nested(valueLines(prefix + "value", next.own, place)),
            [0, `</${tag}>`],
          ],
          "\t".repeat(depth + 1),
          schema.root.source.eol,
        );
        next.source = { use, parameter, value: "", list: null, keep: { xml, sig: JSON.stringify([use, parameter, "", null]) } };
      }
    }
    if (index < 0) rows.push({ ...next, result: {} });
    else rows[index] = { ...rows[index], ...next };
  }
  return core().schemaEdit(model, { op: "parameters", id: holder(id, prop), list: prop, rows: rows.map(({ source }) => source) });
}

/** The edit for a property of a link that the core would remove, or put in another place than 1C does. */
function linkEdit(schema, { el }, prop, value) {
  const old = child(el, prop);
  if (prop === "parameterListAllowed" && value && !child(el, "parameter")?.textContent.trim())
    throw Error("Сначала задайте parameter: без него 1С не сохранит parameterListAllowed.");
  if (prop === "required" ? value : typeof value === "string" && !value.trim()) {
    const gone = [old, prop === "parameter" && child(el, "parameterListAllowed")].filter(Boolean);
    return gone.length ? together(schema, gone.map((c) => erase(schema, c))) : null;
  }
  const tag = el.tagName.replace(/[^:]+$/, prop),
    rows = [[0, `<${tag}>${escaped(String(value))}</${tag}>`]];
  if (old) return replace(schema, old, rows);
  const { pos, eol } = schema.root.source,
    earlier = LINK.slice(0, LINK.indexOf(prop));
  const { start, close } = pos.rec(el.children.filter((c) => earlier.includes(c.localName)).at(-1) ?? el.children[0]);
  const indent = indentAt(schema.source, start);
  return { start: close, end: close, text: eol + indent + join(rows, indent, eol) };
}

/** The edit for a new value of one property. */
function setter(schema, entry, prop, value) {
  const { id, model } = entry,
    now = readable(entry, prop),
    { kind, el, list } = ownerOf(entry);
  const edit = (op, data) => core().schemaEdit(model, { op, id, ...data });
  if (PARAMETER_LISTS.includes(prop)) return parameterEdit(schema, entry, prop, value);
  switch (prop) {
    case "type": {
      if (typeof value !== "string") throw Error("type: нужна строка.");
      if (now.incomplete) throw Error(`Тип ${now.type}: ${LOST}`);
      const old = child(el, "valueType"),
        values = kind === "param" ? childrenOf(el, "value") : [];
      const rows = value.trim() ? typeLines(value, el) : [];
      if (typeFromLines(rows, el) === now) return null;
      if (childrenOf(el, "availableValue").length)
        throw Error("Доступные значения заданы для прежнего типа. Сначала передайте availableValue: [].");
      const clear = values.map((c, i) => (i ? erase(schema, c) : replace(schema, c, [[0, '<value xsi:nil="true"/>']])));
      if (old) return together(schema, [rows.length ? replace(schema, old, rows) : erase(schema, old), ...clear]);
      if (values.length > 1) throw Error("Сначала очистите value: у параметра несколько значений.");
      // The core knows the place of a new element.
      const added = edit("type", { text: "Булево" });
      return {
        ...added,
        text: added.text.replace(
          /([ \t]*)<valueType>[\s\S]*<\/valueType>/,
          (_, indent) => indent + join(rows, indent, schema.root.source.eol),
        ),
      };
    }
    case "right": {
      const old = childrenOf(el, "right"),
        place = child(el, "comparisonType");
      const rows = keepRows(schema, old, [now].flat(), [value].flat(), (v) =>
        valueLines(old[0]?.tagName ?? place.tagName.replace("comparisonType", "right"), v, el),
      ).flat();
      const indent = indentAt(schema.source, schema.root.source.pos.rec(place).start),
        { eol } = schema.root.source;
      const text = rows.map(([depth, line]) => eol + indent + join([[depth, line]], "", eol)).join(""),
        at = schema.root.source.pos.rec(place).close;
      if (!old.length) return text ? { start: at, end: at, text } : null;
      return together(schema, [{ ...erase(schema, old[0]), text }, ...old.slice(1).map((c) => erase(schema, c))]);
    }
    case "value": {
      const old = childrenOf(el, "value"),
        wanted = [value].flat(),
        settings = core().paramValueOf(model, id);
      const values = [now].flat();
      if (!settings) {
        if (old.length !== 1 || wanted.length !== 1) throw Error("value: нужно одно значение.");
        if (incomplete(now)) throw Error(LOST);
        if (now !== null && typeof wanted[0] !== "object" && typeOf(wanted[0]) !== typeOf(now))
          throw Error(`value: сейчас значение типа ${typeOf(now)}. Передайте его в том же виде.`);
        return replace(schema, old[0], valueLines(old[0].tagName, wanted[0], el));
      }
      const name = kind === "param" ? null : child(el, "parameter")?.textContent;
      const parameter =
        name === null ? entry : [...schema.entries.values()].find((e) => ownerOf(e)?.kind === "param" && e.item.name === name);
      const typeEl = parameter && child(ownerOf(parameter).el, "valueType"),
        { eol } = schema.root.source;
      const indent = el.children[0] ? indentAt(schema.source, schema.root.source.pos.rec(el.children[0]).start) : "";
      const tag = old[0]?.tagName ?? el.children[0].tagName.replace(/[^:]+$/, "value");
      const rows = keepRows(schema, old, values, wanted, (v) => (fits(v, typeEl), valueLines(tag, v, el)));
      // The core puts a value without its own text as it is given.
      return edit("paramValue", {
        data: { kind: "values", variant: "own", values: rows.map((r) => ({ value: null, xml: join(r, indent, eol) })) },
      });
    }
    case "periodAdditionBegin":
    case "periodAdditionEnd":
      if (incomplete(now)) throw Error(LOST);
      return replace(schema, child(el, prop), valueLines(child(el, prop).tagName, value, el));
    case "groups":
      return edit("groups", { groups: array(value, prop) });
    case "orderExpression":
      return edit("order", {
        list: array(value, prop).map((r) => {
          const { orderType = "Asc", ...rest } = only(r, ["expression", "orderType", "autoOrder"], prop);
          if (!["Asc", "Desc"].includes(orderType)) throw Error("orderType: Asc или Desc.");
          return { ...rest, orderType };
        }),
      });
    case "availableValue": {
      const old = childrenOf(el, prop),
        typeEl = child(el, "valueType"),
        { eol } = schema.root.source;
      const indent = indentAt(schema.source, schema.root.source.pos.rec(el.children[0]).start) + "\t";
      const rows = keepRows(schema, old, now, array(value, prop), (v) => {
        const { value: own = null, presentation } = only(v, ["value", "presentation"], prop);
        fits(own, typeEl);
        return [
          [0, "<availableValue>"],
          ...nested(valueLines("value", own, el)),
          ...(presentation === undefined ? [] : nested(valueLines("presentation", textValue(presentation), el))),
          [0, "</availableValue>"],
        ];
      });
      // The core writes the source of a value as it is given: here it is the whole inside of the row.
      return edit("available", {
        list: rows.map((r) => {
          const valueXml = join(r, indent.slice(1), eol).replace(/^<availableValue>\s*|\s*<\/availableValue>$/g, "");
          return { value: "own", presentation: "", keep: { value: "own", presentation: "", valueXml } };
        }),
      });
    }
    case "role": {
      const lost = child(el, "role")?.children.find((c) => !ROLE.includes(c.localName));
      if (lost) throw Error(`Правка потеряла бы неизвестный элемент ${lost.localName}. Измените это место в Конфигураторе.`);
      return edit("role", { role: { ...now, ...only(value, ROLE, prop) } });
    }
    case "userSetting": {
      const next = only(value, ["include", "viewMode", "presentation"], prop);
      const written = child(el, "viewMode")?.textContent,
        mode = next.viewMode === now.viewMode ? written : (next.viewMode ?? written);
      if (mode !== undefined && !VIEW_MODES.includes(mode)) throw Error("viewMode: " + VIEW_MODES.join(", ") + ".");
      // The core leaves out Auto as a default, but 1C has another one. So the core writes a different word in its place.
      const spare = written === "Normal" ? "Inaccessible" : "Normal";
      const result = edit("userSetting", { data: { ...now, ...next, viewMode: mode === "Auto" ? spare : (mode ?? "Auto") } });
      return mode === "Auto" && result?.text
        ? { ...result, text: result.text.replace(`viewMode>${spare}<`, "viewMode>Auto<") }
        : result;
    }
  }
  if (list === "appearance" && ["fields", "conditions", "areas", "presentation"].includes(prop)) {
    const item = core().appearanceItemOf(model, id);
    if (prop === "fields") item.fields = keepFields(now, value);
    else if (prop === "areas") item.areas = { ...now, ...only(value, AREAS, prop) };
    else if (prop === "presentation") item.presentation = string(value, prop);
    else {
      const old = child(el, "filter"),
        tag = (old?.tagName ?? el.tagName).replace(/[^:]+$/, "filter"),
        itemTag = tag.replace(/filter$/, "item");
      const place = { scope: el.scope, depth: el.depth + 1 };
      const rows = keepRows(schema, childrenOf(old, "item"), now, array(value, prop), (v) =>
        comparisonLines(itemTag, only(v, ["use", "field", "comparisonType", "value"], prop), place),
      );
      const all = rows.length ? [[0, `<${tag}>`], ...nested(rows.flat()), [0, `</${tag}>`]] : [[0, `<${tag}/>`]];
      if (old) return replace(schema, old, all);
      Object.assign(item, {
        flat: false,
        keep: {
          ...item.keep,
          filterXml: join(all, indentAt(schema.source, schema.root.source.pos.rec(el).start) + "\t", schema.root.source.eol),
        },
      });
    }
    return edit("appearanceItem", { data: item });
  }
  const field = list === "userFields" && core().userFieldOf(model, id);
  if (typeof value !== typeof now)
    throw Error(`${prop}: нужно ${typeof now === "boolean" ? "true или false" : "строковое значение"}.`);
  if (field) return edit("userField", { data: { ...field, [prop]: value } });
  const own = kind === "link" && LINK.indexOf(prop) >= LINK.indexOf("parameter");
  // The core keeps the tag of a text that stays.
  if (own && !(typeof value === "string" && value.trim() && child(el, prop))) return linkEdit(schema, { el }, prop, value);
  return prop === "name" && kind === "set" ? edit("renameSet", { name: value }) : edit("set", { prop, value });
}
const string = (value, prop) => {
  if (typeof value !== "string") throw Error(prop + ": нужна строка.");
  return value;
};
const typeFromLines = (rows, el) => (rows.length ? typeFrom(piece(join(rows), el)) : "");
/** The core writes the fields anew and knows only their names. */
function keepFields(now, value) {
  const wanted = array(value, "fields").map((r) => (typeof r === "string" ? { field: fieldName(r) } : r));
  if (isDeepStrictEqual(now, wanted)) return wanted.map(({ field }) => ({ field }));
  if ([...now, ...wanted].some((r) => r?.incomplete)) throw Error(LOST);
  return wanted.map((r) => ({ field: fieldName(only(r, ["field"], "fields").field) }));
}

/** Does the read value have everything that was asked for? */
function covers(wanted, actual) {
  if (wanted === undefined) return true;
  if (Array.isArray(wanted))
    return Array.isArray(actual) && wanted.length === actual.length && wanted.every((v, i) => covers(v, actual[i]));
  if (wanted && typeof wanted === "object")
    return (
      !!actual &&
      typeof actual === "object" &&
      Object.entries(wanted).every(([key, v]) => covers(key === "value" ? lone(v) : v, actual[key]))
    );
  return wanted === actual;
}
/** The core replaces an unknown word with its default and skips what it does not like. Compare what is written with what was asked. */
function confirm(entry, prop, value) {
  const actual = valueOf(entry, prop);
  const fail = (name, wanted) => {
    const words = core()
      .propertyChoices(entry.model, entry.id, prop)
      ?.map((word) => word.value)
      .join(", ");
    throw Error(
      `Недопустимое значение ${name}: ${JSON.stringify(wanted)}. ` +
        (words ? `Допустимы ${words}.` : `Записалось бы ${JSON.stringify(short(actual ?? null)).slice(0, LONG)}.`),
    );
  };
  if (prop === "role") {
    for (const [key, wanted] of Object.entries(value))
      if (wanted !== false && wanted !== "" && wanted != null && String(actual[key] ?? "") !== String(wanted))
        throw Error(`Роль не сохранит ${key}: ${JSON.stringify(wanted)}. Исправьте его или очистите пустой строкой.`);
    return;
  }
  if (PARAMETER_LISTS.includes(prop)) {
    for (const wanted of value) {
      const found = actual.find((r) => r.parameter === wanted.parameter);
      // Known parameters are read in the short form: a colour, a word of an enumeration, a Russian text.
      const long = wanted.value?.type === TEXT ? textValue(found?.value) : { type: wanted.value?.type, value: found?.value };
      if (
        wanted.value === null
          ? found
          : !covers(wanted, found) && !(typeof found?.value === "string" && covers(wanted, { ...found, value: long }))
      )
        fail(wanted.parameter, wanted.list ?? wanted.value);
    }
    return;
  }
  let wanted = value;
  if (prop === "type") wanted = typeFromLines(value.trim() ? typeLines(value, ownerOf(entry).el) : [], ownerOf(entry).el);
  else if (prop === "value") wanted = isDeepStrictEqual(value, []) ? null : lone(value);
  else if (prop === "right") wanted = lone(value);
  else if (prop === "fields") wanted = value.map((r) => (typeof r === "string" ? { field: r.trim() } : r));
  else if (["title", "presentation"].includes(prop)) wanted = value.replace(/\s*\n\s*/g, " ").trim();
  else if (typeof value === "string" && !TEXTS.includes(prop)) wanted = value.trim();
  if (
    covers(
      wanted,
      typeof actual === "string" && !TEXTS.includes(prop) && prop !== "value" && prop !== "right" ? actual.trim() : actual,
    )
  )
    return;
  // The same title is made from the name of the field, so the file does not repeat it. A blank text removes the element.
  if ((prop === "title" && actual === "") || (TEXTS.includes(prop) && !wanted.trim() && !actual.trim())) return;
  fail(prop, value);
}
/** The children of the element that belong to the property, and the ones that follow it. */
const OWN = {
  type: ["valueType"],
  title: ["title", "lwsTitle"],
  conditions: ["filter"],
  fields: ["selection"],
  areas: AREAS,
  filterGroup: ["groupType"],
  groups: ["group"],
  detail: ["detailExpression"],
  total: ["totalExpression"],
  userSetting: USER_SETTING,
  restrict: ["useRestriction"],
  attrRestrict: ["attributeUseRestriction"],
};
const FOLLOW = {
  type: ["value"],
  parameter: ["parameterListAllowed"],
  detail: ["detailExpressionPresentation"],
  total: ["totalExpressionPresentation"],
};
const besides = (name) => Error(`Правка потеряла бы или изменила бы ${name} рядом. Измените это место в Конфигураторе.`);

/** Everything outside the property has to stay. Returns the names of the other places that changed with it. */
function checkSet(before, after, entry, prop, value) {
  const { el, parent, tag } = ownerOf(entry),
    [group, flag] = prop.split(".");
  const own = tag && !el ? [tag] : entry.id.endsWith("|" + prop) ? ["item"] : (OWN[group] ?? [group]),
    follow = FOLLOW[prop] ?? [],
    also = new Set();
  const lost = [],
    got = [];
  for (const place of compare(rootOf(before), rootOf(after), el ?? parent)) {
    if (place.at !== (el ?? parent)) {
      const link = prop === "name" && place.at.localName === "dataSetLink";
      if (link) also.add("dataSetLink");
      else if (!(
        place.lost.length === 1 &&
        place.lost[0] === el &&
        !place.got.length &&
        el.children.every((c) => own.includes(c.localName))
      ))
        throw besides(place.at.localName);
      continue;
    }
    const others = (parent) =>
      parent.children.filter((c) => !own.includes(c.localName) && !follow.includes(c.localName)).map(print);
    if (place.moved && !isDeepStrictEqual(others(place.at), others(place.after))) throw besides("порядок элементов");
    for (const c of [...place.lost, ...place.got])
      if (follow.includes(c.localName)) also.add(c.localName);
      else if (!own.includes(c.localName)) throw besides(c.localName);
    lost.push(...place.lost);
    got.push(...place.got);
  }
  const comments = (c) => [...c.comments, ...c.children.flatMap(comments)];
  const kept = got.flatMap(comments);
  if (lost.flatMap(comments).some((text) => !kept.includes(text))) throw besides("комментарий");
  if (["title", "presentation", "userSetting"].includes(prop) && missing(foreign(lost), foreign(got)).length)
    throw Error("Текст задан на нескольких языках. Измените его в Конфигураторе.");
  if (flag) {
    const rest = (parts) => parts.flatMap((c) => c.children).filter((c) => c.localName !== flag);
    if (missing(rest(lost), rest(got)).length || missing(rest(got), rest(lost)).length) throw besides(group);
  }
  // Rows that were not asked to change.
  const list = { conditions: 1, fields: 1, appearance: 1, inputParameters: 1, outputParameters: 1 }[prop];
  const rows = (parts) =>
    list
      ? parts.flatMap((c) => (c.localName === "item" ? [c] : childrenOf(c, "item")))
      : parts.filter((c) => own.includes(c.localName));
  const now = valueOf(entry, prop);
  if (Array.isArray(now)) {
    const left = PARAMETER_LISTS.includes(prop)
      ? []
      : [value].flat().map((v) => (prop === "fields" && typeof v === "string" ? { field: v } : v));
    const changed = PARAMETER_LISTS.includes(prop)
      ? now.filter((r) => value.some((v) => v.parameter === r.parameter && !covers(v, r))).length
      : now.filter((r) => {
          const at = left.findIndex((v) => isDeepStrictEqual(v, r));
          if (at >= 0) left.splice(at, 1);
          return at < 0;
        }).length;
    if (missing(rows(lost), rows(got)).length > changed) throw besides(prop);
  }
  return [...also];
}

/** Line ends as in XML. A character that XML cannot hold is refused before anything is written. */
const clean = (operation) =>
  JSON.parse(
    JSON.stringify(operation, (key, value) => {
      if (typeof value !== "string") return value;
      if (!value.isWellFormed() || /[\0-\x08\x0B\x0C\x0E-\x1F\uFFFE\uFFFF]/.test(value))
        throw Error("В тексте есть символ, недопустимый в XML.");
      return lines(value);
    }),
  );

const step = (schema, { start, end, text }) => open(schema.source.slice(0, start) + text + schema.source.slice(end));
function idOf(schema, el, id) {
  if (ownerOf(schema.entries.get(id) ?? { model: schema.root })?.el === el) return id;
  return [...schema.entries.values()].find((e) => ownerOf(e)?.el === el)?.id;
}
/** The element at the same place of the changed schema. */
function counterpart(after, el) {
  if (!el.parent.tagName) return rootOf(after);
  return counterpart(after, el.parent).children[el.parent.children.indexOf(el)];
}
const failed = (edit) => {
  if (edit?.error) throw Error(edit.error);
  return edit;
};

function set(schema, id, prop, value) {
  if (value === undefined) throw Error("Укажите value.");
  const entry = find(schema, id);
  if (isDeepStrictEqual(readable(entry, prop), value)) return { schema, id };
  const edit = setter(schema, entry, prop, value);
  if (edit?.error === "Недопустимое значение") confirm(entry, prop, value);
  if (!failed(edit)) {
    confirm(entry, prop, value);
    return { schema, id };
  }
  const after = step(schema, edit),
    { el } = ownerOf(entry);
  const also = checkSet(schema, after, entry, prop, value);
  const newId = (el && !entry.list && idOf(after, counterpart(after, el), id)) || id;
  // A list goes away with its last row.
  confirm(after.entries.get(newId) ? find(after, newId) : find(after, entry.parent), prop, value);
  return { schema: after, id: newId, also };
}

const ADDED = { source: "sourceDataSet", dest: "destinationDataSet" };
function add(schema, entry, what, given = {}) {
  if (!Object.hasOwn(ADD, what)) throw Error("what: " + Object.keys(ADD).join(", ") + ".");
  let model = entry?.model ?? schema.root,
    target = entry?.id;
  if (entry && ownerOf(entry)?.kind === "nested") {
    if (!entry.item.schema) throw Error("У вложенной схемы нет содержимого.");
    model = entry.item.schema;
    target = undefined;
  }
  const values = { ...only(given, ADD[what], "value") };
  if (values.kind !== undefined && !KINDS[what].includes(values.kind)) throw Error("kind: " + KINDS[what].join(", ") + ".");
  // These are written by the edits of a property: the core takes only simple types and values.
  const later =
    { param: ["type"], filter: ["value"], appearance: ["fields", "conditions", "appearance", "presentation"] }[what] ?? [];
  const now = Object.fromEntries(Object.entries(values).filter(([key]) => !later.includes(key)));
  let request = { op: "add", what, target, values: now };
  if (what === "appearance" || what === "userField") {
    const list = what === "appearance" ? "|appearance" : "|userFields";
    if (!target?.endsWith(list)) throw Error(`Для ${what} укажите id списка: узел${list}.`);
    const empty = { use: true, flat: true, fields: [], conditions: [], appearance: [], presentation: "" };
    request =
      what === "appearance"
        ? { op: "appearanceItem", id: target, data: empty }
        : { op: "userField", id: target, data: { kind: "expression", ...values } };
  }
  const edit = failed(core().schemaEdit(model, request));
  if (!edit) throw Error(`Операция add ${what} неприменима к ${entry?.id ?? "схеме"}.`);
  let after = step(schema, edit),
    added = find(after, edit.id);
  const { el } = ownerOf(added),
    also = new Set();
  const holds = (c) => c === el || c.children.some(holds);
  for (const { at, lost, got, moved } of compare(rootOf(schema), rootOf(after))) {
    if (lost.length || moved) throw besides(at.localName);
    got.filter((c) => !holds(c)).forEach((c) => also.add(c.localName));
  }
  for (const [key, value] of Object.entries(now)) {
    const prop = what === "filterGroup" ? "filterGroup" : (ADDED[key] ?? key);
    if (["kind", "axis", "object"].includes(key)) continue;
    if (what === "group" && key === "field") {
      if (added.item.groupFields?.[0]?.path !== value) throw Error("Недопустимое значение field: " + JSON.stringify(value));
    } else if (valueOf(added, prop) !== undefined) confirm(added, prop, value);
    else if ((added.item[key === "field" ? "path" : key] ?? "") !== value)
      throw Error(`Элемент не сохранит ${key}: ${JSON.stringify(value)}.`);
  }
  for (const key of later)
    if (values[key] !== undefined) after = set(after, added.id, what === "filter" ? "right" : key, values[key]).schema;
  return { schema: after, id: added.id, also: [...also] };
}

/** A copy gets identifiers of its own: user settings are stored by them, data sets are found by name. */
function copy(schema, entry) {
  const edit = failed(core().schemaEdit(entry.model, { op: "copy", id: entry.id }));
  if (!edit) throw Error(`Операция copy неприменима к ${entry.id}.`);
  let after = step(schema, edit),
    { el } = ownerOf(find(after, edit.id));
  const taken = new Set([...after.entries.values()].filter((e) => ownerOf(e)?.kind === "set").map((e) => e.item.name));
  const edits = [],
    inside = (c) => {
      if (/serSettingID$/.test(c.localName) && c.textContent)
        edits.push(replace(after, c, [[0, `<${c.tagName}>${crypto.randomUUID()}</${c.tagName}>`]]));
      if (c !== el && c.localName === "item" && /^DataSet/.test(kindOf(c))) {
        const name = child(c, "name"),
          base = name.textContent.replace(/\d+$/, "");
        let number = 1;
        while (taken.has(base + number)) number++;
        taken.add(base + number);
        edits.push(replace(after, name, [[0, `<${name.tagName}>${base + number}</${name.tagName}>`]]));
      }
      c.children.forEach(inside);
    };
  inside(el);
  if (edits.length) after = step(after, together(after, edits));
  ({ el } = ownerOf(find(after, edit.id)));
  const own = ({ localName, textContent }) =>
    (/^(name|dataPath)$/.test(localName) || /serSettingID$/.test(localName)) && !!textContent;
  for (const { at, lost, got, moved } of compare(rootOf(schema), rootOf(after)))
    if (lost.length || moved || got.length !== 1 || got[0] !== el) throw besides(at.localName);
  for (const { at, lost, got, moved } of compare(ownerOf(entry).el, el))
    if (moved || ![...lost, ...got].every(own)) throw besides(at.localName);
  return { schema: after, id: edit.id };
}

function move(schema, entry, value) {
  if (!["up", "down"].includes(value)) throw Error("Для move передайте value: up или down.");
  const { el } = ownerOf(entry) ?? {},
    dir = value === "up" ? -1 : 1;
  if (!el || entry.list || el.localName === "settings" || entry.item.kind === "axis")
    throw Error(`Элемент ${entry.id} нельзя переместить.`);
  const edit = failed(core().schemaEdit(entry.model, { op: "move", id: entry.id, dir }));
  if (!edit) throw Error("Дальше двигать некуда.");
  const after = step(schema, edit);
  for (const { at, lost, got } of compare(rootOf(schema), rootOf(after)))
    if (lost.length || got.length || at !== el.parent) throw besides(at.localName);
  const near = childrenOf(el.parent, el.localName);
  const moved = childrenOf(counterpart(after, el.parent), el.localName)[near.indexOf(el) + dir];
  if (print(moved) !== print(el)) throw besides(el.localName);
  return { schema: after, id: idOf(after, moved, edit.id) };
}

function remove(schema, entry) {
  const edit = failed(core().schemaEdit(entry.model, { op: "remove", id: entry.id }));
  if (!edit) throw Error(`Операция remove неприменима к ${entry.id}.`);
  const after = step(schema, edit),
    { el } = ownerOf(entry),
    also = new Set();
  for (const { at, lost, got, moved } of compare(rootOf(schema), rootOf(after))) {
    if (got.length || moved) throw besides(at.localName);
    for (const c of lost)
      if (missing([c], [el, ...(el.parent.children.length === 1 ? [el.parent] : [])]).length) also.add(c.localName);
  }
  if ([...also].some((name) => !["dataSetLink", "template"].includes(name))) throw besides([...also].join(", "));
  return { schema: after, id: null, also: [...also] };
}

function autofill(schema, entry, value) {
  if (entry.item.kind !== "DataSetQuery")
    throw Error("autofill работает только для набора данных с запросом, например set:НаборДанных1.");
  const edit = core().autoFillEdit(entry.model, entry.id, { removeMissing: value === true });
  if (!edit) throw Error("Включите у набора autoFillFields и проверьте запрос: ядро не смогло получить его поля.");
  const { added, removed, absent, parameters: created = [] } = failed(edit);
  const answer = { id: entry.id, autofill: { id: entry.id, added, removed, absent, parameters: created } };
  if (edit.none) return { schema, ...answer };
  const after = step(schema, edit);
  for (const { at, lost, moved } of compare(rootOf(schema), rootOf(after)))
    if (moved || lost.some((c) => value !== true || c.localName !== "field")) throw besides(at.localName);
  return { schema: after, ...answer };
}

function apply(schema, operation) {
  const { op, id, what, prop, value } = clean(operation);
  const entry = id && find(schema, id);
  if (entry?.repeated) throw Error(`Элемент ${id} встречается в схеме несколько раз, правка по нему невозможна.`);
  if (op === "add") return add(schema, entry, what, value);
  if (!entry) throw Error("Укажите id.");
  if (op === "set") return set(schema, id, prop, value);
  return { copy, move, remove, autofill }[op](schema, entry, value);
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
  forget();
  let schema = open(doc.schema);
  const before = new Set(queriesOf(schema).map((q) => q.text)),
    ids = [],
    autofill = [],
    also = [];
  operations.forEach((operation, i) => {
    try {
      const result = apply(schema, operation);
      schema = result.schema;
      ids.push(result.id);
      if (result.also?.length) also.push({ operation: i + 1, elements: result.also });
      if (result.autofill) autofill.push(result.autofill);
    } catch (error) {
      throw Error(`Ничего не записано. Операция ${i + 1} (${operation.op}): ${error.message}`);
    }
  });
  const { source } = schema,
    queries = queriesOf(schema)
      .filter((q) => !before.has(q.text))
      .map(checkQuery);
  const saved = source === doc.schema ? doc : await api("save", path, { revision, changes: { schema: source } });
  return {
    fqn,
    revision: saved.revision,
    changed: saved !== doc,
    ids,
    ...(also.length && { also }),
    ...(queries.length && { queries }),
    ...(autofill.length && { autofill }),
  };
}
