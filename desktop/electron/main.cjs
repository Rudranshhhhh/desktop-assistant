const { app, BrowserWindow, globalShortcut, ipcMain, Tray, Menu, nativeImage } = require("electron");
const { spawn } = require("child_process");
const path = require("path");

let mainWindow;
let companionWindow;
let tray;
let backendProcess;
const backendUrl = "http://127.0.0.1:8765";

async function backendIsHealthy() {
  try {
    const response = await fetch(`${backendUrl}/health`);
    return response.ok;
  } catch {
    return false;
  }
}

async function ensureBackend() {
  if (await backendIsHealthy()) return;
  const root = path.resolve(__dirname, "..", "..");
  const python = path.join(root, "backend", ".venv", "Scripts", "python.exe");
  backendProcess = spawn(
    python,
    ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8765"],
    { cwd: path.join(root, "backend"), windowsHide: true, stdio: "ignore" }
  );
  backendProcess.on("exit", () => { backendProcess = undefined; });
  for (let attempt = 0; attempt < 30; attempt += 1) {
    if (await backendIsHealthy()) return;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error("JARVIS backend did not become healthy.");
}

function createMainWindow() {
  mainWindow = new BrowserWindow({
    width: 1180,
    height: 780,
    minWidth: 900,
    minHeight: 620,
    title: "JARVIS",
    backgroundColor: "#080d16",
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  mainWindow.loadURL("http://127.0.0.1:5173");
}

function createCompanionWindow() {
  companionWindow = new BrowserWindow({
    width: 104,
    height: 104,
    x: 0,
    y: 0,
    frame: false,
    transparent: true,
    resizable: false,
    movable: true,
    alwaysOnTop: true,
    skipTaskbar: true,
    show: true,
    hasShadow: false,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  companionWindow.loadURL("http://127.0.0.1:5173/#/companion");
  companionWindow.setAlwaysOnTop(true, "floating");
  companionWindow.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });

  companionWindow.once("ready-to-show", () => {
    // Place it near the bottom-right of the primary display.
    const { screen } = require("electron");
    const area = screen.getPrimaryDisplay().workArea;
    companionWindow.setPosition(area.x + area.width - 124, area.y + area.height - 124);
  });
}

app.whenReady().then(() => {
  ensureBackend()
    .catch((error) => console.error(error.message))
    .finally(() => {
      createMainWindow();
      createCompanionWindow();
    });

  tray = new Tray(nativeImage.createEmpty());
  tray.setToolTip("JARVIS");
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: "Open JARVIS", click: () => {
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.show();
        mainWindow.focus();
      }
    }},
    { type: "separator" },
    { label: "Quit", click: () => app.quit() },
  ]));

  globalShortcut.register("CommandOrControl+Shift+Space", () => {
    if (!companionWindow || companionWindow.isDestroyed()) return;
    if (companionWindow.isVisible()) companionWindow.hide();
    else companionWindow.show();
  });

  globalShortcut.register("CommandOrControl+Shift+J", () => {
    if (!mainWindow || mainWindow.isDestroyed()) createMainWindow();
    else if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
  });

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createMainWindow();
      createCompanionWindow();
    }
  });
});

ipcMain.handle("jarvis:backend-health", async () => {
  try {
    const response = await fetch("http://127.0.0.1:8765/health");
    return await response.json();
  } catch {
    return { status: "offline" };
  }
});

ipcMain.handle("jarvis:state", async () => {
  try {
    const response = await fetch(`${backendUrl}/api/state`);
    return await response.json();
  } catch {
    return { state: "ERROR", message: "Backend unavailable." };
  }
});

ipcMain.handle("jarvis:chat", async (_event, messages, conversationId) => {
  try {
    const response = await fetch("http://127.0.0.1:8765/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages, conversation_id: conversationId }),
    });
    const payload = await response.json();
    if (!response.ok) {
      throw new Error(payload.detail || "The backend could not process the message.");
    }
    return payload;
  } catch (error) {
    return { error: error instanceof Error ? error.message : "Unable to contact the backend." };
  }
});

async function backendRequest(path, options = {}) {
  const response = await fetch(`http://127.0.0.1:8765${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.detail || "Backend request failed.");
  return payload;
}

ipcMain.handle("jarvis:conversations", () => backendRequest("/api/conversations"));
ipcMain.handle("jarvis:create-conversation", () => backendRequest("/api/conversations", { method: "POST" }));
ipcMain.handle("jarvis:conversation", (_event, id) => backendRequest(`/api/conversations/${id}`));
ipcMain.handle("jarvis:memories", () => backendRequest("/api/memories"));
ipcMain.handle("jarvis:activity", () => backendRequest("/api/activity"));
ipcMain.handle("jarvis:skills", () => backendRequest("/api/skills"));
ipcMain.handle("jarvis:settings", () => backendRequest("/api/settings"));
ipcMain.handle("jarvis:update-settings", (_event, settings) => backendRequest("/api/settings", {
  method: "PUT",
  body: JSON.stringify(settings),
}));
ipcMain.handle("jarvis:update-memory", (_event, id, memory) => backendRequest(`/api/memories/${id}`, {
  method: "PUT",
  body: JSON.stringify(memory),
}));
ipcMain.handle("jarvis:delete-memory", (_event, id) => backendRequest(`/api/memories/${id}`, {
  method: "DELETE",
}));
ipcMain.handle("jarvis:update-skill", (_event, name, enabled) => backendRequest(`/api/skills/${encodeURIComponent(name)}`, {
  method: "PUT",
  body: JSON.stringify({ enabled }),
}));
ipcMain.handle("jarvis:rename-conversation", (_event, id, title) => backendRequest(`/api/conversations/${id}`, {
  method: "PATCH",
  body: JSON.stringify({ title }),
}));
ipcMain.handle("jarvis:delete-conversation", (_event, id) => backendRequest(`/api/conversations/${id}`, {
  method: "DELETE",
}));
ipcMain.handle("jarvis:approval", (_event, id, approved) => backendRequest(`/api/approvals/${id}`, {
  method: "POST",
  body: JSON.stringify({ approved }),
}));

app.on("will-quit", () => globalShortcut.unregisterAll());
app.on("before-quit", () => {
  if (backendProcess && !backendProcess.killed) backendProcess.kill();
});

app.on("window-all-closed", (event) => {
  // Keep the companion alive while the app process is running on Windows.
  // A proper tray + quit action will be added in a later milestone.
  if (process.platform !== "darwin") return;
});
