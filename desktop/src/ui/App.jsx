import React, { useEffect, useRef, useState } from "react";
import { Activity, Brain, Command, History, Mic, Settings, Shield, Sparkles, Wrench, Trash2, Pencil, Square, Volume2 } from "lucide-react";
import { shouldStartRecording } from "./voice-utils.js";

const nav = [
  ["Overview", Activity],
  ["Chat", Sparkles],
  ["Memory", Brain],
  ["Skills", Wrench],
  ["Activity", History],
  ["Settings", Settings],
];

function SectionHeading({ title, description, action }) {
  return <section className="section-heading"><div><h3>{title}</h3><p>{description}</p></div>{action}</section>;
}

export default function App() {
  const [backend, setBackend] = useState("Checking...");
  const [activePage, setActivePage] = useState("Overview");
  const [assistantState, setAssistantState] = useState("IDLE");
  const [message, setMessage] = useState("");
  const [messages, setMessages] = useState([]);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [activity, setActivity] = useState([]);
  const [confirmation, setConfirmation] = useState(null);
  const [conversationId, setConversationId] = useState(null);
  const [conversations, setConversations] = useState([]);
  const [memories, setMemories] = useState([]);
  const [skills, setSkills] = useState([]);
  const [settings, setSettings] = useState(null);
  const [memoryQuery, setMemoryQuery] = useState("");
  const [editingMemory, setEditingMemory] = useState(null);
  const [settingsSaved, setSettingsSaved] = useState(false);
  const [approvalBusy, setApprovalBusy] = useState(false);
  const [approvalRemaining, setApprovalRemaining] = useState(null);
  const [recording, setRecording] = useState(false);
  const [recordingElapsed, setRecordingElapsed] = useState(0);
  const [voiceError, setVoiceError] = useState("");
  const [speaking, setSpeaking] = useState(false);
  const recorderRef = useRef(null);
  const streamRef = useRef(null);
  const voiceSessionRef = useRef(null);
  const cancelledRecordingRef = useRef(false);
  const recordingStartedRef = useRef(0);
  const audioRef = useRef(null);
  const audioUrlRef = useRef(null);
  const playbackRef = useRef(null);
  const initializationTokenRef = useRef(0);
  const initializingRef = useRef(false);
  const pushToTalkActiveRef = useRef(false);
  const confirmationVoiceRef = useRef(false);

  const refresh = () => {
    window.jarvis?.conversations().then(setConversations).catch(() => {});
    window.jarvis?.memories().then(setMemories).catch(() => {});
    window.jarvis?.activity().then((items) => setActivity(items.map((item) => ({
      tool: item.tool, call_id: item.call_id, result: JSON.parse(item.result), timestamp: item.created_at,
    })))).catch(() => {});
    window.jarvis?.skills().then(setSkills).catch(() => {});
  };

  useEffect(() => {
    window.jarvis?.backendHealth()
      .then((result) => setBackend(result.status === "ok" ? "Connected" : "Offline"))
      .catch(() => setBackend("Offline"));
    refresh();
    window.jarvis?.settings().then(setSettings).catch(() => {});
    const timer = setInterval(() => {
      window.jarvis?.assistantState().then((result) => setAssistantState(result.state)).catch(() => {});
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    const unsubscribe = window.jarvis?.onPushToTalk?.(({ active }) => {
      pushToTalkActiveRef.current = active;
      if (active) void startRecording();
      else void stopRecording();
    });
    return () => unsubscribe?.();
  }, [recording, sending, speaking, settings, messages, conversationId]);

  useEffect(() => {
    if (!recording) {
      setRecordingElapsed(0);
      return undefined;
    }
    const timer = setInterval(() => {
      const elapsed = Math.floor((Date.now() - recordingStartedRef.current) / 1000);
      setRecordingElapsed(elapsed);
      const maximum = settings?.voice?.max_recording_seconds || 60;
      if (elapsed >= maximum) stopRecording();
    }, 250);
    return () => clearInterval(timer);
  }, [recording, settings]);

  useEffect(() => {
    if (!confirmation?.expires_at) {
      setApprovalRemaining(null);
      return undefined;
    }
    let expiredNotified = false;
    const update = () => {
      const remaining = Math.max(0, Math.ceil((Date.parse(confirmation.expires_at) - Date.now()) / 1000));
      setApprovalRemaining(remaining);
      if (remaining === 0 && !expiredNotified) {
        expiredNotified = true;
        setConfirmation(null);
        if (confirmationVoiceRef.current) {
          void speakResponse("The approval request expired. Nothing was executed.");
        }
        confirmationVoiceRef.current = false;
      }
    };
    update();
    const timer = setInterval(update, 1000);
    return () => clearInterval(timer);
  }, [confirmation]);

  const loadConversation = async (id) => {
    const loaded = await window.jarvis?.conversation(id);
    if (!loaded) return;
    setConversationId(loaded.id);
    setMessages(loaded.messages.filter((item) => item.role !== "tool").map((item) => ({ role: item.role, content: item.content })));
    setActivePage("Chat");
  };

  const sendMessage = async (event) => {
    event.preventDefault();
    const content = message.trim();
    if (!content || sending) return;
    const nextMessages = [...messages, { role: "user", content }];
    setMessages(nextMessages);
    setMessage("");
    setError("");
    setSending(true);
    try {
      const result = await window.jarvis?.chat(nextMessages, conversationId) ?? { error: "Desktop bridge unavailable." };
      if (result.error) throw new Error(result.error);
      setMessages([...nextMessages, { role: "assistant", content: result.message }]);
      setConfirmation(result.confirmation_required || null);
      if (result.conversation_id) {
        setConversationId(result.conversation_id);
        refresh();
      }
      if (result.events?.length) refresh();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to send message.");
    } finally {
      setSending(false);
    }
  };

  const approveVoiceOrTextAction = async () => {
    if (!confirmation || approvalBusy) return;
    setApprovalBusy(true);
    try {
      const result = await window.jarvis?.resolveApproval(confirmation.id, true);
      if (result?.error) throw new Error(result.error);
      setMessages((current) => [...current, { role: "assistant", content: result.message }]);
      setConfirmation(null);
      refresh();
      if (confirmationVoiceRef.current) {
        await speakResponse(result.message);
      }
      confirmationVoiceRef.current = false;
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to approve the action.");
    } finally {
      setApprovalBusy(false);
    }
  };

  const rejectVoiceOrTextAction = async () => {
    if (!confirmation || approvalBusy) return;
    setApprovalBusy(true);
    try {
      await window.jarvis?.resolveApproval(confirmation.id, false);
      setConfirmation(null);
      if (confirmationVoiceRef.current) {
        await speakResponse("The requested action was rejected. Nothing was executed.");
      }
      confirmationVoiceRef.current = false;
      refresh();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to reject the action.");
    } finally {
      setApprovalBusy(false);
    }
  };

  const stopSpeaking = () => {
    audioRef.current?.pause();
    if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
    if (playbackRef.current) {
      window.jarvis?.cancelPlayback(playbackRef.current).catch(() => {});
    }
    audioRef.current = null;
    audioUrlRef.current = null;
    playbackRef.current = null;
    setSpeaking(false);
  };

  const speakResponse = async (text) => {
    if (!settings?.voice?.output_enabled) return;
    stopSpeaking();
    setSpeaking(true);
    try {
      const result = await window.jarvis?.speak(text);
      if (!result?.audio_base64) throw new Error("Voice output returned no audio.");
      const bytes = Uint8Array.from(atob(result.audio_base64), (character) => character.charCodeAt(0));
      const playback = await window.jarvis?.startPlayback();
      if (!playback?.playback_id) throw new Error("Unable to start voice playback.");
      const url = URL.createObjectURL(new Blob([bytes], { type: result.content_type }));
      const audio = new Audio(url);
      playbackRef.current = playback.playback_id;
      audioUrlRef.current = url;
      audioRef.current = audio;
      audio.onended = async () => {
        await window.jarvis?.completePlayback(playback.playback_id).catch(() => {});
        URL.revokeObjectURL(url);
        playbackRef.current = null;
        audioUrlRef.current = null;
        setSpeaking(false);
      };
      await audio.play();
    } catch (requestError) {
      if (playbackRef.current) await window.jarvis?.cancelPlayback(playbackRef.current).catch(() => {});
      if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
      playbackRef.current = null;
      audioUrlRef.current = null;
      setVoiceError(requestError instanceof Error ? requestError.message : "Unable to play voice output.");
      setSpeaking(false);
    }
  };

  const startRecording = async () => {
    if (!shouldStartRecording({
      recording,
      sending,
      speaking,
      initializationActive: initializingRef.current,
      inputEnabled: !settings?.voice || Boolean(settings.voice.input_enabled),
    })) return;
    const token = ++initializationTokenRef.current;
    initializingRef.current = true;
    pushToTalkActiveRef.current = true;
    setVoiceError("");
    cancelledRecordingRef.current = false;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: settings?.voice?.microphone_id ? { deviceId: { exact: settings.voice.microphone_id } } : true,
      });
      if (token !== initializationTokenRef.current || !pushToTalkActiveRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        initializingRef.current = false;
        setRecording(false);
        return;
      }
      const session = await window.jarvis?.voiceSession();
      if (token !== initializationTokenRef.current || !pushToTalkActiveRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        if (session?.session_id) await window.jarvis?.cancelVoiceSession(session.session_id).catch(() => {});
        initializingRef.current = false;
        setRecording(false);
        return;
      }
      if (!session?.session_id) throw new Error(session?.error || "Unable to start a voice session.");
      const recorder = new MediaRecorder(stream);
      const chunks = [];
      recorder.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
      recorder.onstop = async () => {
        stream.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
        const cancelled = cancelledRecordingRef.current;
        cancelledRecordingRef.current = false;
        if (cancelled) return;
        try {
          const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
          const bytes = new Uint8Array(await blob.arrayBuffer());
          const result = await window.jarvis?.voiceChat(bytes, blob.type, conversationId, session.session_id);
          if (result?.error) throw new Error(result.error);
          const nextMessages = [...messages, { role: "user", content: result.transcription }];
          setMessages([...nextMessages, { role: "assistant", content: result.message }]);
          confirmationVoiceRef.current = Boolean(result.confirmation_required);
          setConfirmation(result.confirmation_required || null);
          if (result.conversation_id) {
            setConversationId(result.conversation_id);
            refresh();
          }
          if (!result.confirmation_required) await speakResponse(result.message);
        } catch (requestError) {
          setVoiceError(requestError instanceof Error ? requestError.message : "Unable to process voice input.");
        } finally {
          voiceSessionRef.current = null;
          pushToTalkActiveRef.current = false;
          initializingRef.current = false;
          setRecording(false);
        }
      };
      recorderRef.current = recorder;
      streamRef.current = stream;
      voiceSessionRef.current = session.session_id;
      recordingStartedRef.current = Date.now();
      setRecording(true);
      initializingRef.current = false;
      recorder.start();
    } catch (requestError) {
      if (initializationTokenRef.current !== token) {
        streamRef.current?.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
        initializingRef.current = false;
        pushToTalkActiveRef.current = false;
        setRecording(false);
        return;
      }
      streamRef.current?.getTracks().forEach((track) => track.stop());
      const sessionId = voiceSessionRef.current;
      if (sessionId) await window.jarvis?.cancelVoiceSession(sessionId).catch(() => {});
      voiceSessionRef.current = null;
      recorderRef.current = null;
      initializingRef.current = false;
      pushToTalkActiveRef.current = false;
      setRecording(false);
      setVoiceError(requestError instanceof Error ? requestError.message : "Microphone permission was denied.");
    }
  };

  const stopRecording = () => {
    if (initializingRef.current) {
      initializationTokenRef.current += 1;
      initializingRef.current = false;
      pushToTalkActiveRef.current = false;
      streamRef.current?.getTracks().forEach((track) => track.stop());
      const sessionId = voiceSessionRef.current;
      if (sessionId) void window.jarvis?.cancelVoiceSession(sessionId).catch(() => {});
      voiceSessionRef.current = null;
      streamRef.current = null;
      recorderRef.current = null;
      setRecording(false);
      return;
    }
    if (recorderRef.current && recorderRef.current.state !== "inactive") {
      recorderRef.current.stop();
      recorderRef.current = null;
    }
    pushToTalkActiveRef.current = false;
    setRecording(false);
  };

  const cancelRecording = async () => {
    initializationTokenRef.current += 1;
    initializingRef.current = false;
    pushToTalkActiveRef.current = false;
    const sessionId = voiceSessionRef.current;
    cancelledRecordingRef.current = true;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    if (sessionId) await window.jarvis?.cancelVoiceSession(sessionId).catch(() => {});
    if (recorderRef.current && recorderRef.current.state !== "inactive") recorderRef.current.stop();
    recorderRef.current = null;
    streamRef.current = null;
    voiceSessionRef.current = null;
    setRecording(false);
  };

  const overview = <><section className="welcome-card"><div className="welcome-glow"/><div className="welcome-copy">
    <span className="eyebrow">YOUR DESKTOP COMPANION</span><h2>How can I help you today?</h2>
    <p>Chat, manage explicit memories, configure skills, and review JARVIS activity from one local workspace.</p>
  </div><div className="large-mark"><Sparkles size={42}/></div></section>
  <SectionHeading title="Quick actions" description="Common things you can ask JARVIS to do." />
  <div className="quick-grid">
    <button className="quick-card" onClick={() => setActivePage("Chat")}><Mic/><b>Start chat</b><span>Talk to your assistant</span></button>
    <button className="quick-card" onClick={() => setActivePage("Skills")}><Wrench/><b>Manage skills</b><span>Enable or disable tools</span></button>
    <button className="quick-card" onClick={() => setActivePage("Memory")}><Brain/><b>Review memory</b><span>Manage saved context</span></button>
  </div></>;

  const chat = <><SectionHeading title="Chat with JARVIS" description="Conversation is processed by your local backend." />
    <div className="chat-box">{messages.length === 0 && <div className="assistant-message"><div className="tiny-mark"><Sparkles size={15}/></div><div><b>JARVIS</b><p>Systems initialized. How can I help?</p></div></div>}
      {messages.map((item, index) => <div className={`chat-message ${item.role}`} key={`${item.role}-${index}`}><b>{item.role === "user" ? "YOU" : "JARVIS"}</b><p>{item.content}</p></div>)}
      {sending && <div className="chat-message assistant"><b>JARVIS</b><p className="muted">Thinking...</p></div>}
      {error && <div className="chat-error">{error}</div>}
      {voiceError && <div className="chat-error">{voiceError}</div>}
      <form className="composer" onSubmit={sendMessage}><button type="button" className={`voice-button ${recording ? "active" : ""}`} onClick={recording ? stopRecording : startRecording} title={recording ? "Stop recording and submit" : "Start voice input"} disabled={sending || speaking}>{recording ? <Square size={14}/> : <Mic size={14}/>}</button>{recording && <button type="button" className="voice-button active" onClick={cancelRecording} title="Cancel recording">×</button>}<input value={message} onChange={(event) => setMessage(event.target.value)} placeholder={recording ? `Listening... ${recordingElapsed}s` : "Message JARVIS..."} /><button type="submit" disabled={!message.trim() || sending}>{sending ? "..." : "Send"}</button>{speaking && <button type="button" className="voice-button active" onClick={stopSpeaking} title="Stop speaking"><Volume2 size={14}/></button>}</form>
    </div>
    {confirmation && <div className="confirmation-card"><b>Approval required</b><p>JARVIS wants to use <strong>{confirmation.tool}</strong> with:</p><pre>{JSON.stringify(confirmation.arguments, null, 2)}</pre><small>Expires in {approvalRemaining ?? "..."} seconds</small>
      <button type="button" disabled={approvalBusy} onClick={rejectVoiceOrTextAction}>Reject</button>
      <button type="button" disabled={approvalBusy} onClick={approveVoiceOrTextAction}>{approvalBusy ? "Processing..." : "Approve"}</button>
    </div>}
    <SectionHeading title="Saved conversations" description="Conversation history persists locally." action={<button className="small-button" onClick={async () => { const created = await window.jarvis?.createConversation?.(); if (created) { setConversationId(created.id); setMessages([]); refresh(); } }}>New</button>} />
    <div className="activity-list">{conversations.map((conversation) => <div className="history-row" key={conversation.id}><button className="history-item" onClick={() => loadConversation(conversation.id)}>{conversation.title}</button><button className="icon-button" title="Rename" onClick={async () => { const title = window.prompt("Conversation name", conversation.title); if (title) { await window.jarvis?.renameConversation(conversation.id, title); refresh(); } }}><Pencil size={13}/></button><button className="icon-button danger" title="Delete" onClick={async () => { if (window.confirm("Delete this conversation?")) { await window.jarvis?.deleteConversation(conversation.id); if (conversation.id === conversationId) { setConversationId(null); setMessages([]); } refresh(); } }}><Trash2 size={13}/></button></div>)}{conversations.length === 0 && <span className="muted">No saved conversations yet.</span>}</div>
  </>;

  const filteredMemories = memories.filter((memory) => `${memory.key} ${memory.content} ${memory.category}`.toLowerCase().includes(memoryQuery.toLowerCase()));
  const memory = <><SectionHeading title="Memory" description="Only information explicitly saved by you is retained." /><div className="toolbar"><input value={memoryQuery} onChange={(event) => setMemoryQuery(event.target.value)} placeholder="Search memories..." /></div><div className="memory-grid">{filteredMemories.map((item) => <div className="memory-card" key={item.id}><div><b>{item.key}</b><small>{item.category}</small></div><p>{item.content}</p><div><button className="icon-button" onClick={() => setEditingMemory(item)}><Pencil size={13}/> Edit</button><button className="icon-button danger" onClick={async () => { await window.jarvis?.deleteMemory(item.id); refresh(); }}><Trash2 size={13}/> Delete</button></div></div>)}{filteredMemories.length === 0 && <span className="muted">No matching memories.</span>}</div>{editingMemory && <MemoryEditor memory={editingMemory} onClose={() => setEditingMemory(null)} onSaved={() => { setEditingMemory(null); refresh(); }} />}</>;

  const skillsPage = <><SectionHeading title="Skills" description="Control which registered tools JARVIS may use." /><div className="skill-list">{skills.map((skill) => <div className="skill-row" key={skill.name}><div><b>{skill.name}</b><small>{skill.description} · {skill.permission}</small></div><button className={`toggle ${skill.enabled ? "on" : ""}`} onClick={async () => { await window.jarvis?.updateSkill(skill.name, !skill.enabled); refresh(); }}>{skill.enabled ? "Enabled" : "Disabled"}</button></div>)}</div></>;
  const activityPage = <><SectionHeading title="Activity" description="Persisted tool execution history." /><div className="activity-list">{activity.map((event, index) => <div className="activity-item" key={`${event.call_id}-${index}`}><span className={`dot ${event.result?.success ? "online" : ""}`}/><span><b>{event.tool}</b><small>{event.result?.success ? "Completed" : event.result?.error || "Failed"} · {event.timestamp}</small></span></div>)}{activity.length === 0 && <span className="muted">No activity yet.</span>}</div></>;
  const settingsPage = <SettingsView settings={settings} setSettings={setSettings} saved={settingsSaved} setSaved={setSettingsSaved} />;

  return <div className="app-shell"><aside className="sidebar"><div className="brand"><div className="brand-mark"><Sparkles size={19}/></div><div><b>JARVIS</b><small>PERSONAL AI</small></div></div><div className="nav-label">WORKSPACE</div>{nav.map(([label, Icon]) => <button className={`nav-item ${activePage === label ? "active" : ""}`} key={label} onClick={() => setActivePage(label)}><Icon size={17}/><span>{label}</span></button>)}<div className="sidebar-bottom"><div className="connection"><span className={`dot ${backend === "Connected" ? "online" : ""}`}/><span>Backend {backend}</span></div><div className="shortcut"><Command size={13}/> Ctrl + Shift + Space <span>Companion</span></div></div></aside>
    <main className="main"><header className="topbar"><div><span className="eyebrow">PERSONAL WORKSPACE</span><h1>{activePage}</h1></div><div className="profile-chip"><span className="status-pulse"/>{assistantState}</div></header>{activePage === "Overview" && overview}{activePage === "Chat" && chat}{activePage === "Memory" && memory}{activePage === "Skills" && skillsPage}{activePage === "Activity" && activityPage}{activePage === "Settings" && settingsPage}<footer><Shield size={14}/> Local-first architecture · Actions require permissions</footer></main></div>;
}

