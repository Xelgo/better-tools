// Projects and modules for MCP. It stays free of the SDK, so tests run it with Node.js alone.
import { checkSaved, findProject, findProjectByName, moduleTabs } from "./mcpCheck.mjs";

// CR LF, a lone CR and LF each end a line, as in the editor, find_definition and find_usages.
const LINES = /\r\n|\r|\n/;

export function mainConfiguration(projects) {
  const main = projects.find((p) => p.id === "main" && p.kind === "configuration");
  return main ? { name: main.label, kind: main.kind, id: main.id } : null;
}

/** The main configuration. With projectName it also checks that the caller means this project. */
export async function mainProject(api, projectName) {
  const { projects } = await api("workspace");
  const main = mainConfiguration(projects);
  if (!main) throw Error("В рабочей области нет основной конфигурации.");
  if (projectName !== undefined && projectName !== main.name)
    throw Error(
      projects.some((p) => p.label === projectName)
        ? `Инструмент работает только с основной конфигурацией "${main.name}".`
        : "Проверьте projectName в list_projects.",
    );
  return main;
}

/** A configuration or an extension for the metadata tools. Its requests and answers use paths without a prefix. */
export async function metadataProject(api, projectName, change = false, allowExternal = false) {
  return metadataScope(api, await findProject(api, projectName, change), allowExternal);
}

export async function formProject(api, { projectName, formPath }, change) {
  const { projects } = await api("workspace");
  const project = findProjectByName(projects, projectName, change);
  if (project.kind !== "externalFolder") return metadataScope(api, project, true);
  // 文件夹本身没有表单。只在它的子项目中查找，随后由 resolve 核对描述文件中的类型和名称。
  const owner = formPath.split(".")[1];
  const members = projects.filter((p) => p.kind === "external" && p.externalFolder === project.id);
  return metadataScope(api, findProjectByName(members, owner, true), true);
}

async function metadataScope(api, project, allowExternal) {
  if (!allowExternal && ["external", "externalFolder"].includes(project.kind))
    throw Error("В projectName укажите конфигурацию или расширение из list_projects.");
  if (project.kind === "external") return externalScope(api, project);
  if (project.kind === "externalFolder") return { ...scope(api, project), externalFolder: true };
  if (project.kind !== "extension") return scope(api, project);
  const { projects, revision } = await api("workspace");
  const source = projects.find((p) => p.id === project.owner);
  return {
    ...scope(api, project),
    extension: true,
    workspaceRevision: revision,
    source: source && scope(api, source),
    // The command "Перейти к оригиналу" of the IDE. It finds the original by UUID.
    original: async ({ path, node, kind }) => {
      const { revision } = await api("workspace");
      const ref = node.parent ? node.id : "";
      return api("workspace", project.prefix + path, { op: "original", revision, kind, name: node.name, ref, members: true });
    },
  };
}

/** The same for the tools that change metadata. */
export const changedProject = (api, projectName) => metadataProject(api, projectName, true);
export const objectProject = (api, projectName) => metadataProject(api, projectName, false, true);
export const changedObjectProject = (api, projectName) => metadataProject(api, projectName, true, true);

const scope = (api, { prefix, id, label, path }) => ({
  id,
  name: label,
  projectPath: path,
  api: (route, path = "Configuration.xml", body) => api(route, prefix + path, body),
  local: (path) => path.slice(prefix.length),
});

// Both metadata and form attributes go through this scope. Only the reader can reject a missing type.
function externalScope(api, project) {
  async function request(...args) {
    try {
      return await api(...args);
    } catch (error) {
      if (project.owner && error.missingTypeReference) {
        const hint = await extensionTypeHint(api, project.owner, error.missingTypeReference).catch(() => undefined);
        if (hint) error.message = hint;
      }
      throw error;
    }
  }
  return { ...scope(request, project), external: true };
}

async function extensionTypeHint(api, owner, fqn) {
  const { projects } = await api("workspace");
  const [kind, name] = fqn.split(".");
  const matches = (node) => node.kind === "group" ? node.children.some(matches) : node.kind === kind && node.label === name;
  for (const project of projects) {
    if (project.kind !== "extension" || project.owner !== owner) continue;
    const tree = await scope(api, project).api("tree").catch(() => undefined);
    if (tree?.children.some(matches))
      return `Есть только в расширении: ${name}. 1С не принимает такие типы во внешних отчётах и обработках.`;
  }
}

async function borrowObject(source, resolve, fqn, mainAttribute) {
  const { path, kind, node, revision } = await resolve(await source.api("metadata"), fqn, source);
  const form = ["Form", "CommonForm"].includes(kind);
  return {
    path,
    form,
    // ref is a position in the XML, so it is valid only for the revision that has been read.
    item: {
      kind,
      name: node.name,
      ref: node.parent ? node.id : "",
      sourceRevision: revision,
      mainAttribute: mainAttribute ?? "",
    },
  };
}

