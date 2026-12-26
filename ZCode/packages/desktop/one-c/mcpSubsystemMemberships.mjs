import { z } from "zod";
import { changedProject, metadataProject } from "./mcpModules.mjs";

export function registerSubsystemMembershipTools(tool, { fqn, resolve }) {
  const subsystemObject = fqn.refine((address) => address.split(".").length === 2, "Укажите объект верхнего уровня.");
  tool(
    "get_subsystem_memberships",
    'Прочитать членство объекта верхнего уровня в подсистемах его проекта. Пример вызова {"projectName":"Конфигурация","fqn":"Catalog.Сотрудники"}. direct — прямая ссылка, viaOwn — отбор через элемент объекта, viaDescendants — отбор через подчинённые подсистемы. Для записи возьмите revision объекта и ревизии нужных подсистем. При editable=false у объекта или revision=null у подсистемы запись недоступна.',
    { fqn: subsystemObject },
    async ({ fqn: address }, project) => {
      const { path, revision, doc, node } = await resolve(await project.api("metadata"), address, project);
      const rows = await project.api("subsystem-memberships", path);
      const ancestors = new Set();
      for (const { name, direct, viaOwn } of rows) {
        if (!direct && !viaOwn) continue;
        for (let end = name.lastIndexOf("."); end > 0; end = name.lastIndexOf(".", end - 1)) {
          ancestors.add(name.slice(0, end));
        }
      }
      return {
        fqn: address,
        revision,
        editable: Boolean(doc.support && node.support),
        subsystems: rows.map((row) => ({
          ...row,
          path: project.local(row.path),
          viaDescendants: ancestors.has(row.name),
        })),
      };
    },
    metadataProject,
  );
  tool(
    "set_subsystem_memberships",
    'Установить прямое членство по снимку get_subsystem_memberships. Пример вызова {"projectName":"Конфигурация","fqn":"Catalog.Сотрудники","revision":"<ревизия объекта>","changes":[{"name":"Учёт.Прокат","include":true,"revision":"<ревизия подсистемы>"}]}. include=false исключает объект. Для name используйте имя строки из снимка. Пакет сохраняется целиком, changedPaths перечисляет записанные файлы. При конфликте перечитайте снимок.',
    {
      fqn: subsystemObject,
      revision: z.string().min(1),
      changes: z
        .array(z.strictObject({ name: z.string().min(1), include: z.boolean(), revision: z.string().min(1) }))
        .min(1),
    },
    async ({ fqn: address, revision, changes }, project) => {
      const { path } = await resolve(await project.api("metadata"), address, project);
      const saved = await project.api("save", path, { revision, changes: {}, subsystemMemberships: changes });
      return {
        fqn: address,
        revision: saved.revision,
        changedPaths: saved.subsystemsChanged.map(({ path }) => project.local(path)),
      };
    },
    changedProject,
  );
}
