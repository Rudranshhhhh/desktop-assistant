import React, { useEffect, useState } from "react";
import { Sparkles } from "lucide-react";

export default function Companion() {
  const [open, setOpen] = useState(false);
  const [assistantState, setAssistantState] = useState({ state: "IDLE", message: "" });

  useEffect(() => {
    let active = true;
    const refresh = async () => {
      const next = await window.jarvis?.assistantState();
      if (active && next) setAssistantState(next);
    };
    refresh();
    const timer = setInterval(refresh, 800);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    window.jarvis?.setCompanionPopover(open);
  }, [open]);

  return (
    <div className={`companion-root${open ? " companion-open" : ""} companion-${assistantState.state.toLowerCase()}`}>
      {open && <div className="companion-popover">
        <b>JARVIS</b>
        <p>{assistantState.message || "I'm here."}</p>
        <small>{assistantState.state}</small>
      </div>}
      <button className="companion-button" onClick={() => setOpen(!open)} aria-label="Open JARVIS companion">
        <span className="companion-ring ring-one"/><span className="companion-ring ring-two"/>
        <span className="companion-core"><Sparkles size={25}/></span>
      </button>
    </div>
  );
}