export async function canBorrow(resolve, project, fqn) {
  const { source } = project;
  if (!source || !fqn) return false;
  const { path, item } = await borrowObject(source, resolve, fqn);
  // 只验证借用计划，原始写入失败后不自动修改扩展。
  const result = await source.api("workspace", path, {
    op: "previewBorrow",
    revision: project.workspaceRevision,
    id: project.id,
    ...item,
  });
  return result.created;
}

export async function borrowReferenceHint(resolve, project, fqn) {
  if (await canBorrow(resolve, project, fqn)) {
    const args = JSON.stringify({ projectName: project.name, fqn });
    return `${fqn} доступен для заимствования из связанной конфигурации ${JSON.stringify(project.source.name)}. Вызовите borrow_metadata(${args}) и повторите исходную операцию.`;
  }
}

export function languageHint(projectName, { languageWarning }) {
  if (!languageWarning) return {};
  const args = JSON.stringify({ projectName, fqn: "Language." + languageWarning.name });
  return { hint: languageWarning.message + " С согласия пользователя вызовите borrow_metadata(" + args + ")." };
}

/** Runs the command "Добавить в расширение" of the IDE. All its rules are in extension_borrow.py. */
export async function borrowMetadata(api, resolve, { projectName, fqn, modulePath, mainAttribute }) {
  if (!fqn === !modulePath) throw Error("Укажите fqn или modulePath.");
  const target = await findProject(api, projectName, true);
  if (target.kind !== "extension")
    throw Error(`"${projectName}" - не расширение. Укажите в projectName расширение из list_projects.`);
  const { projects, revision } = await api("workspace");
  const owner = projects.find((p) => p.id === target.owner);
  if (!owner)
    throw Error(`Расширение "${projectName}" не связано с основной конфигурацией. Попросите пользователя связать их в IDE: "Настроить проект…".`);
  const source = { ...scope(api, owner), missing: (address) => `В конфигурации "${owner.label}" нет ${address}.` };
  let path = modulePath;
  let item = { kind: "bsl", mainAttribute };
  let form = false;
  if (fqn) ({ path, item, form } = await borrowObject(source, resolve, fqn, mainAttribute));
  if (mainAttribute === "Layout") {
    if (!form) throw Error("Для Layout укажите fqn формы.");
    item.mainAttribute = "";
  }
  const result = await source.api("workspace", path, { op: "borrow", revision, id: target.id, ...item });
  const isForm = form || path.endsWith("/Ext/Form/Module.bsl");
  const hint = [result.formWarning,
    isForm && !result.created && "Чтобы исправить ранее заимствованную форму, вызовите refresh_form с revision и stamp из get_form_layout_snapshot.",
    isForm && !mainAttribute && !result.formWarning && "Чтобы добавить используемые поля, повторите borrow_metadata с mainAttribute=Form.",
    result.listWarning, languageHint(projectName, result).hint].filter(Boolean).join(" ");
  return {
    ...(fqn ? { fqn } : { modulePath, namePrefix: result.prefix }),
    origin: "borrowed",
    created: result.created,
    message: result.created ? "Добавлено в расширение." : "Уже есть в расширении, ничего не изменено.",
    ...(hint && { hint }),
    fileCount: result.paths.length,
    objects: result.objects,
    files: result.paths.map(scope(api, target).local),
  };
}

export function externalFolderProject(project, projects, apps) {
  const owner = projects.find((p) => p.id === project.owner);
  const id = project.buildApplicationId;
  const app = apps.find((a) => a.id === id && a.owner === owner?.id);
  return {
    id: project.id, name: project.label, kind: project.kind, path: project.path,
    configurationId: owner?.id ?? null, configuration: owner?.label ?? null,
    buildApplication: id ? { id, name: app?.base.name ?? null } : null,
  };
}

export async function listProjects(api) {
  const [workspace, { projects, apps, defaults }] = await Promise.all([api("current-workspace"), api("workspace")]);
  const label = (id) => projects.find((p) => p.id === id)?.label;
  // Configurations go first, as before the other kinds were listed.
  const order = (p) => (p.kind === "configuration" ? 0 : 2) + (p.id === "main" ? 0 : 1);
  return {
    workspace,
    projects: [...projects]
      .sort((a, b) => order(a) - order(b))
      .map((p) => ({
        ...(p.kind === "externalFolder" ? externalFolderProject(p, projects, apps) : {
          id: p.id,
          name: p.label,
          kind: p.kind,
          ...(p.kind !== "configuration" && { configuration: label(p.owner) ?? null }),
        }),
        applications: apps
          .filter((app) => app.owner === p.id)
          .map((app) => ({
            id: app.id,
            name: app.base.name,
            default: defaults[p.id] === app.id,
            updates: app.updates.map(label),
          })),
      })),
  };
}

