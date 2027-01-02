// Data composition schemas for MCP. The core of the schema editor makes the edits: each one replaces a range
// of the source text, so the rest keeps its bytes. It stays free of the SDK, so tests run it with Node.js alone.
import { addExamples, core, open, rootOf, find, ownerOf, valueOf, load } from "./mcpDcsRead.mjs";
import { addDataParameter, replace, together, confirm, besides, step, idOf, counterpart, failed, set } from "./mcpDcsSet.mjs";
import { lines, forget, print, missing, compare, child, childrenOf, kindOf, only } from "./mcpDcsXml.mjs";
import { findProject } from "./mcpCheck.mjs";

import { queriesOf, queryWarning, readDcs as readSchema } from "./mcpDcsRead.mjs";

export async function readDcs(api, args) {
  if (!args.previewAutofill) {
    if (args.query !== undefined) throw Error("Для проверки query включите previewAutofill.");
    return readSchema(api, args);
  }
  const { projectName, fqn, id, query } = args;
  const { doc, prefix } = await load(api, projectName, fqn);
  forget();
  const schema = open(doc.schema);
  const entry = find(schema, id);
  if (entry.item.kind !== "DataSetQuery") throw Error("Для previewAutofill нужен id набора с запросом.");
  const text = query ?? entry.item.query?.text ?? "";
  const result = queryPreview(entry, text);
  if (result.syntax === "ok") {
    const parsed = core().parseSdbl(text);
    const select = parsed.queries?.filter((q) => q?.type === "Select" && !q.into).at(-1);
    const sources = select?.from ?? [];
    result.sources = sources.flatMap((item) => [item, ...(item.joins ?? [])])
      .map(({ source, alias }) => ({ table: source?.name, alias }));
    result.model = sources.length === 1 && !sources[0].joins?.length && sources[0].source?.type === "Table"
      ? await balanceFields(api, prefix, sources[0], select.fields ?? []) : { state: "notChecked" };
  }
  return { fqn, revision: doc.revision, id, ...result };
}

// Only check direct columns of a known balances table. Never mistake a missing model for a bad query.
async function balanceFields(api, prefix, { source, alias }, fields) {
  const match = /^РегистрНакопления\.([\p{L}_][\p{L}\p{N}_]*)\.Остатки$/iu.exec(source.name);
  if (!match) return { state: "notChecked" };
  const name = match[1];
  let nodes;
  try {
    ({ nodes } = await api("document", prefix + "AccumulationRegisters/" + name + ".xml"));
  } catch {
    return { state: "unavailable", message: "Не удалось прочитать описание регистра в этом проекте." };
  }
  if (nodes[0]?.kind !== "AccumulationRegister") return { state: "unavailable" };
  if (nodes[0].props.some((p) => p.key === "RegisterType" && p.value === "Turnovers"))
    return { state: "unsupported", message: "У оборотного регистра нет таблицы остатков." };
  const names = new Set();
  for (const node of nodes) {
    if (node.kind === "Dimension") names.add(node.name.toLowerCase());
    if (node.kind === "Resource") names.add(node.name.toLowerCase() + "остаток");
  }
  const unknown = [];
  let checked = 0;
  for (const { expression } of fields) {
    const parts = expression?.parts;
    if (expression?.type !== "CompoundIdentifier" || parts.length !== 2 ||
        parts[0].toLowerCase() !== (alias ?? "Остатки").toLowerCase()) continue;
    checked++;
    if (!names.has(parts[1].toLowerCase())) unknown.push(parts.join("."));
  }
  if (!checked) return { state: "notChecked" };
  return unknown.length ? { state: "unknownField", unknown } : { state: "directColumnsChecked", checked };
}

function queryPreview(entry, text) {
  const autoFillFields = !!entry.item.autoFill;
  const check = checkQuery({ id: entry.id, text });
  const output = check.syntax === "ok" ? core().queryResult(text) : null;
  const columns = output?.columns.map((column) => column.name) ?? [];
  const known = new Set(entry.item.fields.map((field) => field.field?.toLowerCase()));
  const result = { ...check, autoFillFields, columns, missing: columns.filter((c) => !known.has(c.toLowerCase())) };
  if (!autoFillFields) return { ...result, stage: "disabled", message: "В наборе отключено autoFillFields." };
  if (check.syntax === "empty") return { ...result, stage: "query", message: "У набора нет текста запроса." };
  if (check.syntax !== "ok") return { ...result, stage: "parse" };
  if (!output) return { ...result, stage: "columns", message: "Разбор завершён, но ядро не поддерживает извлечение колонок этой конструкции." };
  return { ...result, stage: "columnsRead" };
}

