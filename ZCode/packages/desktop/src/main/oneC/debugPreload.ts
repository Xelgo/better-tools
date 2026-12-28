import { contextBridge, ipcRenderer } from "electron";

contextBridge.exposeInMainWorld("oneCPanelAction", (id: string, action: string) =>
  ipcRenderer.send("one-c:panel-action", id, action));

contextBridge.exposeInMainWorld("oneCChooseFolder", (path = "") => ipcRenderer.invoke("one-c:choose-folder", path));
contextBridge.exposeInMainWorld("oneCChooseFile", (mode: string, name = "") =>
  ipcRenderer.invoke("one-c:choose-file", mode, name));
contextBridge.exposeInMainWorld("oneCLanguage", (lang: string) => ipcRenderer.send("one-c:language", lang));
contextBridge.exposeInMainWorld("oneCSaveSettings", (name: string, text: string) =>
  ipcRenderer.invoke("one-c:save-settings", name, text));
contextBridge.exposeInMainWorld("oneCRevealBuild", (id: number) => ipcRenderer.invoke("one-c:reveal-build", id));
contextBridge.exposeInMainWorld("oneCErrorArrival", {
  onPending(handler: () => void) {
    ipcRenderer.on("one-c:debug-error-pending", () => handler());
  },
  raise: () => ipcRenderer.invoke("one-c:debug-error-raise"),
});

if (process.argv.includes("--one-c-debug-menu")) {
  contextBridge.exposeInMainWorld("oneCOpenDocument", (handler: (project: string, path: string) => void) => {
    ipcRenderer.on("one-c:open-document", (_event, project: string, path: string) => handler(project, path));
    ipcRenderer.send("one-c:documents-ready");
  });
  contextBridge.exposeInMainWorld("oneCReload", () => ipcRenderer.send("one-c:reload"));
  contextBridge.exposeInMainWorld("oneCTheme", (theme: string) => ipcRenderer.send("one-c:theme", theme));
  contextBridge.exposeInMainWorld("oneCPanelsMenu", {
    onCommand(handler: (id: string) => void) {
      ipcRenderer.on("one-c:show-panel", (_event, id: string) => handler(id));
    },
    update(panels: { id: string; title: string; reason: string; icon?: string }[]) {
      ipcRenderer.send("one-c:panels", panels);
    },
  });
  contextBridge.exposeInMainWorld("oneCToolbar", {
    onOpen(handler: () => void) {
      ipcRenderer.on("one-c:toolbar", () => handler());
    },
  });
  contextBridge.exposeInMainWorld("oneCDebugMenu", {
    onCommand(handler: (id: string) => void) {
      ipcRenderer.on("one-c:debug-command", (_event, id: string) => handler(id));
    },
    update(connected: boolean, paused: boolean, recording: boolean, canTerminate: boolean,
      canDisable: boolean, canEnable: boolean) {
      ipcRenderer.send("one-c:debug-state", { connected, paused, recording, canTerminate, canDisable, canEnable });
    },
    look(look: { keys?: Record<string, string>; icons?: Record<string, string> }) {
      ipcRenderer.send("one-c:debug-look", look);
    },
  });
}
