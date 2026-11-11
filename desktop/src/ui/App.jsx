import React, { useEffect, useState } from "react";
import { Activity, Brain, Command, History, Mic, Settings, Shield, Sparkles, Wrench, Trash2, Pencil } from "lucide-react";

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
      <form className="composer" onSubmit={sendMessage}><input value={message} onChange={(event) => setMessage(event.target.value)} placeholder="Message JARVIS..." /><button type="submit" disabled={!message.trim() || sending}>{sending ? "..." : "Send"}</button></form>
    </div>
    {confirmation && <div className="confirmation-card"><b>Approval required</b><p>JARVIS wants to use <strong>{confirmation.tool}</strong> with:</p><pre>{JSON.stringify(confirmation.arguments, null, 2)}</pre>
      <button type="button" onClick={async () => { await window.jarvis?.resolveApproval(confirmation.id, false); setConfirmation(null); refresh(); }}>Reject</button>
      <button type="button" onClick={async () => { const result = await window.jarvis?.resolveApproval(confirmation.id, true); setMessages((current) => [...current, { role: "assistant", content: result.message }]); setConfirmation(null); refresh(); }}>Approve</button>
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
  return <><SectionHeading title="Settings" description="Local assistant configuration." /><div className="settings-card"><label>LLM model<input value={settings.model} readOnly /></label><label>Groq API key<input value={settings.api_key_configured ? "Configured in backend/.env" : "Not configured"} readOnly /></label><label>Approved directories<input value={settings.approved_directories} onChange={(event) => setSettings({...settings, approved_directories: event.target.value})} placeholder="C:\Users\you\Documents;C:\Users\you\Projects" /></label><div className="settings-row"><span>Wake word<small>{settings.wake_word}</small></span><span>Microphone<small>{settings.microphone}</small></span></div><button className="small-button primary" onClick={async () => { const updated = await window.jarvis?.updateSettings({ approved_directories: settings.approved_directories }); setSettings(updated); setSaved(true); setTimeout(() => setSaved(false), 2000); }}>{saved ? "Saved" : "Save settings"}</button></div></>;
}