export async function createExternalReportDcs(api, { projectName, fqn, ownerRevision }) {
  const [kind, report, member, name, ...rest] = fqn.split(".");
  if (kind !== "ExternalReport" || member !== "Template" || !name || rest.length)
    throw Error("Укажите ExternalReport.ИмяОтчёта.Template.ИмяМакета.");
  const project = await findProject(api, projectName, true);
  if (project.kind !== "external") throw Error("Выберите проект внешнего отчёта.");
  const path = project.prefix + project.entry;
  const { nodes: [owner], revision } = await api("document", path);
  if (owner.kind !== kind || owner.name !== report) throw Error(`В проекте ${projectName} нет отчёта ${report}.`);
  const saved = await api("create", path, { externalMainDcs: true, name, revision: ownerRevision ?? revision });
  return { fqn, ownerRevision: saved.revision, revision: saved.schemaRevision };
}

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
  filter: ["field", "comparisonType", "value", "use"],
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
  const owner = entry && ownerOf(entry);
  if (what === "param" && owner?.kind === "slist" && owner.tag === "dataParameters")
    return addDataParameter(schema, entry, given);
  if (what === "param" && given?.parameter !== undefined)
    throw Error("Для параметра схемы пропустите id. Для значения в варианте укажите id списка, например variant:0/s|dataParameters.");
  const list = { selectionFolder: "selection", filterGroup: "filter" }[what] ?? what;
  const settings = ["selection", "filter", "order", "groupFields"].includes(list);
  const parentMatches = (owner?.kind === "slist" && owner.tag === list) ||
    (owner?.kind === "sitem" && owner.list === list && entry.item.folder);
  if ((what === "field" && owner?.kind !== "set") || (settings && !parentMatches)) {
    const example = entry && addExamples(entry).find((op) => op.what === (what === "field" ? "selection" : list));
    const hint = example ? JSON.stringify(example) : "Укажите id набора для field или id списка настроек для " + list;
    throw Error(`Операция add ${what} неприменима к ${entry?.id ?? "схеме"}. ${hint}`);
  }
  const values = { ...only(given, ADD[what], "value") };
  if (what === "selection" && typeof values.field === "string" && owner.el) {
    const field = values.field.trim().toLowerCase();
    const existing = [...schema.entries.values()].find((row) => {
      const item = ownerOf(row);
      return item?.list === "selection" && item.el?.parent === owner.el && row.item.path?.toLowerCase() === field;
    });
    if (existing) return { schema, id: existing.id };
  }
  if (values.kind !== undefined && !KINDS[what].includes(values.kind)) throw Error("kind: " + KINDS[what].join(", ") + ".");
  // These are written by the edits of a property: the core takes only simple types and values.
  const later =
    { param: ["type"], filter: ["value", "use"], appearance: ["fields", "conditions", "appearance", "presentation"] }[what] ?? [];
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
    if (values[key] !== undefined) after = set(after, added.id, key === "value" ? "right" : key, values[key]).schema;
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
  if (!edit) {
    const preview = queryPreview(entry, entry.item.query?.text ?? "");
    throw Error(`autofill ${entry.id} (${preview.stage}). ${preview.message ?? "Не удалось сформировать изменения."} Проверьте read_dcs с previewAutofill=true.`);
  }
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
  const before = new Map(queriesOf(schema).map((q) => [q.id, q])),
    ids = [],
    warnings = [],
    autofill = [],
    also = [];
  operations.forEach((operation, i) => {
    try {
      const result = apply(schema, operation);
      schema = result.schema;
      ids.push(result.id);
      if (result.warning) warnings.push({ operation: i + 1, ...result.warning });
      if (result.also?.length) also.push({ operation: i + 1, elements: result.also });
      if (result.autofill) autofill.push(result.autofill);
    } catch (error) {
      throw Error(`Ничего не записано. Операция ${i + 1} (${operation.op}): ${error.message}`);
    }
  });
  const { source } = schema, queries = [];
  for (const q of queriesOf(schema)) {
    const old = before.get(q.id);
    if (old?.text !== q.text) queries.push(checkQuery(q));
    else if (old.autoFill === q.autoFill) continue;
    const warning = queryWarning(q);
    if (warning) warnings.push(warning);
  }
  const saved = source === doc.schema ? doc : await api("save", path, { revision, changes: { schema: source } });
  return {
    fqn,
    revision: saved.revision,
    changed: saved.revision !== doc.revision,
    ...(saved.externalBuild && { build: saved.externalBuild }),
    ids,
    ...(warnings.length && { warnings }),
    ...(also.length && { also }),
    ...(queries.length && { queries }),
    ...(autofill.length && { autofill }),
  };
}
