import { app, BrowserWindow, Menu, dialog } from "electron";
import { resolve, join } from "node:path";
import { createHash } from "node:crypto";
import { findPython } from "../ZCode/packages/desktop/one-c/python.mjs";
import { prepareLanguage, tr, oneCDebugMenu, oneCPanelsMenu, oneCToolbarMenu, showOneCWindow, workspaceBrand } from "../ZCode/packages/desktop/src/main/oneC/index.ts";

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
    prepareLanguage(root);
    rebuildMenu();
    process.env.ONEC_PYTHON = findPython(process.env, process.platform, tr);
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
