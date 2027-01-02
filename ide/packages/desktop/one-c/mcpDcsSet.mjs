// A new value for one property of a data composition schema. An edit replaces a range of the source text and is compared
// with what was asked, so nothing beside it changes.
import { isDeepStrictEqual } from "node:util";
import {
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
  readable,
} from "./mcpDcsRead.mjs";
import {
  piece,
  print,
  missing,
  compare,
  child,
  childrenOf,
  only,
  fieldName,
  TEXT,
  known,
  local,
  escaped,
  typeOf,
  valueLines,
  join,
  incomplete,
  textValue,
  typeLines,
  typeFrom,
  fits,
  comparisonLines,
} from "./mcpDcsXml.mjs";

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
// The order in which 1C writes a link.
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

function parameterLines(place, parameter, value, use, typed) {
  const tag = local("dcscor:item", place)[0],
    prefix = tag.slice(0, -4);
  const type = typed ? ` xsi:type="${local("dcsset:SettingsParameterValue", place)[0]}"` : "";
  return [
    [0, `<${tag}${type}>`],
    ...(use ? [] : [[1, `<${prefix}use>false</${prefix}use>`]]),
    [1, `<${prefix}parameter>${escaped(parameter)}</${prefix}parameter>`],
    ...nested(valueLines(prefix + "value", value, place)),
    [0, `</${tag}>`],
  ];
}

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
        const xml = join(
          parameterLines(place, parameter, next.own, use, prop !== "inputParameters"),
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

// The page edits existing data parameter rows. Only the insertion is missing:
// reuse the typed row above, then edit its properties with the page's ordinary setters.
export function addDataParameter(schema, entry, given) {
  const { parameter, value, use = true, userSetting } = only(given, ["parameter", "value", "use", "userSetting"], "param");
  const { el, parent, node } = ownerOf(entry);
  if (node !== "root") throw Error("Параметры данных задаются в корне варианта, например variant:0/s|dataParameters.");
  const matches = entry.model.parameters.filter((p) => p.name === parameter);
  if (typeof parameter !== "string" || !parameter || matches.length !== 1)
    throw Error("Укажите parameter из параметров схемы: " + (entry.model.parameters.map((p) => p.name).join(", ") || "нет параметров") + ".");
  if (value === undefined || typeof use !== "boolean") throw Error("Передайте value и при необходимости use (true или false).");
  const items = childrenOf(el, "item");
  if (items.some((item) => child(item, "parameter")?.textContent.trim().toLowerCase() === parameter.toLowerCase()))
    throw Error("Параметр уже есть в варианте. Измените его по id из read_dcs.");
  const target = el ?? parent;
  if (childrenOf(parent, "dataParameters").length > 1) throw Error("В варианте несколько списков dataParameters.");
  const { pos, eol } = schema.root.source;
  const rec = pos.rec(target);
  const indent = indentAt(schema.source, rec.start);
  const rows = parameterLines(target, parameter, null, use, true);
  const tag = local("dcsset:dataParameters", target)[0];
  const lines = el ? rows : [[0, `<${tag}>`], ...nested(rows), [0, `</${tag}>`]];
  // Settings order: userFields, selection, filter, dataParameters, order, ...
  const previous = el ? items.at(-1) : parent.children.findLast((c) => ["userFields", "selection", "filter"].includes(c.localName));
  const at = previous ? pos.rec(previous).close : rec.contentStart;
  const text = eol + indent + "\t" + join(lines, indent + "\t", eol);
  const edit = rec.selfClosing
    ? { start: rec.close - 2, end: rec.close, text: ">" + text + eol + indent + `</${target.tagName}>` }
    : { start: at, end: at, text };
  let after = step(schema, edit);
  const id = entry.id + ":" + items.length;
  const added = find(after, id);
  const row = ownerOf(added).el;
  if (added.item.path !== parameter || row.parent.localName !== "dataParameters") throw besides("dataParameters");
  for (const { at, lost, got, moved } of compare(rootOf(schema), rootOf(after)))
    if (lost.length || moved || got.some((c) => c !== row && c !== row.parent)) throw besides(at.localName);
  confirm(added, "use", use);
  after = set(after, id, "value", value).schema;
  if (userSetting !== undefined) after = set(after, id, "userSetting", userSetting).schema;
  if (userSetting?.include === true && matches[0].restricted)
    return { schema: after, id, warning: {
      message: `Параметр "${parameter}" добавлен в вариант, но скрыт от пользователя из-за useRestriction=true. Чтобы снять ограничение для всей схемы, передайте fix в operations инструмента edit_dcs.`,
      fix: { op: "set", id: matches[0].id, prop: "useRestriction", value: false },
    } };
  return { schema: after, id };
}

/** The edit for a property of a link. The list of parameters goes away with its parameter. */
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
        name === null ? entry : [...schema.entries.values()].find((e) =>
          e.model === model && ownerOf(e)?.kind === "param" && e.item.name === name);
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
      const next = { ...now, ...only(value, ["include", "viewMode", "presentation"], prop) };
      if (!VIEW_MODES.includes(next.viewMode)) throw Error("viewMode: " + VIEW_MODES.join(", ") + ".");
      return edit("userSetting", { data: next });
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

export { replace, together, confirm, besides, step, idOf, counterpart, failed, set };
