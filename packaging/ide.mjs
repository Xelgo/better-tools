import { app, BrowserWindow, Menu, dialog } from "electron";
import { extname, resolve, join } from "node:path";
import { fileURLToPath } from "node:url";
import { realpath, stat } from "node:fs/promises";
import { execFile, spawn } from "node:child_process";
import { promisify } from "node:util";
import { findPython } from "../ZCode/packages/desktop/one-c/python.mjs";
import { createHash } from "node:crypto";
import { chooseWorkspaceFolder, isOneCWindow, prepareLanguage, tr, oneCDebugMenu, oneCPanelsMenu, oneCToolbarMenu, showOneCWindow, workspaceBrand } from "../ZCode/packages/desktop/src/main/oneC/index.ts";

app.setName(workspaceBrand.name);
app.setAppUserModelId(workspaceBrand.appId);
// Chromium loads its own strings before ready. Workspace preferences still control the IDE itself.
const requested = app.commandLine.getSwitchValue("lang") || app.getPreferredSystemLanguages()[0] || "";
const locale = /^ru(-|$)/i.test(requested) ? "ru" : /^en-GB$/i.test(requested) ? "en-GB" : "en-US";
app.commandLine.removeSwitch("lang");
app.commandLine.appendSwitch("lang", locale);
const profile = process.env.ZCODE_DATA_BASE_DIR ||= join(app.getPath("appData"), "BetterTools");
// Electron начинает писать кеш до ready. Для прямого запуска область станет известна после выбора папки или поиска файла.
app.setPath("userData", process.env.ZCODE_DESKTOP_USER_DATA_DIR || join(profile, "one-c/direct"));
// В режиме разработки до каталога приложения могут идти параметры Electron.
const paths = process.argv.slice(1).filter(arg => !arg.startsWith("-"));
const argument = paths[app.isPackaged ? 0 : 1];
let initial = process.env.ZCODE_1C_ROOT || argument;
let root, sendFile, python;
const pending = [];

function folderHint(target) {
  if (target?.workspaces) {
    return dialog.showErrorBox(app.name, tr("Проект подключён к нескольким рабочим областям. Откройте нужную область в стартере и выберите файл в навигаторе.\n\n{paths}",
      { paths: target.workspaces.join("\n") }));
  }
  dialog.showErrorBox(app.name, tr("Откройте папку выгрузки или рабочую область с этим проектом. Файлы EPF и ERF можно подключить в навигаторе."));
}

const lookupTimeout = 15000;

function localPath(input) {
  if (!/^file:/i.test(input)) return resolve(input);
  try {
    return fileURLToPath(input);
  } catch {
    // 无效的文件地址不应阻止用户选择工作区。
    dialog.showErrorBox(app.name, tr("Неверный адрес файла."));
  }
}

async function inspect(file) {
  const info = await stat(file).catch(() => undefined);
  if (info?.isDirectory()) return { root: await realpath(file) };
  if (info?.isFile() && [".bsl", ".xml"].includes(extname(file).toLowerCase())) return file;
}

async function locate(input) {
  // Сетевой путь может не ответить ещё до запуска Python.
  let timer, file;
  try {
    file = await Promise.race([inspect(input), new Promise(done => { timer = setTimeout(done, lookupTimeout); })]);
  } finally {
    clearTimeout(timer);
  }
  if (typeof file !== "string") return file;
  // 探测每个解释器和查找项目共用同一个截止时间。零超时会让 Node 无限等待。
  const deadline = performance.now() + lookupTimeout;
  const remaining = () => Math.floor(deadline - performance.now());
  const script = join(app.getAppPath(), "one-c", "desktop_file.py");
  try {
    python ||= findPython(process.env, process.platform, tr, remaining);
    const timeout = remaining();
    if (timeout <= 0) return;
    const { stdout } = await promisify(execFile)(python, ["-I", "-B", "-X", "utf8", script, file],
      { windowsHide: true, encoding: "utf8", timeout, killSignal: "SIGKILL" });
    return JSON.parse(stdout);
  } catch (error) {
    if (!error.killed && remaining() > 0) throw error;
  }
}

function deliver(target) {
  if (!target || target.root !== root) return folderHint(target);
  const win = BrowserWindow.getAllWindows().find(isOneCWindow);
  if (win?.isMinimized()) win.restore();
  win?.focus();
  if (!target.path) return;
  if (sendFile) sendFile(target);
  else pending.push(target);
}

