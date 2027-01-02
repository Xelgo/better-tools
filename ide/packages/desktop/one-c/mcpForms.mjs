// Tools of managed forms for MCP. They are registered in the order of mcp.mjs.
import { z } from "zod";
import { api } from "./mcpReader.mjs";
import { formProject, languageHint } from "./mcpModules.mjs";
import { registerFormRenameTool } from "./mcpFormRename.mjs";
import "./web/formCommon.js";

const { checkFormSource } = globalThis;
const choiceList = z.array(z.strictObject({
  type: z.enum(["xs:string", "xs:decimal", "xs:boolean", "xs:dateTime"]),
  value: z.string().describe("Точный текст значения. Для дат ГГГГ-ММ-ДДTчч:мм:сс, для булевых true или false."),
  title: z.string(),
  sourceIndex: z.number().int().nonnegative().optional().describe("Сохраните sourceIndex строки при изменении, копировании и перемещении, чтобы перенести переводы. Для новой строки пропустите."),
}));
const visibility = z.strictObject({ common: z.boolean(), roles: z.record(z.string(), z.boolean()) });
const commandSet = z.array(z.string().min(1)).describe("Исключённые команды из choices без повторов. [] возвращает все команды.");
const titleChanges = z.array(z.union([
  z.strictObject({ name: z.literal("TitleFormatted"), value: z.boolean() }),
  z.strictObject({ name: z.literal("Title"), value: z.string(), language: z.string().optional() }),
])).max(128);
const structuredProperties = z.array(z.union([
  z.strictObject({ name: z.literal("ChoiceList"), value: choiceList }),
  z.strictObject({ name: z.literal("UserVisible"), value: visibility }),
  z.strictObject({ name: z.literal("CommandSet"), value: commandSet }),
])).length(1);

// Keep the reader's distinction between a borrowed member and a read-only member of the original.
function bindings(doc, project, brief = false) {
  const info = doc.bindingInfo;
  if (!project.extension && !brief) return info;
  const nodes = [...doc.nodes, ...(doc.baseFormAttributes ?? []), ...(doc.baseFormMembers ?? [])];
  const members = (kind, rows = []) => {
    const byName = new Map(rows.map((row) => [row.name, row]));
    return nodes.filter((n) => n.kind === kind && (kind === "Button" || n.parent === "0"))
      .map((n) => {
        const item = { name: n.name, ...byName.get(n.name) };
        if (project.extension) item.origin = n.extensionOrigin ?? "own";
        if (brief && kind === "Attribute") {
          item.types = info.mainAttribute?.name === n.name ? info.mainAttribute.types : doc.formPaths?.[n.name]?.types;
          if (!item.types?.length) item.dataType = n.props.find(p => p.key === "Type")?.value;
        }
        if (item.origin === "source" && doc.extensionForm?.minimal) {
          if (kind === "Command") item.handler = n.props.find(p => p.key === "Action")?.value || "";
          if (kind === "Button") item.command = n.props.find(p => p.key === "CommandName")?.value || "";
        }
        return item;
      });
  };
  if (!project.extension) return { ...info, attributes: members("Attribute") };
  return { ...info, attributes: members("Attribute"), commands: members("Command", info.commands),
    buttons: members("Button", info.buttons), extensionForm: doc.extensionForm, stamp: doc.stamp };
}

function sourceProperties(selected) {
  const key = p => p.key + ":" + (p.language ?? "ru");
  const others = selected.slice(1).map(n => new Map(n.props.map(p => [key(p), p.value])));
  return selected[0].props.filter(p => others.every(index => index.has(key(p))))
    .map(p => ({ ...p, kind: "readonly", mixed: others.some(index => index.get(key(p)) !== p.value) }));
}

function elementInfo(node, doc) {
  const view = node.props.find((p) => p.key === "ElementKind");
  const dataPath = node.props.find((p) => p.key === "DataPath")?.value;
  const path = doc.formPaths?.[dataPath];
  return {
    ref: node.id, name: node.name, kind: node.kind, elementType: node.elementType,
    display: view?.display, origin: node.extensionOrigin, dataPath,
    types: path?.types, dataType: path?.dataType,
  };
}

function propertyValue(p) {
  if (p.mixed) return null;
  if (p.kind === "choiceList") return p.choiceItems;
  if (p.kind === "userVisible" || p.kind === "commandSet") return JSON.parse(p.value);
  return p.value;
}

