const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("jarvis", {
  backendHealth: () => ipcRenderer.invoke("jarvis:backend-health"),
});
