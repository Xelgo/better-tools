// Finds Python for the reader. The starter does the same in starter/native/src/app.rs.
import { spawnSync } from "node:child_process";
import { accessSync, constants } from "node:fs";
import { delimiter, join } from "node:path";

// macOS gives programs opened from Finder a short PATH without Homebrew and python.org.
const MAC_FOLDERS = ["/opt/homebrew/bin", "/usr/local/bin", "/Library/Frameworks/Python.framework/Versions/Current/bin"];
// Older distributions keep a separate python3.11 or later next to an outdated python3.
const NAMES = ["python3", "python3.14", "python3.13", "python3.12", "python3.11"];
const CHECK = "import sys; sys.exit(sys.version_info < (3, 11))";

export function extendPath(env = process.env, platform = process.platform) {
  if (platform !== "darwin") return;
  const folders = (env.PATH || "").split(delimiter).filter(Boolean);
  env.PATH = [...folders, ...MAC_FOLDERS.filter((folder) => !folders.includes(folder))].join(delimiter);
}

export function findPython(env = process.env, platform = process.platform) {
  if (platform === "win32") return "py";
  extendPath(env, platform);
  if (env.ONEC_PYTHON) return env.ONEC_PYTHON;
  const folders = (env.PATH || "").split(delimiter).filter(Boolean);
  for (const name of NAMES) {
    for (const folder of folders) {
      const file = join(folder, name);
      // The Apple file is Python 3.9, or only an offer to install the developer tools.
      if (platform === "darwin" && file === "/usr/bin/python3") continue;
      try {
        accessSync(file, constants.X_OK);
      } catch {
        continue;
      }
      // A signal or a time-out gives null, so compare with zero.
      if (spawnSync(file, ["-I", "-c", CHECK], { env, stdio: "ignore", timeout: 15000 }).status === 0) return file;
    }
  }
  throw Error("Не найден Python 3.11 или новее. Установите его и запустите Better Tools снова.");
}
