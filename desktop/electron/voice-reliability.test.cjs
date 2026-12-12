const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const utilitySource = fs.readFileSync(path.join(__dirname, "..", "src", "ui", "voice-utils.js"), "utf8");
assert.ok(utilitySource.includes("export function shouldStartRecording"));
assert.ok(utilitySource.includes("export function approvalOutcomeMessage"));
assert.ok(utilitySource.includes("Nothing was executed."));

const appSource = fs.readFileSync(path.join(__dirname, "..", "src", "ui", "App.jsx"), "utf8");
assert.ok(appSource.includes("confirmationVoiceRef.current = pendingApprovals.length > 0"));
assert.ok(appSource.includes("setApprovalQueue(pendingApprovals.slice(1))"));
assert.ok(appSource.includes("await speakResponse(result.message)"));
assert.ok(appSource.includes("The requested action was rejected. Nothing was executed."));
assert.ok(appSource.includes("The approval request expired. Nothing was executed."));
assert.ok(appSource.includes("initializationTokenRef.current"));
assert.ok(appSource.includes("cancelVoiceSession"));

console.log("Voice approval and push-to-talk reliability checks passed.");
