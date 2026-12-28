import { app, BrowserWindow, dialog, nativeImage, nativeTheme, screen, shell } from "electron";
import { spawn, type ChildProcess } from "node:child_process";
import { translator } from "./language.js";
import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { findPython } from "../../../one-c/python.mjs";
import { createBslHost } from "./bslHost.js";
import type { OneCWorkspace } from "./contract.js";
import { savedLanguage, savedTheme, themeChoice } from "./theme.js";
import { windowSize } from "./windowSize.js";

export const workspaceBrand = {
  name: "better tools",
  appId: "BetterTools.Desktop",
  icon: join(app.getAppPath(), "one-c", "web", "brand", "better-tools.png"),
};

const readerFolder = join(app.getAppPath(), "one-c");
export let tr = translator(readerFolder, "ru");
export let oneCLocale: "ru-RU" | "en-US" = "ru-RU";

function setLanguage(language: string) {
  oneCLocale = language === "en" ? "en-US" : "ru-RU";
  tr = translator(readerFolder, language);
}

export function prepareLanguage(folder?: string) {
  setLanguage(savedLanguage(folder, app.getPreferredSystemLanguages()[0] ?? ""));
}

let current: BrowserWindow | undefined;
export function isOneCWindow(win: BrowserWindow) {
  return current === win;
}

// The page owns the list of panels. A reason is set while the panel cannot be opened.
let quickPanels: { id: string; title: string; reason: string; icon?: string }[] = [];

export function oneCPanelsMenu(): Electron.MenuItemConstructorOptions {
  const show = (id: string) => () => current?.webContents.send("one-c:show-panel", id);
  return {
    label: tr("Показать панель"),
    enabled: quickPanels.length > 0,
    submenu: [
      ...quickPanels.map(({ id, title, reason, icon }) => ({
        label: tr(title),
        icon: menuIcon(icon),
        enabled: !reason,
        toolTip: tr(reason),
        click: show(id),
      })),
      { type: "separator" },
      { label: tr("Другие…"), click: show("others") },
    ],
  };
}

// The page owns the buttons. A native menu cannot be dragged from, so the item opens the list of the page.
export function oneCToolbarMenu(): Electron.MenuItemConstructorOptions {
  return {
    label: tr("Кнопки панели…"),
    enabled: !!current,
    click: () => current?.webContents.send("one-c:toolbar"),
  };
}

type DebugMenuState = {
  connected: boolean;
  paused: boolean;
  recording: boolean;
  canTerminate: boolean;
  canDisable: boolean;
  canEnable: boolean;
};
let debugMenuState: DebugMenuState | undefined;
// Current key combinations and PNG data URLs by command, both owned by the page and not checked yet.
type DebugMenuLook = { keys?: Record<string, unknown>; icons?: Record<string, unknown> };
let debugMenuLook: DebugMenuLook = {};

// Only the commands of the menu are ever looked up, other names from the page are ignored.
function debugMenuText(kind: keyof DebugMenuLook, id: string, limit: number) {
  const value = debugMenuLook[kind]?.[id];
  return typeof value === "string" && value.length <= limit ? value : undefined;
}

function menuIcon(data: unknown) {
  if (typeof data !== "string" || data.length > 16_384 || !data.startsWith("data:image/png;base64,")) return undefined;
  const image = nativeImage.createFromBuffer(Buffer.from(data.split(",")[1] ?? "", "base64"), {
    scaleFactor: 2,
  });
  // macOS paints template images in the color of the menu text.
  image.setTemplateImage(true);
  return image;
}

