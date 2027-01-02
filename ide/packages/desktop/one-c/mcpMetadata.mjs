import { randomUUID } from "node:crypto";
import { z } from "zod";
import { api } from "./mcpReader.mjs";
import { metadataOrderRevision } from "./mcpMetadataOrder.mjs";
import { borrowReferenceHint, canBorrow } from "./mcpModules.mjs";
import { finalHints, mainDcs, schemaHint, schemaTemplate, validateSchemas } from "./mcpReportDcs.mjs";

// Only an extension has own and borrowed objects. The answers about a configuration stay without the field.
const origin = (project, node) =>
  project.extension && {
    origin: node?.props.some((p) => p.key === "ObjectBelonging" && p.value === "Adopted") ? "borrowed" : "own",
  };
async function borrowAdvice(project, address, fallback) {
  // Проверяем план в службе IDE. Например, команду нельзя заимствовать отдельно по FQN.
  if (await canBorrow(resolve, project, address).catch(() => false))
    return "Добавьте его в расширение через borrow_metadata.";
  return fallback;
}

async function resolve(schema, address, project = { api }) {
  const { api: read, missing } = project;
  async function absent() {
    if (missing) return missing(address);
    if (project.extension) {
      const advice = await borrowAdvice(project, address, "Проверьте имя объекта в get_metadata_objects и его состав в get_metadata_details.");
      return `В расширении "${project.name}" нет ${address}. ${advice}`;
    }
    return "Объект не найден: " + address;
  }
  const external = schema.externalObject;
  if (!address && !external)
    return { path: "Configuration.xml", kind: "Configuration", revision: schema.revision };
  const parts = address.split(".");
  let path, doc, node, kind;
  for (let i = 0; i < parts.length; i += 2) {
    const [key, name] = parts.slice(i, i + 2);
    if (i === 0 && external) {
      if (key !== external.kind || name !== external.name)
        throw Error("Укажите имя и вид выбранного внешнего объекта.");
      path = external.path;
      doc = await read("document", path);
      node = doc.nodes[0];
    } else if (i === 0 ? Object.hasOwn(schema.kinds, key) : schema.descriptors[kind]?.includes(key)) {
      path = (path ? path.slice(0, -4) + "/" : "") + schema.fileFolders[key] + "/" + name + ".xml";
      doc = await read("document", path).catch(async (error) => {
        throw error.status === 404 ? Error(await absent()) : error;
      });
      node = doc.nodes[0];
    } else if (schema.children[kind]?.includes(key)) {
      node = doc.nodes.find((n) => n.parent === node.id && n.kind === key && n.name === name);
    } else throw Error("Недопустимый вид метаданных: " + key);
    if (node?.kind !== key || node.name !== name)
      throw Error(await absent());
    kind = key;
  }
  return { path, doc, node, kind, revision: doc.revision };
}

export function briefProperties(props) {
  const values = Object.create(null);
  // The reader puts the Russian translation first.
  for (const p of props) {
    if (!Object.hasOwn(values, p.key)) values[p.key] = p.items ? p.items.map((item) => item.name) : p.value;
  }
  return values;
}
const registerKinds = new Set(["AccumulationRegister", "InformationRegister", "AccountingRegister", "CalculationRegister"]);

