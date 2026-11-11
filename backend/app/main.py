from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .config import get_settings
from .ai.orchestrator import Orchestrator
from .groq_client import GroqClient, GroqClientError
from .security.permissions import PermissionManager
from .security.approvals import ApprovalStore
from .memory.database import Database
from .memory.conversation_store import ConversationStore
from .memory.memory_manager import MemoryManager
from .memory.document_reader import ensure_approved_path, extract_text
from .tools.app_control import definitions as application_definitions
from .tools.file_manager import build_definitions as file_definitions
from .tools.registry import ToolRegistry
from .tools.system_info import definitions as system_definitions
from .tools.memory_tools import build_definitions as memory_definitions
from .tools.documents import build_definitions as document_definitions
from .state import assistant_state

settings = get_settings()
groq = GroqClient(settings.groq_api_key, settings.groq_model)
registry = ToolRegistry()
database = Database(str((__import__("pathlib").Path(__file__).parent.parent / "data" / "jarvis.sqlite3")))
conversations = ConversationStore(database)
memories = MemoryManager(database)
saved_directories = database.fetch_one(
    "SELECT value FROM preferences WHERE key = 'approved_directories'"
)
if saved_directories:
    settings.jarvis_approved_dirs = saved_directories["value"]
for definition in (
    application_definitions()
    + system_definitions()
    + file_definitions(settings)
    + memory_definitions(memories)
    + document_definitions(settings)
):
    registry.register(definition)
orchestrator = Orchestrator(
    groq,
    registry,
    PermissionManager(),
    max_iterations=settings.max_tool_iterations,
)
approvals = ApprovalStore(database)
app = FastAPI(title="JARVIS Local Assistant API", version="0.2.0")

# Local desktop development only. Tighten origins for packaged production builds.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "jarvis-backend",
        "stage": "groq-chat",
    }

@app.get("/api/status")
async def status():
    return {
        "assistant": "JARVIS",
        "wake_word": "not-configured",
        "llm": "configured" if settings.groq_api_key else "not-configured",
        "memory": "configured",
        "assistant_state": assistant_state.get(),
    }


@app.get("/api/state")
async def state():
    return assistant_state.get()


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=12000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)
    conversation_id: str | None = None


class ChatResponse(BaseModel):
    message: str
    model: str
    events: list[dict] = Field(default_factory=list)
    confirmation_required: dict | None = None
    conversation_id: str | None = None


@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    assistant_state.set("THINKING", "Processing your request.")
    messages = [message.model_dump() for message in request.messages]
    conversation_id = request.conversation_id
    if not conversation_id:
        conversation_id = conversations.create(
            messages[0]["content"][:60] or "New conversation"
        )["id"]
    last_message = messages[-1]
    conversations.add_message(conversation_id, last_message["role"], last_message["content"])
    try:
        result = await orchestrator.run(messages)
    except GroqClientError as exc:
        assistant_state.set("ERROR", str(exc))
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if result.confirmation_required:
        assistant_state.set("AWAITING_CONFIRMATION", "Approval required.")
        pending = approvals.create(
            conversation_id,
            result.confirmation_required["tool"],
            result.confirmation_required["arguments"],
            result.pending_context or messages,
        )
        result.confirmation_required["id"] = pending["id"]
        result.confirmation_required["expires_at"] = pending["expires_at"]
    for event in result.events:
        conversations.add_tool_event(conversation_id, event)
    conversations.add_message(conversation_id, "assistant", result.message)
    if not result.confirmation_required:
        assistant_state.set("SPEAKING", "Response ready.")
    return ChatResponse(
        message=result.message,
        model=settings.groq_model,
        events=result.events,
        confirmation_required=result.confirmation_required,
        conversation_id=conversation_id,
    )


class ApprovalRequest(BaseModel):
    approved: bool