async function openFile(input) {
  const file = localPath(input);
  if (!file) return;
  const target = await locate(file);
  if (!target?.path || target.root === root) return deliver(target);
  // Finder мог выбрать процесс другой области. При запуске с файлом IDE найдёт нужное окно по блокировке.
  const env = { ...process.env };
  delete env.ZCODE_1C_ROOT;
  delete env.ZCODE_DESKTOP_USER_DATA_DIR;
  const args = app.isPackaged ? [] : [app.getAppPath()];
  const child = spawn(process.execPath, [...args, file], { env, detached: true, stdio: "ignore" });
  child.once("error", folderHint);
  child.unref();
}

// Finder может передать файл ещё до ready.
app.on("open-file", (event, file) => {
  event.preventDefault();
  if (!app.isReady()) initial = file;
  else void openFile(file).catch(folderHint);
});

function rebuildMenu() {
  const name = app.name;
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    // The first menu on macOS belongs to the application: without it "Файл" takes its place and Cmd+Q is lost.
    ...(process.platform === "darwin" ? [{ label: name, submenu: [
      { label: tr("О программе {name}", { name }), role: "about" },
      { type: "separator" }, { label: tr("Службы"), role: "services" },
      { type: "separator" }, { label: tr("Скрыть {name}", { name }), role: "hide" },
      { label: tr("Скрыть остальные"), role: "hideOthers" }, { label: tr("Показать все"), role: "unhide" },
      { type: "separator" }, { label: tr("Завершить {name}", { name }), role: "quit" },
    ] }] : []),
    { label: tr("Файл"), submenu: [{ label: tr("Закрыть окно"), role: "close" }] },
    { label: tr("Правка"), submenu: [
      { label: tr("Отменить", {}, "undo"), role: "undo" }, { label: tr("Повторить", {}, "redo"), role: "redo" },
      { type: "separator" }, { label: tr("Вырезать"), role: "cut" }, { label: tr("Копировать"), role: "copy" },
      { label: tr("Вставить"), role: "paste" }, { label: tr("Выделить всё"), role: "selectAll" },
    ] },
    { label: tr("Вид", {}, "view"), submenu: [
      { label: tr("Увеличить масштаб"), role: "zoomIn" }, { label: tr("Уменьшить масштаб"), role: "zoomOut" },
      // The role answers only to Ctrl+Shift+=, the hidden item adds the same key without Shift.
      { label: tr("Увеличить масштаб"), role: "zoomIn", accelerator: "CmdOrCtrl+=", visible: false },
      { label: tr("Фактический размер"), role: "resetZoom" }, { label: tr("На весь экран"), role: "togglefullscreen" },
    ] },
    oneCDebugMenu(),
    { label: tr("Окно"), submenu: [
      oneCPanelsMenu(), oneCToolbarMenu(), { type: "separator" },
      { label: tr("Свернуть", {}, "window"), role: "minimize" }, { label: tr("Развернуть", {}, "window"), role: "zoom" },
    ] },
    { label: tr("Справка"), submenu: [{ label: tr("О программе"), role: "about" }] },
  ]));
}

app.whenReady().then(async () => {
  prepareLanguage();
  if (initial) initial = localPath(initial);
  if (!initial) {
    initial = await chooseWorkspaceFolder();
    if (!initial) return app.quit();
  }
  const target = await locate(initial);
  if (!target?.root) {
    folderHint(target);
    return app.quit();
  }
  root = target.root;
  // Ключ совпадает с catalog::hash стартера, чтобы файл попал в окно своей рабочей области.
  const key = process.platform === "win32" ? root.toLowerCase() : root;
  const id = createHash("sha256").update(key).digest("hex").slice(0, 24);
  app.setPath("userData", process.env.ZCODE_DESKTOP_USER_DATA_DIR || join(profile, "one-c/windows", id));
  if (!app.requestSingleInstanceLock(target)) return app.quit();
  app.on("second-instance", (_event, _args, _cwd, data) => {
    // Прежние версии IDE запрашивали блокировку без данных.
    deliver(data && Object.keys(data).length ? data : { root });
  });
  app.on("window-all-closed", () => app.quit());
  if (target.path) pending.push(target);
  prepareLanguage(root);
  rebuildMenu();
  await showOneCWindow(root, rebuildMenu, send => {
    sendFile = send;
    if (send) for (const file of pending.splice(0)) send(file);
  }, python);
  // The starter waits for this line, see STARTED in starter/native/src/app.rs.
  const win = BrowserWindow.getAllWindows().find(isOneCWindow);
  if (!win) return app.quit();
  win.webContents.once("did-finish-load", () => console.error("Better Tools IDE: started"));
}).catch(error => {
  console.error(error.message);
  dialog.showErrorBox(app.name, error.message);
  app.quit();
});
