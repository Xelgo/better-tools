// One private watcher for the reader's registered sources. EOF means the reader exited.
import { lstatSync, readdirSync, statSync, watch } from "node:fs";
import { createInterface } from "node:readline";
import { basename, dirname, join, sep } from "node:path";

const send = (data) => process.stdout.write(JSON.stringify(data) + "\n");
const input = createInterface({ input: process.stdin });
input.on("close", () => process.exit(0));
const watchers = new Map();

// Where the OS has no recursive watch, Node follows every file and loses it after an atomic replacement.
// A watch on each directory reports names, so it survives any number of replacements.
function watchFolders(root, accepts, report, fail) {
  const top = new Map();
  let watched;
  let failed = false;
  // A new directory can get the inode number of a deleted one, so the creation time is compared as well.
  function identity() {
    try {
      const info = statSync(root, { bigint: true });
      return [info.dev, info.ino, info.birthtimeNs].join();
    } catch {
      return null;
    }
  }
  function close(folders, path) {
    const folder = folders.get(path);
    if (!folder) return;
    folders.delete(path);
    folder.observer.close();
    for (const nested of folder.nested.keys()) close(folder.nested, nested);
  }
  function stop() {
    close(top, "");
    if (!failed) fail();
    failed = true;
  }
  function add(folders, path, created) {
    if (failed) return;
    try {
      if (created && !lstatSync(join(root, path)).isDirectory()) return;
      const nested = new Map();
      const observer = watch(join(root, path), (event, name) => {
        // The root reports its own removal under its own name, which a child can have too.
        if (!path && event === "rename" && identity() !== watched) name = null;
        const rel = name && (path ? path + "/" + name : name);
        report(event, rel);
        if (!rel || event !== "rename" || !accepts(rel)) return;
        // The name may now belong to another directory, or to none.
        close(nested, rel);
        add(nested, rel, true);
      });
      folders.set(path, { observer, nested });
      observer.on("error", stop);
      for (const entry of readdirSync(join(root, path), { withFileTypes: true })) {
        const rel = path ? path + "/" + entry.name : entry.name;
        if (!accepts(rel)) continue;
        if (created) report("rename", rel);
        if (entry.isDirectory()) add(nested, rel, created);
      }
    } catch (error) {
      // A nested directory can disappear or become a file before it is read. Its parent reports that.
      if (!path || !["ENOENT", "ENOTDIR"].includes(error.code)) stop();
      else close(folders, path);
    }
  }
  function restart() {
    close(top, "");
    watched = identity();
    add(top, "", false);
  }
  restart();
  // The OS drops events silently when its queue is full, so after a mass change every watch is set again.
  return (lost) => {
    if (failed || (!lost && identity() === watched)) return lost;
    restart();
    return true;
  };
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
    let renew = (lost) => lost;
    function flush() {
      clearTimeout(timer);
      timer = undefined;
      overflow = renew(overflow);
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
      } else {
        let failed = false;
        renew = watchFolders(root, accepts, report, () => {
          failed = true;
          send({ id, failed });
        });
        if (failed) continue;
      }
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
