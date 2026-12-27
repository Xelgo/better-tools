import { z } from "zod";
import { api } from "./mcpReader.mjs";
import { borrowReferenceHint, canBorrow } from "./mcpModules.mjs";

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
        throw (missing || project.extension) && error.status === 404 ? Error(await absent()) : error;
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
      (create && kind === "Template" && k === "templatetype" && v === "SpreadsheetDocument") ||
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
