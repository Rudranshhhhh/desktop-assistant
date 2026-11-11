from __future__ import annotations

import uuid
from typing import Any

from .database import Database


class ConversationStore:
    def __init__(self, database: Database):
        self.database = database

    def create(self, title: str = "New conversation") -> dict[str, Any]:
        conversation_id = str(uuid.uuid4())
        self.database.execute(
            "INSERT INTO conversations (id, title) VALUES (?, ?)",
            (conversation_id, title[:120]),
        )
        return self.get(conversation_id)

    def get(self, conversation_id: str) -> dict[str, Any] | None:
        conversation = self.database.fetch_one(
            "SELECT * FROM conversations WHERE id = ?", (conversation_id,)
        )
        if conversation:
            conversation["messages"] = self.database.fetch_all(
                "SELECT role, content, tool_call_id, created_at FROM messages "
                "WHERE conversation_id = ? ORDER BY id",
                (conversation_id,),
            )
        return conversation

    def list(self) -> list[dict[str, Any]]:
        return self.database.fetch_all(
            "SELECT * FROM conversations ORDER BY updated_at DESC, created_at DESC"
        )

    def rename(self, conversation_id: str, title: str) -> bool:
        return self.database.execute(
            "UPDATE conversations SET title = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (title.strip()[:120], conversation_id),
        ) > 0

    def delete(self, conversation_id: str) -> bool:
        return self.database.execute(
            "DELETE FROM conversations WHERE id = ?", (conversation_id,)
        ) > 0

    def add_message(self, conversation_id: str, role: str, content: str, tool_call_id: str | None = None) -> None:
        self.database.execute(
            "INSERT INTO messages (conversation_id, role, content, tool_call_id) VALUES (?, ?, ?, ?)",
            (conversation_id, role, content, tool_call_id),
        )
        self.database.execute(
            "UPDATE conversations SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (conversation_id,),
        )

    def add_tool_event(self, conversation_id: str, event: dict[str, Any]) -> None:
        import json

        self.database.execute(
            "INSERT INTO tool_events (conversation_id, tool, call_id, status, result) VALUES (?, ?, ?, ?, ?)",
            (
                conversation_id,
                event.get("tool", "unknown"),
                event.get("call_id", ""),
                "completed" if event.get("result", {}).get("success") else "failed",
                json.dumps(event.get("result", {})),
            ),
        )

    def activity(self, limit: int = 100) -> list[dict[str, Any]]:
        return self.database.fetch_all(
            "SELECT * FROM tool_events ORDER BY id DESC LIMIT ?", (limit,)
        )
