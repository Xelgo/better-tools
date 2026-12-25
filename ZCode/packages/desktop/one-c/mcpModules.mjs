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
  if (!known && (!doc.missing || !doc.support)) throw Error("Модуль недоступен");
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
  const { text, revision } = await moduleDocument(api, prefix, modulePath);
  const source = text
    .split(/\r?\n/)
    .slice(startLine - 1, endLine)
    .join("\n");
  return { modulePath, project: kind, revision, source };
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
