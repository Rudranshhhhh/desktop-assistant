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
and saves approved directories. Microphone controls are available in Chat and
voice configuration is available in Settings; wake-word activation remains
unavailable until a validated local model is installed.

### Voice interaction

Voice input is available from the Chat microphone button or the global
`Ctrl+Shift+M` toggle shortcut. Audio is recorded locally by Electron using the
browser microphone permission, sent only after recording stops to the local
FastAPI backend, and transcribed with Groq Whisper. The recognized text is sent
through the same chat/orchestrator/conversation/approval pipeline as typed
messages. Voice output uses Edge TTS and is played in memory; generated audio
is not persisted.

Install the backend dependencies after pulling the voice changes:

```powershell
cd backend
pip install -r requirements.txt
```

Voice configuration is available under Settings. `GROQ_TRANSCRIPTION_MODEL`,
`VOICE_MAX_RECORDING_SECONDS`, `VOICE_MAX_UPLOAD_BYTES`, `VOICE_LANGUAGE`,
`VOICE_TTS_VOICE`, `VOICE_TTS_RATE`, and `VOICE_TTS_VOLUME` can be set in
`backend/.env`. Voice preferences changed in the UI are stored in SQLite.
Voice input is disabled by default only when explicitly disabled in Settings;
voice output and wake-word detection can be toggled independently.

Wake-word detection is intentionally reported as unavailable. No validated
local model for the exact “Hey JARVIS” phrase is shipped, so the application
does not pretend to provide continuous wake-word activation. This keeps
continuous microphone audio local and avoids uploading audio before an
intentional push-to-talk session.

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
JARVIS tray menu provides `Open JARVIS` and `Quit`; quitting stops only the
backend process started by that Electron instance. Development loads Vite at
`http://127.0.0.1:5173`; production loads the built `dist/index.html` with
`npm run start:production`.

## Future milestones

1. Add local wake-word detection using openWakeWord.
2. Add speech capture, transcription and TTS.

The Electron packaging configuration is present in `desktop/package.json`, but
the Python backend is intentionally not bundled yet. A deployment build must
ship Python, the backend virtual environment/dependencies, and `backend/.env`
through a separate installer or deployment step.

## Safety defaults

- Never execute model-generated shell commands directly.
- Tools must be registered Python functions with validated arguments.
- File access should be limited to user-approved directories.
- Require confirmation for destructive, privileged or externally visible actions.
- Keep API keys in `backend/.env`, never in the React bundle.
