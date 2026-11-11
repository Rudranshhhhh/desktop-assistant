import React, { useEffect, useState } from "react";
import { Activity, Brain, Command, History, Mic, Settings, Shield, Sparkles, Wrench } from "lucide-react";

const nav = [
  ["Overview", Activity],
  ["Chat", Sparkles],
  ["Memory", Brain],
  ["Skills", Wrench],
  ["Activity", History],
  ["Settings", Settings],
];

export default function App() {
  const [backend, setBackend] = useState("Checking...");
  const [message, setMessage] = useState("");

  useEffect(() => {
    window.jarvis?.backendHealth()
      .then((result) => setBackend(result.status === "ok" ? "Connected" : "Offline"))
      .catch(() => setBackend("Offline"));
  }, []);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-mark"><Sparkles size={19}/></div><div><b>JARVIS</b><small>PERSONAL AI</small></div></div>
        <div className="nav-label">WORKSPACE</div>
        {nav.map(([label, Icon], index) => (
          <button className={`nav-item ${index === 0 ? "active" : ""}`} key={label}>
            <Icon size={17}/><span>{label}</span>
          </button>
        ))}
        <div className="sidebar-bottom">
          <div className="connection"><span className={`dot ${backend === "Connected" ? "online" : ""}`}/><span>Backend {backend}</span></div>
          <div className="shortcut"><Command size={13}/> Ctrl + Shift + Space <span>Companion</span></div>
        </div>
      </aside>

      <main className="main">
        <header className="topbar"><div><span className="eyebrow">PERSONAL WORKSPACE</span><h1>Good day.</h1></div><div className="profile-chip"><span className="status-pulse"/> Local assistant</div></header>
        <section className="welcome-card">
          <div className="welcome-glow"/>
          <div className="welcome-copy">
            <span className="eyebrow">YOUR DESKTOP COMPANION</span>
            <h2>How can I help you today?</h2>
            <p>Your JARVIS workspace is ready. The AI engine, voice pipeline and skills will be connected in the next setup milestones.</p>
          </div>
          <div className="large-mark"><Sparkles size={42}/></div>
        </section>

        <section className="section-heading"><div><h3>Quick actions</h3><p>Common things you can ask JARVIS to do.</p></div></section>
        <div className="quick-grid">
          <div className="quick-card"><Mic/><b>Start voice chat</b><span>Talk to your assistant</span></div>
          <div className="quick-card"><Wrench/><b>Manage skills</b><span>Configure desktop tools</span></div>
          <div className="quick-card"><Brain/><b>Review memory</b><span>Manage saved context</span></div>
        </div>

        <section className="section-heading"><div><h3>Chat with JARVIS</h3><p>Chat UI placeholder — Groq integration comes next.</p></div></section>
        <div className="chat-box">
          <div className="assistant-message"><div className="tiny-mark"><Sparkles size={15}/></div><div><b>JARVIS</b><p>Systems initialized. I'm ready for the next stage of configuration.</p></div></div>
          <form className="composer" onSubmit={(e) => { e.preventDefault(); setMessage(""); }}>
            <input value={message} onChange={(e) => setMessage(e.target.value)} placeholder="Message JARVIS..." />
            <button type="submit" disabled={!message.trim()}>Send</button>
          </form>
        </div>
        <footer><Shield size={14}/> Local-first architecture · Actions will require permissions</footer>
      </main>
    </div>
  );
}
