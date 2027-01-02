// Checks of saved modules, objects and forms for MCP. It stays free of the SDK, so tests run it with Node.js alone.
import { setTimeout as delay } from "node:timers/promises";
import { reportWarning } from "./mcpReportDcs.mjs";

const SEVERITIES = ["error", "warning", "info", "hint"];
const MESSAGES = {
  disabled: "BSL Analyzer отключён. Модуль не проверен.",
  missing: "BSL Analyzer не найден. Установите анализатор и перезапустите рабочую область.",
  starting: "BSL Analyzer запускается и читает конфигурацию, модуль ещё не проверен. Повторите вызов.",
  failed:
    "BSL Analyzer не ответил или остановился, модуль не проверен. Если повторный вызов не поможет, перезапустите рабочую область.",
  unsupported: "Эта версия BSL Analyzer не отдаёт замечания, модуль не проверен.",
  skipped: "Модуль закрыт правилами поддержки, анализатор его не проверяет.",
};

const TAB_STATES = {
  current: "Текст совпадает с сохранённым.",
  pending: "Вкладка ещё не обновилась.",
  edited: "Во вкладке есть несохранённые правки пользователя.",
  unknown: "Окно не ответило.",
};

export const moduleTabs = (states = []) => states.map((state) => ({ state, message: TAB_STATES[state] }));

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
  const result = await api("check-object", prefix + "Configuration.xml", args);
  return reportWarning((route, path) => api(route, prefix + path), result, args);
}

export async function checkModule(api, { projectName, modulePath, includeAll, offset, limit, waitSeconds }) {
  const owner = await findProject(api, projectName);
  const path = owner.prefix + modulePath;
  const deadline = Date.now() + waitSeconds * 1000;
  let status = await api("bsl", path, { action: "status" });
  while (status.state === "starting" && Date.now() < deadline) {
    await delay(Math.min(250, Math.max(0, deadline - Date.now())));
    status = await api("bsl", path, { action: "status" });
  }
  const reply = await api("bsl", path, { action: "checkFile", saved: true });
  const tabs = moduleTabs(reply.tabs);
  const file = { modulePath, project: owner.kind, tabs };
  // Without a result there is no total: an agent must not read it as a module without errors.
  if (!reply.items || reply.skipped) {
    const state = reply.skipped ? "skipped" : reply.state;
    if (state === "starting" && reply.reason)
      return { ...file, state, reason: reply.reason, elapsedSeconds: reply.elapsedSeconds,
        message: reply.reason + ". Модуль ещё не проверен. Повторите вызов." };
    if (state === "cancelled") return { ...file, state, message: reply.reason };
    return { ...file, state, message: reply.disabled ? MESSAGES.disabled : (reply.skipped && reply.reason) || MESSAGES[state] || MESSAGES.failed };
  }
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
    ...file,
    state: "checked",
    ...(reply.disabledByIDE && { disabledByIDE: reply.disabledByIDE }),
    ...(reply.jsonSettingsError && { jsonSettingsError: reply.jsonSettingsError }),
    ...(reply.ignoredJsonFields && { ignoredJsonFields: reply.ignoredJsonFields }),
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
