import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from ..memory.database import Database


class ApprovalStore:
    def __init__(self, database: Database, ttl_seconds: int = 300):
        self.database = database
        self.ttl_seconds = ttl_seconds

    def create(
        self,
        conversation_id: str | None,
        tool: str,
        arguments: dict[str, Any],
        context: list[dict[str, Any]],
        call_id: str = "",
        tool_calls: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        action_id = str(uuid.uuid4())
        expires_at = (datetime.now(timezone.utc) + timedelta(seconds=self.ttl_seconds)).isoformat()
        self.database.execute(
            "INSERT INTO pending_actions (id, conversation_id, tool, call_id, arguments, tool_calls, context, status, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
            (action_id, conversation_id, tool, call_id, json.dumps(arguments), json.dumps(tool_calls or []), json.dumps(context), expires_at),
        )
        return self.get(action_id)

    def get(self, action_id: str) -> dict[str, Any] | None:
        action = self.database.fetch_one(
            "SELECT * FROM pending_actions WHERE id = ?", (action_id,)
        )
        if not action:
            return None
        if action["status"] == "pending" and datetime.fromisoformat(
            action["expires_at"]
        ) <= datetime.now(timezone.utc):
            self.database.execute(
                "UPDATE pending_actions SET status = 'expired' WHERE id = ?",
                (action_id,),
            )
            action["status"] = "expired"
        action["arguments"] = json.loads(action["arguments"])
        action["tool_calls"] = json.loads(action["tool_calls"])
        action["context"] = json.loads(action["context"])
        return action

    def finish(self, action_id: str, status: str) -> bool:
        return self.database.execute(
            "UPDATE pending_actions SET status = ? WHERE id = ? AND status = 'pending'",
            (status, action_id),
        ) > 0

    def claim(self, action_id: str) -> bool:
        return self.database.execute(
            "UPDATE pending_actions SET status = 'approved' WHERE id = ? AND status = 'pending'",
            (action_id,),
        ) > 0
