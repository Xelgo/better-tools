const { app, BrowserWindow, clipboard, dialog, ipcMain, nativeTheme, shell } = require("electron");
const childProcess = require("node:child_process");
const execFile = require("node:util").promisify(childProcess.execFile);
const fs = require("node:fs/promises");
const path = require("node:path");
const { once } = require("node:events");
const { createHash } = require("node:crypto");
const { createInterface } = require("node:readline");

const repo = path.resolve(__dirname, "../ZCode");
const desktop = path.join(repo, "packages/desktop");
const { choose, compare, valid } = require("./versions.cjs");
// The development Electron image is also branded and can report isPackaged.
const packaged = __dirname === path.join(process.resourcesPath, "app", "starter");
const profile = process.env.ZCODE_DATA_BASE_DIR || (packaged
  ? path.join(app.getPath("appData"), "BetterTools") : path.resolve(__dirname, "../.profile"));
const home = path.join(profile, "one-c");
const catalog = path.join(home, "launcher.json");
const direct = process.env.ZCODE_1C_ROOT || (packaged && process.argv[1] && !process.argv[1].startsWith("-")
  ? path.resolve(process.argv[1]) : "");
const starterVersion = packaged ? app.getVersion() : "0.0.0";
let applications, pendingRoot, source = "", releases = [];
// The proxy password when the system has no protected storage for it.
let password = "";

function python(script, args, input) {
  const running = execFile(process.platform === "win32" ? "py" : "python3",
    ["-I", "-B", "-X", "utf8", path.join(__dirname, script), ...args, ...(input ? ["--stdin"] : [])],
    { windowsHide: true, cwd: __dirname, env: { ...process.env, ZCODE_DATA_BASE_DIR: profile } });
  // If the command has already stopped, its own error says more.
  running.child.stdin.on("error", () => {});
  // Other programs can see the arguments of a process, so passwords go through stdin.
  running.child.stdin.end(input ? JSON.stringify(input) : "");
  return running;
}

async function packages(action, ...args) {
  const form = typeof args.at(-1) === "object" ? args.pop() : {};
  const input = /^(catalog|install|proxy.*)$/.test(action) && { ...form, session: password };
  try {
    return JSON.parse((await python("packages.py", [action, ...args], input)).stdout);
  } catch (error) {
    throw new Error(error.stderr?.trim() || error.message);
  }
}

function versionInfo() {
  const versions = Object.keys(applications.ide).sort((a, b) => compare(b, a));
  return {
    versions, directory: applications.directory, starterVersion, packaged, source,
    sourceVersion: packaged ? null : require("../ZCode/package.json").version,
    resolved: Object.fromEntries((entries || []).filter(item => item.ideVersion)
      .map(item => [item.ideVersion, choose(item.ideVersion, applications.ide)])),
    paths: Object.fromEntries(versions.map(v => [v, path.dirname(applications.ide[v])])),
    update: applications.update && compare(applications.update, starterVersion) > 0 ? applications.update : null,
    releases: releases.filter(({ kind, version }) => kind === "ide" ||
      (packaged && compare(version, applications.update || starterVersion) > 0 && compare(version, starterVersion) > 0)),
  };
}

function preference(value) {
  if (value && !valid(value)) throw new Error("Некорректная версия IDE.");
  return value || "";
}

function resolveIDE(item) {
  const version = choose(item.ideVersion, applications.ide);
  if (version) {
    const exe = applications.ide[version];
    return { exe, args: [], cwd: path.dirname(exe), reader: path.join(path.dirname(exe), "resources/app/one-c") };
  }
  if (!packaged && !item.ideVersion)
    return { exe: process.execPath, args: [desktop], cwd: repo, reader: path.join(desktop, "one-c") };
}
const key = (p) => path.normalize(p).toLowerCase();
const workspaceHash = (p) => createHash("sha256").update(key(p)).digest("hex");
const makeEntry = (p) => ({ path: p, name: path.basename(p) || p, pinned: false, lastUsed: 0 });
let entries, win;
let busy = false;

async function workspaceCommand(action, root, ...args) {
  const isProgress = line => line.startsWith('{"progress"');
  try {
    const running = python("workspace.py", [action, root, ...args], args.includes("--install") && { session: password });
    createInterface({ input: running.child.stdout }).on("line", line => {
      if (isProgress(line) && win && !win.isDestroyed()) win.webContents.send("progress", JSON.parse(line).progress);
    });
    const { stdout } = await running;
    return JSON.parse(stdout.split("\n").filter(line => !isProgress(line)).join("\n"));
  } catch (error) {
    throw new Error(error.stderr?.trim() || error.message);
  }
}

