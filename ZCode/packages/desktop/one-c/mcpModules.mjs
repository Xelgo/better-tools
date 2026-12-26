// Projects and modules for MCP. It stays free of the SDK, so tests run it with Node.js alone.
import { findProject } from "./mcpCheck.mjs";

/** The main configuration. With projectName it also checks that the caller means this project. */
export async function mainProject(api, projectName) {
  const { projects } = await api("workspace");
  const main = projects.find((p) => p.id === "main" && p.kind === "configuration");
  if (!main) throw Error("В рабочей области нет основной конфигурации.");
  if (projectName !== undefined && projectName !== main.label)
    throw Error(
      projects.some((p) => p.label === projectName)
        ? `Инструмент работает только с основной конфигурацией "${main.label}".`
        : "Проверьте projectName в list_projects.",
    );
  return { name: main.label, kind: main.kind, id: main.id };
}

/** A configuration or an extension for the metadata tools. Its requests and answers use paths without a prefix. */
export async function metadataProject(api, projectName, change = false) {
  const project = await findProject(api, projectName, change);
  if (project.kind === "external")
    throw Error("Метаданные внешних отчётов и обработок через MCP не меняются, доступны их модули и СКД.");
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
    missing: (address) =>
      `В расширении "${projectName}" нет ${address}. Если это объект основной конфигурации, сначала добавьте его через borrow_metadata. Имена объектов расширения покажет get_metadata_objects.`,
  };
}

/** The same for the tools that change metadata. */
export const changedProject = (api, projectName) => metadataProject(api, projectName, true);

const scope = (api, { prefix, id, label }) => ({
  id,
  name: label,
  api: (route, path = "Configuration.xml", body) => api(route, prefix + path, body),
  local: (path) => path.slice(prefix.length),
});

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
      mainAttribute: mainAttribute ?? (form ? "Form" : ""),
    },
  };
}

export async function borrowReferenceHint(resolve, project, fqn) {
  const { source } = project;
  if (!source || !fqn) return;
  const { path, item } = await borrowObject(source, resolve, fqn);
  // 只验证借用计划，原始写入失败后不自动修改扩展。
  const result = await source.api("workspace", path, {
    op: "previewBorrow",
    revision: project.workspaceRevision,
    id: project.id,
    ...item,
  });
  if (result.created) {
    const args = JSON.stringify({ projectName: project.name, fqn });
    return `${fqn} доступен для заимствования из связанной конфигурации ${JSON.stringify(source.name)}. Вызовите borrow_metadata(${args}) и повторите исходную операцию.`;
  }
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
  const existingForm = !result.created && (form || path.endsWith("/Ext/Form/Module.bsl"));
  return {
    ...(fqn ? { fqn } : { modulePath, namePrefix: result.prefix }),
    origin: "borrowed",
    created: result.created,
    message: result.created ? "Добавлено в расширение." : "Уже есть в расширении, ничего не изменено.",
    ...(existingForm && { hint: "Чтобы исправить ранее заимствованную форму, вызовите refresh_form с revision и stamp из get_form_layout_snapshot." }),
    fileCount: result.paths.length,
    objects: result.objects,
    files: result.paths.map(scope(api, target).local),
  };
}

export async function listProjects(api) {
  const { projects, apps, defaults } = await api("workspace");
  const label = (id) => projects.find((p) => p.id === id)?.label;
  // Configurations go first, as before the other kinds were listed.
  const order = (p) => (p.kind === "configuration" ? 0 : 2) + (p.id === "main" ? 0 : 1);
  return {
    projects: [...projects]
      .sort((a, b) => order(a) - order(b))
      .map((p) => ({
        id: p.id,
        name: p.label,
        kind: p.kind,
        ...(p.kind !== "configuration" && { configuration: label(p.owner) ?? null }),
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

async function moduleDocument(api, prefix, path) {
  const known = (await api("modules", prefix + "Configuration.xml")).includes(path);
  const doc = await api("document", prefix + path);
  if (!known && !doc.missing) throw Error("Модуль недоступен");
  return doc;
}

export async function listModules(api, { projectName, nameFilter, limit, offset }) {
  const { prefix, kind } = await findProject(api, projectName);
  const filter = nameFilter.toLowerCase();
  const list = (await api("modules", prefix + "Configuration.xml")).filter((p) => p.toLowerCase().includes(filter));
  return { project: kind, total: list.length, objects: list.slice(offset, offset + limit) };
}

export async function readModule(api, { projectName, modulePath, startLine, endLine }) {
  const { prefix, kind } = await findProject(api, projectName);
  const { text, revision, support } = await moduleDocument(api, prefix, modulePath);
  const source = text
    .split(/\r?\n/)
    .slice(startLine - 1, endLine)
    .join("\n");
  return { modulePath, project: kind, revision, source, ...(!support && { readOnly: true }) };
}

async function save(api, { projectName, modulePath, revision }, change) {
  const { prefix, kind } = await findProject(api, projectName);
  await moduleDocument(api, prefix, modulePath);
  const saved = await api("save", prefix + modulePath, { revision, ...change });
  return { modulePath, project: kind, revision: saved.revision, ...saved.method };
}

export const writeModule = (api, { source, ...args }) => save(api, args, { text: source });

export const editMethod = (api, { action, name, source, after, region, ...args }) =>
  save(api, args, { method: { action, name, source, after, region } });

export async function moduleStructure(api, { projectName, modulePath }) {
  const { prefix, kind } = await findProject(api, projectName);
  const { text } = await moduleDocument(api, prefix, modulePath);
  const methods = [];
  text.split(/\r?\n/).forEach((line, i) => {
    const m =
      /^\s*(?:(?:Асинх|Async)\s+)?(Процедура|Функция|Procedure|Function)\s+([\p{L}\p{N}_]+)\s*\(/iu.exec(
        line,
      );
    if (m) methods.push({ name: m[2], kind: m[1], line: i + 1 });
  });
  return { project: kind, methods };
}

export async function searchCode(api, { projectName, ...args }) {
  const { prefix, kind } = await findProject(api, projectName);
  return { project: kind, ...(await api("search", prefix + "Configuration.xml", args)) };
}
