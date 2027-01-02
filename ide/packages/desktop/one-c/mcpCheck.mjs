// Checks of saved modules, objects and forms for MCP. It stays free of the SDK, so tests run it with Node.js alone.
import { setTimeout as delay } from "node:timers/promises";
import { reportWarning } from "./mcpReportDcs.mjs";

const SEVERITIES = ["error", "warning", "info", "hint"];
const FULL_LIST = "Полный список даёт check_module без фильтров. Читайте до nextOffset=null.";
const MESSAGES = {
  disabled: "BSL Analyzer отключён. Модуль не проверен.",
  missing: "BSL Analyzer не найден. Установите анализатор и перезапустите рабочую область.",
  starting: "BSL Analyzer запускается и читает конфигурацию, модуль ещё не проверен. Повторите вызов.",
  failed:
    "BSL Analyzer не ответил или остановился, модуль не проверен. Если повторный вызов не поможет, перезапустите рабочую область.",
  unsupported: "Эта версия BSL Analyzer не отдаёт замечания, модуль не проверен.",
  skipped: "Модуль закрыт правилами поддержки, анализатор его не проверяет.",
  stale: "После записи модуль изменился. Перечитайте его и вызовите check_module.",
  busy: "Анализатор занят. Вызовите check_module позже.",
  timeout: "Проверка заняла больше 20 секунд. Вызовите check_module.",
};

const TAB_STATES = {
  current: "Текст совпадает с сохранённым.",
  replaced: "MCP заменил черновик пользователя. Ctrl+Z (⌘Z на macOS) вернёт его.",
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
  const { prefix, entry } = await findProject(api, projectName);
  const result = await api("check-object", prefix + "Configuration.xml", args);
  return reportWarning((route, path) => api(route, prefix + path), result, args, entry);
}

// One failed comparison per stdio connection. Never share the old source with another agent.
let retry;

function retryMessage(check, projectName, modulePath, revision) {
  const args = { projectName, modulePath, important: true, afterWrite: revision };
  const reason = check.reason === "metadataReload" ? check.message : check.reason ? check.reason + "." : {
    starting: "BSL Analyzer запускается.",
    busy: "Анализатор занят.",
    timeout: "Проверка заняла больше 20 секунд.",
  }[check.state];
  return `${reason} Повторите только проверку check_module(${JSON.stringify(args)}).`;
}

export async function checkModule(api, args) {
  const { method, ranges, startLine, endLine } = args;
  if ([method, ranges, startLine || endLine].filter(Boolean).length > 1)
    throw Error("Укажите только один фильтр строк — method, ranges или границы startLine и endLine.");
  if (startLine > endLine || ranges?.some(([start, end]) => start > end))
    throw Error("Конец диапазона не может быть раньше начала.");
  const owner = await findProject(api, args.projectName);
  const path = owner.prefix + args.modulePath;
  if (!args.afterWrite) return checkFile(api, path, owner.kind, args);
  if (!args.important || method || ranges || startLine || endLine || args.severity || args.offset ||
      args.includeAll === false || (args.limit ?? 100) !== 100)
    throw Error(FULL_LIST);
  const revision = args.afterWrite;
  const pending = retry?.api === api && retry.path === path && retry.revision === revision ? retry : null;
  const saved = pending ? JSON.parse(pending.data) : {};
  const result = await checkFile(api, path, owner.kind, args, {
    revision, before: saved.before, changesKnown: !!saved.changesKnown,
    changed: changedRange(saved.ranges ?? [], saved.changedLines),
  });
  if (result.state === "checked" && result.revision !== revision)
    return { state: "stale", message: MESSAGES.stale };
  if (pending && result.baseline) pending.compared = true;
  if (["starting", "busy", "timeout"].includes(result.state))
    result.message = retryMessage(result, args.projectName, args.modulePath, revision);
  return result;
}

// The bitmap includes replacements beyond the first 20. Merge once, even for thousands of edits.
function changedRange(ranges, bitmap) {
  const spans = ranges.filter(r => r.startLine <= r.endLine).map(r => [r.startLine, r.endLine]);
  const extra = Buffer.from(bitmap ?? "", "base64");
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
  return (first, last) => {
    let low = 0, high = merged.length;
    while (low < high) {
      const mid = (low + high) >> 1;
      if (merged[mid][1] < first) low = mid + 1;
      else high = mid;
    }
    return low < merged.length && merged[low][0] <= last;
  };
}