export function oneCDebugMenu(): Electron.MenuItemConstructorOptions {
  const { connected, paused, recording, canTerminate, canDisable, canEnable } = debugMenuState ?? {};
  const command = (id: string, label: string, enabled = true) => ({
    label,
    enabled: !!debugMenuState && enabled,
    icon: menuIcon(debugMenuLook.icons?.[id]),
    // The menu only shows the combination. The page handles the keyboard itself: macOS ignores
    // registerAccelerator, but gives the menu only the keys that the page has not handled.
    accelerator: debugMenuText("keys", id, 40),
    registerAccelerator: false,
    // Do not check triggeredByAccelerator here: it is also true for Enter in the open menu.
    click: () => current?.webContents.send("one-c:debug-command", id),
  });
  return {
    label: tr("Отладка"),
    submenu: [
      command("dbgStart", tr("Запустить отладку"), !connected),
      command("dbgCustom", tr("Запуск с параметрами…"), !connected),
      command("dbgProfiles", tr("Конфигурации запуска…")),
      command("dbgContinue", tr("Продолжить"), !!paused),
      command("dbgStep", tr("Шаг через"), !!paused),
      command("dbgIn", tr("Шаг в"), !!paused),
      command("dbgOut", tr("Шаг из"), !!paused),
      command("dbgCursor", tr("Идти до курсора"), !!paused),
      { type: "separator" },
      command("dbgMeasure", recording ? tr("Завершить замер") : tr("Начать замер"), !!connected),
      command("dbgDisconnect", tr("Отключить", {}, "detach"), !!connected),
      command("dbgTerminate", tr("Завершить"), !!canTerminate),
      { type: "separator" },
      command("dbgShowTargets", tr("Предметы отладки")),
      command("dbgShowPoints", tr("Точки останова")),
      command("dbgDisableAll", tr("Отключить все точки останова"), !!canDisable),
      command("dbgEnableAll", tr("Включить все точки останова"), !!canEnable),
      command("dbgRemoveAll", tr("Убрать все точки останова"), !!canDisable || !!canEnable),
      command("dbgShowErrors", tr("Остановка по ошибке…")),
      command("dbgShowStack", tr("Стек вызовов")),
      command("dbgShowLocals", tr("Локальные переменные")),
      command("dbgShowWatch", tr("Табло")),
      command("dbgShowCollections", tr("Просмотр коллекций")),
      command("dbgShowMeasure", tr("Замеры")),
      { type: "separator" },
      command("dbgSettings", tr("Настройки отладки…")),
    ],
  };
}

