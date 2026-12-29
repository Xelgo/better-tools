// Finds Python for the reader. The starter does the same in starter/native/src/python.rs.
import { spawnSync } from "node:child_process";
import { accessSync, constants, readFileSync, realpathSync } from "node:fs";
import { delimiter, isAbsolute, join, sep } from "node:path";

// macOS gives programs opened from Finder a short PATH without Homebrew and python.org.
const MAC_FOLDERS = ["/opt/homebrew/bin", "/usr/local/bin", "/Library/Frameworks/Python.framework/Versions/Current/bin"];
// The next choice when plain python3 or `py` gives no suitable Python. Older distributions keep a separate python3.11
// or later. In Windows PY_PYTHON takes such a line: a setting of the user can choose an old Python, and `py`
// of Python 3.9 and older compares versions as text, so 3.9 is newer than 3.14 for it.
const LINES = ["3.14", "3.13", "3.12", "3.11"];
const targets = { x64: ["x86_64", "win-amd64"], arm64: ["arm64", "aarch64", "win-arm64"] };
const CHECK = "import os, sys, sysconfig; from importlib.util import find_spec; "
  + "cpu = sysconfig.get_platform() if os.name == 'nt' else os.uname().machine; "
  + `sys.exit(sys.version_info < (3, 11) or sys.maxsize <= 2**32 or cpu not in ${JSON.stringify(targets[process.arch]) || "[cpu]"} `
  + "or not (find_spec('_ctypes') and find_spec('_sqlite3')))";

/** `py` starts the found Python in this process and its children, for the user nothing changes. */
function selectLine(file, env, check) {
  // The install manager must not download Python without consent.
  const quiet = { ...env, PYTHON_MANAGER_AUTOMATIC_INSTALL: "false" };
  for (const name of ["PYLAUNCHER_ALLOW_INSTALL", "PYLAUNCHER_ALWAYS_INSTALL"]) delete quiet[name];
  let status = check(file, quiet);
  if (status === 0) return true;
  // An active environment is stronger than the variables.
  delete quiet.VIRTUAL_ENV;
  for (const line of LINES) {
    // `py` is absent, or it hangs and would hang every time.
    if (status === null) return false;
    const variables = { PY_PYTHON: line, PYTHON_MANAGER_DEFAULT: line };
    status = check(file, { ...quiet, ...variables });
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

// A standalone MCP client can start the reader without the starter or Electron.
function defaultProfile(env, platform) {
  if (platform === "win32") return env.APPDATA && join(env.APPDATA, "BetterTools");
  const folder = platform === "darwin" ? "Library/Application Support" : ".config";
  const config = (platform === "linux" && env.XDG_CONFIG_HOME) || (env.HOME && join(env.HOME, folder));
  return config && join(config, "BetterTools");
}

// The starter publishes this name only after checking the archive and starting Python.
function profilePython(env, platform, check) {
  const profile = env.ZCODE_DATA_BASE_DIR || defaultProfile(env, platform);
  if (!profile || !isAbsolute(profile)) return;
  const system = { win32: "win", darwin: "mac", linux: "linux" }[platform];
  try {
    const parent = join(realpathSync.native(profile), "one-c/tools/python", system + "-" + process.arch);
    const name = readFileSync(join(parent, "current"), "utf8");
    if (!/^\d+\.\d+\.\d+-\d{8}-[a-zA-Z0-9]{6}$/.test(name)) return;
    const root = join(parent, name);
    const file = join(root, platform === "win32" ? "python/python.exe" : "python/bin/python3");
    if (realpathSync.native(file).startsWith(root + sep) && check(file, env) === 0) return file;
  } catch {
    // This profile has no usable copy.
  }
}

export function findPython(env = process.env, platform = process.platform, tr = text => text, remaining = () => 15000) {
  function check(file, variables) {
    const timeout = remaining();
    if (timeout <= 0) return null;
    return spawnSync(file, ["-I", "-c", CHECK], {
      env: variables, stdio: "ignore", timeout, killSignal: "SIGKILL", windowsHide: true,
    }).status;
  }
  extendPath(env, platform);
  const folders = (env.PATH || env.Path || "").split(delimiter).map((entry) => entry.replace(/^"|"$/g, "")).filter(isAbsolute);
  if (platform === "win32") {
    for (const folder of folders) {
      if (remaining() <= 0) return;
      const file = join(folder, process.platform === "win32" ? "py.exe" : "py");
      try {
        accessSync(file, constants.X_OK);
      } catch {
        continue;
      }
      if (selectLine(file, env, check)) return file;
      break;
    }
  } else if (env.ONEC_PYTHON) {
    return env.ONEC_PYTHON;
  }
  const names = platform === "win32" ? ["python.exe"] : ["python3", ...LINES.map((line) => "python" + line)];
  for (const name of names) {
    for (const folder of folders) {
      if (remaining() <= 0) return;
      if (platform === "win32" && /[\\/]WindowsApps[\\/]?$/i.test(folder)) continue;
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
  if (remaining() <= 0) return;
  const managed = profilePython(env, platform, check);
  if (managed) return managed;
  throw Error(tr("Не найден Python 3.11 или новее. Установите его и запустите Better Tools снова."));
}
