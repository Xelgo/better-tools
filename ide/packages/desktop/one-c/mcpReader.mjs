import { spawn } from "node:child_process";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { isAbsolute } from "node:path";
import { request } from "node:http";
import { findPython } from "./python.mjs";

const target = process.argv[2];
let workspaceKey = process.argv[3];
let reader;
async function connect() {
  let address = target;
  if (target && isAbsolute(target)) {
    reader = spawn(
      findPython(),
      [
        "-I",
        "-B",
        fileURLToPath(new URL("app.py", import.meta.url)),
        target,
        "--stdio-parent",
      ],
      { windowsHide: true, stdio: ["pipe", "pipe", "inherit"] },
    );
    reader.once("exit", () => process.exit(process.stdin.readableEnded ? 0 : 1));
    const lines = createInterface({ input: reader.stdout });
    address = (await lines[Symbol.asyncIterator]().next()).value;
    lines.close();
  }
  if (!/^http:\/\/127\.0\.0\.1:\d+\/?$/.test(address))
    throw Error("Укажите полный путь к выгрузке или локальный адрес Better Tools.");
  return new URL(address).origin;
}
const origin = await connect();
const disconnected = new AbortController();
export async function api(route, path = "Configuration.xml", body, signal) {
  // The reader already checks this HTTP connection between modules. Leave one-shot writes alone.
  if (route === "search" && body?.regex)
    signal = signal ? AbortSignal.any([signal, disconnected.signal]) : disconnected.signal;
  const url = new URL("/api/" + route, origin);
  if (!body) url.searchParams.set("path", path);
  // 大型配置导入、应用和导出可能持续数分钟。直接等待本地服务响应，不跟随重定向。
  const payload = body ? Buffer.from(JSON.stringify({ ...body, path })) : undefined;
  const headers = { Origin: origin, "X-1C-Editor": "1", "Content-Type": "application/json" };
  if (workspaceKey) headers["X-Better-Tools-Workspace"] = workspaceKey;
  if (payload) headers["Content-Length"] = payload.length;
  const response = await new Promise((resolve, reject) => {
    const req = request(url, { method: body ? "POST" : "GET", headers, signal }, resolve);
    req.on("error", reject);
    req.end(payload);
  });
  if (route === "validate" && body?.action === "start" && response.statusCode === 200 &&
      response.headers["content-type"]?.startsWith("application/x-ndjson")) {
    // Keep the owner connection until completion, but let stdio shutdown close it.
    const lines = createInterface({ input: response });
    try {
      return JSON.parse((await lines[Symbol.asyncIterator]().next()).value);
    } finally {
      lines.close();
      response.socket?.unref();
      response.on("error", () => {}).resume();
    }
  }
  const chunks = [];
  for await (const chunk of response) chunks.push(chunk);
  if (response.statusCode === 403)
    throw Error("На этом порту открыта другая рабочая область или MCP отключён.");
  const data = JSON.parse(Buffer.concat(chunks).toString("utf8"));
  if (response.statusCode !== 200) {
    const error = Error(data.error || "HTTP " + response.statusCode);
    error.status = response.statusCode;
    if (data.missingTypeReference) error.missingTypeReference = data.missingTypeReference;
    throw error;
  }
  return data;
}

const connection = await api("mcp");
const activeKey = connection.mcpServers["better-tools"].args[2];
if (!activeKey || (workspaceKey && workspaceKey !== activeKey))
  throw Error("Этот адрес MCP не соответствует рабочей области. Обновите JSON подключения.");
workspaceKey = activeKey;
export const workspaceId = activeKey;

process.stdin.once("end", () => {
  disconnected.abort();
  if (!reader) return;
  // 客户端可以一次写完请求后关闭 stdin。等在途请求及 stdout 响应完成再关闭子进程。
  reader.unref();
  reader.stdin.unref();
  reader.stdout.unref();
  process.once("beforeExit", () => {
    reader.ref();
    reader.stdin.end();
  });
});