export async function createExternalMember(api, { projectName, kind, name, initGit, initialCommit }) {
  const { projects, revision } = await api("workspace");
  const folder = findProjectByName(projects, projectName, true);
  if (folder.kind !== "externalFolder")
    throw Error("Укажите в projectName общую папку внешних объектов из list_projects (kind=externalFolder).");
  // 从同一个工作区快照读取目标和版本，交给 IDE 已有的创建操作。
  const { projects: updated, git } = await api("workspace", "Configuration.xml", {
    op: "newExternalMember", initGit, initialCommit,
    revision,
    id: folder.id,
    kind,
    name,
  });
  const member = updated.find((p) => p.externalFolder === folder.id && p.label === name);
  return {
    git,
    projectId: member.id,
    projectName: member.label,
    configuration: updated.find((p) => p.id === member.owner)?.label ?? null,
    path: `${member.label}/${member.entry}`,
    modulePath: `${member.label}/Ext/ObjectModule.bsl`,
  };
}

export async function listModules(api, { projectName, nameFilter, limit, offset }) {
  const { prefix, kind } = await findProject(api, projectName);
  const filter = nameFilter.toLowerCase();
  const list = (await api("modules", prefix + "Configuration.xml")).filter((p) => p.toLowerCase().includes(filter));
  return { project: kind, total: list.length, objects: list.slice(offset, offset + limit) };
}

async function moduleDocument(api, projectName, modulePath, route = "module") {
  const { prefix, kind } = findProjectByName(await api("module-projects"), projectName);
  const path = prefix + modulePath;
  return { kind, path, doc: await api(route, path) };
}

function moduleState({ missing, textSha256, tabs }) {
  return { fileExists: !missing, sourceOrigin: missing ? "missing" : "disk", textSha256, tabs: moduleTabs(tabs) };
}

export async function readModule(api, { projectName, modulePath, startLine, endLine }) {
  const { kind, doc } = await moduleDocument(api, projectName, modulePath, "module?tabs=1");
  const { text, revision, support } = doc;
  const source = text
    .split(LINES)
    .slice(startLine - 1, endLine)
    .join("\n");
  return { modulePath, project: kind, revision, source, ...moduleState(doc), ...(!support && { readOnly: true }) };
}

async function save(api, { projectName, modulePath, revision, check }, change) {
  const { kind, path, doc } = await moduleDocument(api, projectName, modulePath);
  let saved;
  try {
    saved = await api("save", path, { revision, ...change, ...(check && "text" in change && { trackChanges: true }) });
  } catch (error) {
    if (error.status !== 409) throw error;
    // Read again after rejection: the file may have changed between the initial read and publication.
    const current = await api("module?tabs=1", path).catch(() => null);
    if (!current || current.revision === revision) throw error;
    const message = "Модуль не записан. Передана неверная revision или файл изменён на диске. " +
      "Текст запроса не перенесён во вкладку. Вызовите read_module_source, сверьте правки и используйте revision из ответа.";
    throw Object.assign(Error(message), { moduleConflict: {
      error: message, modulePath, project: kind, suppliedRevision: revision, currentRevision: current.revision,
      ...moduleState(current),
    } });
  }
  const result = { modulePath, project: kind, revision: saved.revision, ...saved.method,
    ...(saved.edits && { edits: saved.edits }),
    ...(saved.externalBuild && { build: saved.externalBuild }) };
  if (!check) return result;
  // An older reader may know the resulting ranges but not which original lines survived.
  const before = !doc.missing && doc.revision === revision && ("text" in change || saved.lineMap)
    ? { revision, text: doc.text, lineMap: saved.lineMap } : undefined;
  return checkSaved(api, path, result, change.method?.action, saved.changedLines, projectName, before);
}

export const editSource = (api, { edits, ...args }) => save(api, args, { edits });

export const writeModule = (api, { source, ...args }) => save(api, args, { text: source });

export const editMethod = (api, { action, name, source, after, region, ...args }) =>
  save(api, args, { method: { action, name, source, after, region } });

export async function moduleStructure(api, { projectName, modulePath }) {
  const { prefix, kind } = findProjectByName(await api("module-projects"), projectName);
  return { project: kind, ...(await api("methods", prefix + modulePath, { action: "outline" })) };
}

export async function searchCode(api, { projectName, ...args }, signal) {
  const { prefix, kind } = findProjectByName(await api("module-projects"), projectName);
  return { project: kind, ...(await api("search", prefix + "Configuration.xml", args, signal)) };
}