@app.post("/api/approvals/{action_id}")
async def resolve_approval(action_id: str, request: ApprovalRequest):
    action = approvals.get(action_id)
    if not action or action["status"] != "pending":
        raise HTTPException(status_code=409, detail="Approval is missing, expired, or already resolved.")
    if not request.approved:
        approvals.finish(action_id, "rejected")
        assistant_state.set("IDLE", "Action rejected.")
        return {"status": "rejected", "message": "Action rejected and not executed."}
    if not approvals.claim(action_id):
        raise HTTPException(status_code=409, detail="Approval was already resolved.")
    assistant_state.set("EXECUTING", f"Running {action['tool']}.")
    tool = registry.get(action["tool"])
    if not tool:
        raise HTTPException(status_code=400, detail="The requested tool is no longer available.")
    result = await registry.execute(action["tool"], action["arguments"])
    if not result.get("success"):
        assistant_state.set("ERROR", result.get("error", "Action failed."))
        return {"status": "failed", "message": result.get("error", "Action failed."), "result": result}
    conversations.add_tool_event(action["conversation_id"], {
        "tool": action["tool"], "call_id": action_id, "result": result
    })
    tool_call_id = action_id
    for item in reversed(action["context"]):
        for call in item.get("tool_calls", []):
            tool_call_id = call.get("id", action_id)
            break
        if tool_call_id != action_id:
            break
    try:
        final = await groq.chat(
            [
                *action["context"],
                {
                    "role": "tool",
                    "tool_call_id": tool_call_id,
                    "content": __import__("json").dumps(result),
                },
            ]
        )
        message = final["message"].get("content") or "Action completed."
    except GroqClientError:
        message = "Action completed successfully."
    conversations.add_message(action["conversation_id"], "assistant", message)
    assistant_state.set("SPEAKING", "Action completed.")
    return {"status": "approved", "message": message, "result": result}


@app.get("/api/conversations")
async def list_conversations():
    return conversations.list()


@app.post("/api/conversations")
async def create_conversation():
    return conversations.create()


@app.get("/api/conversations/{conversation_id}")
async def get_conversation(conversation_id: str):
    conversation = conversations.get(conversation_id)
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conversation


class RenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)


@app.patch("/api/conversations/{conversation_id}")
async def rename_conversation(conversation_id: str, request: RenameRequest):
    if not conversations.rename(conversation_id, request.title):
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conversations.get(conversation_id)


@app.delete("/api/conversations/{conversation_id}")
async def delete_conversation(conversation_id: str):
    if not conversations.delete(conversation_id):
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"deleted": True}


class MemoryRequest(BaseModel):
    category: str = Field(min_length=1, max_length=40)
    key: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=12000)


@app.get("/api/memories")
async def list_memories(query: str = "", category: str | None = None):
    return memories.list(query, category)


@app.post("/api/memories")
async def save_memory(request: MemoryRequest):
    return memories.save(request.category, request.key, request.content)


@app.put("/api/memories/{memory_id}")
async def update_memory(memory_id: int, request: MemoryRequest):
    if not memories.get(memory_id):
        raise HTTPException(status_code=404, detail="Memory not found.")
    memories.database.execute(
        "UPDATE memories SET category = ?, key = ?, content = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (request.category, request.key, request.content, memory_id),
    )
    return memories.get(memory_id)


@app.delete("/api/memories/{memory_id}")
async def delete_memory(memory_id: int):
    if not memories.delete(memory_id):
        raise HTTPException(status_code=404, detail="Memory not found.")
    return {"deleted": True}


@app.get("/api/activity")
async def activity():
    return conversations.activity()


@app.get("/api/skills")
async def skills():
    return [
        {
            "name": name,
            "description": tool.description,
            "permission": tool.permission,
            "enabled": registry.enabled(name),
        }
        for name, tool in registry._tools.items()
    ]


class SkillRequest(BaseModel):
    enabled: bool


@app.put("/api/skills/{name}")
async def update_skill(name: str, request: SkillRequest):
    if not registry.set_enabled(name, request.enabled):
        raise HTTPException(status_code=404, detail="Skill not found.")
    return {"name": name, "enabled": request.enabled}


@app.get("/api/settings")
async def get_settings_view():
    return {
        "model": settings.groq_model,
        "approved_directories": settings.jarvis_approved_dirs,
        "api_key_configured": bool(settings.groq_api_key),
        "wake_word": "Hey JARVIS (not configured)",
        "microphone": "Not configured",
    }


class SettingsRequest(BaseModel):
    approved_directories: str = Field(default="", max_length=4000)


@app.put("/api/settings")
async def update_settings_view(request: SettingsRequest):
    settings.jarvis_approved_dirs = request.approved_directories
    database.execute(
        "INSERT INTO preferences (key, value) VALUES ('approved_directories', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP",
        (request.approved_directories,),
    )
    return await get_settings_view()


class DocumentRequest(BaseModel):
    path: str = Field(min_length=1, max_length=1024)


@app.post("/api/documents/extract")
async def document_extract(request: DocumentRequest):
    try:
        approved_path = ensure_approved_path(request.path, settings.jarvis_approved_dirs)
        return {"path": str(approved_path), "text": extract_text(str(approved_path))}
    except (OSError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