export async function metadataDetails({ objectFqns, full, sections, offset, limit }, project) {
  const include = new Set(sections ?? ["properties", "children", "recorders"]);
  const { api } = project;
  const schema = await api("metadata"),
    objects = [];
  const registers = new Set();
  for (const address of objectFqns.slice(offset, offset + limit)) {
    const { node, revision, doc, path } = await resolve(schema, address, project);
    const members = new Map();
    if (include.has("attributes") || include.has("tabularSections")) {
      for (const child of doc.nodes) {
        if (!members.has(child.parent)) members.set(child.parent, []);
        members.get(child.parent).push(child);
      }
    }
    const attributes = (parent) => (members.get(parent.id) ?? [])
      .filter((n) => n.kind === "Attribute")
      .map((n) => ({ name: n.name, type: briefProperties(n.props).Type ?? null, ...origin(project, n) }));
    const children = !include.has("children") ? [] : node.parent
      ? doc.nodes.filter((n) => n.parent === node.id)
      : (await api("children", path)).flatMap((n) => (n.kind === "group" ? n.children : [n]));
    objects.push({
      fqn: address,
      revision,
      ...(["Enum", "TabularSection"].includes(node.kind) && {
        orderRevision: metadataOrderRevision(project, path, revision, node),
      }),
      ...origin(project, node),
      ...(include.has("properties") && { properties: full ? node.props : briefProperties(node.props) }),
      ...(include.has("attributes") && { attributes: attributes(node) }),
      ...(include.has("tabularSections") && {
        tabularSections: (members.get(node.id) ?? []).filter((n) => n.kind === "TabularSection")
          .map((n) => ({ name: n.name, columns: attributes(n), ...origin(project, n) })),
      }),
      ...(include.has("children") && { children: children.map((n) => ({
        kind: n.kind,
        name: n.name || n.label,
        // Modules and other files of the object have kinds in lower case. Standard attributes belong to the platform.
        ...(project.extension && /^[A-Z]/.test(n.kind) && n.kind !== "StandardAttribute" && (n.props ? origin(project, n) : { origin: n.extensionOrigin ?? "own" })),
      })) }),
    });
    if (include.has("recorders") && !node.parent && registerKinds.has(node.kind)) registers.add(address);
  }
  if (registers.size) {
    const recorders = await api("register-recorders", "Configuration.xml", { objectFqns: [...registers] });
    for (const object of objects) {
      if (registers.has(object.fqn)) object.recorders = recorders[object.fqn];
    }
  }
  const end = offset + objects.length;
  return { objects, total: objectFqns.length, returned: objects.length, nextOffset: end < objectFqns.length ? end : null };
}

const numberSigns = new Map([
  ["any", "Any"],
  ["nonnegative", "Nonnegative"],
  ["любой", "Any"],
  ["неотрицательный", "Nonnegative"],
  ["неотрицательное", "Nonnegative"],
]);
function dataType(raw) {
  const value = String(raw);
  const match = /^(String|Строка|Number|Число)(?:\((\d+)(?:,\s*(\d+)(?:,([^,()]+))?)?\))?$/iu.exec(value);
  if (match) {
    const number = /number|число/iu.test(match[1]);
    let sign;
    if (match[4] !== undefined) {
      // 数值符号是类型限定符，读取器将其与长度和精度一起写入。
      if (!number) throw Error("Допустимый знак задаётся только для числового типа.");
      sign = numberSigns.get(match[4].trim().toLowerCase());
      if (!sign) throw Error("Допустимый знак числа должен быть Any или Nonnegative.");
    }
    return number
      ? { type: "decimal", digits: Number(match[2] || 15), fraction: Number(match[3] || 0), sign }
      : { type: "string", length: Number(match[2] || 50) };
  }
  const [type, reference, ...rest] = value.split(".");
  if (rest.length) throw Error("Некорректный тип данных");
  return {
    type: { Boolean: "boolean", Булево: "boolean", Дата: "DateTime" }[type] || type,
    reference,
  };
}
// The wizard of the IDE starts the name of a new object with the prefix too. Attributes and forms have none.
const prefixed = ({ prefix }, name) => (name.toLowerCase().startsWith(prefix.toLowerCase()) ? name : prefix + name);

/** The next operations of a batch may use the name of a new object without the prefix, in types too. */
async function fullNames(operations, project) {
  if (!project.extension) return operations;
  const schema = await project.api("metadata");
  const renamed = new Map();
  async function full(text) {
    const [kind, name, ...rest] = text.split(".");
    const top = (schema.typeGroups[kind] ?? kind) + "." + name;
    const own = renamed.get(top);
    if (!own) return text;
    for (const place of [project, project.source].filter(Boolean)) {
      const other = await resolve(schema, top, { ...place, missing: () => "absent" }).catch((error) => {
        if (error.message !== "absent") throw error;
      });
      if (other)
        throw Error(
          `Имя ${top} неоднозначно: в пакете создаётся ${own}, но такой объект уже есть в расширении или конфигурации. Ничего не записано. Для нового объекта укажите имя с префиксом, операции с другим выполните отдельным вызовом.`,
        );
    }
    return [kind, own.split(".")[1], ...rest].join(".");
  }
  async function value(v) {
    if (Array.isArray(v)) return Promise.all(v.map(value));
    return typeof v === "string" ? (await Promise.all(v.split("\n").map(full))).join("\n") : v;
  }
  const result = [];
  for (const op of operations) {
    const [kind, name, ...rest] = op.fqn.split(".");
    const created = op.action === "create" && !rest.length;
    const item = { ...op, fqn: created ? op.fqn : await full(op.fqn) };
    if (op.properties)
      item.properties = await Promise.all(
        op.properties.map(async (p) => (/^(synonym|comment)$/i.test(p.name) ? p : { ...p, value: await value(p.value) })),
      );
    result.push(item);
    if (created && prefixed(schema, name) !== name) renamed.set(op.fqn, kind + "." + prefixed(schema, name));
  }
  return result;
}

