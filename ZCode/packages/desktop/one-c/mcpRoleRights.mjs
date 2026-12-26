import { z } from "zod";
import { changedProject, metadataProject } from "./mcpModules.mjs";

function roleFile(roleFqn) {
  return `Roles/${roleFqn.slice("Role.".length)}/Ext/Rights.xml`;
}

export function registerRoleRightsTools(tool, fqn) {
  const object = fqn.refine((value) => value.split(".").length === 2, "Укажите Вид.Имя объекта");
  const roleFqn = object.refine((value) => value.startsWith("Role."), "Укажите Role.Имя роли");

  tool(
    "get_role_rights",
    "Прочитать сохранённые права роли в конфигурации или расширении из list_projects. С objectFqn ответ ограничен объектом и его подчинёнными правами. objects и types показывают допустимые адреса и права, assigned содержит явные true и false, conditions — ограничения. Для записи используйте revision.",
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
    "Записать отдельные флаги прав роли в выбранном проекте. Сначала вызовите get_role_rights. Передайте revision из ответа и changes с точными objectFqn, right и value (true или false). Если нужны связанные права из deps, укажите их явно в том же пакете. Весь пакет проверяется до записи. Меняются исходники проекта.",
    {
      roleFqn,
      revision: z.string().regex(/^[a-f0-9]{64}$/u),
      changes: z
        .array(
          z.strictObject({
            objectFqn: object,
            right: z.string().min(1),
            value: z.boolean(),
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
          value: doc.rights.assigned[objectFqn][right],
        })),
      };
    },
    changedProject,
  );
}
