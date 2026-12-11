const { app, BrowserWindow, globalShortcut, ipcMain, Tray, Menu, nativeImage, dialog } = require("electron");
const { spawn } = require("child_process");
const { randomUUID } = require("crypto");
const path = require("path");

let mainWindow;
let companionWindow;
let tray;
let backendProcess;
let pushToTalkActive = false;
const backendUrl = "http://127.0.0.1:8765";
const isDevelopment = !app.isPackaged && process.env.JARVIS_PRODUCTION !== "1";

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
  try {
    backendProcess = spawn(
    python,
    ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8765"],
    { cwd: path.join(root, "backend"), windowsHide: true, stdio: "ignore" }
    );
  } catch (error) {
    throw new Error(`Could not start the Python backend: ${error.message}`);
  }
  const startupError = new Promise((_, reject) => {
    backendProcess.once("error", (error) => reject(new Error(`Could not start Python: ${error.message}`)));
  });
  backendProcess.on("exit", () => { backendProcess = undefined; });
  for (let attempt = 0; attempt < 30; attempt += 1) {
    if (await backendIsHealthy()) return;
    await Promise.race([startupError, new Promise((resolve) => setTimeout(resolve, 250))]);
  }
  throw new Error("JARVIS backend did not become healthy.");
}

function loadFrontend(window, hash = "") {
  if (isDevelopment) return window.loadURL(`http://127.0.0.1:5173/${hash}`);
  return window.loadFile(path.join(__dirname, "..", "dist", "index.html"), { hash });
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

  loadFrontend(mainWindow);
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

  loadFrontend(companionWindow, "/companion");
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
    .then(() => {
      createMainWindow();
      createCompanionWindow();
    })
    .catch((error) => {
      dialog.showErrorBox("JARVIS backend unavailable", `${error.message}\n\nCheck backend/.venv and backend/.env.`);
      app.quit();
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

  globalShortcut.register("CommandOrControl+Shift+M", () => {
    pushToTalkActive = !pushToTalkActive;
    for (const window of [mainWindow, companionWindow]) {
      if (window && !window.isDestroyed()) {
        window.webContents.send("jarvis:push-to-talk", { active: pushToTalkActive });
      }
    }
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
  const headers = options.body instanceof FormData
    ? {}
    : { "Content-Type": "application/json" };
  const response = await fetch(`http://127.0.0.1:8765${path}`, {
    headers,
    ...options,
  });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.detail || "Backend request failed.");
  return payload;
}

ipcMain.handle("jarvis:voice-chat", async (_event, audio, contentType, conversationId, sessionId) => {
  try {
    const form = new FormData();
    form.append("session_id", sessionId || randomUUID());
    if (conversationId) form.append("conversation_id", conversationId);
    form.append("audio", new Blob([audio], { type: contentType }), "recording.webm");
    const response = await fetch(`${backendUrl}/api/voice/chat`, { method: "POST", body: form });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "Voice request failed.");
    return payload;
  } catch (error) {
    return { error: error instanceof Error ? error.message : "Unable to process voice input." };
  }
});

ipcMain.handle("jarvis:voice-session", () => backendRequest("/api/voice/sessions", { method: "POST" }));
ipcMain.handle("jarvis:voice-cancel", (_event, id) => backendRequest(`/api/voice/sessions/${id}`, { method: "DELETE" }));
ipcMain.handle("jarvis:voice-speak", (_event, text) => {
  const form = new FormData();
  form.append("text", text);
  return backendRequest("/api/voice/speak", { method: "POST", body: form });
});
ipcMain.handle("jarvis:voice-playback-start", () => backendRequest("/api/voice/playback/start", { method: "POST" }));
ipcMain.handle("jarvis:voice-playback-complete", (_event, id) => backendRequest(`/api/voice/playback/${id}/complete`, { method: "POST" }));
ipcMain.handle("jarvis:voice-playback-cancel", (_event, id) => backendRequest(`/api/voice/playback/${id}/cancel`, { method: "POST" }));
ipcMain.handle("jarvis:voice-settings", () => backendRequest("/api/settings"));
ipcMain.handle("jarvis:update-voice-settings", (_event, settings) => backendRequest("/api/voice/settings", {
  method: "PUT",
  body: JSON.stringify(settings),
}));
ipcMain.handle("jarvis:microphones", async () => {
  try {
    const devices = await mainWindow.webContents.executeJavaScript(
      "navigator.mediaDevices.enumerateDevices().then(items => items.filter(item => item.kind === 'audioinput').map(item => ({id:item.deviceId, label:item.label || 'Microphone'})))"
    );
    return devices;
  } catch {
    return [];
  }
});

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
