const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const source = fs.readFileSync(path.join(__dirname, "main.cjs"), "utf8");
assert.ok(source.includes('window.loadURL(`http://127.0.0.1:5173/${hash ? `#${hash}` : ""}`)'));
assert.ok(source.includes('ipcMain.on("jarvis:companion-popover"'));

const handlers = [
  "jarvis:project-summary",
  "jarvis:create-event",
  "jarvis:update-event",
  "jarvis:update-event-exception",
  "jarvis:delete-event-exception",
  "jarvis:voice-chat",
  "jarvis:voice-session",
  "jarvis:voice-cancel",
  "jarvis:voice-speak",
  "jarvis:voice-settings",
  "jarvis:update-voice-settings",
  "jarvis:microphones",
];

for (const name of handlers) {
  const occurrences = source.split(`ipcMain.handle("${name}"`).length - 1;
  assert.equal(occurrences, 1, `${name} must be registered exactly once`);
  const registration = source.indexOf(`ipcMain.handle("${name}"`);
  const chatHandler = source.indexOf('ipcMain.handle("jarvis:chat"');
  assert.ok(registration > chatHandler, `${name} should be in the top-level IPC section`);
}

const chatHandlerBody = source.slice(
  source.indexOf('ipcMain.handle("jarvis:chat"'),
  source.indexOf("async function backendRequest"),
);
for (const name of handlers) {
  assert.equal(chatHandlerBody.includes(`ipcMain.handle("${name}"`), false);
}

console.log("Electron IPC registration checks passed.");
