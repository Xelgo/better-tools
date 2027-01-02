// Reading a data composition schema for MCP: the core of the schema editor, the parts of a schema and their properties.
// It stays free of the SDK, so tests run it with Node.js alone.
import { readFileSync } from "node:fs";
import { createContext, runInContext } from "node:vm";
import { findProject } from "./mcpCheck.mjs";
import {
  DOMParser,
  piece,
  forget,
  print,
  child,
  childrenOf,
  kindOf,
  valueFrom,
  valuesFrom,
  incomplete,
  textFrom,
  typeFrom,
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
// A kind that is not here takes every property that the core knows for it.
const ONLY = {
  DataSetObject: ["name", "objectName"],
  DataSetUnion: ["name"],
  DataSetFieldFolder: ["dataPath", "title", ...RESTRICTIONS.map((key) => "restrict." + key)],
  DataSetFieldNestedDataSet: ["dataPath", "field", "title"],
  StructureItemNestedObject: ["userSetting"],
};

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
  const { parseSdbl, tokenizeSdbl } = context.BslQueryBuilderCore;
  return (loaded = { ...context.DcsPreview, parseSdbl, tokenizeSdbl });
}

export const queriesOf = ({ entries }) =>
  [...entries.values()].filter((e) => e.item.kind === "DataSetQuery")
    .map((e) => ({ id: e.id, text: valueOf(e, "query") ?? "", autoFill: e.item.autoFill }));

function hasSelection(text) {
  let tokens;
  try {
    tokens = core().tokenizeSdbl(text, { includeComments: false });
  } catch {
    // An unfinished query must still be writable.
    return false;
  }
  let start = -1, found = false;
  for (const [i, token] of tokens.entries()) {
    // The data set gets the result of the last query of the batch.
    if (token.type === "Keyword" && token.value === "SELECT" && tokens[i - 1]?.raw === ";") found = false;
    if (token.raw === "{") {
      const next = tokens[i + 1];
      start = next?.type === "Keyword" && next.value === "SELECT" ? i : -1;
    } else if (token.raw === "}") {
      if (start >= 0 && i > start + 2) found = true;
      start = -1;
    }
  }
  return found;
}

export function queryWarning({ id, text, autoFill }) {
  if (autoFill !== false || hasSelection(text)) return;
  const message = 'При autoFillFields=false без {ВЫБРАТЬ …} или {SELECT …} 1С может прервать формирование отчёта с ошибкой "Поле не найдено", даже если поле запроса указано в наборе. Установите autoFillFields=true или добавьте в запрос {ВЫБРАТЬ …}.';
  return { id, code: "dcs-autofill", message: id + ". " + message };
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
  userSetting: (_, { model, id }) => core().userSettingOf(model, id) ?? undefined,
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
    throw error.status === 404 ? Error("Макет не найден: " + fqn) : error;
  });
  if (typeof doc.schema !== "string") throw Error("Макет не является схемой компоновки данных: " + fqn);
  return { path, doc, prefix };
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

// Use the actual list owners, including empty lists with no XML element yet.
const listExamples = {
  selection: { field: "Номенклатура" },
  order: { field: "Номенклатура", orderType: "Asc" },
  filter: { field: "Номенклатура", comparisonType: "Equal", value: "Значение" },
  groupFields: { field: "Номенклатура" },
};
export function addExamples(entry) {
  const owner = ownerOf(entry);
  if (owner?.kind === "set")
    return [{ op: "add", what: "field", id: entry.id, value: { dataPath: "Номенклатура", field: "Номенклатура" } }];
  const examples = [];
  const list = entry.list ? entry.id : entry.id + "|dataParameters";
  const data = entry.model.source.owners[list];
  if (data?.tag === "dataParameters" && data.node === "root") {
    const available = entry.model.parameters.find((p) =>
      !childrenOf(data.el, "item").some((item) => child(item, "parameter")?.textContent === p.name));
    if (available) {
      const value = valueOf({ model: entry.model, id: available.id, item: available }, "value");
      examples.push({ op: "add", what: "param", id: list, value: {
        parameter: available.name, value: incomplete(value) || ![value].flat().length ? null : value,
        use: true, userSetting: { include: true, viewMode: "QuickAccess" },
      } });
    }
  }
  for (const [what, value] of Object.entries(listExamples)) {
    const id = entry.list ? entry.id : entry.id + "|" + what;
    const target = entry.model.source.owners[id];
    if (target?.kind === "slist" && target.tag === what)
      examples.push({ op: "add", what, id, value });
  }
  if (owner?.kind === "snode" && entry.item.kind === "root") {
    if (!entry.model.prefix)
      examples.push({ op: "add", what: "total", value: { dataPath: "Количество", expression: "Сумма(Количество)" } });
    examples.push({ op: "add", what: "group", id: entry.id, value: { field: "Товар" } });
  }
  return examples;
}

export async function readDcs(api, { projectName, fqn, id, prop, offset = 0, limit, examples = false }) {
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
  if (examples) head.addExamples = addExamples(entry);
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
  if (prop === "dataParameters") {
    const example = addExamples(entry).find((op) => op.what === "param");
    throw Error("Для добавления параметра в вариант используйте add param с id списка variant:0/s|dataParameters. " +
      (example ? JSON.stringify(example) : "Существующую строку меняйте по id из read_dcs через set value, use или userSetting."));
  }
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

export {
  LONG,
  TEXTS,
  core,
  open,
  rootOf,
  find,
  ownerOf,
  holder,
  PARAMETER_LISTS,
  itemByCatalog,
  parameterRows,
  valueOf,
  short,
  foreign,
  load,
  readable,
};
