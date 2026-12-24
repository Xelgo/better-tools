// XML of a data composition schema for MCP: the parser, the comparison of two versions and the values as JSON.
import { isDeepStrictEqual } from "node:util";

const TOKEN =
  /<!--[\s\S]*?-->|<\?[\s\S]*?\?>|<!\[CDATA\[([\s\S]*?)\]\]>|<(\/?)([^\s>/]+)((?:[^>"']|"[^"]*"|'[^']*')*?)(\/?)>|[^<]+/g;
const ENTITIES = { lt: "<", gt: ">", amp: "&", quot: '"', apos: "'" };
const lines = (text) => text.replace(/\r\n?/g, "\n");
const decode = (text) =>
  text.replace(/&(?:#x([\da-fA-F]+)|#(\d+)|(\w+));/g, (whole, hex, number, name) =>
    name ? (ENTITIES[name] ?? whole) : String.fromCodePoint(hex ? parseInt(hex, 16) : Number(number)),
  );

const attributesOf = (source) =>
  [...source.matchAll(/([^\s=]+)\s*=\s*("[^"]*"|'[^']*')/g)].map(([, name, value]) => [name, decode(value.slice(1, -1))]);

// The part of the DOM that the core reads. Python has already checked the XML.
class Element {
  children = [];
  parts = [];
  comments = [];
  constructor(tagName, attributes, parent) {
    this.tagName = tagName;
    this.localName = tagName.slice(tagName.indexOf(":") + 1);
    this.source = attributes;
    this.parent = parent;
    this.depth = parent ? parent.depth + 1 : 0;
    this.scope = parent?.scope ?? {};
    if (!attributes.includes("xmlns")) return;
    this.scope = Object.create(this.scope);
    for (const [name, value] of attributesOf(attributes)) if (/^xmlns(:|$)/.test(name)) this.scope[name.slice(6)] = value;
  }
  getAttribute(name) {
    return attributesOf(this.source).find(([key]) => key === name)?.[1] ?? null;
  }
  get textContent() {
    return this.parts.map((part) => (typeof part === "string" ? part : part.textContent)).join("");
  }
}
function build(xml, parent) {
  const open = [parent];
  for (const [token, cdata, closing, name, attributes, empty] of xml.matchAll(TOKEN)) {
    if (closing) open.pop();
    else if (name) {
      const element = new Element(name, attributes, open.at(-1));
      open.at(-1).children.push(element);
      open.at(-1).parts.push(element);
      if (!empty) open.push(element);
    } else if (cdata !== undefined) open.at(-1).parts.push(lines(cdata));
    else if (token[0] !== "<") open.at(-1).parts.push(decode(lines(token)));
    else open.at(-1).comments.push(token);
  }
  return parent.children[0];
}
class DOMParser {
  parseFromString(xml) {
    return { documentElement: build(xml, new Element("", "")) };
  }
}
/** Read a piece of XML as if it stood inside the parent. */
function piece(xml, parent) {
  const place = new Element("", "", parent);
  return build(xml, place);
}

// Comparison of two versions. Prefixes, indents and the form of an empty tag do not matter.
let prints = new Map();
const forget = () => prints.clear();
const expand = (name, scope) => {
  const at = name.indexOf(":"),
    space = at > 0 ? scope[name.slice(0, at)] : undefined;
  return space ? `{${space}}${name.slice(at + 1)}` : name;
};
const ownText = (el) => {
  const text = el.parts.filter((part) => typeof part === "string").join("");
  return el.children.length ? text.trim() : expand(text, el.scope);
};
const shell = (el) =>
  (el.shell ??= JSON.stringify([
    el.tagName.includes(":") ? expand(el.tagName, el.scope) : `{${el.scope[""] ?? ""}}${el.tagName}`,
    attributesOf(el.source)
      .filter(([name]) => !/^xmlns(:|$)/.test(name))
      .map(([name, value]) => [expand(name, el.scope), expand(value, el.scope)])
      .sort(([a], [b]) => (a < b ? -1 : 1)),
    el.comments,
  ]));
/** Equal elements have equal numbers. */
function print(el) {
  if (el.print !== undefined) return el.print;
  const key = JSON.stringify([shell(el), ownText(el), el.children.map(print)]);
  if (!prints.has(key)) prints.set(key, prints.size);
  return (el.print = prints.get(key));
}
/** Elements of the first list that the second one does not have. */
function missing(list, other) {
  const count = new Map();
  for (const el of other) count.set(print(el), (count.get(print(el)) ?? 0) + 1);
  return list.filter((el) => {
    const rest = count.get(print(el)) ?? 0;
    count.set(print(el), rest - 1);
    return rest <= 0;
  });
}
/** Every place where the versions differ: the parent with the children it lost and got. Stops at the given element. */
function compare(a, b, stop, found = []) {
  let lost = missing(a.children, b.children),
    got = missing(b.children, a.children);
  const order = (list, out) => list.filter((el) => !out.includes(el)).map(print);
  const moved = !isDeepStrictEqual(order(a.children, lost), order(b.children, got));
  if (a !== stop)
    for (const x of [...lost]) {
      const y = got.find(
        (el) => shell(el) === shell(x) && (x.children.length || el.children.length) && ownText(x).trim() === ownText(el).trim(),
      );
      if (!y) continue;
      lost = lost.filter((el) => el !== x);
      got = got.filter((el) => el !== y);
      compare(x, y, stop, found);
    }
  if (lost.length || got.length || moved) found.push({ at: a, after: b, lost, got, moved });
  return found;
}

const child = (el, name) => el?.children.find((c) => c.localName === name);
const childrenOf = (el, name) => el?.children.filter((c) => c.localName === name) ?? [];
const kindOf = (el) => el?.getAttribute("xsi:type")?.replace(/^.*:/, "") ?? "";

const COMPARISONS = [
  "Equal",
  "NotEqual",
  "Less",
  "LessOrEqual",
  "Greater",
  "GreaterOrEqual",
  "InList",
  "NotInList",
  "InListByHierarchy",
  "NotInListByHierarchy",
  "InHierarchy",
  "NotInHierarchy",
  "Contains",
  "NotContains",
  "BeginsWith",
  "NotBeginsWith",
  "Like",
  "NotLike",
  "Filled",
  "NotFilled",
];
function only(value, names, what) {
  if (!value || typeof value !== "object" || Array.isArray(value))
    throw Error(`${what}: нужен объект с полями ${names.join(", ")}.`);
  const extra = Object.keys(value).filter((key) => !names.includes(key));
  if (extra.length) throw Error(`${what}: неизвестные поля ${extra.join(", ")}. Допустимы ${names.join(", ")}.`);
  return value;
}
// The core skips a row without a field.
const fieldName = (field) => {
  if (typeof field !== "string" || !field.trim()) throw Error("Укажите field.");
  return field.trim();
};

// Values. A string, a number, a boolean and null are written as they are, all the rest as {"type": ..., ...}.
// What this form cannot hold is read with "incomplete" and is never written.
const DATA = "http://v8.1c.ru/8.1/data/",
  COMPOSITION = "http://v8.1c.ru/8.1/data-composition-system/";
const SPACES = {
  xs: "http://www.w3.org/2001/XMLSchema",
  v8: DATA + "core",
  v8ui: DATA + "ui",
  ent: DATA + "enterprise",
  cfg: DATA + "enterprise/current-config",
  style: DATA + "ui/style",
  web: DATA + "ui/colors/web",
  win: DATA + "ui/colors/windows",
  dcscor: COMPOSITION + "core",
  dcsset: COMPOSITION + "settings",
  mxl: "http://v8.1c.ru/8.2/data/spreadsheet",
  chart: "http://v8.1c.ru/8.2/data/chart",
};
const TEXT = "v8:LocalStringType",
  DATE = "xs:dateTime",
  REFERENCE = "dcscor:DesignTimeValue";
const PERIOD =
  /^(Custom|Today|Yesterday|Tomorrow|NextDay|Month|(This|Last|Next|FromBeginningOfThis|TillEndOfThis)(Week|TenDays|Month|Quarter|HalfYear|Year)(TillSame\w+)?)$/;
const BEGINNING = /^(Custom|BeginningOf(This|Last|Next)(Day|Week|TenDays|Month|Quarter|HalfYear|Year))$/;
const PERIODS = {
  "v8:StandardPeriod": [PERIOD, "startDate", "endDate"],
  "v8:StandardBeginningDate": [BEGINNING, "date"],
};
const WORDS = {
  [DATE]: /^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])T([01]\d|2[0-3]):[0-5]\d:[0-5]\d$/,
  "xs:decimal": /^-?\d+(\.\d+)?$/,
  "xs:boolean": /^(true|false)$/,
};
/** "d5p1:CatalogRef.X" as "cfg:CatalogRef.X". */
function known(name, scope) {
  const [, space, word] = /^\{(.*)\}(.*)$/.exec(expand(name ?? "", scope)) ?? [];
  const prefix = Object.keys(SPACES).find((key) => SPACES[key] === space);
  return prefix && `${prefix}:${word}`;
}
/** The same name back with a prefix of this place. The second item declares the prefix if the place has none. */
function local(name, { scope, depth }) {
  const [, prefix, word] = /^(\w+):(.+)$/.exec(name) ?? [],
    space = Object.hasOwn(SPACES, prefix ?? "") && SPACES[prefix];
  if (!space) throw Error(`Неизвестный тип ${JSON.stringify(name)}. Пример: ${REFERENCE}.`);
  for (const key in scope) if (key && scope[key] === space) return [`${key}:${word}`, ""];
  return [`d${depth + 1}p1:${word}`, ` xmlns:d${depth + 1}p1="${space}"`];
}
const escaped = (text) => text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const typeOf = (value) =>
  value === null ? "null" : ({ string: "xs:string", number: "xs:decimal", boolean: "xs:boolean" }[typeof value] ?? value.type);

/** The element of a value as lines with their depth. The place is the parent element. */
function valueLines(tag, value, place) {
  if (value === null) return [[0, `<${tag} xsi:nil="true"/>`]];
  const type = typeOf(value);
  if (typeof value !== "object" || Array.isArray(value)) {
    if (!type || (typeof value === "number" && !WORDS["xs:decimal"].test(String(value))))
      throw Error("Недопустимое значение " + JSON.stringify(value));
    return valueLines(tag, { type, value: String(value) }, place);
  }
  if (value.incomplete) throw Error("Значение прочитано не полностью, записать его нельзя. Измените это место в Конфигураторе.");
  if (typeof type !== "string")
    throw Error('Для значения-объекта укажите type, например {"type":"xs:dateTime","value":"2026-12-31T00:00:00"}.');
  const [word, space] = local(type, place),
    open = `<${tag}${space} xsi:type="${word}"`;
  if (Object.hasOwn(PERIODS, type)) {
    const [variants, ...dates] = PERIODS[type];
    only(value, ["type", "variant", ...dates], type);
    if (!variants.test(value.variant)) throw Error(`${type}: недопустимый variant ${JSON.stringify(value.variant)}.`);
    const rows = dates
      .filter((key) => value[key] !== undefined)
      .map((key) => {
        if (!WORDS[DATE].test(value[key])) throw Error(`${key}: нужна дата вида 2026-12-31T00:00:00.`);
        return [1, `<v8:${key}>${value[key]}</v8:${key}>`];
      });
    if (value.variant === "Custom" && rows.length < dates.length) throw Error(`${type}: для Custom укажите ${dates.join(", ")}.`);
    return [
      [0, open + ">"],
      [1, `<v8:variant xsi:type="${word}Variant">${value.variant}</v8:variant>`],
      ...rows,
      [0, `</${tag}>`],
    ];
  }
  only(value, ["type", "value"], type);
  if (type === TEXT) {
    const texts = Object.entries(
      only(value.value, Object.keys(value.value ?? {}), 'value с текстом по языкам, например {"ru":"Текст"}'),
    );
    if (texts.some(([, text]) => typeof text !== "string")) throw Error("Текст на каждом языке должен быть строкой.");
    if (!texts.length) return [[0, open + "/>"]];
    return [
      [0, open + ">"],
      ...texts.flatMap(([lang, text]) => [
        [1, "<v8:item>"],
        [2, `<v8:lang>${escaped(lang)}</v8:lang>`],
        [2, text ? `<v8:content>${escaped(text)}</v8:content>` : "<v8:content/>"],
        [1, "</v8:item>"],
      ]),
      [0, `</${tag}>`],
    ];
  }
  if (typeof value.value !== "string") throw Error(type + ": value должно быть строкой.");
  if (WORDS[type] && !WORDS[type].test(value.value))
    throw Error(`${type}: недопустимое значение ${JSON.stringify(value.value)}.`);
  let text = value.value,
    more = "";
  if (type === "v8ui:Color" && text.includes(":")) [text, more] = local(text, place);
  return [
    [0, text ? `<${tag}${more === space ? space : space + more} xsi:type="${word}">${escaped(text)}</${tag}>` : open + "/>"],
  ];
}
const join = (rows, indent = "", eol = "\n") =>
  rows.map(([depth, text], i) => (i ? eol + indent : "") + "\t".repeat(depth) + text.replace(/\r?\n/g, eol)).join("");
/** Is it exactly what the lines would write? */
function writes(el, make) {
  try {
    return print(piece(join(make()), el.parent)) === print(el);
  } catch {
    return false;
  }
}
function valueFrom(el) {
  const type = known(el.getAttribute("xsi:type"), el.scope),
    text = el.textContent;
  const simple = { "xs:string": text, "xs:decimal": Number(text), "xs:boolean": text === "true" }[type];
  const forms = el.getAttribute("xsi:nil") ? [null] : simple === undefined ? [] : [simple];
  if (type === TEXT)
    forms.push({
      type,
      value: Object.fromEntries(el.children.map((c) => [child(c, "lang")?.textContent, child(c, "content")?.textContent])),
    });
  else if (Object.hasOwn(PERIODS, type ?? ""))
    forms.push({ type, ...Object.fromEntries(el.children.map((c) => [c.localName, c.textContent])) });
  else if (type) forms.push({ type, value: (type === "v8ui:Color" && known(text, el.scope)) || text });
  const exact = forms.find((form) => writes(el, () => valueLines(el.tagName, form, el.parent)));
  return exact === undefined ? { ...(type && { type }), incomplete: true } : exact;
}
/** Several elements are an array, one is the value itself. */
const valuesFrom = (list) => (list.length === 1 ? valueFrom(list[0]) : list.map(valueFrom));
const incomplete = (value) => [value].flat().some((v) => v?.incomplete);
/** A text: a string if only Russian, otherwise with all its languages. */
function textFrom(el) {
  const value = valueFrom(el);
  return value?.type === TEXT && isDeepStrictEqual(Object.keys(value.value ?? {}), ["ru"])
    ? value.value.ru
    : typeof value === "string"
      ? { type: "xs:string", value }
      : value;
}
const textValue = (text) => (typeof text === "string" ? { type: TEXT, value: { ru: text } } : text);

const REFERENCES = {
  Справочник: "Catalog",
  Документ: "Document",
  Перечисление: "Enum",
  ПланВидовХарактеристик: "ChartOfCharacteristicTypes",
  ПланСчетов: "ChartOfAccounts",
  ПланВидовРасчета: "ChartOfCalculationTypes",
  БизнесПроцесс: "BusinessProcess",
  Задача: "Task",
  ПланОбмена: "ExchangePlan",
};
const PLAIN = {
  Булево: "xs:boolean",
  СтандартныйПериод: "v8:StandardPeriod",
  СтандартнаяДатаНачала: "v8:StandardBeginningDate",
  УникальныйИдентификатор: "v8:UUID",
  Тип: "v8:Type",
  Null: "v8:Null",
  ТаблицаЗначений: "v8:ValueTable",
};
const DATES = { Дата: "Date", ДатаВремя: "DateTime", Время: "Time" };
const nameOf = (map, word) => Object.keys(map).find((key) => map[key] === word);
function typeLines(text, place) {
  const types = [],
    qualifiers = {},
    inner = { scope: place.scope, depth: place.depth + 1 };
  const add = (name, rows) => {
    if (qualifiers[name]) throw Error(`Тип ${JSON.stringify(text)}: ${name} указан дважды.`);
    qualifiers[name] = [
      [1, `<v8:${name}Qualifiers>`],
      ...rows.map(([key, word]) => [2, `<v8:${key}>${word}</v8:${key}>`]),
      [1, `</v8:${name}Qualifiers>`],
    ];
  };
  for (const part of text.split(/,(?![^(]*\))/).map((word) => word.trim())) {
    let found, type;
    if ((found = /^Строка(?:\((\d+)(, *фикс\.)?\))?$/.exec(part))) {
      type = "xs:string";
      add("String", [
        ["Length", found[1] ?? 0],
        ["AllowedLength", found[2] ? "Fixed" : "Variable"],
      ]);
    } else if ((found = /^Число(?:\((\d+), *(\d+)(; *неотрицательное)?\))?$/.exec(part))) {
      type = "xs:decimal";
      add("Number", [
        ["Digits", found[1] ?? 15],
        ["FractionDigits", found[2] ?? 2],
        ["AllowedSign", found[3] ? "Nonnegative" : "Any"],
      ]);
    } else if (Object.hasOwn(DATES, part)) {
      type = DATE;
      add("Date", [["DateFractions", DATES[part]]]);
    } else if ((found = /^(.+)Ссылка\.([\p{L}_][\p{L}\d_]*)$/u.exec(part)) && Object.hasOwn(REFERENCES, found[1]))
      type = `cfg:${REFERENCES[found[1]]}Ref.${found[2]}`;
    else type = Object.hasOwn(PLAIN, part) ? PLAIN[part] : null;
    if (!type)
      throw Error(
        `Неизвестный тип ${JSON.stringify(part)}. Примеры: Строка(50), Строка(10, фикс.), Число(15, 2; неотрицательное), Дата, ДатаВремя, Время, Булево, СправочникСсылка.Имя.`,
      );
    const [word, space] = local(type, inner);
    types.push([1, `<v8:Type${space}>${word}</v8:Type>`]);
  }
  return [
    [0, "<valueType>"],
    ...types,
    ...["Number", "String", "Date"].flatMap((name) => qualifiers[name] ?? []),
    [0, "</valueType>"],
  ];
}
function typeFrom(el) {
  if (!el) return "";
  const of = (name, key) => child(child(el, name + "Qualifiers"), key)?.textContent;
  const text = el.children
    .filter((c) => !/Qualifiers$/.test(c.localName))
    .map((c) => {
      const word = known(c.textContent, c.scope) ?? c.textContent,
        [, kind, name] = /^cfg:(\w+)Ref\.(.+)$/.exec(word) ?? [];
      if (word === "xs:string")
        return `Строка(${of("String", "Length")}${of("String", "AllowedLength") === "Fixed" ? ", фикс." : ""})`;
      if (word === "xs:decimal")
        return `Число(${of("Number", "Digits")}, ${of("Number", "FractionDigits")}${of("Number", "AllowedSign") === "Nonnegative" ? "; неотрицательное" : ""})`;
      if (word === DATE) return nameOf(DATES, of("Date", "DateFractions")) ?? "Дата";
      return kind && nameOf(REFERENCES, kind) ? `${nameOf(REFERENCES, kind)}Ссылка.${name}` : (nameOf(PLAIN, word) ?? word);
    })
    .join(", ");
  return writes(el, () => typeLines(text, el.parent)) ? text : { type: text, incomplete: true };
}
/** A value has to be of a type that its field or parameter declares. */
function fits(value, typeEl) {
  const type = typeOf(value);
  if (value === null || !typeEl?.children.length || child(typeEl, "TypeSet") || child(typeEl, "TypeId")) return;
  const types = childrenOf(typeEl, "Type").map((c) => known(c.textContent, c.scope) ?? "");
  if (
    type === REFERENCE
      ? types.some((word) => /^cfg:|^$/.test(word))
      : types.includes(type) || !(type in WORDS || type === "xs:string" || Object.hasOwn(PERIODS, type))
  )
    return;
  const { type: text } = [typeFrom(typeEl)].map((t) => (t.type ? t : { type: t }))[0];
  throw Error(
    `Значение ${JSON.stringify(value)} не подходит к типу ${text}. Дату передайте как {"type":"${DATE}","value":"2026-12-31T00:00:00"}, ссылку как {"type":"${REFERENCE}","value":"Перечисление.Виды.Опт"}.`,
  );
}

const comparisonLines = (tag, { use = true, field, comparisonType = "Equal", value = [] }, place) => {
  const prefix = tag.slice(0, -4);
  if (!COMPARISONS.includes(comparisonType)) throw Error("comparisonType: " + COMPARISONS.join(", ") + ".");
  return [
    [0, `<${tag} xsi:type="${local("dcsset:FilterItemComparison", place)[0]}">`],
    ...(use ? [] : [[1, `<${prefix}use>false</${prefix}use>`]]),
    [1, `<${prefix}left xsi:type="${local("dcscor:Field", place)[0]}">${escaped(fieldName(field))}</${prefix}left>`],
    [1, `<${prefix}comparisonType>${comparisonType}</${prefix}comparisonType>`],
    ...[value]
      .flat()
      .flatMap((v) => valueLines(prefix + "right", v, { scope: place.scope, depth: place.depth + 1 }))
      .map(([depth, text]) => [depth + 1, text]),
    [0, `</${tag}>`],
  ];
};
function comparisonFrom(el) {
  const right = childrenOf(el, "right");
  const row = {
    use: child(el, "use")?.textContent !== "false",
    field: child(el, "left")?.textContent ?? "",
    comparisonType: child(el, "comparisonType")?.textContent ?? kindOf(el),
    ...(right.length && { value: valuesFrom(right) }),
  };
  return writes(el, () => comparisonLines(el.tagName, row, el.parent)) ? row : { ...row, incomplete: true };
}
const row = (el, keys, value) => (el.children.every((c) => keys.includes(c.localName)) ? value : { ...value, incomplete: true });

export {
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
};
