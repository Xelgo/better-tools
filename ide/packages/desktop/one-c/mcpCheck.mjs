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
  stale: "После записи модуль изменился. Перечитайте его и вызовите check_module.",
  busy: "Анализатор занят этим модулем. Вызовите check_module позже.",
  timeout: "Проверка заняла больше 20 секунд. Вызовите check_module.",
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

export async function checkModule(api, args) {
  const { method, ranges, startLine, endLine } = args;
  if ([method, ranges, startLine || endLine].filter(Boolean).length > 1)
    throw Error("Укажите только один фильтр строк — method, ranges или границы startLine и endLine.");
  if (startLine > endLine || ranges?.some(([start, end]) => start > end))
    throw Error("Конец диапазона не может быть раньше начала.");
  const owner = await findProject(api, args.projectName);
  return checkFile(api, owner.prefix + args.modulePath, owner.kind, args);
}

// Include replacements past the first 20, but never widen a retry across unchanged lines.
function retryFilter(ranges, extra) {
  const spans = ranges.filter(r => r.startLine <= r.endLine).map(r => [r.startLine, r.endLine]);
  let start;
  for (let line = 1; line <= extra.length * 8; line++) {
    if (extra[line >> 3] & (1 << (line % 8))) start ??= line;
    else if (start) {
      spans.push([start, line - 1]);
      start = undefined;
    }
  }
  const merged = [];
  for (const [a, b] of spans.sort((x, y) => x[0] - y[0])) {
    const last = merged.at(-1);
    if (last && a <= last[1] + 1) last[1] = Math.max(last[1], b);
    else merged.push([a, b]);
  }
  if (!merged.length) return { severity: "error" };
  if (merged.length === 1) return { startLine: merged[0][0], endLine: merged[0][1] };
  return { ranges: merged };
}

// Keep the resolved project path. A later write can still supersede this revision during analysis.
export async function checkSaved(api, path, result, action, changedLines, projectName) {
  const { modulePath, project, revision, edits } = result;
  const saved = { ...result, saved: true };
  const deadline = Date.now() + 20000;
  const signal = AbortSignal.timeout(20000);
  const request = (route, file, body) => api(route, file, body, signal);
  let check, ranges, extra;
  try {
    ranges = edits?.flatMap((edit) => edit.ranges) ?? [];
    if (action === "add" || action === "replace") ranges.push(result);
    extra = Buffer.from(changedLines ?? "", "base64");
    const changed = (line) => (extra[Math.floor(line / 8)] & (1 << (line % 8))) ||
      ranges.some(({ startLine, endLine }) => startLine <= line && line <= endLine);
    check = await checkFile(request, path, project, { modulePath, waitSeconds: 15 },
      { revision, deadline, changed });
    if (check.state === "checked" && check.revision !== revision)
      return { ...saved, check: { state: "stale", message: MESSAGES.stale } };
  } catch (error) {
    const message = signal.aborted ? MESSAGES.timeout : error.message;
    check = { state: signal.aborted ? "timeout" : "failed", message };
  }
  if (["starting", "busy", "timeout"].includes(check.state)) {
    const args = { projectName, modulePath, ...retryFilter(ranges, extra) };
    const reason = check.reason ? check.reason + "." : {
      starting: "BSL Analyzer запускается.",
      busy: "Анализатор занят этим модулем.",
      timeout: "Проверка заняла больше 20 секунд.",
    }[check.state];
    check.message = `${reason} Повторите только проверку check_module(${JSON.stringify(args)}).`;
  }
  return { ...saved, check };
}

function grouped(rows) {
  const groups = new Map();
  for (const { line, column, ...details } of rows) {
    const key = JSON.stringify(details);
    if (!groups.has(key)) groups.set(key, { ...details, lines: [] });
    groups.get(key).lines.push([line, column]);
  }
  return Array.from(groups.values(), ({ lines, ...details }) =>
    lines.length === 1 ? { line: lines[0][0], column: lines[0][1], ...details } : { ...details, lines });
}

function counts(rows, selected) {
  const hiddenBySeverity = { error: 0, warning: 0, info: 0, hint: 0 };
  for (const row of rows) hiddenBySeverity[row.severity]++;
  for (const row of selected) hiddenBySeverity[row.severity]--;
  return hiddenBySeverity;
}

function byPosition(a, b) {
  return a.line - b.line || a.column - b.column;
}

function writeReport(rows, changed, limit) {
  // An error elsewhere can come from this write. Only errors have a cap.
  const errors = [], remarks = [];
  for (const row of rows) {
    if (changed(row.line)) row.changed = true;
    if (row.severity === "error") errors.push(row);
    else if (row.changed) remarks.push(row);
  }
  errors.sort((a, b) => (b.changed ?? 0) - (a.changed ?? 0) || byPosition(a, b));
  const selected = errors.slice(0, limit).concat(remarks.sort(byPosition));
  const hidden = rows.length - selected.length;
  return {
    total: rows.length, shown: selected.length, hidden, hiddenBySeverity: counts(rows, selected),
    diagnostics: grouped(selected),
    ...(hidden && { hint: "Полный список даёт check_module. Для всех ошибок укажите severity=error." }),
  };
}

function readReport(rows, { includeAll = true, offset = 0, limit = 100, ranges, severity, method, ...args }, bounds) {
  if (method && !bounds) throw Error("Не удалось определить границы метода. Обновите Better Tools.");
  const { startLine, endLine } = bounds ?? args;
  const selected = rows.filter(row =>
    (includeAll || ["error", "warning"].includes(row.severity)) && (!severity || row.severity === severity) &&
    (!startLine || row.line >= startLine) && (!endLine || row.line <= endLine) &&
    (!ranges || ranges.some(([a, b]) => a <= row.line && row.line <= b)));
  const end = offset + limit;
  return {
    total: selected.length, hidden: rows.length - selected.length,
    ...((startLine || endLine || severity || ranges) && { hiddenBySeverity: counts(rows, selected) }),
    diagnostics: selected.sort(byPosition).slice(offset, end),
    nextOffset: end < selected.length ? end : null,
  };
}

async function checkFile(api, path, project, args, write) {
  const { modulePath, waitSeconds = 20, method } = args;
  const deadline = Date.now() + waitSeconds * 1000;
  let status = await api("bsl", path, { action: "status" });
  while (status.state === "starting" && Date.now() < deadline) {
    await delay(Math.min(250, Math.max(0, deadline - Date.now())));
    status = await api("bsl", path, { action: "status" });
  }
  const reply = await api("bsl", path, { action: "checkFile", saved: true,
    ...(method && { method }),
    ...(write && { revision: write.revision, checkDeadline: write.deadline }) });
  const tabs = moduleTabs(reply.tabs);
  const file = { modulePath, project, tabs };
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
    ...(write ? writeReport(rows, write.changed, 100) : readReport(rows, args, reply.methodRange)),
  };
}
