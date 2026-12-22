// One private watcher for the reader's registered sources. EOF means the reader exited.
import { watch } from "node:fs";
import { createInterface } from "node:readline";
import { basename, dirname, sep } from "node:path";

const send = (data) => process.stdout.write(JSON.stringify(data) + "\n");
const input = createInterface({ input: process.stdin });
input.on("close", () => process.exit(0));
const watchers = new Map();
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
    try {
      const observer = watch(external ? dirname(path) : path, { recursive: true }, (event, name) => {
        const rel = name?.split(sep).join("/");
        if (!rel) overflow = true;
        else {
          if (rel.split("/").some((part) => !part || part.startsWith("."))) return;
          if (external && rel !== descriptor && !rel.startsWith(directory)) return;
          if (pending.size >= 1024) overflow = true;
          if (!overflow) pending.add(rel);
          if (!overflow && event === "rename") renamed.add(rel);
        }
        timer ??= setTimeout(flush, 120);
      });
      observer.on("error", () => {
        observer.close();
        send({ id, failed: true });
      });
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
