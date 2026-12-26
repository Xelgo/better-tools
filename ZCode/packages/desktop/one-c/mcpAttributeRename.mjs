import { z } from "zod";

export function registerAttributeRename(tool, { fqn, page, changedProject }) {
  const address = { fqn, newName: z.string().min(1).max(80) };
  tool(
    "review_attribute_rename",
    "Обзор переименования собственного реквизита объекта или табличной части. changes — имя и точно определённые привязки, attention — места для ручной проверки. Для следующей страницы передайте reviewToken и nextOffset как offset. Покажите обзор пользователю перед записью.",
    { ...address, ...page, reviewToken: z.string().min(1).optional() },
    (args, project) => project.api("attribute-rename-review", undefined, args),
    changedProject,
  );
  tool(
    "rename_object_attribute",
    "Переименовать собственный реквизит с сохранением UUID. Передайте прежний fqn, newName, reviewToken и revision из review_attribute_rename. После подтверждения пользователя укажите confirmed: true. Проверьте attention, новую карточку реквизита, снимки форм и check_object.",
    { ...address, ...page, reviewToken: z.string().min(1), revision: z.string().min(1), confirmed: z.literal(true) },
    (args, project) => project.api("attribute-rename", undefined, args),
    changedProject,
  );
}
