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
history with new/rename/delete controls; Memory supports searching, editing,
archiving, deleting, version history, and review of pending suggestions;
Schedule supports task/project management and timetable preview/confirmation;
Skills supports enabling/disabling registered tools; Activity shows persisted
tool results; and Settings includes memory policy and local storage controls.
Microphone controls are available in Chat and voice configuration is available
in Settings; wake-word activation remains unavailable until a validated local
model is installed.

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

## Persistence, memory, and privacy

When `JARVIS_DATA_DIR` is empty, the default data root is
`%LOCALAPPDATA%\JARVIS\data\` on Windows. The encrypted database is
`jarvis.db`; encrypted recovery backups are placed in `backups\`. The random
256-bit database key is protected with Windows DPAPI in
`%LOCALAPPDATA%\JARVIS\keys\database.key.dpapi` and is never sent to the
renderer or Electron IPC.

The backend uses SQLCipher for database-at-rest encryption, versioned schema
migrations, and an integrity-verified encrypted backup before applying schema
upgrades. The original legacy database at `backend\data\jarvis.sqlite3` is
copied and verified before promotion; it is retained rather than deleted.
The current startup migration has only been exercised against synthetic test
databases in this repository session, not the user's real database. Review the
storage status in Settings and verify recovery before manually removing any
legacy plaintext copy.

If migration fails, JARVIS may use a separate ACL-restricted plaintext
fallback and reports that state in Settings. It does not claim that fallback
is encrypted. If an existing encrypted database cannot be unlocked or its
protected key is missing, startup fails with a recovery message rather than
creating an empty database. Recovery backups are encrypted and require the
same Windows account/DPAPI-protected key. Imported timetable files are stored under `data\imports\` with Windows ACL
restrictions, but are not encrypted by SQLCipher. User-created exports and
other document files are outside database encryption. Recovery backups are
SQLCipher-encrypted database copies; they are not a backup of imported source
files.

Memory extraction uses Groq only on the current user message, not the whole
conversation or the full personal database. Validated suggestions are saved
locally; sensitive, uncertain, low-confidence, or conflicting suggestions
wait for review. Automatic memory and the confirmation policy are configurable
in Settings. FTS5 keyword retrieval plus confidence, importance, and recency
ranking provides a small context package to the existing orchestrator. There
is no vector database or cloud synchronization.

The memory dashboard exposes review/edit/archive/delete and version history.
Privacy export returns database records and metadata as JSON; source file
contents are not embedded. Delete-all removes personal memories, tasks,
projects, events, timetable imports and imported timetable files while
preserving conversation history. It cannot remove JSON exports already
downloaded elsewhere, approved source documents, or retained legacy plaintext
database copies; the API reports this limitation.

## Tasks, events, and timetable imports

Projects, tasks, and events are stored in the encrypted SQLite database and
have local API create/read/update/delete foundations. Due-date and event
timestamps require timezones. Timetable imports accept CSV, plain text,
Markdown, and text-based PDF; CSV headers must include `day`, `subject`,
`start_time`, and `end_time`, with optional `room`. Scanned PDFs, images, and
spreadsheets are not supported. Extracted sessions are validated for time
format and overlaps, presented for editing, and saved only after confirmation.
Changed timetables can replace an older import; overlapping schedules are
rejected unless the user selects the timetable to replace. Recurring sessions
are stored as weekly events using the selected IANA timezone.
Explicit chat requests to remember or create an assignment can also produce a
structured task. Weekday deadlines are normalized by the backend using the
desktop's IANA timezone; uncertain task extractions are not saved.

Key local endpoints include:

- `GET/POST/PUT/DELETE /api/memories` and `/api/memories/pending/...`
- `GET/POST/PATCH/DELETE /api/projects`
- `GET/POST/PATCH/DELETE /api/tasks`
- `GET/POST/PATCH/DELETE /api/events`
- `POST /api/timetable/import`, `GET/PUT /api/timetable/preview/{id}`, and
  `POST /api/timetable/confirm/{id}`
- `GET /api/privacy/storage-status`, `GET /api/privacy/export`, and
  `POST /api/privacy/delete-all`

Conversation and memory APIs are available through the local FastAPI service
and the desktop dashboard.

## Life management

The Schedule dashboard and chat/voice assistant use the same encrypted task,
project, event, and timetable records. Registered life-management tools can
create, update, complete, and query tasks; retrieve project progress from
actual task records; query deadlines and upcoming events; create persistent
reminders; and generate daily or weekly plan proposals. Task priority is
ranked deterministically with an explanation based on urgency, importance,
effort, project importance, and blockers.

Availability is calculated from event occurrences, approved planned task
blocks, working hours, recurring breaks, and configured buffers in the
selected IANA timezone. Configure the timezone and work preferences in
Schedule settings; calendar and reminder actions ask for a timezone instead
of silently assuming UTC when no preference is set. Date-only task deadlines
are stored at 11:59 PM local time. A plan remains a proposal until explicitly
approved, and approval rechecks its conflicts before reserving time.

Reminders persist in SQLCipher and are scheduled by the backend with bounded
waits. Electron claims due deliveries, displays desktop notifications, and
acknowledges them; `/health` reports whether reminders are enabled, pending,
and whether the backend scheduler is running. Notifications require both the
backend and desktop notification client to be available. Deleting tasks,
rescheduling tasks, cancelling reminders, and approving plans use the
existing confirmation workflow where applicable.

Useful endpoints include:

- `GET /api/tasks/prioritized` and `POST /api/tasks/{id}/complete`
- `GET /api/availability/day/{date}`, `/api/availability/week/{date}`, and
  `POST /api/availability/find-slot`
- `POST /api/planning/day`, `POST /api/planning/week`, and
  `POST /api/planning/{id}/approve`
- `GET/POST/PATCH/DELETE /api/reminders` and reminder snooze/dismiss actions
- `GET /api/projects/{id}/summary`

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

## Remaining work

- Validate encrypted migration and restore behavior with a copy of the user's
  real legacy database before relying on the promoted database.
- Add stronger semantic duplicate detection and user-facing candidate-source
  attribution beyond the existing exact-title/conflict checks.
- Add holiday-aware recurrence and desktop controls for editing individual
  occurrences of recurring events.
- Add richer task filters and direct task-dependency editing in the dashboard.
- Extend the current document APIs to persist document metadata and expose
  relationships to memories/projects.
- Add a portable key-provider implementation before supporting non-Windows
  platforms. The current production encryption-key provider requires Windows
  DPAPI.
- Add local wake-word detection using a validated model.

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
