const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("jarvis", {
  backendHealth: () => ipcRenderer.invoke("jarvis:backend-health"),
  assistantState: () => ipcRenderer.invoke("jarvis:state"),
  chat: (messages, conversationId) => ipcRenderer.invoke("jarvis:chat", messages, conversationId),
  conversations: () => ipcRenderer.invoke("jarvis:conversations"),
  createConversation: () => ipcRenderer.invoke("jarvis:create-conversation"),
  conversation: (id) => ipcRenderer.invoke("jarvis:conversation", id),
  memories: () => ipcRenderer.invoke("jarvis:memories"),
  activity: () => ipcRenderer.invoke("jarvis:activity"),
  skills: () => ipcRenderer.invoke("jarvis:skills"),
  settings: () => ipcRenderer.invoke("jarvis:settings"),
  updateSettings: (settings) => ipcRenderer.invoke("jarvis:update-settings", settings),
  updateMemory: (id, memory) => ipcRenderer.invoke("jarvis:update-memory", id, memory),
  deleteMemory: (id) => ipcRenderer.invoke("jarvis:delete-memory", id),
  updateSkill: (name, enabled) => ipcRenderer.invoke("jarvis:update-skill", name, enabled),
  renameConversation: (id, title) => ipcRenderer.invoke("jarvis:rename-conversation", id, title),
  deleteConversation: (id) => ipcRenderer.invoke("jarvis:delete-conversation", id),
  resolveApproval: (id, approved) => ipcRenderer.invoke("jarvis:approval", id, approved),
  voiceChat: (audio, contentType, conversationId, sessionId) => ipcRenderer.invoke("jarvis:voice-chat", audio, contentType, conversationId, sessionId),
  voiceSession: () => ipcRenderer.invoke("jarvis:voice-session"),
  cancelVoiceSession: (id) => ipcRenderer.invoke("jarvis:voice-cancel", id),
  speak: (text) => ipcRenderer.invoke("jarvis:voice-speak", text),
  startPlayback: () => ipcRenderer.invoke("jarvis:voice-playback-start"),
  completePlayback: (id) => ipcRenderer.invoke("jarvis:voice-playback-complete", id),
  cancelPlayback: (id) => ipcRenderer.invoke("jarvis:voice-playback-cancel", id),
  microphones: () => ipcRenderer.invoke("jarvis:microphones"),
  updateVoiceSettings: (settings) => ipcRenderer.invoke("jarvis:update-voice-settings", settings),
  onPushToTalk: (callback) => {
    const listener = (_event, payload) => callback(payload);
    ipcRenderer.on("jarvis:push-to-talk", listener);
    return () => ipcRenderer.removeListener("jarvis:push-to-talk", listener);
  },
});