function selectedChoices(op, index, schema) {
  const kind = op.fqn.split(".").at(-2);
  const fields = schema[kind];
  const selected = new Map();
  for (const { name, value } of op.properties ?? []) {
    const field = fields?.[name.toLowerCase()];
    if (!field?.choices) continue;
    const { choices } = field;
    if (typeof value !== "string" || !Object.hasOwn(choices, value)) {
      const options = Object.entries(choices).map(([key, text]) => `${key} — ${text}`).join(", ");
      const missing = field.name === "RegisterType" && !Object.hasOwn(choices, "Turnovers")
        ? " В этой версии «Обороты» не поддерживаются." : "";
      throw Error(
        `Операция ${index + 1}, ${op.fqn}. Для свойства ${field.name} («${field.label}») передано ${JSON.stringify(value)}. ` +
        `Допустимые значения: ${options}.${missing} Выполнено: 0. Ничего не записано.`,
      );
    }
    selected.set(field.name, { name: field.name, value, display: choices[value] });
  }
  return [...selected.values()];
}

async function prepareBatch(operations, project) {
  const named = await fullNames(operations, project);
  await validateSchemas(named, project, prefixed);
  const schema = !project.external && named.some((op) => op.properties?.length)
    ? await project.api("metadata-choices") : {};
  return named.map((op, index) => ({ op, properties: selectedChoices(op, index, schema) }));
}

// Continuations never outlive the MCP connection. A repeated request returns its original answer,
// including the original continuation, without replaying a successful write.
const batches = new Map();
function retain(key, entry) {
  batches.set(key, entry);
  if (batches.size > 16) batches.delete(batches.keys().next().value);
}

async function verifyBatch(project, batch) {
  for (const [path, { revision, step }] of batch.files) {
    const current = await project.api("document", path).catch((error) => {
      throw Error(`Не удалось сверить шаг ${step} (${path}): ${error.message}`);
    });
    if (!revision || current.revision !== revision)
      throw Error(`Изменился результат шага ${step} (${path}). Ожидалась revision ${revision}, сейчас ${current.revision}. Продолжение с шага ${batch.completed.length + 1} остановлено.`);
  }
}

async function executeBatch(batch, project) {
  const { steps, completed, files } = batch;
  while (completed.length < steps.length) {
    const index = completed.length;
    const { op, properties } = steps[index];
    try {
      const result = await change(op, op.action === "create", project,
        (path, revision) => files.set(path, { revision, step: index + 1 }));
      if (properties.length) result.properties = properties;
      completed.push(result);
    } catch (error) {
      const message = "Выполнено: " + index + ". " + op.fqn + " · " + error.message;
      if (!index) throw Error(message);
      const resumeToken = randomUUID();
      retain(resumeToken, { scope: batch.scope, batch });
      return {
        state: "error", failure: { step: index + 1, fqn: op.fqn, message }, completed: finalHints(completed, steps), resumeToken,
        notStarted: index + 1 < steps.length ? { first: index + 2, last: steps.length } : null,
      };
    }
  }
  return { completed: finalHints(completed, steps) };
}

export async function applyBatch({ operations, resumeToken, requestId }, project) {
  const scope = JSON.stringify([project.id, project.projectPath, project.name]);
  const key = resumeToken ?? (requestId && "initial:" + requestId);
  const prior = batches.get(key);
  const signature = JSON.stringify(operations);
  if (prior && prior.scope !== scope) throw Error("Пакет относится к другому проекту.");
  if (prior?.answer) {
    if (prior.signature !== signature) throw Error("С этим идентификатором уже передан другой запрос.");
    return prior.answer;
  }
  if (resumeToken && (!prior?.batch || operations.length !== 1 || requestId))
    throw Error("Для продолжения нужны действующий resumeToken и одна операция без requestId.");
  const run = async () => {
    const steps = await prepareBatch(operations, project);
    if (!prior) return executeBatch({ scope, steps, completed: [], files: new Map() }, project);
    const batch = prior.batch;
    const failed = batch.steps[batch.completed.length].op;
    if (failed.action !== steps[0].op.action || failed.fqn !== steps[0].op.fqn)
      throw Error(`Передайте исправленный шаг ${batch.completed.length + 1} (${failed.action} ${failed.fqn}).`);
    await verifyBatch(project, batch);
    batch.steps[batch.completed.length] = steps[0];
    return executeBatch(batch, project);
  };
  const answer = run();
  if (key) retain(key, { scope, signature, answer });
  try {
    return await answer;
  } catch (error) {
    if (key && batches.get(key)?.answer === answer) {
      if (prior) retain(key, prior);
      else batches.delete(key);
    }
    throw error;
  }
}