function palette(doc, selected, common, byId) {
  const single = selected.length === 1 ? selected[0] : null;
  const target = single && doc.bindingInfo?.eventTargets?.[single.id];
  const layout = globalThis.formControlLayout(single, doc.formPaths);
  const properties = single?.elementType && !layout ? globalThis.formControlProperties(single.props) : single?.props ?? common;
  const events = doc.bindingInfo?.eventTypes?.[target?.type] ?? [];
  const writable = new Set(common.filter((p) => p.kind !== "readonly" && (!p.language || p.titleTranslation)).map((p) => p.id));
  const choices = (p) => single && p.kind === "dataPath"
    ? Object.fromEntries(globalThis.formFieldPaths(doc.formPaths, byId, single).map(([key, entry]) => [key, entry.title || key]))
    : p.choices;
  return {
    revision: doc.revision,
    elements: selected.map((node) => elementInfo(node, doc)),
    visibilityRoles: single?.props.some((p) => p.kind === "userVisible") ? doc.visibilityRoles : undefined,
    properties: properties.map((p) => ({
      key: p.key, language: p.language, label: p.label, group: p.group,
      kind: p.kind, editor: globalThis.formPropertyEditor(p),
      readOnly: !writable.has(p.id) || Boolean(p.disabled),
      value: propertyValue(p), mixed: Boolean(p.mixed), valueTypes: p.valueTypes,
      display: single ? p.display : undefined,
      choices: choices(p), max: p.max, default: p.default, implicit: single ? p.implicit : undefined,
    })),
    events: single ? (layout ? layout.events(events) : events).map((event) => ({
      ...event, bindings: target.bindings[event.event] ?? [],
    })) : undefined,
  };
}

function attributeType(type, dataType) {
  if (!Array.isArray(type)) return dataType(type);
  const types = type.map((value) => {
    const entry = dataType(value);
    // 单类型命令会在读取器内展开日期限定符，复合类型需要显式传递。
    return ["Date", "Time", "DateTime"].includes(entry.type) && entry.reference === undefined
      ? { type: "dateTime", fractions: entry.type } : entry;
  });
  return { types };
}

function structuralChange(selected, common, changes) {
  const change = changes.find(({ name }) => ["ElementKind", "DataPath", "ChoiceList", "UserVisible", "CommandSet"].includes(name));
  if (!change) return;
  if (selected.length !== 1 || changes.length !== 1)
    throw Error("Свойство " + change.name + " меняется отдельно для одного элемента формы");
  const { name, value } = change;
  const prop = common.find((p) => p.key === name);
  const element = selected[0].name;
  if (prop?.kind === "commandSet" && commandSet.safeParse(value).success) {
    if (new Set(value).size !== value.length || value.some(id => !prop.choices.includes(id)))
      throw Error("Укажите исключённые команды из CommandSet.choices без повторов");
    return { changeCommandSet: { name: element, excluded: value } };
  }
  if (prop?.kind === "choiceList" && choiceList.safeParse(value).success)
    return { changeChoices: { name: element, items: value } };
  if (prop?.kind === "userVisible" && visibility.safeParse(value).success)
    return { changeVisibility: { name: element, ...value } };
  if (typeof value === "string" && prop?.kind === "dataPath")
    return { changeDataPath: { name: element, dataPath: value } };
  if (name !== "ElementKind" || typeof value !== "string" || prop?.kind !== "choice")
    throw Error("Недоступное свойство или неверное значение " + name);
  if (!Object.hasOwn(prop.choices, value))
    throw Error("Выберите доступный вид элемента из ElementKind.choices");
  return { changeKind: { name: element, kind: value } };
}

function layout(doc, project) {
  if (!project.extension) return doc.layout;
  const nodes = new Map(doc.nodes.map((n) => [n.id, n]));
  function mark(item) {
    const node = nodes.get(item.ref);
    item.origin = node?.extensionOrigin ?? (doc.bindingInfo.borrowed ? "unknown" : "own");
    if (node?.extensionChanged) item.changed = true;
    item.children.forEach(mark);
    item.bar.forEach(mark);
  }
  mark(doc.layout);
  doc.layout.origin = doc.bindingInfo.borrowed ? "borrowed" : "own";
  return doc.layout;
}

function briefLayout(item) {
  const { kind, ref, name, data, origin, changed, barRef, children, bar } = item;
  const result = { kind, ref, name, data, origin, changed, barRef,
    children: children.map(briefLayout), bar: bar.map(briefLayout) };
  if (item.title) result.title = item.title;
  for (const key of ["SearchStringAddition", "SearchControlAddition", "ViewStatusAddition"]) {
    if (item[key]) result[key] = { ref: item[key].ref };
  }
  return result;
}

