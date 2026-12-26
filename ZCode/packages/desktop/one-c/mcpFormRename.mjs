import { z } from "zod";
import { changedProject } from "./mcpModules.mjs";

export function registerFormRenameTool(tool, { fqn, formFile }) {
  tool(
    "rename_form_group",
    "Переименовать существующую обычную группу (UsualGroup). Передайте elementRef и revision из get_form_layout_snapshot. Первый вызов возвращает обзор ссылок. Для сохранения повторите с reviewRevision и индексами selected (с нуля).",
    {
      formPath: fqn,
      elementRef: z.string().min(1),
      revision: z.string().min(1),
      newName: z.string().min(1).max(80),
      reviewRevision: z.string().min(1).optional(),
      selected: z.array(z.int().nonnegative()).optional().describe("Пустой массив оставляет модуль без правок."),
    },
    async ({ formPath, elementRef, revision, newName, reviewRevision, selected }, project) => {
      const preview = reviewRevision === undefined;
      if (preview !== (selected === undefined))
        throw Error("Для сохранения передайте reviewRevision и selected вместе");
      const { api } = project;
      const file = await formFile(project, formPath);
      const doc = await api("document", file);
      if (doc.revision !== revision) throw Error("Версия формы изменилась. Откройте снимок заново.");
      const group = doc.nodes.find((node) => node.id === elementRef && node.orderGroup && node.kind === "UsualGroup");
      if (!group) throw Error("Выберите обычную группу формы (UsualGroup)");
      const renameItem = { name: group.name, newName, reviewRevision: reviewRevision ?? null, selected };
      const result = await api(preview ? "preview" : "save", file, {
        revision,
        changes: {},
        structure: { formSteps: [{ renameItem }] },
        pictureStamps: doc.pictureStamps,
      });
      if (preview) {
        if (!result.renameReview?.reviewRevision) throw Error("Обновите службу Better Tools для переименования группы.");
        return { formPath, elementRef, revision, ...result.renameReview };
      }
      return {
        formPath,
        elementRef,
        name: newName,
        revision: result.revision,
        moduleRevision: result.bindingInfo.moduleRevision,
      };
    },
    changedProject,
  );
}
