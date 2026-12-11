import asyncio
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.ai.orchestrator import Orchestrator
from app.security.permissions import PermissionLevel
from app.tools.registry import ToolDefinition, ToolRegistry
from pydantic import BaseModel


class EchoArgs(BaseModel):
    value: str


class FakeClient:
    def __init__(self):
        self.calls = 0

    async def chat(self, messages, tools=None):
        self.calls += 1
        if self.calls == 1:
            return {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call-1",
                        "type": "function",
                        "function": {"name": "echo", "arguments": json.dumps({"value": "ok"})},
                    }],
                }
            }
        return {"message": {"role": "assistant", "content": "Done."}}


class MultiCallClient:
    def __init__(self):
        self.calls = []

    async def chat(self, messages, tools=None):
        self.calls.append(messages)
        if len(self.calls) == 1:
            return {"message": {"role": "assistant", "tool_calls": [
                {"id": "provider-a", "function": {"name": "echo", "arguments": '{"value":"a"}'}},
                {"id": "provider-b", "function": {"name": "echo", "arguments": '{"value":"b"}'}},
            ]}}
        return {"message": {"role": "assistant", "content": "Both complete."}}


async def echo(args: EchoArgs):
    await asyncio.sleep(0)
    return {"success": True, "value": args.value}


class OrchestratorTests(unittest.IsolatedAsyncioTestCase):
    async def test_tool_call_then_final_response(self):
        registry = ToolRegistry()
        registry.register(ToolDefinition("echo", "Echo a value.", EchoArgs, echo, PermissionLevel.SAFE))
        result = await Orchestrator(FakeClient(), registry).run([
            {"role": "user", "content": "Echo ok"}
        ])
        self.assertEqual(result.message, "Done.")
        self.assertEqual(result.events[0]["result"]["value"], "ok")

    async def test_invalid_arguments_are_reported(self):
        registry = ToolRegistry()
        registry.register(ToolDefinition("echo", "Echo a value.", EchoArgs, echo, PermissionLevel.SAFE))
        result = await registry.execute("echo", {})
        self.assertFalse(result["success"])
        self.assertIn("Invalid arguments", result["error"])

    async def test_multiple_tool_calls_preserve_ids_and_continue_with_all_results(self):
        client = MultiCallClient()
        registry = ToolRegistry()
        registry.register(ToolDefinition("echo", "Echo a value.", EchoArgs, echo, PermissionLevel.SAFE))
        result = await Orchestrator(client, registry).run([{"role": "user", "content": "Echo both"}])
        self.assertEqual([event["call_id"] for event in result.events], ["provider-a", "provider-b"])
        tool_messages = [message for message in client.calls[1] if message.get("role") == "tool"]
        self.assertEqual([message["tool_call_id"] for message in tool_messages], ["provider-a", "provider-b"])

    async def test_pending_call_uses_exact_id_and_validated_arguments(self):
        client = FakeClient()
        registry = ToolRegistry()
        registry.register(ToolDefinition("echo", "Echo a value.", EchoArgs, echo, PermissionLevel.MODERATE))
        result = await Orchestrator(client, registry).run([{"role": "user", "content": "Echo ok"}])
        self.assertEqual(result.confirmation_required["id"], "call-1")
        self.assertEqual(result.pending_tool_calls[0]["id"], "call-1")


if __name__ == "__main__":
    unittest.main()