function commandTooltip(doc, command) {
  const commands = doc.nodes.filter(
    (n) => n.kind === "Command" && n.parent === "0" && n.name === command,
  );
  if (commands.length !== 1) throw Error("Укажите имя команды, сохранённой в этой форме");
  const props = commands[0].props.filter((p) => p.key === "ToolTip");
  const russian = props.filter((p) => p.language === undefined);
  if (russian.length !== 1 || russian[0].kind !== "multiline")
    throw Error("Подсказка команды недоступна для редактирования");
  return {
    russian: russian[0],
    translations: Object.fromEntries(props.filter((p) => p.language).map((p) => [p.language, p.value])),
  };
}

export function registerFormTools(register, { fqn, properties, fieldNames, resolve, dataType }) {
  // 表单和事件共用项目解析，避免单个编辑工具漏掉外部对象。
  function tool(name, description, schema, run, change = true) {
    register(name, description, { projectName: z.string(), ...schema },
      async (args) => run(args, await formProject(api, args, change)), false);
  }

  async function formFile(project, formPath, schema) {
    const { path, kind } = await resolve(schema ?? await project.api("metadata"), formPath, project);
    if (!["Form", "CommonForm"].includes(kind)) throw Error("Нужна форма");
    return path.slice(0, -4) + "/Ext/Form.xml";
  }
  registerFormRenameTool(tool, { fqn, formFile });
  registerDynamicList(tool, fqn, formFile);
  tool(
    "add_form_fields",
    "Добавить поля в сохранённую форму элемента справочника (OBJECT). fields — имена реквизитов, например Наименование. Для новой формы списка (LIST) задайте колонки через formFields в create_metadata. Настройки списка меняйте через form_dynamic_list, колонки через add_form_element. Повторы запрещены.",
    { formPath: fqn, fields: fieldNames, revision: z.string().optional() },
    async ({ formPath, fields, revision }, project) => {
      const { api } = project;
      if (project.external)
        throw Error("add_form_fields работает только с формой элемента справочника. Для внешней формы используйте add_form_element с dataPath из get_form_layout_snapshot.");
      const schema = await api("metadata");
      if (!schema.catalogFormFields)
        throw Error("Обновите службу Better Tools для добавления полей.");
      if (!/^Catalog\.[^.]+\.Form\.[^.]+$/.test(formPath)) throw Error("Нужна форма справочника");
      const file = await formFile(project, formPath, schema);
      const doc = project.extension || revision === undefined ? await api("document", file) : null;
      if (doc?.extensionForm?.minimal) {
        const main = doc.baseFormAttributes.find(n => n.props.some(p => p.key === "MainAttribute" && p.value === "true"));
        checkFormSource(doc, { controls: fields, attribute: main?.name });
      }
      const current = revision ?? doc.revision;
      const res = await api("save", file, { revision: current, changes: {}, formFields: fields });
      return { formPath, revision: res.revision, fields };
    },
  );
  tool(
    "bind_form_command",
    "Связать кнопку с командой управляемой формы и клиентской процедурой, в том числе во внешнем объекте. Несуществующие кнопка и команда создаются. Для новой процедуры укажите createHandler. Создание процедуры обновит открытый модуль и может заменить черновик. Сначала получите обе версии через get_form_layout_snapshot.",
    {
      formPath: fqn,
      button: z
        .string()
        .min(1)
        .max(80)
        .optional()
        .describe("Без button команда сохраняется без размещения."),
      before: z.string().min(1).max(80).optional(),
      command: z.string().min(1).max(80),
      handler: z.string().min(1).max(80),
      title: z.string().max(255).optional(),
      generation: z.enum(["client", "serverNoContext", "server"]).optional(),
      createHandler: z.boolean().default(false),
      revision: z.string(),
      moduleRevision: z.string(),
    },
    saveBinding,
  );
  tool(
    "bind_form_event",
    "Событие формы или элемента из events и eventTargets полного снимка (без brief=true). Для внешнего отчёта или обработки укажите в projectName имя объекта или общей папки. Для заимствованных укажите callType. При createHandler имя можно пропустить. Создание процедуры обновит открытый модуль и может заменить черновик. Пустой handler снимает привязку.",
    {
      formPath: fqn,
      event: z.string().min(1),
      elementRef: z.string().optional(),
      handler: z.string().max(80).optional(),
      generation: z.enum(["client", "serverNoContext", "server"]).optional(),
      callType: z.enum(["before", "after", "instead"]).optional(),
      createHandler: z.boolean().default(false),
      revision: z.string(),
      moduleRevision: z.string(),
    },
    saveBinding,
  );
  async function saveBinding({ projectName: _projectName, formPath, revision, ...bindCommand }, project) {
    const { api } = project;
    const file = await formFile(project, formPath);
    const current = await api("document", file);
    const { bindingInfo } = current;
    checkFormSource(current, { refs: [bindCommand.elementRef], controls: [bindCommand.button, bindCommand.before],
      command: bindCommand.command });
    if (!bindingInfo) throw Error("Обновите службу Better Tools.");
    if (bindCommand.createHandler && bindCommand.handler === undefined)
      bindCommand.handler = globalThis.formHandler.generated(bindingInfo, bindCommand);
    const doc = await api("save", file, { revision, bindCommand });
    return { formPath, revision: doc.revision, ...bindings(doc, project), ...languageHint(project.name, doc) };
  }
  tool(
    "form_command_tooltip",
    "Прочитать или изменить подсказку команды управляемой формы. Возьмите command и revision из get_form_layout_snapshot. Для связанной кнопки используйте имя после Form.Command. в buttons[].command. Без toolTip инструмент читает, строка меняет русский перевод, пустая строка убирает его. Другие переводы сохраняются.",
    {
      formPath: fqn,
      command: z.string().min(1).max(80),
      revision: z.string(),
      toolTip: z.string().max(65535).optional(),
    },
    async ({ formPath, command, revision, toolTip }, project) => {
      const { api } = project;
      const file = await formFile(project, formPath);
      const doc = await api("document", file);
      if (doc.revision !== revision) throw Error("Версия формы изменилась");
      let { russian, translations } = commandTooltip(doc, command);
      if (toolTip !== undefined) {
        const saved = await api("save", file, {
          revision, changes: { [russian.id]: toolTip }, pictureStamps: doc.pictureStamps,
        });
        revision = saved.revision;
        ({ russian, translations } = commandTooltip(saved, command));
      }
      return { formPath, command, revision, toolTip: russian.value, translations };
    },
  );
  tool(
    "form_element_properties",
    "Передайте refs и revision из снимка формы. Для одного элемента доступны тип, вид, свойства и события, для нескольких — общие свойства. Для таблицы набор свойств зависит от источника. Явно заданные в XML значения остаются видны. Без changes только читает. Для записи передайте пары name/value для свойств с readOnly=false. Значение default удаляет явно заданное свойство. EnableContentChange соответствует флажку в Конфигураторе. Значение false в MCP записывается как true в XML, true в MCP возвращает значение по умолчанию без тега. По одному для одного элемента меняйте ElementKind (ключ choices), DataPath (путь), ChoiceList (массив {type, value, title}, тип из valueTypes), UserVisible ({common, roles} с именами из visibilityRoles), CommandSet (массив исключённых команд из choices). У одной декорации TitleFormatted включает разметку сразу для всех языков. Пример changes — [{name:\"TitleFormatted\",value:true},{name:\"Title\",language:\"ru\",value:\"<b>Текст</>\"},{name:\"Title\",language:\"en\",value:\"<b>Text</>\"}]. Коды языков берите из строк Title, по умолчанию ru. Затем обновите снимок. Элементы с origin=source доступны только для чтения.",
    {
      formPath: fqn,
      refs: z.array(z.string()).min(1).max(1000),
      revision: z.string(),
      changes: z.union([properties, structuredProperties, titleChanges]).optional(),
    },
    async ({ formPath, refs, revision, changes }, project) => {
      const { api } = project;
      const file = await formFile(project, formPath);
      const doc = await api("document", file);
      if (doc.revision !== revision) throw Error("Версия формы изменилась");
      if (changes?.length) checkFormSource(doc, { refs });
      const byId = new Map(doc.nodes.map((n) => [n.id, n]));
      const reference = refs.length === 1 && globalThis.formListReference(byId.get(refs[0]), doc.formPaths);
      if (reference) {
        const { fields } = await api("preview", file, { revision, listReference: reference });
        Object.assign(doc.formPaths, fields);
      }
      const proposed = new Map(changes?.map(({ name, value }) => [name, String(value)]));
      const selected = [...new Set(refs)].map(id => {
        const node = byId.get(id);
        const draft = {};
        for (const prop of node?.props ?? []) {
          if (proposed.has(prop.key)) draft[prop.id] = proposed.get(prop.key);
        }
        return globalThis.formPaletteNode(node, doc.formPaths, draft);
      });
      const source = selected.some(n => n?.extensionOrigin === "source");
      if (selected.some(n => !globalThis.hasFormPalette(n) && n?.extensionOrigin !== "source")) throw Error("Нужны элементы формы");
      const common = source ? sourceProperties(selected) : globalThis.commonFormProperties(selected);
      const single = selected.length === 1 && selected[0];
      if (single && !source && single.support !== 0) {
        common.push(...single.props.filter((p) => ["dataPath", "choiceList", "userVisible", "commandSet"].includes(p.kind) && !p.disabled));
      }
      if (single && !source && single.support && single.props.some(p => p.key === "TitleFormatted")) {
        // Для одной декорации используем те же адреса переводов, что и у помощника заголовка.
        for (const p of single.props) {
          if (p.disabled || !["TitleFormatted", "Title"].includes(p.key) || !["bool", "multiline"].includes(p.kind)) continue;
          const item = common.find(entry => entry.id === p.id);
          if (item) item.titleTranslation = true;
          else common.push({ ...p, ids: [p.id], titleTranslation: true });
        }
      }
      if (!changes?.length) return palette(doc, selected, common, byId);
      for (const {name} of changes) {
        const missing = selected.find(node => !node.props.some(p => p.key === name && !p.disabled));
        if (missing) {
          const original = byId.get(missing.id);
          const reason = original.props.some(p => p.key === name)
            ? "Проверьте свойство " + globalThis.formPropertyDependency(missing.kind, name) + "."
            : "Проверьте вид элемента.";
          throw Error("Недоступное общее свойство " + name + " · " + missing.kind + " (" + missing.name + "). " + reason);
        }
      }
      const step = structuralChange(selected, common, changes);
      if (step) {
        const saved = await api("save", file, {
          revision, changes: {}, structure: { formSteps: [step] }, pictureStamps: doc.pictureStamps,
        });
        return { revision: saved.revision, updated: 1, ...languageHint(project.name, saved) };
      }
      const patch = {};
      for (const { name, value, language = "ru" } of changes) {
        const prop = common.find((p) => p.key === name && (p.language ?? "ru") === language &&
          (language === "ru" || p.titleTranslation));
        if (!prop && language !== "ru") throw Error("Недоступен перевод заголовка для языка " + language);
        if (prop && Object.hasOwn(patch, prop.id)) throw Error("Свойство указано дважды · " + name);
        if (!prop && common.some((p) => p.key === name))
          throw Error("У свойства " + name + " нет русского перевода, общего для всех элементов.");
        if (!prop || Array.isArray(value)) throw Error("Недоступное общее свойство " + name);
        if (project.extension && prop.kind === "picture" && String(value).startsWith("CommonPicture."))
          await resolve(await api("metadata"), fqn.parse(value), project);
        for (const id of prop.ids) patch[id] = String(value);
      }
      const saved = await api("save", file, { revision, changes: patch, pictureStamps: doc.pictureStamps });
      return { revision: saved.revision, updated: selected.length, ...languageHint(project.name, saved) };
    },
  );
  tool(
    "add_form_element",
    "Добавить элемент управляемой формы, в том числе во внешнем объекте. Для dataPaths, formElementKinds и formFieldKinds запросите полный снимок без brief=true. Для dataPath можно задать kind из dataPaths[путь].kinds или оставить вид по умолчанию. Без привязки возьмите kind из formElementKinds либо formFieldKinds для полей. parent и before — имена контейнера и следующего элемента, source — таблица дополнения. Для реквизита формы укажите kind=Attribute, name и type как в create_metadata. Для списка используйте form_dynamic_list. Для таблицы списка columns задаёт пути колонок в нужном порядке, [] создаёт пустую таблицу. Чтобы добавить несколько колонок в готовую таблицу или группу колонок, передайте parent и columns без dataPath.",
    {
      formPath: fqn,
      revision: z.string(),
      dataPath: z.string().optional(),
      columns: z.array(z.string().min(1)).max(1000).optional(),
      name: z.string().optional(),
      title: z.string().optional(),
      type: z.union([z.string().min(1), z.array(z.string().min(1)).min(1)]).optional()
        .describe('Для Attribute укажите простой тип, например TextDocument, или составной, например ["String(50)","Number(12,2)"].'),
      kind: z.enum([
        "Attribute", "InputField", "LabelField", "CheckBoxField", "PictureField", "RadioButtonField",
        "SpreadSheetDocumentField", "TextDocumentField", "CalendarField", "PeriodField", "ProgressBarField",
        "TrackBarField", "ChartField", "GanttChartField", "DendrogramField", "GraphicalSchemaField",
        "HTMLDocumentField", "GeographicalSchemaField", "FormattedDocumentField", "PlannerField", "PDFDocumentField",
        "Table", "ColumnGroup", "UsualGroup", "InvisibleGroup",
        "Pages", "Page", "CommandBar", "Button", "Popup", "ButtonGroup", "LabelDecoration", "PictureDecoration",
        "FormItemAddition",
      ]).optional(),
      command: z.string().max(80).optional()
        .describe("Команда формы для Button, новая создаётся. Без команды 1С не показывает кнопку."),
      source: z.string().optional(),
      additionType: z.enum(["SearchStringRepresentation", "ViewStatusRepresentation", "SearchControl"]).optional(),
      parent: z.string().optional(),
      before: z.string().optional(),
    },
    async ({ projectName: _projectName, formPath, revision, ...element }, project) => {
      const { api } = project;
      const file = await formFile(project, formPath);
      const doc = await api("document", file);
      if (!doc.formPaths)
        throw Error("Перезапустите Better Tools для добавления элемента");
      const { kind, name, type, ...options } = element;
      const attribute = kind === "Attribute";
      checkFormSource(doc, {
        controls: [element.parent, element.before, element.source, attribute ? undefined : name],
        attribute: attribute ? name : element.dataPath?.split(".")[0], command: element.command,
      });
      for (const path of element.columns ?? []) checkFormSource(doc, { attribute: path.split(".")[0] });
      if (attribute ? !name || !type || Object.keys(options).length : type !== undefined)
        throw Error("Для Attribute нужны name и type без параметров размещения. Для других элементов уберите type.");
      const step = attribute ? { attribute: { name, ...attributeType(type, dataType) } } : { element };
      const saved = await api("save", file, {
        revision,
        changes: {},
        structure: { formSteps: [step] },
      });
      if (saved.addedElement?.names)
        return { revision: saved.revision, names: saved.addedElement.names, ...languageHint(project.name, saved) };
      return { revision: saved.revision, name: saved.addedElement, dataPath: element.dataPath, ...languageHint(project.name, saved) };
    },
  );
  tool(
    "remove_form_elements",
    "Убрать элементы с формы вместе с вложенными. Укажите ref элементов и revision из get_form_layout_snapshot. Данные и модуль сохраняются.",
    { formPath: fqn, refs: z.array(z.string()).min(1), revision: z.string() },
    async ({ formPath, refs, revision }, project) => {
      const { api } = project;
      const file = await formFile(project, formPath);
      const doc = await api("document", file);
      checkFormSource(doc, { refs });
      if (!doc.canRemoveFormItems)
        throw Error("Перезапустите Better Tools для удаления элементов формы");
      const saved = await api("save", file, {
        revision, changes: {}, removeFormItems: refs, pictureStamps: doc.pictureStamps,
      });
      return { revision: saved.revision, removed: refs.length };
    },
  );
  tool(
    "move_form_element",
    "Переместить элемент до или после другого в той же группе. Имена и revision из get_form_layout_snapshot.",
    {
      formPath: fqn,
      element: z.string(),
      target: z.string(),
      position: z.enum(["before", "after"]),
      revision: z.string(),
    },
    async ({ formPath, element, target, position, revision }, project) => {
      const { api } = project;
      const file = await formFile(project, formPath);
      const doc = await api("document", file);
      checkFormSource(doc, { controls: [element, target] });
      const source = doc.nodes.find((n) => n.orderGroup && n.name === element);
      if (!source) throw Error("Нет такого элемента");
      const siblings = doc.nodes.filter((n) => n.orderGroup === source.orderGroup);
      const list = siblings.filter((n) => n !== source);
      const index = list.findIndex((n) => n.name === target);
      if (index < 0) throw Error("Нужен другой элемент той же группы");
      list.splice(index + Number(position === "after"), 0, source);
      const orders = Object.fromEntries(
        list.flatMap((n, i) => (n === siblings[i] ? [] : [[n.id, siblings[i].id]])),
      );
      const saved = await api("save", file, { revision, changes: {}, orders, moveFormItem: source.id });
      return { revision: saved.revision, order: list.map((n) => n.name) };
    },
  );
  tool(
    "copy_form_group",
    "Скопировать группу со всем поддеревом в той же форме. Имя группы и revision возьмите из get_form_layout_snapshot. По умолчанию копия появится сразу после исходной группы.",
    {
      formPath: fqn,
      element: z.string().min(1),
      parent: z.string().optional().describe("Имя контейнера. Пустая строка — корень формы."),
      before: z.string().min(1).optional().describe("Имя следующего элемента в выбранном или исходном контейнере."),
      revision: z.string().min(1),
    },
    async ({ formPath, element, parent, before, revision }, project) => {
      const { api } = project;
      const file = await formFile(project, formPath);
      const doc = await api("document", file);
      if (!doc.canCopyFormGroup)
        throw Error("Перезапустите Better Tools для копирования группы формы");
      if (doc.revision !== revision) throw Error("Версия формы изменилась");
      const saved = await api("save", file, { revision, copyFormGroup: { element, parent, before } });
      const { names: [name], cleared } = saved.addedElement;
      const ref = saved.nodes.find((node) => node.orderGroup && node.name === name).id;
      return { revision: saved.revision, name, ref, cleared };
    },
  );
  tool(
    "get_form_layout_snapshot",
    "Начните с brief=true. Снимок содержит дерево элементов с именами, заданными заголовками (title), видами, ref и путями данных (data), реквизиты с типами (attributes), основной реквизит (mainAttribute), команды и версии файлов. Полный снимок по умолчанию включает также доступные пути с типами и видами (dataPaths), события и оформление. В полном режиме можно раскрыть ссылку списка через listReference, например Список.Ref. Настройки списка читает и меняет form_dynamic_list. Для свойств передайте refs и revision в form_element_properties. Для внешнего отчёта или обработки передайте FQN формы и имя объекта или общей папки в projectName. В расширении extensionForm.outdated показывает, изменилась ли основная форма. В старых формах с extensionForm.minimal элементы с origin=source доступны только для чтения. Чтобы добавить разметку, вызовите refresh_form или повторите borrow_metadata.",
    { formPath: fqn, brief: z.boolean().optional(),
      listReference: z.string().min(1).optional().describe("Прямой путь с reference=true из dataPaths") },
    async ({ formPath, listReference, brief }, project) => {
      if (brief && listReference) throw Error("Для listReference запросите полный снимок без brief=true.");
      const file = await formFile(project, formPath.replace(".Forms.", ".Form."));
      const doc = await project.api("document", file);
      if (listReference) {
        const { fields } = await project.api("preview", file, { revision: doc.revision, listReference });
        Object.assign(doc.formPaths, fields);
      }
      const hint = project.external ? {
        hint: 'Условное оформление формы через MCP недоступно. Откройте "Условное оформление" в свойствах формы в IDE.',
      } : doc.extensionForm?.minimal && {
        layoutBorrowed: false,
        hint: globalThis.formSourceHint,
      };
      const tree = layout(doc, project);
      if (brief) {
        const { mainAttribute, attributes, commands, buttons, moduleRevision, stamp, extensionForm } = bindings(doc, project, true);
        return { ...briefLayout(tree), ...hint, revision: doc.revision, moduleRevision, stamp, extensionForm,
          mainAttribute, attributes, commands, buttons };
      }
      return { ...tree, ...hint, dataPaths: doc.formPaths, formElementKinds: doc.formElementKinds,
        formFieldKinds: doc.formFieldKinds, formColumnKinds: doc.formColumnKinds,
        revision: doc.revision, ...bindings(doc, project) };
    },
    false,
  );
  tool(
    "refresh_form",
    "Обновить заимствованную форму по revision и stamp из снимка. Для старой формы с пустым BaseForm добавить разметку с сохранением своих элементов и модуля. При конфликте файлы не меняются.",
    { formPath: fqn, revision: z.string().min(1), stamp: z.string().min(1).optional() },
    async ({ formPath, revision: formRevision, stamp }, project) => {
      if (project.external)
        throw Error("refresh_form обновляет только заимствованные формы расширения. Для чтения внешней формы вызовите get_form_layout_snapshot.");
      if (!stamp) throw Error("Передайте stamp из get_form_layout_snapshot для заимствованной формы.");
      const file = await formFile(project, formPath);
      const { revision } = await api("workspace");
      const result = await project.api("workspace", file, { op: "refreshForm", revision, formRevision, stamp });
      return { formPath, updated: result.updated, files: result.paths.map(project.local),
        ...(result.listWarning && { hint: result.listWarning }) };
    },
  );
}