async function loadEntries() {
  try {
    const data = JSON.parse(await fs.readFile(catalog, "utf8"));
    if (
      !Array.isArray(data) ||
      !data.every((item) => item && path.isAbsolute(item.path) && typeof item.name === "string")
    )
      throw new Error("Неверный формат списка рабочих областей.");
    return data;
  } catch (error) {
    if (error.code !== "ENOENT")
      throw new Error("Не удалось прочитать " + catalog + "\n" + error.message);
  }

  // Import once, so removing a shortcut never removes or resurrects a workspace.
  const directory = path.join(home, "workspaces");
  const files = await fs.readdir(directory).catch((error) => {
    if (error.code === "ENOENT") return [];
    throw error;
  });
  const initial = new Map();
  for (const file of files) {
    if (!file.endsWith(".json")) continue;
    try {
      const saved = JSON.parse(await fs.readFile(path.join(directory, file), "utf8"));
      const root = saved?.workspacePath || saved?.projects?.[0]?.path;
      if (typeof root === "string" && path.isAbsolute(root)) initial.set(key(root), makeEntry(root));
    } catch (error) {
      if (!(error instanceof SyntaxError)) throw error;
    }
  }
  return [...initial.values()];
}

async function save(next, beforeCommit) {
  const temp = catalog + ".tmp";
  await fs.writeFile(temp, JSON.stringify(next, null, 2), "utf8");
  try {
    await beforeCommit?.();
    await fs.rename(temp, catalog);
  } catch (error) {
    await fs.unlink(temp).catch(() => {});
    throw error;
  }
  entries = next;
}

async function directory(p) {
  if (!p || !path.isAbsolute(p)) throw new Error("Укажите полный путь к папке.");
  try {
    const real = await fs.realpath(p);
    if ((await fs.stat(real)).isDirectory()) return real;
  } catch {
    /* Include the requested path in the error below. */
  }
  throw new Error("Папка недоступна. Проверьте путь и права доступа.\n" + p);
}

function find(p) {
  return entries.find((item) => key(item.path) === key(p));
}

async function add(p, ideVersion = "") {
  const root = await directory(p);
  const existing = find(root);
  if (existing) return existing.path;
  await save([{ ...makeEntry(root), ideVersion }, ...entries]);
  return root;
}

// The reader restores bindings from this index if a directory is recreated at the same path.
async function recoveryIndex(profileHome, root) {
  const index = path.join(profileHome, "workspaces", workspaceHash(root) + ".json");
  try {
    if (key(await fs.realpath(index)) !== key(index) || !(await fs.lstat(index)).isFile())
      throw new Error("Недопустимый путь к индексу рабочей области.\n" + index);
    return index;
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
  }
}

async function deleteWorkspace(p) {
  const root = await directory(p);
  if (key(root) !== key(path.resolve(p)) || (await fs.lstat(p)).isSymbolicLink())
    throw new Error("Путь рабочей области ведёт по ссылке. Можно удалить только запись из списка.");

  const profileHome = await fs.realpath(home);
  const protectedPaths = [
    path.join(profileHome, "workspaces"),
    __dirname,
    repo,
    ...Object.values(applications.ide),
    ...(applications.starterPath ? [applications.starterPath] : []),
    app.getPath("home"),
    app.getPath("desktop"),
    app.getPath("documents"),
  ];
  const rootKey = key(root);
  const contains = (dir) => key(dir) === rootKey || key(dir).startsWith(rootKey + path.sep);
  if (path.dirname(root) === root || protectedPaths.some(contains))
    throw new Error("Эту папку можно удалить только из списка.\n" + root);

  const index = await recoveryIndex(profileHome, root);
  try {
    // Remove the directory tree itself. Never expand project paths or resolve links inside it.
    await fs.rm(root, { recursive: true, maxRetries: 3 });
  } catch (error) {
    throw new Error("Не удалось удалить папку полностью. Часть файлов могла быть удалена.\n" + error.message);
  }
  if (index) {
    try {
      await fs.unlink(index);
    } catch (error) {
      throw new Error("Папка удалена, но не удалось очистить индекс рабочей области.\n" + error.message);
    }
  }
  await workspaceCommand("settings", root, "--forget");
}

