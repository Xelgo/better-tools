import { dialog, shell, type BrowserWindow, type IpcMainInvokeEvent } from "electron";
import { writeFile } from "node:fs/promises";
import { basename, extname, isAbsolute } from "node:path";
import type { translator } from "./language.js";

function suggestion(value: unknown): value is string {
  return typeof value === "string" && value.length <= 32767 && !/[\0\r\n]/.test(value);
}

function initialPath(name: string) {
  if (!name) return undefined;
  if (isAbsolute(name) && !/^[\\/]{2}/.test(name)) return name;
  return basename(name);
}

function settingsFile(name: unknown, text: unknown): text is string {
  if (typeof text !== "string" || Buffer.byteLength(text) > 65536)
    return false;
  try {
    const settings = JSON.parse(text);
    return settings?.version === 1 && (
      (name === "better-tools-settings.json" && settings.format === "better-tools-ide-settings") ||
      (name === "better-tools-bsl.json" && settings.format === "better-tools-bsl")
    );
  } catch {
    return false;
  }
}

export function installFileDialogs(win: BrowserWindow, url: string, current: () => boolean,
  translate: () => ReturnType<typeof translator>) {
  let picking = false;
  function allowed(event: IpcMainInvokeEvent) {
    return current() && !win.isDestroyed() && event.senderFrame === win.webContents.mainFrame &&
      event.senderFrame.url === url;
  }

  // Пока окно открыто, другие кнопки могут вызвать тот же диалог, а страница может закрыться.
  async function choose<T>(event: IpcMainInvokeEvent, canceled: T, show: () => Promise<T>) {
    if (picking) return canceled;
    picking = true;
    try {
      const result = await show();
      return allowed(event) ? result : canceled;
    } finally {
      picking = false;
    }
  }

  async function open(options: Electron.OpenDialogOptions) {
    const result = await dialog.showOpenDialog(win, options);
    return result.canceled ? "" : result.filePaths[0] ?? "";
  }

  async function save(name: string, filter: string, extension: string, title?: string) {
    const tr = translate();
    const { canceled, filePath } = await dialog.showSaveDialog(win, {
      ...(title ? { title, buttonLabel: tr("Сохранить") } : {}),
      defaultPath: initialPath(name),
      filters: [{ name: filter, extensions: [extension] }],
      properties: extension === "json" && process.platform === "linux" ? [] : ["showOverwriteConfirmation"],
    });
    return canceled ? "" : filePath ?? "";
  }

  const ipc = win.webContents.ipc;
  ipc.handle("one-c:reveal-build", async (event, id: unknown) => {
    if (!allowed(event) || typeof id !== "number" || !Number.isSafeInteger(id) || id <= 0) return false;
    const response = await fetch(url + "api/events/output?id=" + id, { redirect: "error" });
    if (!response.ok) return false;
    const { outputPath } = await response.json() as { outputPath: string | null };
    if (!outputPath || !allowed(event)) return false;
    shell.showItemInFolder(outputPath);
    return true;
  });
  ipc.handle("one-c:choose-folder", (event, name: unknown) => {
    const tr = translate();
    if (!allowed(event) || !suggestion(name))
      throw new Error(tr("Выбор папки доступен только в окне рабочей области"));
    return choose(event, "", () => open({
      title: tr("Выберите папку"),
      buttonLabel: tr("Выбрать"),
      defaultPath: isAbsolute(name) ? initialPath(name) : undefined,
      properties: ["openDirectory", "createDirectory"],
    }));
  });
  ipc.handle("one-c:choose-file", (event, mode: unknown, name: unknown) => {
    const tr = translate();
    if (!allowed(event) || !suggestion(name))
      throw new Error(tr("Не удалось открыть диалог выбора. Введите путь вручную."));
    if (mode === "processor" || mode === "restore") {
      const filter = mode === "processor"
        ? { name: tr("Внешние обработки и отчёты 1С"), extensions: ["xml", "epf", "erf"] }
        : { name: tr("Выгрузка базы"), extensions: ["dt"] };
      return choose(event, "", () => open({
        properties: ["openFile"], defaultPath: initialPath(name), filters: [filter],
      }));
    }
    if (mode !== "cf" && mode !== "cfe" && mode !== "backup")
      throw new Error(tr("Неизвестный режим выбора пути"));
    const backup = mode === "backup";
    const extension = backup ? "dt" : mode;
    return choose(event, "", async () => {
      const path = await save(name, backup ? tr("Выгрузка базы") : tr("Файл платформы"), extension);
      return !path || extname(path) ? path : path + "." + extension;
    });
  });
  ipc.handle("one-c:save-settings", (event, name: unknown, text: unknown) => {
    const tr = translate();
    if (!allowed(event) || !settingsFile(name, text))
      throw new Error(tr("Экспорт настроек доступен только в окне рабочей области"));
    return choose<{ canceled?: boolean; error?: string }>(event, { canceled: true }, async () => {
      const suggested = name === "better-tools-bsl.json" ? name : "better-tools-settings.json";
      const file = await save(suggested, tr("Настройки IDE"), "json", tr("Экспорт настроек IDE"));
      if (!file || !allowed(event)) return { canceled: true };
      try {
        // В Linux системное окно может вернуть занятый путь без вопроса.
        // На всех платформах оно видит имя до того, как IDE добавит расширение.
        const target = extname(file) ? file : file + ".json";
        if (process.platform === "linux" || target !== file) {
          try {
            await writeFile(target, text, { flag: "wx" });
            return {};
          } catch (error) {
            if ((error as NodeJS.ErrnoException).code !== "EEXIST") throw error;
          }
          const { response } = await dialog.showMessageBox(win, {
            type: "question", message: tr("Заменить существующий файл?"), detail: target,
            buttons: [tr("Отмена"), tr("Заменить")], defaultId: 0, cancelId: 0,
          });
          if (response !== 1 || !allowed(event)) return { canceled: true };
        }
        await writeFile(target, text, "utf8");
        return {};
      } catch (error) {
        return { error: (error as Error).message };
      }
    });
  });
}
