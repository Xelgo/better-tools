import { spawn, type ChildProcessByStdio } from "node:child_process";
import { availableParallelism, homedir } from "node:os";
import { join } from "node:path";
import type { Readable, Writable } from "node:stream";

type Analyzer = ChildProcessByStdio<Writable, Readable, null>;

// The private reader pipes carry ASCII frames. LSP content stays opaque here.
export function createBslHost(output: Writable, cwd: string, temp: string) {
  const children = new Map<string, Analyzer>();
  let closed = false;

  function stop(id: string) {
    const child = children.get(id);
    if (!child) return;
    children.delete(id);
    child.stdin.destroy();
    if (child.exitCode === null && !child.killed) child.kill();
  }

  function close() {
    closed = true;
    for (const id of children.keys()) stop(id);
  }
  output.on("error", close);
  output.on("drain", () => {
    for (const child of children.values()) child.stdout.resume();
  });

  function start(id: string, version: string) {
    if (children.has(id) || !/^\d+\.\d+\.\d+$/.test(version)) return;
    const install = join(
      process.env.LOCALAPPDATA || homedir(),
      "BetterTools",
      "bsl-analyzer",
      "v" + version,
    );
    // Windows 任务管理器会把独立的分析器 EXE 单列。每个项目在 Electron
    // 子进程中加载 Rust 模块，避免阻塞主进程，同时保留独立的 LSP 管道。
    const embedded = process.platform === "win32";
    const exe = embedded
      ? process.execPath
      : process.env.ONEC_BSL_ANALYZER || join(install, "bsl-analyzer-app.exe");
    const args = embedded ? [join(install, "better-tools-bsl.node")] : ["lsp", "--mode", "stdio"];
    const workers = String(Math.min(4, availableParallelism()));
    const child = spawn(exe, args, {
      cwd,
      windowsHide: true,
      stdio: ["pipe", "pipe", "ignore"],
      env: {
        ...process.env,
        TEMP: temp,
        TMP: temp,
        TMPDIR: temp,
        ...(embedded && { ELECTRON_RUN_AS_NODE: "1" }),
        BSL_VFS_READERS: process.env.BSL_VFS_READERS || "2",
        BSL_LSP_WORKERS: process.env.BSL_LSP_WORKERS || workers,
        RAYON_NUM_THREADS: process.env.RAYON_NUM_THREADS || workers,
      },
    });
    children.set(id, child);
    const ended = () => {
      if (children.get(id) !== child) return;
      stop(id);
      if (!closed) output.write(id + " close\n");
    };
    child.once("error", ended);
    child.once("close", ended);
    child.stdin.on("error", ended);
    child.stdout.on("error", ended);
    child.stdout.on("data", (chunk: Buffer) => {
      if (children.get(id) !== child) return;
      if (!output.write(id + " data " + chunk.toString("base64") + "\n")) child.stdout.pause();
    });
  }

  function receive(line: string) {
    if (closed) return;
    const [id, op, value] = line.split(" ", 3);
    if (!id || !/^\d+$/.test(id)) return;
    if (op === "start" && value) {
      try {
        start(id, value);
      } catch {
        output.write(id + " close\n");
      }
    }
    if (op === "close") stop(id);
    if (op === "data" && value) children.get(id)?.stdin.write(Buffer.from(value, "base64"));
  }
  return { receive, close };
}
