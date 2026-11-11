const { app, BrowserWindow, globalShortcut, ipcMain } = require("electron");
const path = require("path");

let mainWindow;
let companionWindow;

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
  createMainWindow();
  createCompanionWindow();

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

app.on("will-quit", () => globalShortcut.unregisterAll());

app.on("window-all-closed", (event) => {
  // Keep the companion alive while the app process is running on Windows.
  // A proper tray + quit action will be added in a later milestone.
  if (process.platform !== "darwin") {
    // Do not call app.quit() here.
  }
});
