import React, { useState } from "react";
import { Sparkles } from "lucide-react";

export default function Companion() {
  const [open, setOpen] = useState(false);

  return (
    <div className="companion-root">
      {open && <div className="companion-popover">
        <b>JARVIS</b>
        <p>I'm here. Wake-word detection will be connected in a later milestone.</p>
        <small>Backend and voice engine are being configured.</small>
      </div>}
      <button className="companion-button" onClick={() => setOpen(!open)} aria-label="Open JARVIS companion">
        <span className="companion-ring ring-one"/><span className="companion-ring ring-two"/>
        <span className="companion-core"><Sparkles size={25}/></span>
      </button>
    </div>
  );
}
