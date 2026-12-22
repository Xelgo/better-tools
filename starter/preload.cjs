const { contextBridge, ipcRenderer } = require("electron");
contextBridge.exposeInMainWorld("starter", {
  onManage: (callback) => ipcRenderer.on("manage", (_event, result) => callback(result)),
  command: (action, data) => ipcRenderer.invoke("workspace", action, data),
});
