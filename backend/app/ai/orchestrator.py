import json
import uuid
from dataclasses import dataclass
from typing import Any

from ..groq_client import GroqClient, GroqClientError
from ..security.permissions import PermissionDecision, PermissionManager
from ..tools.registry import ToolRegistry
from .prompts import SYSTEM_PROMPT


@dataclass
class OrchestrationResult:
    message: str
    events: list[dict[str, Any]]
    confirmation_required: dict[str, Any] | None = None
    pending_context: list[dict[str, Any]] | None = None


class Orchestrator:
    def __init__(
        self,
        client: GroqClient,
        registry: ToolRegistry,
        permissions: PermissionManager | None = None,
        max_iterations: int = 5,
    ):
        self.client = client
        self.registry = registry
        self.permissions = permissions or PermissionManager()
        self.max_iterations = max(1, max_iterations)

    async def run(
        self,
        messages: list[dict[str, str]],
        *,
        confirmed_tool_call_id: str | None = None,
    ) -> OrchestrationResult:
        conversation: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            *messages,
        ]
        events: list[dict[str, Any]] = []

        for _ in range(self.max_iterations):
            response = await self.client.chat(conversation, self.registry.schemas())
            assistant = response["message"]
            tool_calls = assistant.get("tool_calls") or []
            conversation.append(assistant)
            if not tool_calls:
                content = assistant.get("content")
                if not isinstance(content, str) or not content.strip():
                    raise GroqClientError("Groq returned no final response.")
                return OrchestrationResult(content.strip(), events)

            for call in tool_calls:
                call_id = call.get("id") or str(uuid.uuid4())
                function = call.get("function", {})
                name = function.get("name")
                try:
                    arguments = json.loads(function.get("arguments", "{}"))
                except (TypeError, json.JSONDecodeError):
                    arguments = None
                tool = self.registry.get(name) if isinstance(name, str) else None
                if tool is None:
                    result = {"success": False, "error": "Unknown or malformed tool call."}
                elif not isinstance(arguments, dict):
                    result = {"success": False, "error": "Tool arguments must be a JSON object."}
                else:
                    decision = self.permissions.check(
                        tool.permission,
                        confirmed=confirmed_tool_call_id == call_id,
                    )
                    if decision is PermissionDecision.CONFIRMATION_REQUIRED:
                        return OrchestrationResult(
                            "This action needs your confirmation before I can continue.",
                            events,
                            {
                                "id": call_id,
                                "tool": name,
                                "arguments": arguments,
                                "description": tool.description,
                            },
                            conversation,
                        )
                    result = await self.registry.execute(name, arguments)
                events.append({"tool": name, "call_id": call_id, "result": result})
                conversation.append(
                    {"role": "tool", "tool_call_id": call_id, "content": json.dumps(result)}
                )

        return OrchestrationResult(
            "I stopped because the task exceeded the safe tool-call limit.",
            events,
        )
