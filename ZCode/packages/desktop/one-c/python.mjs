// Finds Python for the reader. The starter does the same in starter/native/src/python.rs.
import { spawnSync } from "node:child_process";
import { accessSync, constants } from "node:fs";
import { delimiter, join } from "node:path";

// macOS gives programs opened from Finder a short PATH without Homebrew and python.org.
const MAC_FOLDERS = ["/opt/homebrew/bin", "/usr/local/bin", "/Library/Frameworks/Python.framework/Versions/Current/bin"];
// The next choice when plain python3 or `py` gives no suitable Python. Older distributions keep a separate python3.11
// or later. In Windows PY_PYTHON takes such a line: a setting of the user can choose an old Python, and `py`
// of Python 3.9 and older compares versions as text, so 3.9 is newer than 3.14 for it.
const LINES = ["3.14", "3.13", "3.12", "3.11"];
const CHECK = "import sys; from importlib.util import find_spec; "
  + "sys.exit(sys.version_info < (3, 11) or not (find_spec('_ctypes') and find_spec('_sqlite3')))";
const MISSING = "Не найден Python 3.11 или новее. Установите его и запустите Better Tools снова.";

// A signal or a time-out gives null.
const check = (file, env) => spawnSync(file, ["-I", "-c", CHECK], { env, stdio: "ignore", timeout: 15000, windowsHide: true }).status;

/** `py` starts the found Python in this process and its children, for the user nothing changes. */
function selectLine(env) {
  // The install manager must not download Python without consent.
  const quiet = { ...env, PYTHON_MANAGER_AUTOMATIC_INSTALL: "false" };
  for (const name of ["PYLAUNCHER_ALLOW_INSTALL", "PYLAUNCHER_ALWAYS_INSTALL"]) delete quiet[name];
  let status = check("py", quiet);
  if (status === 0) return true;
  // An active environment is stronger than the variables.
  delete quiet.VIRTUAL_ENV;
  for (const line of LINES) {
    // `py` is absent, or it hangs and would hang every time.
    if (status === null) return false;
    const variables = { PY_PYTHON: line, PYTHON_MANAGER_DEFAULT: line };
    status = check("py", { ...quiet, ...variables });
    if (status === 0) {
      Object.assign(env, variables);
      delete env.VIRTUAL_ENV;
      return true;
    }
  }
  return false;
}

export function extendPath(env = process.env, platform = process.platform) {
  if (platform !== "darwin") return;
  const folders = (env.PATH || "").split(delimiter).filter(Boolean);
  env.PATH = [...folders, ...MAC_FOLDERS.filter((folder) => !folders.includes(folder))].join(delimiter);
}

export function findPython(env = process.env, platform = process.platform) {
  if (platform === "win32") {
    if (selectLine(env)) return "py";
    throw Error(MISSING);
  }
  extendPath(env, platform);
  if (env.ONEC_PYTHON) return env.ONEC_PYTHON;
  const folders = (env.PATH || "").split(delimiter).filter(Boolean);
  for (const name of ["python3", ...LINES.map((line) => "python" + line)]) {
    for (const folder of folders) {
      const file = join(folder, name);
      // The Apple file is Python 3.9, or only an offer to install the developer tools.
      if (platform === "darwin" && file === "/usr/bin/python3") continue;
      try {
        accessSync(file, constants.X_OK);
      } catch {
        continue;
      }
      if (check(file, env) === 0) return file;
    }
  }
  throw Error(MISSING);
}
