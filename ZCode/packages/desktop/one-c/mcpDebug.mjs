// The debugger for MCP. It stays free of the SDK, so tests run it with Node.js alone. The rules are in debug_agent.py.
import { findProject } from "./mcpCheck.mjs";

export async function debug(api, action, { projectName, action: what, ...args }) {
  const { id } = await findProject(api, projectName);
  return api("debug", undefined, { op: "agent", action, project: id, do: what, ...args });
}
