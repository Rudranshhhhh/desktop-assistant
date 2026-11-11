# JARVIS

A Windows-first personal desktop AI assistant.

## Architecture

- `desktop/`: Electron + React dashboard and floating companion window.
- `backend/`: FastAPI service for AI orchestration, wake-word detection, memory and tools.
- The floating companion and dashboard share the same backend.
- Wake-word detection is intended to run locally; Groq is called only after activation.

## Prerequisites

- Windows 10/11
- Python 3.11+
- Node.js 20 LTS+
- npm
- A Groq API key (optional for the initial health-check scaffold)

## Day 1 setup

### 1. Backend

Open PowerShell in the repository root:

```powershell
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload --host 127.0.0.1 --port 8765
```

Check `http://127.0.0.1:8765/health`.

### 2. Desktop app

Open a second PowerShell window:

```powershell
cd desktop
npm install
npm run dev
```

The starter launches the main dashboard and a separate floating companion window.
The global shortcut is `Ctrl+Shift+Space` to show/hide the companion.

## Next implementation milestones

1. Add the Groq client and tool-calling loop.
2. Add local wake-word detection using openWakeWord.
3. Add speech capture, transcription and TTS.
4. Implement allow-listed Windows tools (open app, open URL, search approved folders).
5. Add SQLite conversation and explicit memory storage.
6. Add permission prompts, logs, packaging and Windows startup.

## Safety defaults

- Never execute model-generated shell commands directly.
- Tools must be registered Python functions with validated arguments.
- File access should be limited to user-approved directories.
- Require confirmation for destructive, privileged or externally visible actions.
- Keep API keys in `backend/.env`, never in the React bundle.
