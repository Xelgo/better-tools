import { z } from "zod";
import { changedProject, metadataProject } from "./mcpModules.mjs";

function roleFile(roleFqn) {
  return `Roles/${roleFqn.slice("Role.".length)}/Ext/Rights.xml`;
}

export function registerRoleRightsTools(tool, fqn) {
  const object = fqn.refine((value) => value.split(".").length === 2, "Укажите Вид.Имя объекта");
  const roleFqn = object.refine((value) => value.startsWith("Role."), "Укажите Role.Имя роли");
  const address = { objectFqn: fqn, right: z.string().min(1) };

  tool(
    "get_role_rights",
    "Прочитать права роли в конфигурации или расширении из list_projects. Фильтр objectFqn принимает объект верхнего уровня и включает его подчинённые объекты. В objects перечислены объекты верхнего уровня, в types — права по видам, в assigned — явные назначения по полным адресам, включая реквизиты. false означает явный запрет. В conditions сохранены ограничения и шаблоны. Для edit_role_rights используйте revision из ответа.",
    { roleFqn, objectFqn: object.optional() },
    async ({ projectName, roleFqn, objectFqn }, { api }) => {
      const doc = await api("document", roleFile(roleFqn));
      if (!doc.rights || doc.roleRegistered === undefined)
        throw Error("Обновите службу Better Tools для работы с правами роли.");
      if (!doc.roleRegistered)
        throw Error("Роль не зарегистрирована в выбранном проекте: " + roleFqn);
      const { objects, types, assigned, conditions, flags, deps } = doc.rights;
      if (objectFqn && !objects.includes(objectFqn))
        throw Error("Объект не зарегистрирован в выбранном проекте: " + objectFqn);
      const matches = (key) => key === objectFqn || key.startsWith(objectFqn + ".");
      return {
        projectName,
        roleFqn,
        revision: doc.revision,
        exists: doc.exists,
        support: doc.support,
        readOnly: !doc.support,
        objects: objectFqn ? [objectFqn] : objects,
        types,
        assigned: objectFqn
          ? Object.fromEntries(Object.entries(assigned).filter(([key]) => matches(key)))
          : assigned,
        conditions: objectFqn ? conditions.filter(({ key }) => !key || matches(key)) : conditions,
        flags,
        deps,
      };
    },
    metadataProject,
  );

  tool(
    "edit_role_rights",
    "Изменить права роли в исходниках проекта. Передайте revision из get_role_rights. Для каждого элемента changes укажите objectFqn и right. Добавьте value (true разрешает, false явно запрещает) или op: \"unset\" для удаления назначения. После снятия запрета false настройки роли по умолчанию могут открыть доступ (см. flags). Поддерживаются объекты и их подчинённые элементы из редактора прав, включая обычные и стандартные реквизиты, табличные части и их поля, измерения, ресурсы, команды и операции. Пример адреса — Catalog.Товары.Attribute.Артикул. Укажите связанные изменения из deps явно. Весь пакет проверяется до записи. В ответе value равен null, если явного назначения нет.",
    {
      roleFqn,
      revision: z.string().regex(/^[a-f0-9]{64}$/u),
      changes: z
        .array(
          z.xor([
            z.strictObject({ ...address, value: z.boolean() }),
            z.strictObject({ ...address, op: z.literal("unset") }),
          ], {
            error: 'Укажите адрес objectFqn из пар Вид.Имя через точку и право right. Добавьте либо value (true или false), либо op: "unset".',
          }),
        )
        .min(1)
        .max(256),
    },
    async ({ projectName, roleFqn, revision, changes }, { api }) => {
      const doc = await api("save", roleFile(roleFqn), { revision, roleRightChanges: changes });
      return {
        projectName,
        roleFqn,
        revision: doc.revision,
        changes: changes.map(({ objectFqn, right }) => ({
          objectFqn,
          right,
          value: doc.rights.assigned[objectFqn]?.[right] ?? null,
        })),
      };
    },
    changedProject,
  );
}