async function writeMetadata(project, route, path, body) {
  try {
    return await project.api(route, path, body);
  } catch (error) {
    const hint = await borrowReferenceHint(resolve, project, error.missingTypeReference).catch(() => undefined);
    if (hint) throw Error(hint);
    throw error;
  }
}

async function change(
  { fqn: address, revision, properties: fields = [], formType, formFields, setAsDefault },
  create,
  project,
  remember,
) {
  const { api, extension } = project;
  const schema = await api("metadata");
  const parts = address.split(".");
  let [kind, name] = parts.slice(-2);
  if (create && extension && parts.length === 2) {
    name = prefixed(schema, name);
    address = kind + "." + name;
  }
  const ownerFqn = parts.slice(0, -2).join(".");
  if (project.external && create && parts.length === 4 && kind === "Template") {
    const owner = await resolve(schema, ownerFqn, project);
    const type = fields.find((p) => p.name.toLowerCase() === "templatetype")?.value;
    if (type === "DataCompositionSchema") {
      if (owner.kind !== "ExternalReport")
        throw Error("Для создания основной СКД выберите внешний отчёт из list_projects.");
      const current = owner.node.props.find((p) => p.key === "MainDataCompositionSchema")?.value;
      if (current) throw Error(`Основная СКД уже назначена. Прочитайте ${current} через read_dcs.`);
      throw Error("Если в отчёте ещё нет СКД, создайте первую через create_external_report_dcs. Укажите свободное имя макета.");
    }
    if (type !== "SpreadsheetDocument")
      throw Error("Для табличного макета укажите TemplateType=SpreadsheetDocument.");
  }
  if (project.external && create) {
    const member = parts.length === 4 && ["Form", "Attribute", "TabularSection", "Template"].includes(kind);
    const column = parts.length === 6 && parts[2] === "TabularSection" && kind === "Attribute";
    if (!member && !column)
      throw Error("Укажите форму, макет, реквизит или табличную часть внешнего объекта. Для колонки используйте TabularSection.Имя.Attribute.Имя.");
  }
  const owner = await resolve(schema, create ? ownerFqn : address, project);
  const borrowed = origin(project, owner.node)?.origin === "borrowed";
  const dcs = create && schemaTemplate(address, fields);
  // A batch already checked all references, including those created by earlier steps.
  if (!remember && (kind === "Report" || kind === "Template"))
    await validateSchemas([{ action: create ? "create" : "modify", fqn: address, properties: fields, setAsDefault }], project, prefixed);
  if (create && borrowed) {
    const { members } = await project.original(owner).catch((error) => {
      throw Error(`Нельзя добавить ${kind}.${name} в заимствованный объект ${ownerFqn}, оригинал не проверен. ${error.message}`);
    });
    if (members.some((member) => member.toLowerCase() === `${kind}.${name}`.toLowerCase())) {
      const advice = await borrowAdvice(project, address, "Для собственного элемента расширения выберите другое имя.");
      throw Error(`${address} есть в основной конфигурации. ${advice}`);
    }
  }
  const body = { revision: revision ?? owner.revision, changes: {} };
  if ((formType || (setAsDefault && !dcs)) && (!create || kind !== "Form"))
    throw Error("Нужна новая форма объекта");
  if (formFields) {
    const supported =
      (["CHOICE", "FOLDER_CHOICE"].includes(formType) && schema.choiceFormFields) ||
      (owner.kind === "ChartOfAccounts" && formType === "LIST" && schema.accountListFormFields) ||
      (owner.kind === "Catalog" && schema.catalogFormFields) ||
      (owner.kind === "Document" && schema.documentFormFields);
    if (!create || kind !== "Form" || !supported)
      throw Error("Поля можно выбрать для формы выбора, элемента или списка справочника, документа и списка счетов. Проверьте версию службы Better Tools.");
  }
  const spec = { kind, name, formType, formFields, setAsDefault, createRights: kind === "Role" };
  if (create && kind === "Form" && !formType && owner.kind === "Catalog") spec.formType = "OBJECT";
  if (create && kind === "Resource") spec.type = "decimal";
  const values = {};
  for (const field of fields) {
    const k = field.name.toLowerCase(),
      v = field.value;
    if (project.external && !(
      k === "synonym" || k === "comment" ||
      (kind === "Attribute" && k === "type") ||
      (create && kind === "Template" && k === "templatetype" && v === "SpreadsheetDocument") ||
      (!create && parts.length === 2 && k === "defaultform")
    )) throw Error("Свойство недоступно для изменения во внешнем объекте: " + field.name);
    if (project.external && k === "defaultform") {
      if (v !== "" && (typeof v !== "string" || !v.startsWith(address + ".Form.") ||
          (await resolve(schema, v, project)).kind !== "Form"))
        throw Error("Укажите FQN управляемой формы этого внешнего объекта.");
      body.structure = { forms: { defaults: { DefaultForm: v === "" ? "" : v.split(".").at(-1) } } };
    } else if (!create && kind === "Report" && k === mainDcs.toLowerCase()) {
      body.changes[mainDcs] = v;
    } else if (k === "type") {
      if (!schema.typed.includes(kind)) throw Error("У объекта нет редактируемого типа.");
      if (create) Object.assign(spec, dataType(v));
      else if (borrowed)
        throw Error("Тип заимствованного объекта через MCP не меняется: режимы проверки и расширения типа задаёт пользователь в IDE.");
      else body.structure = { ...body.structure, types: { [owner.node.id]: dataType(v) } };
    } else if (create && k === "templatetype" && ["CommonTemplate", "Template"].includes(kind)) {
      spec.templateType = z
        .enum([
          "SpreadsheetDocument",
          "DataCompositionSchema",
          "TextDocument",
          "HTMLDocument",
          "BinaryData",
          "ActiveDocument",
          "GeographicalSchema",
          "GraphicalSchema",
          "DataCompositionAppearanceTemplate",
          "AddIn",
        ])
        .parse(v);
    } else if (create && (k === "synonym" || k === "comment" || k === "reference")) {
      spec[k] = String(v);
    } else if (!create && k === "registerrecords" && Array.isArray(v)) {
      body.structure = { ...body.structure, registers: v };
    } else {
      const value = Array.isArray(v) ? v.join("\n") : String(v);
      if (create) values[k] = value;
      else {
        const p = owner.node.props.find((p) => p.key.toLowerCase() === k);
        if (!p)
          throw Error(
            "Нет свойства " + field.name + (borrowed ? ". Объект заимствован, остальные его свойства заданы в основной конфигурации." : ""),
          );
        if (p.language !== undefined) throw Error("У свойства " + field.name + " нет русского перевода.");
        body.changes[p.id] = value;
      }
    }
  }
  if (create) {
    if (Object.keys(values).length) spec.properties = values;
    if (owner.kind === "Configuration" || schema.descriptors[owner.kind]?.includes(kind)) {
      const res = await writeMetadata(project, "create", owner.path, { ...spec, revision: body.revision });
      remember?.(owner.path, res.revision);
      remember?.(project.local(res.item.path), res.createdRevision);
      return {
        fqn: address,
        path: project.local(res.item.path),
        ownerRevision: res.revision,
        ...(dcs && !setAsDefault && !borrowed && !owner.node.props.some((p) => p.key === mainDcs && p.value)
          && { hint: schemaHint(address) }),
        uuid: res.item.supportId,
        ...origin(project),
      };
    }
    if (!schema.children[owner.kind]?.includes(kind))
      throw Error("Недопустимый вид для " + owner.kind);
    body.structure = { add: [{ ...spec, parent: owner.node.id }] };
  }
  const res = await writeMetadata(project, "save", owner.path, body);
  remember?.(owner.path, res.revision);
  return { fqn: address, path: owner.path, revision: res.revision, ...origin(project, create ? undefined : owner.node) };
}

export { change, dataType, fullNames, origin, resolve };