// The reader owns XML and the form revision, including for an attribute created in this call.
function registerDynamicList(tool, fqn, formFile) {
  const field = z.string().min(1);
  const literal = z.enum(["xs:string", "xs:decimal", "xs:dateTime", "xs:boolean"]);
  const use = z.boolean().optional().describe("false отключает строку без удаления");
  const comparison = z.strictObject({
    use, field, comparison: field.describe("Например Equal, NotEqual, Greater, Contains. Для Filled и NotFilled type и value пустые."),
    type: z.union([literal, z.literal("dcscor:Field"), z.literal("")]), value: z.string(),
  });
  const condition = z.union([comparison, z.strictObject({
    use, group: z.enum(["AndGroup", "OrGroup", "NotGroup"]), items: z.array(comparison).min(1),
  })]);
  const parameter = z.strictObject({ name: field, type: literal, value: z.string() });
  const sections = z.strictObject({
    fields: z.array(z.strictObject({ path: field, field })),
    calculated: z.array(z.strictObject({ name: field, expression: field })),
    parameters: z.array(parameter).describe("Определения параметров запроса"),
    dataParameters: z.array(parameter).describe("Значения параметров в настройках списка"),
    filter: z.array(condition),
    order: z.array(z.strictObject({ use, field, direction: z.enum(["Asc", "Desc"]) })),
    groups: z.array(z.strictObject({ field })),
    appearance: z.array(z.strictObject({ use, field: z.string(), parameter: z.enum(["ЦветТекста", "ЦветФона"]),
      value: z.string().regex(/^#[\da-f]{6}$/i), filter: z.array(condition) })),
    functionalOptions: z.array(z.strictObject({ name: field })).describe("Функциональные опции реквизита формы"),
    always: z.array(field).describe("Полные пути из dataPaths этой таблицы, например Список.Ref.Code."),
  }).partial();
  const userSettings = z.strictObject({
    filter: z.boolean(), order: z.boolean(), appearance: z.boolean(), groups: z.boolean(),
  }).partial().describe("Включать в пользовательские настройки. Передайте только изменяемые флажки.");
  const settings = z.strictObject({
    table: z.string().describe("Полное имя основной таблицы, например Catalog.Товары. Пустая строка для запроса без таблицы."),
    manual: z.boolean(), read: z.boolean(), query: z.string(),
    keyType: z.enum(["Auto", "RowNumber", "FieldValue", "RowKey"]), keys: z.array(field),
    autoFill: z.boolean().describe("Оставьте включённым для привязки колонок и полей ключа"), autoSave: z.boolean(), getInvisible: z.boolean(),
  }).partial();
  tool("form_dynamic_list",
    "Прочитать динамический список по имени реквизита name. Для записи передайте revision и изменения settings, sections или userSettings. " +
    "Создать реквизит — create=true и settings.table либо manual=true с query внутри settings. Без основной таблицы задайте keyType и keys. При keyType=Auto поля ключа очищаются. " +
    "Каждый переданный раздел sections заменяет свои строки целиком, [] очищает, null в ответе означает только чтение. " +
    "Для отбора, порядка, группировки и оформления укажите поле без имени списка. Для всей строки оформления field пустое. " +
    "Через add_form_element разместите таблицу с dataPath=name и columns или добавьте колонку с parent и полным dataPath. " +
    "Отдельные таблицы настроек доступны по путям .Filter, .Order, .Group, .ConditionalAppearance и .Parameters, " +
    "для поля настроек задайте kind=InputField. Колонки параметров доступны по пути .DataParameters.Имя. Свойства таблицы и CommandSet меняет form_element_properties, события — bind_form_event.",
    { formPath: fqn, name: field, revision: field.optional(), create: z.boolean().optional(),
      settings: settings.optional(), sections: sections.optional(), userSettings: userSettings.optional() },
    async ({ formPath, name, revision, create, settings, sections, userSettings }, project) => {
      const file = await formFile(project, formPath);
      const doc = await project.api("document", file);
      const write = create || settings || sections || userSettings;
      if (write && !revision) throw Error("Для записи передайте revision из снимка формы");
      if (revision && revision !== doc.revision) throw Error("Версия формы изменилась");
      const lists = doc.layout?.listSources ?? {};
      const source = Object.hasOwn(lists, name) && lists[name];
      if (create && source) throw Error("Динамический список с таким именем уже есть");
      if (!create && !source) throw Error("Не найден реквизит типа ДинамическийСписок");
      if (!write) {
        const tables = doc.nodes.filter(n => n.kind === "Table" && n.props.some(p => p.key === "DataPath" && p.value === name))
          .map(n => ({ name: n.name, ref: n.id }));
        const settings = { ...source.settings, keyType: source.settings.keyType || "Auto" };
        return { name, revision: doc.revision, settings, sections: source.sections, userSettings: source.userSettings, tables };
      }
      checkFormSource(doc, { attribute: name });
      if (create && !settings) throw Error("Укажите основную таблицу или произвольный запрос в settings");
      const dynamicList = { name };
      if (settings) {
        if (settings.query && !(settings.manual ?? source?.settings.manual)) throw Error("Для текста запроса укажите manual=true");
        dynamicList.settings = settings.keyType === "Auto" ? { ...settings, keyType: "", keys: [] } : settings;
      }
      if (sections) dynamicList.sections = sections;
      if (userSettings) dynamicList.userSettings = userSettings;
      const formSteps = create ? [{ attribute: { name, type: "DynamicList" } }] : [];
      formSteps.push({ dynamicList });
      const saved = await project.api("save", file, { revision, changes: {}, structure: { formSteps } });
      return { name, revision: saved.revision, updated: true };
    });
}
