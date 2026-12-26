// Checks of saved modules, objects and forms for MCP. It stays free of the SDK, so tests run it with Node.js alone.
import { setTimeout as delay } from "node:timers/promises";

const SEVERITIES = ["error", "warning", "info", "hint"];
const MESSAGES = {
  missing:
    "BSL Analyzer не найден или отключён, модуль не проверен. Установите анализатор по руководству Better Tools и перезапустите рабочую область.",
  starting: "BSL Analyzer запускается и читает конфигурацию, модуль ещё не проверен. Повторите вызов.",
  failed:
    "BSL Analyzer не ответил или остановился, модуль не проверен. Если повторный вызов не поможет, перезапустите рабочую область.",
  unsupported: "Эта версия BSL Analyzer не отдаёт замечания, модуль не проверен.",
  skipped: "Модуль закрыт правилами поддержки, анализатор его не проверяет.",
  draft:
    "Модуль открыт в редакторе с другим текстом: есть несохранённые правки или вкладка ещё не обновилась. Модуль не проверен. Повторите вызов через несколько секунд или попросите сохранить правки.",
};

const KINDS = {
  configuration: "конфигурация",
  extension: "расширение",
  external: "внешний объект",
  externalFolder: "папка внешних объектов",
};

/** The main configuration wins over a project of the same name, but not when metadata is changed. */
export function findProjectByName(projects, projectName, change = false) {
  const named = projects.filter((p) => p.label === projectName);
  const main = named.find((p) => p.id === "main" && p.kind === "configuration");
  const owner = main ?? named[0];
  if (named.length > 1 && (change || !main))
    throw Error(
      `Название "${projectName}" есть у нескольких проектов: ${named.map((p) => `${KINDS[p.kind]} (id=${p.id})`).join(", ")}. Уточните у пользователя, какой нужен, и попросите переименовать его в IDE: "Настроить проект…", поле "Название".`,
    );
  if (!owner)
    throw Error("Проверьте projectName. Проекты: " + projects.map((p) => p.label).join(", "));
  return owner;
}

export async function findProject(api, projectName, change = false) {
  const { projects } = await api("workspace");
  return findProjectByName(projects, projectName, change);
}

export async function checkObject(api, { projectName, ...args }) {
  const { prefix } = await findProject(api, projectName);
  return api("check-object", prefix + "Configuration.xml", args);
}

export async function checkModule(api, { projectName, modulePath, includeAll, offset, limit, waitSeconds }) {
  const owner = await findProject(api, projectName);
  const path = owner.prefix + modulePath;
  // Without a result there is no total: an agent must not read it as a module without errors.
  const refuse = (state) => ({ modulePath, project: owner.kind, state, message: MESSAGES[state] ?? MESSAGES.failed });

  const deadline = Date.now() + waitSeconds * 1000;
  let status = await api("bsl", path, { action: "status" });
  while (status.state === "starting" && Date.now() < deadline) {
    await delay(Math.min(250, Math.max(0, deadline - Date.now())));
    status = await api("bsl", path, { action: "status" });
  }
  if (status.state !== "ready") return refuse(status.state);

  const reply = await api("bsl", path, { action: "checkFile", saved: true });
  if (reply.skipped) return refuse("skipped");
  if (reply.open) return refuse("draft");
  if (!reply.items) return refuse(reply.state);
  const rows = reply.items.map(({ range, severity, code, message }) => ({
    line: range.start.line + 1,
    column: range.start.character + 1,
    severity: SEVERITIES[severity - 1] ?? "error",
    code: String(code ?? ""),
    message,
  }));
  const shown = rows
    .filter((row) => includeAll || ["error", "warning"].includes(row.severity))
    .sort((a, b) => a.line - b.line || a.column - b.column);
  const end = offset + limit;
  return {
    modulePath,
    project: owner.kind,
    state: "checked",
    ...(reply.platform?.source === "builtin" && {
      message: `Справка установленной платформы 1С недоступна, использованы встроенные сведения анализатора о ${reply.platform.version}.`,
    }),
    platform: reply.platform,
    revision: reply.revision,
    total: shown.length,
    hidden: rows.length - shown.length,
    diagnostics: shown.slice(offset, end),
    nextOffset: end < shown.length ? end : null,
  };
}
