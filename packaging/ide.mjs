import { app, BrowserWindow, Menu, dialog } from "electron";
import { resolve, join } from "node:path";
import { createHash } from "node:crypto";
import { findPython } from "../ZCode/packages/desktop/one-c/python.mjs";
import { oneCDebugMenu, oneCPanelsMenu, oneCToolbarMenu, showOneCWindow, workspaceBrand } from "../ZCode/packages/desktop/src/main/oneC/index.ts";

app.setName(workspaceBrand.name);
app.setAppUserModelId(workspaceBrand.appId);
const profile = process.env.ZCODE_DATA_BASE_DIR ||= join(app.getPath("appData"), "BetterTools");
let root = process.env.ZCODE_1C_ROOT || process.argv[1];
if (root && !root.startsWith("-")) {
  root = resolve(root);
  const id = createHash("sha256").update(root.toLowerCase()).digest("hex").slice(0, 24);
  app.setPath("userData", process.env.ZCODE_DESKTOP_USER_DATA_DIR || join(profile, "one-c/windows", id));
} else {
  root = undefined;
  app.setPath("userData", join(profile, "one-c/direct"));
}

function rebuildMenu() {
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    // The first menu on macOS belongs to the application: without it "Файл" takes its place and Cmd+Q is lost.
    ...(process.platform === "darwin" ? [{ label: app.name, submenu: [
      { label: "О программе " + app.name, role: "about" },
      { type: "separator" }, { label: "Службы", role: "services" },
      { type: "separator" }, { label: "Скрыть " + app.name, role: "hide" },
      { label: "Скрыть остальные", role: "hideOthers" }, { label: "Показать все", role: "unhide" },
      { type: "separator" }, { label: "Завершить " + app.name, role: "quit" },
    ] }] : []),
    { label: "Файл", submenu: [{ label: "Закрыть окно", role: "close" }] },
    { label: "Правка", submenu: [
      { label: "Отменить", role: "undo" }, { label: "Повторить", role: "redo" },
      { type: "separator" }, { label: "Вырезать", role: "cut" }, { label: "Копировать", role: "copy" },
      { label: "Вставить", role: "paste" }, { label: "Выделить всё", role: "selectAll" },
    ] },
    { label: "Вид", submenu: [
      { label: "Увеличить масштаб", role: "zoomIn" }, { label: "Уменьшить масштаб", role: "zoomOut" },
      // The role answers only to Ctrl+Shift+=, the hidden item adds the same key without Shift.
      { label: "Увеличить масштаб", role: "zoomIn", accelerator: "CmdOrCtrl+=", visible: false },
      { label: "Фактический размер", role: "resetZoom" }, { label: "На весь экран", role: "togglefullscreen" },
    ] },
    oneCDebugMenu(),
    { label: "Окно", submenu: [
      oneCPanelsMenu(), oneCToolbarMenu(), { type: "separator" },
      { label: "Свернуть", role: "minimize" }, { label: "Развернуть", role: "zoom" },
    ] },
    { label: "Справка", submenu: [{ label: "О программе", role: "about" }] },
  ]));
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    const win = BrowserWindow.getAllWindows()[0];
    if (win?.isMinimized()) win.restore();
    win?.focus();
  });
  app.on("window-all-closed", () => app.quit());
  app.whenReady().then(async () => {
    rebuildMenu();
    const python = findPython();
    if (process.platform !== "win32") process.env.ONEC_PYTHON = python;
    await showOneCWindow(root, rebuildMenu);
    // The starter waits for this line, see STARTED in starter/native/src/app.rs.
    BrowserWindow.getAllWindows()[0]?.webContents.once("did-finish-load", () => console.error("Better Tools IDE: started"));
    if (!BrowserWindow.getAllWindows().length) app.quit();
  }).catch(error => {
    console.error(error.message);
    dialog.showErrorBox(app.name, error.message);
    app.quit();
  });
}
