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


if __name__ == "__main__":
    unittest.main()
