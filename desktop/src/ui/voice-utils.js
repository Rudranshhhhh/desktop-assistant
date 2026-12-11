export function voiceEnabled(settings) {
  return Boolean(settings && settings.voice && settings.voice.output_enabled);
}

export function approvalOutcomeMessage(status) {
  if (status === "rejected") return "The requested action was rejected. Nothing was executed.";
  if (status === "expired") return "The approval request expired. Nothing was executed.";
  if (status === "failed") return "The approved action could not be completed.";
  if (status === "approved") return "The approved action was completed.";
  return "The approval status could not be determined.";
}

export function shouldStartRecording({ recording, sending, speaking, initializationActive, inputEnabled }) {
  return !recording && !sending && !speaking && !initializationActive && inputEnabled;
}