function MemoryEditor({ memory, onClose, onSaved }) {
  const [form, setForm] = useState({ category: memory.category, key: memory.key, content: memory.content });
  return <div className="modal-backdrop"><form className="modal-card" onSubmit={async (event) => { event.preventDefault(); await window.jarvis?.updateMemory(memory.id, form); onSaved(); }}><h3>Edit memory</h3><input value={form.category} onChange={(event) => setForm({...form, category: event.target.value})} placeholder="Category" /><input value={form.key} onChange={(event) => setForm({...form, key: event.target.value})} placeholder="Key" /><textarea value={form.content} onChange={(event) => setForm({...form, content: event.target.value})} /><div><button type="button" className="small-button" onClick={onClose}>Cancel</button><button className="small-button primary">Save</button></div></form></div>;
}

function SettingsView({ settings, setSettings, saved, setSaved }) {
  if (!settings) return <p className="muted">Loading settings...</p>;
  const [voice, setVoice] = useState(settings.voice);
  const [microphones, setMicrophones] = useState([]);
  useEffect(() => {
    setVoice(settings.voice);
    window.jarvis?.microphones().then(setMicrophones).catch(() => {});
  }, [settings]);
  const updateVoice = (key, value) => setVoice((current) => ({ ...current, [key]: value }));
  const save = async () => {
    const [updated, voiceSettings] = await Promise.all([
      window.jarvis?.updateSettings({ approved_directories: settings.approved_directories }),
      window.jarvis?.updateVoiceSettings(voice),
    ]);
    setSettings({ ...updated, voice: voiceSettings });
    setSaved(true);
    setTimeout(() => setSaved(false), 2000);
  };
  return <><SectionHeading title="Settings" description="Local assistant configuration." /><div className="settings-card"><label>LLM model<input value={settings.model} readOnly /></label><label>Groq API key<input value={settings.api_key_configured ? "Configured in backend/.env" : "Not configured"} readOnly /></label><label>Approved directories<input value={settings.approved_directories} onChange={(event) => setSettings({...settings, approved_directories: event.target.value})} placeholder="C:\Users\you\Documents;C:\Users\you\Projects" /></label><div className="settings-row"><span>Wake word<small>{settings.voice.wake_word_status}</small></span><span>Push-to-talk<small>Ctrl + Shift + M</small></span></div><h3>Voice</h3><label><span>Enable voice input <input type="checkbox" checked={voice.input_enabled} onChange={(event) => updateVoice("input_enabled", event.target.checked)} /></span></label><label><span>Enable voice output <input type="checkbox" checked={voice.output_enabled} onChange={(event) => updateVoice("output_enabled", event.target.checked)} /></span></label><label>Microphone<select value={voice.microphone_id} onChange={(event) => updateVoice("microphone_id", event.target.value)}><option value="">Default microphone</option>{microphones.map((item) => <option value={item.id} key={item.id}>{item.label}</option>)}</select></label><label>Recognition language<input value={voice.language} onChange={(event) => updateVoice("language", event.target.value)} placeholder="Automatic detection" /></label><label>TTS voice<input value={voice.tts_voice} onChange={(event) => updateVoice("tts_voice", event.target.value)} /></label><div className="settings-row"><label>Speech rate<input value={voice.tts_rate} onChange={(event) => updateVoice("tts_rate", event.target.value)} /></label><label>Speech volume<input value={voice.tts_volume} onChange={(event) => updateVoice("tts_volume", event.target.value)} /></label></div><label>Maximum recording seconds<input type="number" min="1" max="300" value={voice.max_recording_seconds} onChange={(event) => updateVoice("max_recording_seconds", Number(event.target.value))} /></label><div className="settings-row"><span>Wake-word detection<small>{voice.wake_word_available ? "Available" : "Unavailable: model required"}</small></span><button className="small-button" type="button" onClick={() => window.jarvis?.speak("Voice output is working.")}>Test voice</button></div><button className="small-button primary" onClick={save}>{saved ? "Saved" : "Save settings"}</button></div></>;
}
