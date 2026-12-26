import { app, BrowserWindow, Menu, dialog } from "electron";
import { resolve, join } from "node:path";
import { createHash } from "node:crypto";
import { findPython } from "../ZCode/packages/desktop/one-c/python.mjs";
import { prepareLanguage, t, oneCDebugMenu, oneCPanelsMenu, oneCToolbarMenu, showOneCWindow, workspaceBrand } from "../ZCode/packages/desktop/src/main/oneC/index.ts";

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
      { label: t("О программе {name}", { name }), role: "about" },
      { type: "separator" }, { label: t("Службы"), role: "services" },
      { type: "separator" }, { label: t("Скрыть {name}", { name }), role: "hide" },
      { label: t("Скрыть остальные"), role: "hideOthers" }, { label: t("Показать все"), role: "unhide" },
      { type: "separator" }, { label: t("Завершить {name}", { name }), role: "quit" },
    ] }] : []),
    { label: t("Файл"), submenu: [{ label: t("Закрыть окно"), role: "close" }] },
    { label: t("Правка"), submenu: [
      { label: t("Отменить"), role: "undo" }, { label: t("Повторить"), role: "redo" },
      { type: "separator" }, { label: t("Вырезать"), role: "cut" }, { label: t("Копировать"), role: "copy" },
      { label: t("Вставить"), role: "paste" }, { label: t("Выделить всё"), role: "selectAll" },
    ] },
    { label: t("Вид"), submenu: [
      { label: t("Увеличить масштаб"), role: "zoomIn" }, { label: t("Уменьшить масштаб"), role: "zoomOut" },
      // The role answers only to Ctrl+Shift+=, the hidden item adds the same key without Shift.
      { label: t("Увеличить масштаб"), role: "zoomIn", accelerator: "CmdOrCtrl+=", visible: false },
      { label: t("Фактический размер"), role: "resetZoom" }, { label: t("На весь экран"), role: "togglefullscreen" },
    ] },
    oneCDebugMenu(),
    { label: t("Окно"), submenu: [
      oneCPanelsMenu(), oneCToolbarMenu(), { type: "separator" },
      { label: t("Свернуть"), role: "minimize" }, { label: t("Развернуть"), role: "zoom" },
    ] },
    { label: t("Справка"), submenu: [{ label: t("О программе"), role: "about" }] },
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
    process.env.ONEC_PYTHON = findPython(process.env, process.platform, t);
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
