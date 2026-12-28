import { z } from "zod";
import { metadataProject } from "./mcpModules.mjs";
import { api } from "./mcpReader.mjs";

export function registerExtensionProjectTools(tool, briefProperties) {
  tool(
    "create_extension_project",
    'Создать проект расширения для конфигурации с id из list_projects. Платформу выберите из get_server_status, для неё нужен ibcmd. Пример: {"projectId":"main","name":"Прокат","namePrefix":"ТД_","purpose":"Customization","platformVersion":"8.3.27.2130"}. При прямом открытии конфигурации укажите существующий parentPath вне папки её исходников. Перечитайте свойства через get_extension_properties, владельца через list_projects.',
    {
      projectId: z.string().min(1).describe("ID владельца с kind=configuration из list_projects"),
      name: z.string().min(1).max(80).describe("Имя метаданных, проекта и новой папки"),
      namePrefix: z.string().min(1).max(80).describe("Префикс имён собственных объектов расширения"),
      purpose: z.enum(["Patch", "Customization", "AddOn"]).describe("Исправление, адаптация или дополнение"),
      platformVersion: z.string().regex(/^\d+\.\d+\.\d+\.\d+$/).describe("Полная установленная версия из get_server_status"),
      parentPath: z.string().min(1).optional().describe("Полный путь к существующей родительской папке, по умолчанию корень рабочей области"),
    },
    async ({ projectId, name, namePrefix, purpose, platformVersion, parentPath, initGit, initialCommit }) => {
      const { projects, revision, workspacePath } = await api("workspace");
      const owner = projects.find((p) => p.id === projectId && p.kind === "configuration");
      if (!owner) throw Error("Укажите id основной конфигурации из list_projects в projectId.");
      const result = await api("workspace", parentPath ?? workspacePath, {
        op: "newProject", initGit, initialCommit,
        revision,
        kind: "extension",
        owner: owner.id,
        label: name,
        name,
        prefix: namePrefix,
        purpose,
        version: platformVersion,
        synonym: name,
        comment: "",
      });
      const project = result.projects.find((p) => p.kind === "extension" && p.label === name && p.owner === owner.id);
      return {
        git: result.git,
        id: project.id,
        name: project.label,
        kind: project.kind,
        path: project.path,
        configuration: owner.label,
        configurationId: owner.id,
      };
    },
    false,
  );
  tool(
    "get_extension_properties",
    "Перечитать свойства корня расширения по имени проекта из list_projects. Name, NamePrefix, ConfigurationExtensionPurpose и ConfigurationExtensionCompatibilityMode берутся из сохранённого XML.",
    {},
    async (_, project) => {
      if (!project.extension) throw Error("Укажите в projectName расширение из list_projects.");
      const doc = await project.api("document");
      return { revision: doc.revision, properties: briefProperties(doc.nodes[0].props) };
    },
    metadataProject,
  );
}
