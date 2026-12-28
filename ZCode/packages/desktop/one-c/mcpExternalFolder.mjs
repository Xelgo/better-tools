import { z } from "zod";
import { isAbsolute } from "node:path";
import { api } from "./mcpReader.mjs";
import { externalFolderProject } from "./mcpModules.mjs";

export function registerExternalFolderTools(tool) {
  tool(
    "create_external_folder",
    'Создать общую папку внешних обработок и отчётов. Возьмите projectId конфигурации и applicationId из её applications в list_projects. Пример: {"projectId":"main","applicationId":"<id приложения>","name":"Внешние"}. Укажите parentPath для размещения вне рабочей области. Папку и её связи можно перечитать через list_projects.',
    {
      projectId: z.string().min(1).describe("ID проекта с kind=configuration из list_projects"),
      applicationId: z.string().min(1).describe("ID выбранного приложения этой конфигурации из applications"),
      name: z.string().min(1).max(160).describe("Имя проекта и новой папки"),
      parentPath: z.string().refine(isAbsolute, "Укажите полный путь к папке").optional()
        .describe("Существующая родительская папка, по умолчанию корень рабочей области"),
    },
    async ({ projectId, applicationId, name, parentPath, initGit, initialCommit }) => {
      const { projects, revision, workspacePath } = await api("workspace");
      if (!projects.some((p) => p.id === projectId && p.kind === "configuration"))
        throw Error("Укажите id основной конфигурации из list_projects в projectId.");
      const result = await api("workspace", parentPath ?? workspacePath, {
        op: "newProject", revision, kind: "externalFolder", owner: projectId, applicationId, label: name, initGit, initialCommit,
      });
      const oldIds = new Set(projects.map((p) => p.id));
      const folder = result.projects.find((p) => p.kind === "externalFolder" && !oldIds.has(p.id));
      return { ...externalFolderProject(folder, result.projects, result.apps), git: result.git };
    },
    false,
  );
}
