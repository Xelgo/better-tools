// The debugger for MCP. It stays free of the SDK, so tests run it with Node.js alone. The rules are in debug_agent.py.
import { findProject } from "./mcpCheck.mjs";
import { randomUUID } from "node:crypto";

// Private to this stdio adapter, never taken from tool arguments.
const owner = randomUUID();

export async function debug(api, action, { projectName, action: what, ...args }) {
  const { id, kind } = await findProject(api, projectName);
  if (kind === "external" || kind === "externalFolder") {
    const next = "Для отладки укажите в projectName конфигурацию или связанное с ней расширение из list_projects.";
    if (action === "read" && !args.stopId) return { connected: false, next };
    throw Error(next);
  }
  return api("debug", undefined, { op: "agent", action, project: id, do: what, ...args, owner });
}
