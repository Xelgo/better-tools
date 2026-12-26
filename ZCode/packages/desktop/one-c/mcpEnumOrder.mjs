import { createHash } from "node:crypto";
import { z } from "zod";
import { changedProject } from "./mcpModules.mjs";

export function enumOrderRevision(project, path, revision) {
  return createHash("sha256")
    .update(JSON.stringify([project.projectPath, path, revision]))
    .digest("hex");
}

export function registerEnumOrderTool(tool, { fqn, resolve }) {
  tool(
    "reorder_enum_values",
    'Переставить существующие значения перечисления в конфигурации или расширении. В revision передайте orderRevision из get_metadata_details для этого перечисления и проекта. values — все имена EnumValue из children в новом порядке, каждое ровно один раз. Вызов для расширения Прокат: {"projectName":"Прокат","fqn":"Enum.ТД_ВидОперации","revision":"<orderRevision>","values":["Выдача","Поступление"]}.',
    { fqn, revision: z.string().min(1), values: z.array(z.string().min(1)) },
    async ({ fqn: address, revision, values }, project) => {
      if (!/^Enum\.[^.]+$/.test(address)) throw Error("Укажите FQN перечисления: Enum.Имя");
      const { api } = project;
      const { doc, node, path } = await resolve(await api("metadata"), address, project);
      if (revision !== enumOrderRevision(project, path, doc.revision))
        throw Error(
          "Редакция перечисления изменилась или относится к другому объекту или проекту. Получите orderRevision заново через get_metadata_details.",
        );

      const siblings = doc.nodes.filter((n) => n.parent === node.id && n.kind === "EnumValue");
      const byName = new Map(siblings.map((n) => [n.name, n]));
      if (
        byName.size !== siblings.length ||
        siblings.some((n) => !n.orderGroup || n.orderGroup !== siblings[0].orderGroup)
      )
        throw Error(
          "Значения перечисления должны иметь уникальные имена и принадлежать одной группе",
        );

      const seen = new Set();
      const ordered = values.map((name) => {
        const item = byName.get(name);
        if (!item) throw Error(`Неизвестное значение перечисления: ${name}`);
        if (seen.has(name)) throw Error(`Значение перечисления повторяется: ${name}`);
        seen.add(name);
        return item;
      });
      const missing = siblings.find((n) => !seen.has(n.name));
      if (missing) throw Error(`Пропущено значение перечисления: ${missing.name}`);

      // The IDE maps each moving node to its destination slot in the same XML revision.
      const orders = Object.fromEntries(
        ordered.flatMap((n, i) => (n === siblings[i] ? [] : [[n.id, siblings[i].id]])),
      );
      const saved = await api("save", path, { revision: doc.revision, changes: {}, orders });
      return {
        fqn: address,
        path,
        revision: saved.revision,
        orderRevision: enumOrderRevision(project, path, saved.revision),
        order: values,
      };
    },
    changedProject,
  );
}
