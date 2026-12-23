const { contextBridge, ipcRenderer } = require("electron");
contextBridge.exposeInMainWorld("starter", {
  onManage: (callback) => ipcRenderer.on("manage", (_event, result) => callback(result)),
  onProgress: (callback) => ipcRenderer.on("progress", (_event, progress) => callback(progress)),
  command: (action, data) => ipcRenderer.invoke("workspace", action, data),
});
