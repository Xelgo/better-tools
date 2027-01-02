// The tools that the person has turned off in the settings of the workspace are not registered.
import { readFileSync } from "node:fs";
import { api } from "./mcpReader.mjs";

// The tools of "always" cannot be turned off.
const always = new Set(JSON.parse(readFileSync(new URL("mcp_tools.json", import.meta.url), "utf8")).always);
let disabled, unread;
try {
  disabled = new Set((await api("mcp-tools")).disabled);
} catch (error) {
  // The choice of the person is unknown, so nothing that they could have turned off is offered.
  unread = error.message || String(error);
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
  if (unread) return {
    toolsNotice: `Список отключённых инструментов не прочитан, ошибка "${unread}". Поэтому доступны только постоянные инструменты. Перезапустите рабочую область в IDE и переподключите MCP-клиент.`,
  };
  return hidden.size ? {
    disabledTools: [...hidden],
    toolsNotice: 'Эти инструменты отключил пользователь. Включить: стартер, настройки рабочей области (F2), раздел "Инструменты MCP". Затем переподключите MCP-клиент.',
  } : {};
}
