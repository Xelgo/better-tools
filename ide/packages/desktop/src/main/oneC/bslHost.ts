import { spawn, type ChildProcessByStdio } from "node:child_process";
import { availableParallelism } from "node:os";
import { dirname, isAbsolute, join } from "node:path";
import type { Readable, Writable } from "node:stream";

type Analyzer = ChildProcessByStdio<Writable, Readable, null>;

// The private reader pipes carry ASCII frames. LSP content stays opaque here.
export function createBslHost(
  output: Writable,
  cwd: string,
  temp: string,
  translator: typeof import("./language.js").translator,
) {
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

  function failed(id: string, reason: string) {
    if (!closed) output.write(id + " close " + Buffer.from(reason).toString("base64") + "\n");
  }

  function start(id: string, value: string) {
    if (children.has(id)) return;
    // 旧版在 Windows 上总是启动 .node，导致已验证的官方应用无法运行。
    // 只有私有 reader 管道能指定已解析的文件，命令参数由宿主固定。
    // 没有工作区时 reader 不传缓存路径，保留原来的启动目录。
    const [provider, file, language, cache = join(dirname(temp), "platform-help"), corpus] = JSON.parse(
      Buffer.from(value, "base64").toString("utf8"),
    );
    const tr = translator(cwd, language);
    if (!["module", "upstream", "legacy", "override"].includes(provider) || !isAbsolute(file) || !isAbsolute(cache)
        || (corpus !== undefined && !isAbsolute(corpus))) {
      throw new Error(tr("Неверная команда запуска BSL Analyzer"));
    }
    const embedded = provider === "module";
    const exe = embedded ? process.execPath : file;
    const args = embedded ? [file] : ["lsp", "--mode", "stdio"];
    const cores = availableParallelism();
    const workers = String(Math.max(1, Math.min(8, Math.floor((cores - 2) / 2))));
    const child = spawn(exe, args, {
      cwd,
      windowsHide: true,
      stdio: ["pipe", "pipe", "ignore"],
      env: {
        ...process.env,
        TEMP: temp,
        TMP: temp,
        TMPDIR: temp,
        BSL_PLATFORM_HELP_CACHE_DIR: cache,
        ...(corpus && !process.env.BSL_PLATFORM_HELP_CORPUS && { BSL_PLATFORM_HELP_CORPUS: corpus }),
        ...(embedded && { ELECTRON_RUN_AS_NODE: "1" }),
        BSL_VFS_READERS: process.env.BSL_VFS_READERS || (cores <= 8 ? "2" : "4"),
        BSL_LSP_WORKERS: process.env.BSL_LSP_WORKERS || workers,
        RAYON_NUM_THREADS: process.env.RAYON_NUM_THREADS || workers,
      },
    });
    children.set(id, child);
    // 只监测当前子进程的解压目录，不能让其他项目延长超时。
    if (child.pid) output.write(id + " pid " + child.pid + "\n");
    const ended = (reason: string) => {
      if (children.get(id) !== child) return;
      stop(id);
      failed(id, reason);
    };
    const name = embedded ? "better-tools-bsl.node" : "BSL Analyzer";
    const onError = (error: Error) => ended(name + " · " + error.message);
    child.once("error", onError);
    child.once("close", (code, signal) => {
      if (children.get(id) !== child) return;
      stop(id);
      const status = Buffer.from(JSON.stringify([name, String(code), signal])).toString("base64");
      if (!closed) output.write(id + " exit " + status + "\n");
    });
    child.stdin.on("error", onError);
    child.stdout.on("error", onError);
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
      } catch (error) {
        failed(id, String(error));
      }
    }
    if (op === "close") stop(id);
    if (op === "data" && value) children.get(id)?.stdin.write(Buffer.from(value, "base64"));
  }
  return { receive, close };
}
