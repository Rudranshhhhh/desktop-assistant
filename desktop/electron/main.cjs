const { app, BrowserWindow, globalShortcut, ipcMain, Tray, Menu, nativeImage, dialog, Notification, powerMonitor } = require("electron");
const { spawn } = require("child_process");
const { randomUUID } = require("crypto");
const path = require("path");

let mainWindow;
let companionWindow;
let tray;
let backendProcess;
let pushToTalkActive = false;
let companionCollapsedBounds;
let companionExpanded = false;
let reminderPollTimer;
let reminderPollActive = false;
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
  if (isDevelopment) return window.loadURL(`http://127.0.0.1:5173/${hash ? `#${hash}` : ""}`);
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

async function deliverDueReminders() {
  if (reminderPollActive) return;
  reminderPollActive = true;
  try {
    const deliveries = await backendRequest("/api/reminders/deliveries/claim", {
      method: "POST",
    });
    for (const delivery of deliveries) {
      try {
        if (!Notification.isSupported()) {
          throw new Error("Windows notifications are not supported.");
        }
        const notification = new Notification({
          title: delivery.title,
          body: delivery.missed
            ? `${delivery.body || "Reminder"} (missed while JARVIS was unavailable)`
            : delivery.body || "Reminder",
        });
        notification.on("click", () => {
          if (mainWindow && !mainWindow.isDestroyed()) {
            mainWindow.show();
            mainWindow.focus();
          }
        });
        notification.show();
        await backendRequest(
          `/api/reminders/deliveries/${delivery.delivery_id}/delivered`,
          { method: "POST" },
        );
      } catch (error) {
        try {
          await backendRequest(
            `/api/reminders/deliveries/${delivery.delivery_id}/failed`,
            {
              method: "POST",
              body: JSON.stringify({ error: error.message }),
            },
          );
        } catch (recordError) {
          console.error("Could not record reminder delivery failure:", recordError);
        }
        console.error("Reminder notification failed:", error);
      }
    }
  } catch (error) {
    console.error("Could not check for due reminders:", error);
  } finally {
    reminderPollActive = false;
  }
}

app.whenReady().then(() => {
  ensureBackend()
    .then(() => {
      createMainWindow();
      createCompanionWindow();
      void deliverDueReminders();
      reminderPollTimer = setInterval(() => { void deliverDueReminders(); }, 30000);
      powerMonitor.on("resume", deliverDueReminders);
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

ipcMain.on("jarvis:companion-popover", (event, open) => {
  if (
    event.sender !== companionWindow?.webContents ||
    !companionWindow ||
    companionWindow.isDestroyed() ||
    typeof open !== "boolean"
  ) return;

  if (open) {
    if (companionExpanded) return;
    companionCollapsedBounds = companionWindow.getBounds();
    const expandedWidth = 330;
    const expandedHeight = 144;
    const workArea = require("electron").screen.getDisplayMatching(companionCollapsedBounds).workArea;
    const x = companionCollapsedBounds.x + companionCollapsedBounds.width / 2 - (expandedWidth - 38);
    const y = companionCollapsedBounds.y + companionCollapsedBounds.height / 2 - expandedHeight / 2;
    companionWindow.setBounds({
      x: Math.round(Math.max(workArea.x, Math.min(x, workArea.x + workArea.width - expandedWidth))),
      y: Math.round(Math.max(workArea.y, Math.min(y, workArea.y + workArea.height - expandedHeight))),
      width: expandedWidth,
      height: expandedHeight,
    });
    companionExpanded = true;
    return;
  }

  if (!companionExpanded) return;
  companionWindow.setBounds(companionCollapsedBounds);
  companionCollapsedBounds = undefined;
  companionExpanded = false;
});

ipcMain.handle("jarvis:chat", async (_event, messages, conversationId) => {
  try {
    const response = await fetch("http://127.0.0.1:8765/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        messages,
        conversation_id: conversationId,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
      }),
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
    form.append("timezone_name", Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC");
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
ipcMain.handle("jarvis:memories", (_event, includeArchived = false) => backendRequest(`/api/memories?include_archived=${Boolean(includeArchived)}`));
ipcMain.handle("jarvis:memory-dashboard", () => backendRequest("/api/memories/dashboard"));
ipcMain.handle("jarvis:pending-memories", () => backendRequest("/api/memories/pending"));
ipcMain.handle("jarvis:update-pending-memory", (_event, id, candidate) => backendRequest(`/api/memories/pending/${encodeURIComponent(id)}`, {
  method: "PUT",
  body: JSON.stringify(candidate),
}));
ipcMain.handle("jarvis:confirm-pending-memory", (_event, id) => backendRequest(`/api/memories/pending/${encodeURIComponent(id)}/confirm`, {
  method: "POST",
}));
ipcMain.handle("jarvis:reject-pending-memory", (_event, id) => backendRequest(`/api/memories/pending/${encodeURIComponent(id)}/reject`, {
  method: "POST",
}));
ipcMain.handle("jarvis:memory-history", (_event, id) => backendRequest(`/api/memories/${id}/history`));
ipcMain.handle("jarvis:archive-memory", (_event, id, archived) => backendRequest(`/api/memories/${id}/archive?archived=${Boolean(archived)}`, {
  method: "POST",
}));
ipcMain.handle("jarvis:memory-settings", (_event, policy) => backendRequest("/api/privacy/memory-settings", {
  method: "PUT",
  body: JSON.stringify(policy),
}));
ipcMain.handle("jarvis:export-personal-data", () => backendRequest("/api/privacy/export"));
ipcMain.handle("jarvis:delete-all-personal-data", () => backendRequest("/api/privacy/delete-all", {
  method: "POST",
  body: JSON.stringify({ confirm: true }),
}));
ipcMain.handle("jarvis:projects", () => backendRequest("/api/projects"));
ipcMain.handle("jarvis:project-summary", (_event, id) => backendRequest(`/api/projects/${id}/summary`));
ipcMain.handle("jarvis:create-project", (_event, project) => backendRequest("/api/projects", {
  method: "POST",
  body: JSON.stringify(project),
}));
ipcMain.handle("jarvis:update-project", (_event, id, project) => backendRequest(`/api/projects/${id}`, {
  method: "PATCH",
  body: JSON.stringify(project),
}));
ipcMain.handle("jarvis:delete-project", (_event, id) => backendRequest(`/api/projects/${id}`, {
  method: "DELETE",
}));
ipcMain.handle("jarvis:tasks", () => backendRequest("/api/tasks"));
ipcMain.handle("jarvis:prioritized-tasks", () => backendRequest("/api/tasks/prioritized"));
ipcMain.handle("jarvis:create-task", (_event, task) => backendRequest("/api/tasks", {
  method: "POST",
  body: JSON.stringify(task),
}));
ipcMain.handle("jarvis:update-task", (_event, id, task) => backendRequest(`/api/tasks/${id}`, {
  method: "PATCH",
  body: JSON.stringify(task),
}));
ipcMain.handle("jarvis:delete-task", (_event, id) => backendRequest(`/api/tasks/${id}`, {
  method: "DELETE",
}));
ipcMain.handle("jarvis:complete-task", (_event, id) => backendRequest(`/api/tasks/${id}/complete`, {
  method: "POST",
}));
ipcMain.handle("jarvis:events", () => backendRequest("/api/events"));
ipcMain.handle("jarvis:create-event", (_event, event) => backendRequest("/api/events", {
  method: "POST",
  body: JSON.stringify(event),
}));
ipcMain.handle("jarvis:update-event", (_event, id, event) => backendRequest(`/api/events/${id}`, {
  method: "PATCH",
  body: JSON.stringify(event),
}));
ipcMain.handle("jarvis:update-event-exception", (_event, id, occurrenceDate, exception) => backendRequest(
  `/api/events/${id}/exceptions/${encodeURIComponent(occurrenceDate)}`,
  { method: "PUT", body: JSON.stringify(exception) },
));
ipcMain.handle("jarvis:delete-event-exception", (_event, id, occurrenceDate) => backendRequest(
  `/api/events/${id}/exceptions/${encodeURIComponent(occurrenceDate)}`,
  { method: "DELETE" },
));
ipcMain.handle("jarvis:archive-event", (_event, id) => backendRequest(`/api/events/${id}`, {
  method: "DELETE",
}));
ipcMain.handle("jarvis:availability", (_event, day, timezone) => backendRequest(
  `/api/availability/day/${encodeURIComponent(day)}?timezone=${encodeURIComponent(timezone)}`,
));
ipcMain.handle("jarvis:schedule-preferences", () => backendRequest("/api/schedule/preferences"));
ipcMain.handle("jarvis:update-schedule-preferences", (_event, preferences) => backendRequest(
  "/api/schedule/preferences",
  { method: "PUT", body: JSON.stringify(preferences) },
));
ipcMain.handle("jarvis:propose-plan", (_event, planType, startDate, timezone) => backendRequest(
  `/api/planning/${encodeURIComponent(planType)}`,
  {
    method: "POST",
    body: JSON.stringify({ start_date: startDate, timezone }),
  },
));
ipcMain.handle("jarvis:get-plan-for-date", (_event, planType, requestedDate) => backendRequest(
  `/api/planning/${encodeURIComponent(planType)}/${encodeURIComponent(requestedDate)}`,
));
ipcMain.handle("jarvis:approve-plan", (_event, id) => backendRequest(`/api/planning/${id}/approve`, {
  method: "POST",
}));
ipcMain.handle("jarvis:reject-plan", (_event, id) => backendRequest(`/api/planning/${id}/reject`, {
  method: "POST",
}));
ipcMain.handle("jarvis:move-plan-block", (_event, planId, blockId, start) => backendRequest(
  `/api/planning/${planId}/blocks/${blockId}`,
  { method: "PATCH", body: JSON.stringify({ start_datetime: start }) },
));
ipcMain.handle("jarvis:reminders", () => backendRequest("/api/reminders"));
ipcMain.handle("jarvis:reminder-status", () => backendRequest("/api/reminders/status"));
ipcMain.handle("jarvis:create-reminder", (_event, reminder) => backendRequest("/api/reminders", {
  method: "POST",
  body: JSON.stringify(reminder),
}));
ipcMain.handle("jarvis:update-reminder", (_event, id, reminder) => backendRequest(`/api/reminders/${id}`, {
  method: "PATCH",
  body: JSON.stringify(reminder),
}));
ipcMain.handle("jarvis:cancel-reminder", (_event, id) => backendRequest(`/api/reminders/${id}`, {
  method: "DELETE",
}));
ipcMain.handle("jarvis:snooze-reminder", (_event, id, minutes) => backendRequest(`/api/reminders/${id}/snooze`, {
  method: "POST",
  body: JSON.stringify({ minutes }),
}));
ipcMain.handle("jarvis:dismiss-reminder", (_event, id) => backendRequest(`/api/reminders/${id}/dismiss`, {
  method: "POST",
}));
ipcMain.handle("jarvis:complete-reminder", (_event, id) => backendRequest(`/api/reminders/${id}/complete`, {
  method: "POST",
}));
ipcMain.handle("jarvis:reminder-settings", () => backendRequest("/api/reminders/settings"));
ipcMain.handle("jarvis:update-reminder-settings", (_event, enabled) => backendRequest(
  "/api/reminders/settings",
  { method: "PUT", body: JSON.stringify({ enabled }) },
));
ipcMain.handle("jarvis:timetable-previews", () => backendRequest("/api/timetable/preview"));
ipcMain.handle("jarvis:timetables", () => backendRequest("/api/timetable"));
ipcMain.handle("jarvis:import-timetable", async (_event, bytes, filename, title, timezone) => {
  const form = new FormData();
  form.append("file", new Blob([bytes]), filename);
  form.append("title", title);
  form.append("timezone_name", timezone);
  return backendRequest("/api/timetable/import", { method: "POST", body: form });
});
ipcMain.handle("jarvis:update-timetable-preview", (_event, id, preview) => backendRequest(`/api/timetable/preview/${encodeURIComponent(id)}`, {
  method: "PUT",
  body: JSON.stringify(preview),
}));
ipcMain.handle("jarvis:confirm-timetable", (_event, id, replaceImportId) => backendRequest(`/api/timetable/confirm/${encodeURIComponent(id)}`, {
  method: "POST",
  body: JSON.stringify({ replace_import_id: replaceImportId || null }),
}));
ipcMain.handle("jarvis:archive-timetable", (_event, id) => backendRequest(`/api/timetable/${encodeURIComponent(id)}`, {
  method: "DELETE",
}));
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
  if (reminderPollTimer) clearInterval(reminderPollTimer);
  if (backendProcess && !backendProcess.killed) backendProcess.kill();
});

app.on("window-all-closed", (event) => {
  // Keep the companion alive while the app process is running on Windows.
  // A proper tray + quit action will be added in a later milestone.
  if (process.platform !== "darwin") return;
});