export async function showOneCWindow(root?: OneCWorkspace["root"], refreshMenu?: () => void) {
  if (current) {
    current.show();
    current.focus();
    return;
  }
  prepareLanguage(root);
  const folder =
    root ||
    (
      await dialog.showOpenDialog({
        title: tr("better tools — выберите папку рабочей области"),
        buttonLabel: tr("Выбрать"),
        properties: ["openDirectory"],
      })
    ).filePaths[0];
  if (!folder || current) return;
  if (!root) prepareLanguage(folder);
  const python = findPython(process.env, process.platform, tr);
  if (process.platform !== "win32") process.env.ONEC_PYTHON = python;

  // Only in the application of the IDE: the theme also belongs to the other windows of ZCode.
  if (refreshMenu) {
    nativeTheme.themeSource = savedTheme(folder);
    refreshMenu();
  }
  const background = () => (nativeTheme.shouldUseDarkColors ? "#191c22" : "#f6f7f9");
  const win = new BrowserWindow({
    title: workspaceBrand.name,
    icon: workspaceBrand.icon,
    ...windowSize(screen.getPrimaryDisplay().workAreaSize),
    autoHideMenuBar: false,
    backgroundColor: background(),
    webPreferences: {
      preload: join(import.meta.dirname, "../preload/oneCDebug.cjs"),
      additionalArguments: refreshMenu ? ["--one-c-debug-menu"] : [],
      sandbox: true,
      nodeIntegration: false,
      contextIsolation: true,
      partition: "one-c-local",
    },
  });
  current = win;
  win.on("focus", () => win.flashFrame(false));
  const repaint = () => win.setBackgroundColor(background());
  nativeTheme.on("updated", repaint);
  win.webContents.ipc.on("one-c:language", (event, value: unknown) => {
    if (event.senderFrame !== win.webContents.mainFrame || win !== current) return;
    if (value !== "ru" && value !== "en") return;
    setLanguage(value);
    refreshMenu?.();
  });
  if (refreshMenu) {
    win.webContents.ipc.on("one-c:theme", (event, theme: unknown) => {
      if (event.senderFrame !== win.webContents.mainFrame || win !== current) return;
      nativeTheme.themeSource = themeChoice(theme);
    });
    win.webContents.ipc.on("one-c:panels", (event, panels: typeof quickPanels) => {
      if (event.senderFrame !== win.webContents.mainFrame || win !== current) return;
      quickPanels = panels;
      refreshMenu();
    });
    win.webContents.ipc.on("one-c:debug-state", (event, state: DebugMenuState) => {
      if (event.senderFrame !== win.webContents.mainFrame || win !== current) return;
      debugMenuState = state;
      refreshMenu();
    });
    win.webContents.ipc.on("one-c:debug-look", (event, look: DebugMenuLook) => {
      if (event.senderFrame !== win.webContents.mainFrame || win !== current) return;
      debugMenuLook = { ...debugMenuLook, ...look };
      refreshMenu();
    });
  }
  // The reader exits with this window. Give the last tab change time to reach it.
  let flushing = false, readyToClose = false;
  win.on("close", (event) => {
    if (readyToClose || win.webContents.isDestroyed()) return;
    event.preventDefault();
    if (flushing) return;
    flushing = true;
    void Promise.race([
      win.webContents.executeJavaScript("window.flushTabs?.()").catch(() => undefined),
      new Promise((resolve) => setTimeout(resolve, 2000)),
    ]).then(() => {
      flushing = false;
      if (win.isDestroyed()) return;
      readyToClose = true;
      win.close();
      readyToClose = false;
    });
  });
  win.webContents.on("will-prevent-unload", (event) => {
    const save = debugMenuText("keys", "save", 40) ?? (process.platform === "darwin" ? "⌘S" : "Ctrl+S");
    const choice = dialog.showMessageBoxSync(win, {
      type: "warning",
      title: workspaceBrand.name,
      message: tr("Остались несохранённые изменения"),
      detail: tr("Вернитесь в редактор и нажмите {key} в каждом окне и на каждой вкладке с изменениями.", { key: save || tr('"Сохранить"') }),
      buttons: [tr("Вернуться в редактор"), tr("Отбросить изменения")],
      defaultId: 0,
      cancelId: 0,
    });
    if (choice === 1) event.preventDefault();
  });
  const panels = new Map<string, BrowserWindow>();
  win.webContents.ipc.on("one-c:panel-action", (event, id: unknown, action: unknown) => {
    if (event.senderFrame !== win.webContents.mainFrame || win !== current || typeof id !== "string") return;
    const panel = panels.get(id);
    if (!panel || panel.isDestroyed()) return;
    if (action === "focus") {
      if (panel.isMinimized()) panel.restore();
      panel.show();
      panel.focus();
    } else if (action === "pin" || action === "unpin") {
      panel.setAlwaysOnTop(action === "pin");
    }
  });
  win.webContents.setWindowOpenHandler(({ url, frameName }) => {
    if (url === "about:blank" && /^bt-panel-[a-zA-Z][a-zA-Z0-9]{0,47}$/.test(frameName) &&
        win === current && !panels.has(frameName.slice(9))) {
      return {
        action: "allow",
        overrideBrowserWindowOptions: {
          minWidth: 350, minHeight: 220, resizable: true, maximizable: true, minimizable: true,
          backgroundColor: background(), icon: workspaceBrand.icon, autoHideMenuBar: true,
          webPreferences: { sandbox: true, nodeIntegration: false, contextIsolation: true },
        },
      };
    }
    if (url === "https://github.com/itrous/bsl-analyzer/releases/tag/v0.4.10") {
      void shell.openExternal(url).catch(() => dialog.showErrorBox("BSL Analyzer", url));
    }
    return { action: "deny" };
  });
  win.webContents.on("did-create-window", (child, details) => {
    const id = details.frameName.slice(9);
    panels.set(id, child);
    child.setMenu(null);
    child.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    child.webContents.on("will-navigate", event => event.preventDefault());
    child.once("closed", () => panels.delete(id));
  });
  const relocatePanels = () => {
    for (const child of panels.values()) {
      if (child.isDestroyed()) continue;
      const bounds = child.getNormalBounds();
      if (screen.getAllDisplays().some(({ workArea: area }) =>
        bounds.y >= area.y && bounds.y < area.y + area.height - 24 &&
        bounds.x < area.x + area.width - 64 && bounds.x + bounds.width > area.x + 64)) continue;
      const area = screen.getDisplayMatching(win.getBounds()).workArea;
      child.setBounds({ x: area.x, y: area.y, width: Math.min(area.width, bounds.width),
        height: Math.min(area.height, bounds.height) });
    }
  };
  screen.on("display-removed", relocatePanels);
  win.once("closed", () => {
    screen.off("display-removed", relocatePanels);
    for (const child of panels.values()) if (!child.isDestroyed()) child.destroy();
  });
  win.webContents.on("will-navigate", (event) => event.preventDefault());
  const script = join(app.getAppPath(), "one-c", "app.py");
  const reader = spawn(
    python,
    [
      "-I",
      "-X",
      "utf8",
      // New files inside a macOS application would break its signature.
      ...(process.platform === "darwin"
        ? ["-X", `pycache_prefix=${join(app.getPath("userData"), "python")}`]
        : []),
      script,
      "--electron-bsl",
      folder,
    ],
    {
      windowsHide: true,
      stdio: ["pipe", "pipe", "ignore"],
      env: { ...process.env, ONEC_NODE: process.execPath,
        ONEC_SYSTEM_LANGUAGE: app.getPreferredSystemLanguages()[0] ?? "en" },
    },
  );
  const analyzers = createBslHost(
    reader.stdin,
    join(app.getAppPath(), "one-c"),
    join(folder, ".metadata", "BetterTools", "tmp"),
    translator,
  );
  const fail = (message?: unknown) => {
    analyzers.close();
    if (!win.isDestroyed()) {
      win.destroy();
      dialog.showErrorBox(
        workspaceBrand.name,
        typeof message === "string"
          ? message
          : tr("Не удалось запустить модуль чтения XML. Проверьте Python и путь к выгрузке."),
      );
    }
  };
  let errorRaiseTimer: ReturnType<typeof setTimeout> | undefined;
  let nativeRaise: ChildProcess | undefined;
  let nativeRaiseReady: Promise<void> | undefined;
  let errorPending = false;
  function focusWindow() {
    if (win.isMinimized()) win.restore();
    if (!win.isVisible()) win.show();
    if (process.platform === "darwin") app.focus({ steal: true });
    win.moveTop();
    win.focus();
    if (!win.isFocused()) win.flashFrame(true);
  }
  win.once("closed", () => {
    nativeTheme.off("updated", repaint);
    clearTimeout(errorRaiseTimer);
    nativeRaise?.stdin?.end();
    current = undefined;
    quickPanels = [];
    debugMenuState = undefined;
    debugMenuLook = {};
    analyzers.close();
    reader.stdin.end();
  });
  reader.once("error", fail);
  reader.once("exit", fail);
  const lines = createInterface({ input: reader.stdout });
  lines.once("line", (url) => {
    if (url.startsWith("error: ")) return fail(url.slice(7));
    if (!/^http:\/\/127\.0\.0\.1:\d+\/$/.test(url)) return fail();
    lines.on("line", (line) => {
      if (line !== "debug error" && line !== "debug stopped") return analyzers.receive(line);
      if (current !== win || win.isDestroyed()) return;
      if (line === "debug error") {
        errorPending = true;
        win.webContents.send("one-c:debug-error-pending");
      } else if (!win.isFocused()) {
        focusWindow();
      }
    });
    if (win.isDestroyed()) return;
    // Renderer-initiated navigation is blocked. Only reload this reader at its original URL.
    win.webContents.ipc.on("one-c:reload", (event) => {
      if (win !== current || event.senderFrame !== win.webContents.mainFrame || event.senderFrame.url !== url) return;
      win.reload();
    });
    win.webContents.ipc.handle("one-c:debug-error-raise", async (event) => {
      if (!errorPending || win !== current || win.isDestroyed() ||
          event.senderFrame !== win.webContents.mainFrame || event.senderFrame.url !== url) return;
      errorPending = false;
      focusWindow();
      if (!errorRaiseTimer && !nativeRaiseReady) {
        if (win.isAlwaysOnTop()) return;
        win.setAlwaysOnTop(true, "floating");
        if (process.platform === "win32" && !win.isAlwaysOnTop()) {
          const handle = win.getNativeWindowHandle().readBigUInt64LE().toString();
          const helper = spawn(python, ["-I", "-B", join(app.getAppPath(), "one-c", "window_order.py"), handle, String(process.pid)], {
            windowsHide: true,
            stdio: ["pipe", "pipe", "ignore"],
          });
          nativeRaise = helper;
          helper.stdin?.on("error", () => {});
          nativeRaiseReady = new Promise<void>((resolve) => {
            helper.stdout?.once("data", () => resolve());
            helper.once("error", () => resolve());
            helper.once("close", () => {
              nativeRaise = undefined;
              nativeRaiseReady = undefined;
              resolve();
            });
          });
        }
      }
      clearTimeout(errorRaiseTimer);
      await nativeRaiseReady;
      if (win.isDestroyed()) return;
      // 等窗口实际提升后才开始计时，让编辑器能完整显示三次提示。
      clearTimeout(errorRaiseTimer);
      errorRaiseTimer = setTimeout(() => {
        errorRaiseTimer = undefined;
        if (!win.isDestroyed()) win.setAlwaysOnTop(false);
        nativeRaise?.stdin?.end();
      }, 1400);
    });
    // Tk 的独立进程没有编辑器作为父窗口，目录对话框可能被编辑器遮住。
    win.webContents.ipc.handle("one-c:choose-folder", async (event) => {
      if (win !== current || event.senderFrame !== win.webContents.mainFrame || event.senderFrame.url !== url)
        throw new Error(tr("Выбор папки доступен только в окне рабочей области"));
      const result = await dialog.showOpenDialog(win, {
        title: tr("Выберите папку"),
        buttonLabel: tr("Выбрать"),
        properties: ["openDirectory", "createDirectory"],
      });
      return result.canceled ? "" : result.filePaths[0] ?? "";
    });
    win.webContents.ipc.handle("one-c:reveal-build", async (event, id: unknown) => {
      if (win !== current || event.senderFrame !== win.webContents.mainFrame || event.senderFrame.url !== url ||
          typeof id !== "number" || !Number.isSafeInteger(id) || id <= 0) return false;
      const response = await fetch(url + "api/events/output?id=" + id, { redirect: "error" });
      if (!response.ok) return false;
      const { outputPath } = await response.json() as { outputPath: string | null };
      if (!outputPath || win !== current || win.isDestroyed()) return false;
      shell.showItemInFolder(outputPath);
      return true;
    });
    win.webContents.ipc.handle("one-c:save-settings", async (event, name: unknown, text: unknown) => {
      if (win !== current || event.senderFrame !== win.webContents.mainFrame || event.senderFrame.url !== url ||
          typeof name !== "string" || typeof text !== "string" || text.length > 65_536)
        throw new Error(tr("Экспорт настроек доступен только в окне рабочей области"));
      const { canceled, filePath } = await dialog.showSaveDialog(win, {
        title: tr("Экспорт настроек IDE"),
        buttonLabel: tr("Сохранить"),
        defaultPath: name,
        filters: [{ name: tr("Настройки IDE"), extensions: ["json"] }],
      });
      if (canceled || !filePath) return { canceled: true };
      try {
        await writeFile(filePath, text, "utf8");
        return {};
      } catch (error) {
        return { error: (error as Error).message };
      }
    });
    void win.loadURL(url).catch(fail);
  });
}
