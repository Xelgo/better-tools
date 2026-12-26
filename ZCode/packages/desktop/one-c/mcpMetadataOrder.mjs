import { createHash } from "node:crypto";
import { z } from "zod";
import { changedProject } from "./mcpModules.mjs";

export function metadataOrderRevision(project, path, revision, owner) {
  const key = [project.projectPath, path, revision];
  // Embedded owners share the descriptor revision but each owns a distinct list.
  if (owner.parent) key.push(owner.id);
  return createHash("sha256").update(JSON.stringify(key)).digest("hex");
}

function reorderMembers(resolve, { ownerKind, memberKind, listKey }) {
  return async ({ fqn: address, revision, [listKey]: names }, project) => {
    const { api } = project;
    const { doc, node, path } = await resolve(await api("metadata"), address, project);
    if (node.kind !== ownerKind) throw Error(`Укажите FQN объекта вида ${ownerKind}`);
    if (revision !== metadataOrderRevision(project, path, doc.revision, node))
      throw Error(
        "Редакция объекта изменилась или относится к другому объекту или проекту. Получите orderRevision заново через get_metadata_details.",
      );

    const siblings = doc.nodes.filter((n) => n.parent === node.id && n.kind === memberKind);
    const byName = new Map(siblings.map((n) => [n.name, n]));
    if (
      byName.size !== siblings.length ||
      siblings.some((n) => !n.orderGroup || n.orderGroup !== siblings[0].orderGroup)
    )
      throw Error("Дочерние элементы должны иметь уникальные имена и принадлежать одной группе");

    const seen = new Set();
    const ordered = names.map((name) => {
      const item = byName.get(name);
      if (!item) throw Error(`Неизвестное имя дочернего элемента: ${name}`);
      if (seen.has(name)) throw Error(`Имя дочернего элемента повторяется: ${name}`);
      seen.add(name);
      return item;
    });
    const missing = siblings.find((n) => !seen.has(n.name));
    if (missing) throw Error(`Пропущен дочерний элемент: ${missing.name}`);

    // The IDE maps each moving node to its destination slot in the same XML revision.
    const orders = Object.fromEntries(
      ordered.flatMap((n, i) => (n === siblings[i] ? [] : [[n.id, siblings[i].id]])),
    );
    const saved = await api("save", path, { revision: doc.revision, changes: {}, orders });
    return {
      fqn: address,
      path,
      revision: saved.revision,
      orderRevision: metadataOrderRevision(project, path, saved.revision, node),
      order: names,
    };
  };
}

export function registerMetadataOrderTools(tool, { fqn, resolve }) {
  const owner = { fqn, revision: z.string().min(1) };
  const names = z.array(z.string().min(1));
  tool(
    "reorder_enum_values",
    'Переставить существующие значения перечисления в конфигурации или расширении. В revision передайте orderRevision из get_metadata_details для этого перечисления и проекта. values — все имена EnumValue из children в новом порядке, каждое ровно один раз. Вызов для расширения Прокат: {"projectName":"Прокат","fqn":"Enum.ТД_ВидОперации","revision":"<orderRevision>","values":["Выдача","Поступление"]}.',
    { ...owner, values: names },
    reorderMembers(resolve, { ownerKind: "Enum", memberKind: "EnumValue", listKey: "values" }),
    changedProject,
  );
  tool(
    "reorder_tabular_section_columns",
    'Переставить существующие реквизиты табличной части в конфигурации или расширении. Укажите FQN табличной части. В revision передайте её orderRevision из get_metadata_details. columns — все имена Attribute из children в новом порядке, каждое ровно один раз. Вызов для расширения Прокат: {"projectName":"Прокат","fqn":"Document.ТД_ОперацияПроката.TabularSection.Позиции","revision":"<orderRevision>","columns":["Товар","Цена","Количество"]}.',
    { ...owner, columns: names },
    reorderMembers(resolve, {
      ownerKind: "TabularSection",
      memberKind: "Attribute",
      listKey: "columns",
    }),
    changedProject,
  );
}
