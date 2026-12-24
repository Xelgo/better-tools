// Tools of managed forms for MCP. They are registered in the order of mcp.mjs.
import { z } from "zod";
import { api } from "./mcpReader.mjs";
import "./web/formCommon.js";

export function registerFormTools(tool, { fqn, properties, fieldNames, resolve }) {
  tool(
    "add_form_fields",
    "Добавить поля в форму элемента справочника. fields — имена реквизитов, например Наименование, СтепеньПрожарки. Повторы запрещены.",
    { formPath: fqn, fields: fieldNames, revision: z.string().optional() },
    async ({ formPath, fields, revision }) => {
      const schema = await api("metadata");
      if (!schema.catalogFormFields)
        throw Error("Обновите службу Better Tools для добавления полей.");
      if (!/^Catalog\.[^.]+\.Form\.[^.]+$/.test(formPath)) throw Error("Нужна форма справочника");
      const { path } = await resolve(schema, formPath);
      const file = path.slice(0, -4) + "/Ext/Form.xml";
      const current = revision ?? (await api("document", file)).revision;
      const res = await api("save", file, { revision: current, changes: {}, formFields: fields });
      return { formPath, revision: res.revision, fields };
    },
  );
  tool(
    "bind_form_command",
    "Связать кнопку с командой формы и клиентской процедурой. Несуществующие кнопка и команда создаются. Для новой процедуры укажите createHandler. Сначала получите обе версии через get_form_layout_snapshot.",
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
    "Событие формы или элемента. elementRef и допустимые события берите из eventTargets и eventTypes снимка. Пустая строка handler снимает привязку и сохраняет процедуру.",
    {
      formPath: fqn,
      event: z.string().min(1),
      elementRef: z.string().optional(),
      handler: z.string().max(80),
      generation: z.enum(["client", "serverNoContext", "server"]).optional(),
      callType: z.enum(["before", "after", "instead"]).optional(),
      createHandler: z.boolean().default(false),
      revision: z.string(),
      moduleRevision: z.string(),
    },
    saveBinding,
  );
  async function saveBinding({ formPath, revision, ...bindCommand }) {
    const { path, kind } = await resolve(await api("metadata"), formPath);
    if (!["Form", "CommonForm"].includes(kind)) throw Error("Нужна форма");
    const file = path.slice(0, -4) + "/Ext/Form.xml";
    if (!(await api("document", file)).bindingInfo) throw Error("Обновите службу Better Tools.");
    const doc = await api("save", file, { revision, bindCommand });
    return { formPath, revision: doc.revision, ...doc.bindingInfo };
  }
  tool(
    "form_element_properties",
    "Общие свойства элементов. Передайте refs и revision из снимка формы. Без changes только читает, с changes применяет пары name/value ко всему выделению.",
    {
      formPath: fqn,
      refs: z.array(z.string()).min(1).max(1000),
      revision: z.string(),
      changes: properties.optional(),
    },
    async ({ formPath, refs, revision, changes }) => {
      const { path, kind } = await resolve(await api("metadata"), formPath);
      if (!["Form", "CommonForm"].includes(kind)) throw Error("Нужна форма");
      const file = path.slice(0, -4) + "/Ext/Form.xml";
      const doc = await api("document", file);
      if (doc.revision !== revision) throw Error("Версия формы изменилась");
      const byId = new Map(doc.nodes.map((n) => [n.id, n]));
      const selected = [...new Set(refs)].map((id) => byId.get(id));
      if (selected.some((n) => !n?.orderGroup)) throw Error("Нужны элементы формы");
      const common = globalThis.commonFormProperties(selected);
      if (!changes?.length)
        return {
          revision,
          properties: common.map(({ key, label, kind, value, mixed, choices, max }) => ({
            key,
            label,
            kind,
            value: mixed ? null : value,
            mixed,
            choices,
            max,
          })),
        };
      const patch = {};
      for (const { name, value } of changes) {
        const prop = common.find((p) => p.key === name);
        if (!prop || Array.isArray(value)) throw Error("Недоступное общее свойство " + name);
        for (const id of prop.ids) patch[id] = String(value);
      }
      const saved = await api("save", file, { revision, changes: patch });
      return { revision: saved.revision, updated: selected.length };
    },
  );
  tool(
    "add_form_element",
    "Добавить элемент формы по виду или пути к данным. formElementKinds, dataPaths и revision доступны в get_form_layout_snapshot. parent и before — имена контейнера и следующего элемента. У дополнения source задаёт таблицу формы.",
    {
      formPath: fqn,
      revision: z.string(),
      dataPath: z.string().optional(),
      name: z.string().optional(),
      title: z.string().optional(),
      kind: z.enum([
        "InputField", "LabelField", "CheckBoxField", "Table", "ColumnGroup", "UsualGroup", "InvisibleGroup",
        "Pages", "Page", "CommandBar", "Button", "Popup", "ButtonGroup", "LabelDecoration", "PictureDecoration",
        "FormItemAddition",
      ]).optional(),
      source: z.string().optional(),
      additionType: z.enum(["SearchStringRepresentation", "ViewStatusRepresentation", "SearchControl"]).optional(),
      parent: z.string().optional(),
      before: z.string().optional(),
    },
    async ({ formPath, revision, ...element }) => {
      const { path, kind } = await resolve(await api("metadata"), formPath);
      if (!["Form", "CommonForm"].includes(kind)) throw Error("Нужна форма");
      const file = path.slice(0, -4) + "/Ext/Form.xml";
      if (!(await api("document", file)).formPaths)
        throw Error("Перезапустите Better Tools для добавления элемента");
      const saved = await api("save", file, {
        revision,
        changes: {},
        structure: { formSteps: [{ element }] },
      });
      return { revision: saved.revision, name: saved.addedElement, dataPath: element.dataPath };
    },
  );
  tool(
    "remove_form_elements",
    "Убрать поля или кнопки с формы. Укажите ref элементов и revision из get_form_layout_snapshot. Данные и модуль сохраняются.",
    { formPath: fqn, refs: z.array(z.string()).min(1), revision: z.string() },
    async ({ formPath, refs, revision }) => {
      const { path, kind } = await resolve(await api("metadata"), formPath);
      if (!["Form", "CommonForm"].includes(kind)) throw Error("Нужна форма");
      const file = path.slice(0, -4) + "/Ext/Form.xml";
      if (!(await api("document", file)).canRemoveFormItems)
        throw Error("Перезапустите Better Tools для удаления элементов формы");
      const saved = await api("save", file, { revision, changes: {}, removeFormItems: refs });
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
    async ({ formPath, element, target, position, revision }) => {
      const { path, kind } = await resolve(await api("metadata"), formPath);
      if (!["Form", "CommonForm"].includes(kind)) throw Error("Нужна форма");
      const file = path.slice(0, -4) + "/Ext/Form.xml";
      const doc = await api("document", file);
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
      const saved = await api("save", file, { revision, changes: {}, orders });
      return { revision: saved.revision, order: list.map((n) => n.name) };
    },
  );
  tool(
    "get_form_layout_snapshot",
    "Дерево управляемой формы из Ext/Form.xml.",
    { formPath: fqn },
    async ({ formPath }) => {
      const { path, kind } = await resolve(
        await api("metadata"),
        formPath.replace(".Forms.", ".Form."),
      );
      if (!["Form", "CommonForm"].includes(kind)) throw Error("Нужна форма");
      const doc = await api("document", path.slice(0, -4) + "/Ext/Form.xml");
      return { ...doc.layout, dataPaths: doc.formPaths, formElementKinds: doc.formElementKinds,
        revision: doc.revision, ...doc.bindingInfo };
    },
  );
}
