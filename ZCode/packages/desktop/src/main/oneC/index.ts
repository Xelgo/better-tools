import { app, BrowserWindow, dialog, nativeImage, nativeTheme, screen, shell } from "electron";
import { spawn, type ChildProcess } from "node:child_process";
import { readFileSync } from "node:fs";
import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { createBslHost } from "./bslHost.js";
import type { OneCWorkspace } from "./contract.js";
import { savedLanguage, savedTheme, themeChoice } from "./theme.js";
import { windowSize } from "./windowSize.js";

export const workspaceBrand = {
  name: "better tools",
  appId: "BetterTools.Desktop",
  icon: join(app.getAppPath(), "one-c", "web", "brand", "better-tools.png"),
};

let language = "ru";
let words: Record<string, string> | undefined;

export function prepareLanguage(folder?: string) {
  language = savedLanguage(folder, app.getPreferredSystemLanguages()[0] ?? "");
}

export function t(text: string, values?: Record<string, string>): string {
  if (language === "en") {
    words ??= JSON.parse(readFileSync(join(app.getAppPath(), "one-c", "locale", "en.json"), "utf8"));
    text = words?.[text] ?? text;
  }
  return values ? text.replace(/\{(\w+)\}/g, (_, name) => values[name]) : text;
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
    label: t("Показать панель"),
    enabled: quickPanels.length > 0,
    submenu: [
      ...quickPanels.map(({ id, title, reason, icon }) => ({
        label: t(title),
        icon: menuIcon(icon),
        enabled: !reason,
        toolTip: t(reason),
        click: show(id),
      })),
      { type: "separator" },
      { label: t("Другие…"), click: show("others") },
    ],
  };
}

// The page owns the buttons. A native menu cannot be dragged from, so the item opens the list of the page.
export function oneCToolbarMenu(): Electron.MenuItemConstructorOptions {
  return {
    label: t("Кнопки панели…"),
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
    label: t("Отладка"),
    submenu: [
      command("dbgStart", t("Запустить отладку"), !connected),
      command("dbgCustom", t("Запуск с параметрами…"), !connected),
      command("dbgProfiles", t("Конфигурации запуска…")),
      command("dbgContinue", t("Продолжить"), !!paused),
      command("dbgStep", t("Шаг через"), !!paused),
      command("dbgIn", t("Шаг в"), !!paused),
      command("dbgOut", t("Шаг из"), !!paused),
      command("dbgCursor", t("Идти до курсора"), !!paused),
      { type: "separator" },
      command("dbgMeasure", recording ? t("Завершить замер") : t("Начать замер"), !!connected),
      command("dbgDisconnect", t("Отключить"), !!connected),
      command("dbgTerminate", t("Завершить"), !!canTerminate),
      { type: "separator" },
      command("dbgShowTargets", t("Предметы отладки")),
      command("dbgShowPoints", t("Точки останова")),
      command("dbgDisableAll", t("Отключить все точки останова"), !!canDisable),
      command("dbgEnableAll", t("Включить все точки останова"), !!canEnable),
      command("dbgRemoveAll", t("Убрать все точки останова"), !!canDisable || !!canEnable),
      command("dbgShowErrors", t("Остановка по ошибке…")),
      command("dbgShowStack", t("Стек вызовов")),
      command("dbgShowLocals", t("Локальные переменные")),
      command("dbgShowWatch", t("Табло")),
      command("dbgShowCollections", t("Просмотр коллекций")),
      command("dbgShowMeasure", t("Замеры")),
      { type: "separator" },
      command("dbgSettings", t("Настройки отладки…")),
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
        title: t("better tools — выберите папку рабочей области"),
        properties: ["openDirectory"],
      })
    ).filePaths[0];
  if (!folder || current) return;

  // Only in the application of the IDE: the theme also belongs to the other windows of ZCode.
  if (refreshMenu) {
    nativeTheme.themeSource = savedTheme(folder);
    if (!root) prepareLanguage(folder);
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
  if (refreshMenu) {
    win.webContents.ipc.on("one-c:language", (event, value: unknown) => {
      if (event.senderFrame !== win.webContents.mainFrame || win !== current) return;
      if (value !== "ru" && value !== "en") return;
      language = value;
      refreshMenu();
    });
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
      message: t("Остались несохранённые изменения"),
      detail: t("Вернитесь в редактор и нажмите {key} на каждой изменённой вкладке.", { key: save || t('"Сохранить"') }),
      buttons: [t("Вернуться в редактор"), t("Отбросить изменения")],
      defaultId: 0,
      cancelId: 0,
    });
    if (choice === 1) event.preventDefault();
  });
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (url === "https://github.com/itrous/bsl-analyzer/releases/tag/v0.4.10") {
      void shell.openExternal(url).catch(() => dialog.showErrorBox("BSL Analyzer", url));
    }
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (event) => event.preventDefault());
  const script = join(app.getAppPath(), "one-c", "app.py");
  const python = process.env.ONEC_PYTHON || (process.platform === "win32" ? "py" : "python3");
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
  );
  const fail = (message?: unknown) => {
    analyzers.close();
    if (!win.isDestroyed()) {
      win.destroy();
      dialog.showErrorBox(
        workspaceBrand.name,
        typeof message === "string"
          ? message
          : t("Не удалось запустить модуль чтения XML. Проверьте Python и путь к выгрузке."),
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
        throw new Error(t("Выбор папки доступен только в окне рабочей области"));
      const result = await dialog.showOpenDialog(win, {
        title: t("Выберите папку"),
        properties: ["openDirectory", "createDirectory"],
      });
      return result.canceled ? "" : result.filePaths[0] ?? "";
    });
    win.webContents.ipc.handle("one-c:save-settings", async (event, name: unknown, text: unknown) => {
      if (win !== current || event.senderFrame !== win.webContents.mainFrame || event.senderFrame.url !== url ||
          typeof name !== "string" || typeof text !== "string" || text.length > 65_536)
        throw new Error(t("Экспорт настроек доступен только в окне рабочей области"));
      const { canceled, filePath } = await dialog.showSaveDialog(win, {
        title: t("Экспорт настроек IDE"),
        defaultPath: name,
        filters: [{ name: t("Настройки IDE"), extensions: ["json"] }],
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
