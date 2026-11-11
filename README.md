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
- A Groq API key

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
# Edit backend/.env and set GROQ_API_KEY. Optionally set GROQ_MODEL.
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

The app launches the main dashboard and a separate floating companion window.
The global shortcut is `Ctrl+Shift+Space` to show/hide the companion.

The Chat composer sends conversation context to `POST /api/chat`. The API key is
read only by the Python backend and is never included in the Electron renderer.
The default model is `openai/gpt-oss-120b`; set `GROQ_MODEL` if your Groq
account uses another currently supported chat model.

For file tools, configure approved directories as a semicolon-separated list:

```env
JARVIS_APPROVED_DIRS=C:\Users\you\Documents;C:\Users\you\Projects
```

The current agent registry includes approved application/website launchers,
system information, resource usage, battery, date/time, directory listing, and
file-name search. File tools never access paths outside `JARVIS_APPROVED_DIRS`.
The orchestrator limits tool iterations and validates every tool argument with
Pydantic. It never executes model-generated shell commands.

The dashboard navigation is functional: Chat supports persisted conversation
history with new/rename/delete controls; Memory supports search, edit, and
delete; Skills supports enabling/disabling registered tools; Activity shows
persisted tool results; and Settings shows the configured model/API-key state
and saves approved directories. Wake-word and microphone controls remain
placeholders until voice work begins.

## Persistence and document intelligence

The backend creates `backend/data/jarvis.sqlite3` automatically. It stores
conversations, messages, tool activity, pending approvals, and explicitly saved
memories. Conversation and memory APIs are available through the local FastAPI
service and the desktop dashboard.

Set approved document/file directories in `backend/.env`:

```env
JARVIS_APPROVED_DIRS=C:\Users\you\Documents;C:\Users\you\Projects
```

Supported document formats are TXT, PDF, Markdown, JSON, Python, and
JavaScript. Documents are read only from approved directories and are chunked
before being provided to the model.

Pending moderate/sensitive actions expire and must be approved through the
backend approval endpoint. A claimed approval can execute only once.

The backend exposes `/api/state` for the dashboard and floating companion.
States include `IDLE`, `THINKING`, `EXECUTING`, `AWAITING_CONFIRMATION`,
`SPEAKING`, and `ERROR`. The companion polls this shared backend state and
changes its existing logo animation without creating a second assistant engine.

When launched through Electron, the desktop app checks the backend health first
and starts `backend/.venv/Scripts/python.exe` automatically when needed. A
JARVIS tray menu provides `Open JARVIS` and `Quit`; quitting stops the backend
process started by that Electron instance.

## Future milestones

1. Add real-time companion state synchronization.
2. Add backend lifecycle management and system tray integration.
3. Add local wake-word detection using openWakeWord.
4. Add speech capture, transcription and TTS.

## Safety defaults

- Never execute model-generated shell commands directly.
- Tools must be registered Python functions with validated arguments.
- File access should be limited to user-approved directories.
- Require confirmation for destructive, privileged or externally visible actions.
- Keep API keys in `backend/.env`, never in the React bundle.
