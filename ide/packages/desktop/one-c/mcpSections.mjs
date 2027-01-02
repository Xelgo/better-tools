// The tools that the person has turned off in the settings of the workspace are not registered.
import { readFileSync } from "node:fs";
import { api } from "./mcpReader.mjs";

const catalogue = JSON.parse(readFileSync(new URL("mcp_tools.json", import.meta.url), "utf8"));
// The tools of "always" cannot be turned off.
const always = new Set(catalogue.always);
let disabled = new Set(), unread, unsupported;
try {
  const off = new Set((await api("mcp-tools")).disabled);
  // A tool that is on keeps the tools of its "needs": without them it cannot be finished.
  const needed = catalogue.sections.flatMap((section) => section.tools)
    .filter((tool) => !off.has(tool.name)).flatMap((tool) => tool.needs ?? []);
  for (const name of needed) off.delete(name);
  disabled = off;
} catch (error) {
  // A service older than the setting does not know the request (it answers an agent in Russian):
  // there is no choice to follow.
  if (error.status === 400 && error.message === "Нет такого запроса") unsupported = true;
  // The choice of the person is unknown, so nothing that they could have turned off is offered.
  else unread = error.message || String(error);
}
const hidden = new Set();

export function turnedOff(name) {
  if (always.has(name) || (!unread && !disabled.has(name))) return false;
  hidden.add(name);
  return true;
}

export function checkTurnedOff(name) {
  if (hidden.has(name)) throw Error("Инструмент отключён. Причину и порядок включения покажет get_server_status.");
}

// What get_server_status adds for the agent to tell the person.
export function toolsStatus() {
  if (unsupported) return {
    toolsNotice: "Запущенная версия IDE не поддерживает список отключённых инструментов, поэтому доступны все. Чтобы отключение действовало, откройте рабочую область в новой версии IDE и переподключите MCP-клиент.",
  };
  if (unread) return {
    toolsNotice: `Список отключённых инструментов не прочитан, ошибка "${unread}". Поэтому доступны только постоянные инструменты. Перезапустите рабочую область в IDE и переподключите MCP-клиент.`,
  };
  return hidden.size ? {
    disabledTools: [...hidden],
    toolsNotice: 'Эти инструменты отключил пользователь. Включить: стартер, настройки рабочей области (F2), раздел "Инструменты MCP". Затем переподключите MCP-клиент.',
  } : {};
}
