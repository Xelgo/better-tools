// One private watcher for the reader's registered sources. EOF means the reader exited.
import { lstatSync, readdirSync, watch } from "node:fs";
import { createInterface } from "node:readline";
import { basename, dirname, join, sep } from "node:path";

const send = (data) => process.stdout.write(JSON.stringify(data) + "\n");
const input = createInterface({ input: process.stdin });
input.on("close", () => process.exit(0));
const watchers = new Map();

// Where the OS has no recursive watch, Node follows every file and loses it after an atomic replacement.
// A watch on each directory reports names, so it survives any number of replacements.
function watchFolders(root, accepts, report, fail) {
  const folders = new Map();
  let failed = false;
  function stop() {
    for (const observer of folders.values()) observer.close();
    folders.clear();
    if (!failed) fail();
    failed = true;
  }
  function add(folder, created) {
    if (failed) return;
    try {
      const observer = watch(join(root, folder), (event, name) => {
        const rel = name && (folder ? folder + "/" + name : name);
        report(event, rel);
        if (!rel || event !== "rename" || !accepts(rel)) return;
        // The name may now belong to another directory, or to none.
        if (folders.has(rel)) {
          for (const [key, stale] of folders) {
            if (key !== rel && !key.startsWith(rel + "/")) continue;
            stale.close();
            folders.delete(key);
          }
        }
        if (lstatSync(join(root, rel), { throwIfNoEntry: false })?.isDirectory()) add(rel, true);
      });
      folders.set(folder, observer);
      observer.on("error", stop);
      for (const entry of readdirSync(join(root, folder), { withFileTypes: true })) {
        const rel = folder ? folder + "/" + entry.name : entry.name;
        if (!accepts(rel)) continue;
        if (created) report("rename", rel);
        if (entry.isDirectory() && !folders.has(rel)) add(rel, created);
      }
    } catch (error) {
      // A nested directory can disappear before it is read. Its parent reports the removal.
      if (!folder || error.code !== "ENOENT") stop();
    }
  }
  add("", false);
  return !failed;
}

input.once("line", (line) => {
  for (const { id, path, kind } of JSON.parse(line)) {
    const external = kind === "external";
    const descriptor = basename(path);
    const directory = descriptor.slice(0, -4) + "/";
    const pending = new Set();
    const renamed = new Set();
    let timer;
    let overflow = false;
    function flush() {
      clearTimeout(timer);
      timer = undefined;
      // Some file systems also report the parent directory when only a child changed.
      for (const path of pending) {
        for (let i = path.indexOf("/"); i > 0; i = path.indexOf("/", i + 1)) {
          const parent = path.slice(0, i);
          if (!renamed.has(parent)) pending.delete(parent);
        }
      }
      renamed.clear();
      if (pending.size || overflow) send({ id, paths: overflow ? null : [...pending] });
      pending.clear();
      overflow = false;
    }
    const root = external ? dirname(path) : path;
    const accepts = (rel) =>
      !rel.split("/").some((part) => !part || part.startsWith(".")) &&
      (!external || rel === descriptor || (rel + "/").startsWith(directory));
    function report(event, name) {
      const rel = name?.split(sep).join("/");
      if (!rel) overflow = true;
      else {
        if (!accepts(rel)) return;
        if (pending.size >= 1024) overflow = true;
        if (!overflow) pending.add(rel);
        if (!overflow && event === "rename") renamed.add(rel);
      }
      timer ??= setTimeout(flush, 120);
    }
    try {
      if (process.platform === "darwin" || process.platform === "win32") {
        const observer = watch(root, { recursive: true }, report);
        observer.on("error", () => {
          observer.close();
          send({ id, failed: true });
        });
      } else if (!watchFolders(root, accepts, report, () => send({ id, failed: true }))) continue;
      watchers.set(id, flush);
      send({ id, ready: true });
    } catch {
      send({ id, failed: true });
    }
  }
  input.on("line", (raw) => {
    const { id, barrier } = JSON.parse(raw);
    setImmediate(() => {
      watchers.get(id)?.();
      send({ id, barrier });
    });
  });
});
