import { z } from "zod";
import { api } from "./mcpReader.mjs";
import { borrowReferenceHint } from "./mcpModules.mjs";

// Only an extension has own and borrowed objects. The answers about a configuration stay without the field.
const origin = (project, node) =>
  project.extension && {
    origin: node?.props.some((p) => p.key === "ObjectBelonging" && p.value === "Adopted") ? "borrowed" : "own",
  };
async function resolve(schema, address, { api: read, missing } = { api }) {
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
      doc = await read("document", path).catch((error) => {
        throw missing && /\[(?:Errno|WinError) [23]\]/.test(error.message) ? Error(missing(address)) : error;
      });
      node = doc.nodes[0];
    } else if (schema.children[kind]?.includes(key)) {
      node = doc.nodes.find((n) => n.parent === node.id && n.kind === key && n.name === name);
    } else throw Error("Недопустимый вид метаданных: " + key);
    if (node?.kind !== key || node.name !== name)
      throw Error(missing ? missing(address) : "Объект не найден: " + address);
    kind = key;
  }
  return { path, doc, node, kind, revision: doc.revision };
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
  if (project.external && create && parts.length === 4 && parts[0] === "ExternalReport" && kind === "Template")
    throw Error("Для первой основной СКД внешнего отчёта используйте create_external_report_dcs.");
  if (project.external && create && (parts.length !== 4 || !["Form", "Attribute"].includes(kind)))
    throw Error("Создайте форму или реквизит внутри выбранного внешнего объекта.");
  const owner = await resolve(schema, create ? ownerFqn : address, project);
  const borrowed = origin(project, owner.node)?.origin === "borrowed";
  if (create && borrowed) {
    const { members } = await project.original(owner).catch((error) => {
      throw Error(`Нельзя добавить ${kind}.${name} в заимствованный объект ${ownerFqn}, оригинал не проверен. ${error.message}`);
    });
    if (members.some((member) => member.toLowerCase() === `${kind}.${name}`.toLowerCase()))
      throw Error(`${address} есть в основной конфигурации. Добавьте его в расширение через borrow_metadata.`);
  }
  const body = { revision: revision ?? owner.revision, changes: {} };
  if ((formType || setAsDefault) && (!create || kind !== "Form"))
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
      (!create && parts.length === 2 && k === "defaultform")
    )) throw Error("Свойство недоступно для изменения во внешнем объекте: " + field.name);
    if (project.external && k === "defaultform") {
      if (v !== "" && (typeof v !== "string" || !v.startsWith(address + ".Form.") ||
          (await resolve(schema, v, project)).kind !== "Form"))
        throw Error("Укажите FQN управляемой формы этого внешнего объекта.");
      body.structure = { forms: { defaults: { DefaultForm: v === "" ? "" : v.split(".").at(-1) } } };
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
      return {
        fqn: address,
        path: project.local(res.item.path),
        ownerRevision: res.revision,
        uuid: res.item.supportId,
        ...origin(project),
      };
    }
    if (!schema.children[owner.kind]?.includes(kind))
      throw Error("Недопустимый вид для " + owner.kind);
    body.structure = { add: [{ ...spec, parent: owner.node.id }] };
  }
  const res = await writeMetadata(project, "save", owner.path, body);
  return { fqn: address, path: owner.path, revision: res.revision, ...origin(project, create ? undefined : owner.node) };
}

export { change, dataType, fullNames, origin, resolve };