async function launch(p) {
  const root = await directory(p);
  const item = find(root) || makeEntry(root);
  applications = await packages("list");
  const target = resolveIDE(item);
  if (!target) {
    if (!win) pendingRoot = root;
    return { manage: true, info: versionInfo(), selected: await add(root), entries };
  }
  // Electron uses userData for its single-instance lock. Keep the reader's profile shared.
  const id = workspaceHash(root).slice(0, 24);
  const child = childProcess.spawn(target.exe, target.args, {
    cwd: target.cwd,
    detached: true,
    stdio: "ignore",
    env: {
      ...process.env,
      ZCODE_1C_ROOT: root,
      ZCODE_DATA_BASE_DIR: profile,
      ZCODE_DESKTOP_USER_DATA_DIR: path.join(home, "windows", id),
    },
  });
  await once(child, "spawn");
  child.unref();
  try {
    await save([{ ...item, lastUsed: Date.now() }, ...entries.filter((other) => other !== item)]);
  } catch (error) {
    dialog.showErrorBox("Не удалось сохранить список рабочих областей", error.message);
  }
  if (win) win.close();
  else app.quit();
}

async function run(action, data) {
  if (action === "list") {
    const selected = pendingRoot;
    pendingRoot = undefined;
    return { entries, parent: app.getPath("documents"), info: versionInfo(), manage: !!selected, selected };
  }
  if (action === "manager") {
    applications = await packages("list");
    return { info: versionInfo(), manage: true };
  }
  let nextSource = "";
  if (action === "directory" || action === "local") {
    const { canceled, filePaths } = await dialog.showOpenDialog(win, {
      title: action === "directory" ? "Куда устанавливать новые версии IDE?" : "Папка с пакетами и контрольными суммами",
      properties: ["openDirectory", "createDirectory"],
    });
    if (canceled) return {};
    if (action === "directory") {
      applications = await packages("directory", filePaths[0]);
      return { info: versionInfo() };
    }
    nextSource = filePaths[0];
  }
  if (["online", "local"].includes(action)) {
    releases = await packages("catalog", nextSource);
    source = nextSource;
    releases.sort((a, b) => compare(b.version, a.version));
    return { info: versionInfo(), refreshed: true };
  }
  if (action === "install") {
    const release = versionInfo().releases.find((r) => r.version === data.version && r.kind === data.kind);
    if (!release) throw new Error("Обновите список версий.");
    applications = await packages("install", source, release.kind, release.version, release.digest);
    return { info: versionInfo() };
  }
  if (action === "uninstall") {
    applications = await packages("remove", preference(data.version));
    return { info: versionInfo() };
  }
  if (action === "restart" && versionInfo().update && packaged) {
    app.relaunch({ execPath: applications.starterPath, args: [] });
    app.quit();
    return {};
  }
  if (action === "proxy") return { proxy: await packages(action) };
  if (action === "proxySave" || action === "proxyTest") {
    const proxy = await packages(action, data);
    if (action === "proxySave") password = proxy.session ? data.password || password : "";
    return { proxy };
  }
  if (action === "choose" || action === "add") {
    const { canceled, filePaths } = await dialog.showOpenDialog(win, {
      title: action === "add" ? "Добавить рабочую область" : "Где создать рабочую область?",
      properties: ["openDirectory"],
    });
    if (canceled) return {};
    if (action === "choose") return { parent: filePaths[0] };
    return { selected: await add(filePaths[0]), entries };
  }

  const name = data.name?.trim();
  if (action === "create" || action === "settings") {
    if (!name || name.length > 120) throw new Error("Введите название до 120 символов.");
  }
  if (action === "create") {
    if (/[<>:"/\\|?*\p{Cc}]|(?:\.$)/u.test(name) || /^(con|prn|aux|nul|com\d|lpt\d)(\.|$)/i.test(name))
      throw new Error("Укажите допустимое имя новой папки.");
    const version = preference(data.ideVersion);
    const root = path.join(await directory(data.parent.trim()), name);
    await workspaceCommand(
      "create", root, "--hash-threads", data.hashThreads,
      ...(data.port ? ["--port", data.port] : []),
      ...(data.enabled === false ? ["--disable"] : []),
    );
    return { selected: await add(root, version), entries, info: versionInfo() };
  }

  const item = find(data.path);
  if (!item) throw new Error("Выберите рабочую область.");
  switch (action) {
    case "readSettings":
      return { settings: await workspaceCommand("settings", item.path) };
    case "analyzer":
      return { analyzer: await workspaceCommand("analyzer", item.path) };
    case "analyzerInstall":
      return { analyzer: await workspaceCommand("analyzer", item.path, "--install") };
    case "copyMcp": {
      applications = await packages("list");
      const target = resolveIDE(item);
      if (!target) throw new Error("Сначала установите IDE.");
      const config = await workspaceCommand("config", item.path);
      config.mcpServers["better-tools"].args[0] = path.join(target.reader, "mcp.mjs");
      clipboard.writeText(JSON.stringify(config, null, 2));
      return {};
    }
    case "launch":
      return (await launch(item.path)) || {};
    case "folder": {
      const error = await shell.openPath(await directory(item.path));
      if (error) throw new Error(error);
      return {};
    }
    case "settings": {
      const ideVersion = preference(data.ideVersion);
      await workspaceCommand(
        "settings", item.path, "--port", data.port, data.enabled ? "--enable" : "--disable",
        "--hash-threads", data.hashThreads,
      );
      await save(
        entries.map((other) => (other === item ? { ...item, name, pinned: !!data.pinned, ideVersion } : other)),
      );
      return { entries, selected: item.path, info: versionInfo() };
    }
    case "remove": {
      const next = entries.filter((other) => other !== item);
      await save(next, data.deleteFolder === true ? () => deleteWorkspace(item.path) : undefined);
      return { entries };
    }
    default:
      throw new Error("Неизвестная команда.");
  }
}

async function start() {
  await fs.mkdir(home, { recursive: true });
  applications = await packages("list");
  if (packaged && versionInfo().update) {
    app.relaunch({ execPath: applications.starterPath, args: process.argv.slice(1) });
    app.quit();
    return;
  }
  entries = await loadEntries();
  if (direct && !(await launch(direct))?.manage) return;

  // The colours of the header in style.css.
  const overlay = () => nativeTheme.shouldUseDarkColors
    ? { color: "#20232a", symbolColor: "#d8dee6", height: 45 }
    : { color: "#f6f8fa", symbolColor: "#273443", height: 45 };
  win = new BrowserWindow({
    width: 620,
    height: 600,
    minWidth: 510,
    minHeight: 390,
    title: "Рабочие области · better tools",
    icon: path.join(desktop, "one-c/web/brand/better-tools.ico"),
    titleBarStyle: "hidden",
    titleBarOverlay: overlay(),
    backgroundColor: overlay().color,
    autoHideMenuBar: true,
    webPreferences: {
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      preload: path.join(__dirname, "preload.cjs"),
    },
  });
  win.removeMenu();
  // macOS draws its window buttons itself and has no such method.
  nativeTheme.on("updated", () => win.setTitleBarOverlay?.(overlay()));
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  win.webContents.on("will-navigate", (event) => event.preventDefault());
  ipcMain.handle("workspace", async (event, action, data = {}) => {
    if (event.senderFrame !== win.webContents.mainFrame || busy) return {};
    busy = true;
    try {
      return await run(action, data);
    } catch (error) {
      return { error: error.message };
    } finally {
      busy = false;
    }
  });
  await win.loadFile(path.join(__dirname, "index.html"));
}

app.setName("better tools");
if (process.platform === "win32") app.setAppUserModelId("BetterTools.Starter");
app.setPath("userData", path.join(home, "starter"));
app.on("window-all-closed", () => app.quit());
if (!app.requestSingleInstanceLock({ direct })) {
  app.quit();
} else {
  app.on("second-instance", async (_event, _argv, _cwd, data) => {
    if (!win || busy) return;
    if (win.isMinimized()) win.restore();
    win.focus();
    if (data.direct) {
      busy = true;
      try {
        const result = await launch(data.direct);
        if (result?.manage) win.webContents.send("manage", result);
      } catch (error) {
        dialog.showErrorBox(app.name, error.message);
      } finally {
        busy = false;
      }
    }
  });
  app
    .whenReady()
    .then(start)
    .catch((error) => {
      dialog.showErrorBox(app.name, error.message);
      app.quit();
    });
}