// Keep the resolved project path. A later write can still supersede this revision during analysis.
export async function checkSaved(api, path, result, action, changedLines, projectName, before) {
  const { modulePath, project, revision, edits } = result;
  const saved = { ...result, saved: true };
  const deadline = Date.now() + 20000;
  const signal = AbortSignal.timeout(20000);
  const request = (route, file, body) => api(route, file, body, signal);
  let check;
  const ranges = edits?.flatMap((edit) => edit.ranges) ?? [];
  if (action === "add" || action === "replace") ranges.push(result);
  const changesKnown = !!(action || edits || changedLines !== undefined);
  if (retry?.api === api && !retry.compared && retry.path === path && retry.revision === before?.revision) {
    // The write before this one has not been checked yet. The line map covers only the last edit. Match the original and final text again.
    const original = JSON.parse(retry.data).before;
    if (original) before = { revision: original.revision, text: original.text };
  }
  try {
    check = await checkFile(request, path, project, { modulePath, waitSeconds: 15 },
      { revision, deadline, before, changesKnown, changed: changedRange(ranges, changedLines) });
    if (check.state === "checked" && check.revision !== revision)
      return { ...saved, check: { state: "stale", message: MESSAGES.stale } };
  } catch (error) {
    const message = signal.aborted ? MESSAGES.timeout : error.message;
    check = { state: signal.aborted ? "timeout" : "failed", message };
  }
  if (["starting", "busy", "timeout"].includes(check.state)) {
    clearTimeout(retry?.timer);
    retry = undefined;
    const data = JSON.stringify({ before, changedLines, ranges, changesKnown });
    if (Buffer.byteLength(data) <= 2 * 1024 * 1024) {
      const timer = setTimeout(() => { retry = undefined; }, 120000).unref();
      retry = { api, path, revision, data, timer };
    }
    check.baseline = false;
    check.message = retryMessage(check, projectName, modulePath, revision);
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

// Some compiler problems are reported as info. Keep the analyzer's level in the answer.
const COMPILE = new Set([
  "ParseError", "SemicolonPresence", "InvalidCharacterInFile", "DuplicateMethodDeclaration",
  "UnresolvedName", "UnresolvedBareCall", "UnresolvedMethodCall", "MissingCommonModuleMethod",
  "MismatchedArgCount", "MissedRequiredParameter", "UnknownTypeInNew", "MisplacedLoopControl",
  "ProcedureReturnsValue", "ReservedWordAsMethodName", "SeveralCompilerDirectives", "UnknownPreprocessorSymbol",
  "GlobalContextMethodConflict", "BuiltinMethodConflict", "AwaitOutsideAsync", "FormDataObjectMethod",
]);

function important(row) {
  return row.severity === "error" || row.severity === "warning" ||
    (row.severity === "info" && COMPILE.has(row.code));
}

export async function projectProblems(api, { projectName, ...filters }) {
  const { prefix, kind } = findProjectByName(await api("module-projects"), projectName);
  const result = await api("bsl", prefix + "Configuration.xml", {
    action: "projectProblems", ...filters, ...(filters.important && { compileCodes: [...COMPILE] }),
  });
  if (result.diagnostics) result.diagnostics = grouped(result.diagnostics);
  return { project: kind, projectName, ...result };
}

function priority(row) {
  const rank = row.severity === "error" ? 0 : COMPILE.has(row.code) ? 1 : 2;
  if (row.new) return rank;
  return (row.changed ? 3 : 6) + rank;
}

function byPriority(a, b) {
  return priority(a) - priority(b) || Number(!!b.changed) - Number(!!a.changed) || byPosition(a, b);
}

// Count occurrences, but measure the serialized groups.
function bounded(rows, format, budget = 19000) {
  const page = rows.slice(0, 100).map(row => row.message?.length > 2000 || row.code.length > 256
    ? { ...row, code: row.code.slice(0, 256), message: row.message?.slice(0, 2000), truncated: true }
    : row);
  if (JSON.stringify(format(page)).length <= budget) return page;
  let low = 0, high = page.length - 1;
  while (low < high) {
    const mid = Math.ceil((low + high) / 2);
    if (JSON.stringify(format(page.slice(0, mid))).length <= budget) low = mid;
    else high = mid - 1;
  }
  return page.slice(0, Math.max(1, low));
}

function byCode(rows) {
  const totals = new Map();
  for (const { code } of rows) totals.set(code, (totals.get(code) ?? 0) + 1);
  const top = [...totals].sort((a, b) => b[1] - a[1]).filter(([code]) => code.length <= 64).slice(0, 16);
  return Object.fromEntries(top);
}

function writeReport(rows, baseline, changesKnown, brief) {
  const candidates = rows.filter(row => row.changed || row.new || row.severity === "error" ||
    (!brief && !changesKnown) || (!baseline && important(row)));
  const selected = bounded(candidates.sort(byPriority), grouped, brief ? 3500 : undefined);
  const hidden = rows.length - selected.length;
  const omitted = candidates.slice(selected.length);
  const shown = new Set(candidates.slice(0, selected.length));
  const hiddenNew = omitted.filter(row => row.new).length;
  const hiddenChanged = omitted.filter(row => row.changed).length;
  return {
    baseline, ...(!changesKnown && { changesKnown }),
    ...(hiddenNew && { hiddenNew }), ...(hiddenChanged && { hiddenChanged }),
    total: rows.length, shown: selected.length, hidden, hiddenBySeverity: counts(rows, selected),
    ...(brief && hidden && { topHiddenCodes: byCode(rows.filter(row => !shown.has(row))) }),
    diagnostics: grouped(selected),
    ...((hidden || selected.some(row => row.truncated)) && { hint: FULL_LIST }),
  };
}

function readReport(rows, args, { methodRange, lineCount }) {
  const { includeAll = true, offset = 0, limit = 100, ranges, severity, method } = args;
  if (method && !methodRange) throw Error("Не удалось определить границы метода. Обновите Better Tools.");
  const { startLine, endLine } = methodRange ?? args;
  if (startLine > lineCount || ranges?.some(([start]) => start > lineCount))
    throw Error(`Диапазон выходит за конец модуля. Строк в модуле — ${lineCount}.`);
  const selected = rows.filter(row =>
    (!args.important || important(row)) &&
    (includeAll || ["error", "warning"].includes(row.severity)) && (!severity || row.severity === severity) &&
    (!startLine || row.endLine >= startLine) && (!endLine || row.line <= endLine) &&
    (!ranges || ranges.some(([a, b]) => a <= row.endLine && row.line <= b)));
  for (const row of selected) delete row.endLine;
  selected.sort(args.important ? byPriority : byPosition);
  let diagnostics = selected.slice(offset, offset + limit);
  if (args.important) diagnostics = bounded(diagnostics, page => page, 3500);
  const end = offset + diagnostics.length;
  return {
    total: selected.length, hidden: rows.length - selected.length,
    ...((startLine || endLine || severity || ranges || args.important) && { hiddenBySeverity: counts(rows, selected) }),
    ...(args.important && end < selected.length && {
      remainingBySeverity: counts(selected.slice(end), []), topRemainingCodes: byCode(selected.slice(end)),
    }),
    ...(diagnostics.some(row => row.truncated) && { hint: FULL_LIST }),
    diagnostics,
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
  // Leave room for the envelope under the Reader's 32 MiB request limit.
  const before = write?.before;
  const compare = before && Buffer.byteLength(JSON.stringify(before)) < 32 * 1024 * 1024 - 16384;
  const check = () => api("bsl", path, { action: "checkFile", saved: true,
    ...(compare && { before }),
    ...(method && { method }),
    ...(write && { revision: write.revision, checkDeadline: write.deadline ?? Date.now() + 20000 }) });
  let reply = await check();
  while (!write?.deadline && reply.reason === "metadataReload" && Date.now() < deadline) {
    await delay(Math.min(250, Math.max(0, deadline - Date.now())));
    reply = await check();
  }
  const tabs = moduleTabs(reply.tabs);
  const file = { modulePath, project, tabs };
  // Without a result there is no total: an agent must not read it as a module without errors.
  if (!reply.items || reply.skipped) {
    const state = reply.skipped ? "skipped" : reply.state;
    if (reply.reason === "metadataReloadFailed")
      return { ...file, state, reason: reply.reason, message: MESSAGES.failed };
    if (reply.reason === "metadataReload" || reply.reason === "inputsChanged")
      return { ...file, state: reply.reason === "metadataReload" ? "starting" : "stale",
        reason: reply.reason, message: reply.message, retryAfterSeconds: reply.retryAfterSeconds };
    if (state === "starting" && reply.reason)
      return { ...file, state, reason: reply.reason, elapsedSeconds: reply.elapsedSeconds,
        message: reply.reason + ". Модуль ещё не проверен. Повторите вызов." };
    if (state === "cancelled") return { ...file, state, message: reply.reason };
    return { ...file, state, message: reply.disabled ? MESSAGES.disabled : (reply.skipped && reply.reason) || MESSAGES[state] || MESSAGES.failed };
  }
  const baseline = reply.baseline === true;
  const rows = reply.items.map(({ range, severity, code, message, new: added, changed }) => {
    const line = range.start.line + 1, endLine = (range.end ?? range.start).line + 1;
    const row = { line, column: range.start.character + 1, severity: SEVERITIES[severity - 1] ?? "error",
      code: String(code ?? ""), message };
    if (!write) row.endLine = endLine;
    else {
      if (baseline && added) row.new = true;
      if (changed || write.changed(line, endLine)) row.changed = true;
    }
    return row;
  });
  return {
    ...file,
    state: "checked",
    ...(reply.nameCheckWarning && { nameCheckWarning: reply.nameCheckWarning }),
    ...(reply.disabledByIDE && { disabledByIDE: reply.disabledByIDE }),
    ...(reply.jsonSettingsError && { jsonSettingsError: reply.jsonSettingsError }),
    ...(reply.ignoredJsonFields && { ignoredJsonFields: reply.ignoredJsonFields }),
    ...(reply.platform?.source === "builtin" && {
      message: `Справка установленной платформы 1С недоступна, использованы встроенные сведения анализатора о ${reply.platform.version}.`,
    }),
    platform: reply.platform,
    revision: reply.revision,
    ...(write ? writeReport(rows, baseline, write.changesKnown, !!args.afterWrite) : readReport(rows, args, reply)),
  };
}
