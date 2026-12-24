import { contextBridge, ipcRenderer } from "electron";

contextBridge.exposeInMainWorld("oneCChooseFolder", () => ipcRenderer.invoke("one-c:choose-folder"));

if (process.argv.includes("--one-c-debug-menu")) {
  contextBridge.exposeInMainWorld("oneCPanelsMenu", {
    onCommand(handler: (id: string) => void) {
      ipcRenderer.on("one-c:show-panel", (_event, id: string) => handler(id));
    },
    update(panels: { id: string; title: string; reason: string }[]) {
      ipcRenderer.send("one-c:panels", panels);
    },
  });
  contextBridge.exposeInMainWorld("oneCDebugMenu", {
    onCommand(handler: (id: string) => void) {
      ipcRenderer.on("one-c:debug-command", (_event, id: string) => handler(id));
    },
    update(connected: boolean, paused: boolean, recording: boolean, canTerminate: boolean) {
      ipcRenderer.send("one-c:debug-state", { connected, paused, recording, canTerminate });
    },
  });
}
