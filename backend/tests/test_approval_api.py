import atexit
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from pydantic import BaseModel


sys.path.insert(0, str(Path(__file__).parents[1]))
_test_storage = tempfile.TemporaryDirectory()
os.environ["JARVIS_DATA_DIR"] = str(Path(_test_storage.name) / "data")
atexit.register(_test_storage.cleanup)


class _SyntheticKeyProvider:
    def __init__(self, _path):
        pass

    def load_key(self):
        return None

    def create_key(self):
        return b"a" * 32


from app.memory import storage as storage_module

storage_module._legacy_database_path = lambda: Path(_test_storage.name) / "no-legacy.db"
with (
    patch.object(storage_module, "DPAPIKeyProvider", _SyntheticKeyProvider),
    patch.object(storage_module, "restrict_file_access", lambda _path: None),
):
    import app.main as app_main

from app.ai.orchestrator import OrchestrationResult, Orchestrator
from app.security.approvals import ApprovalStore
from app.security.permissions import PermissionLevel
from app.tools.registry import ToolDefinition, ToolRegistry


class _Arguments(BaseModel):
    value: str


class _FinalResponse:
    async def chat(self, _messages, _tools=None):
        return {"message": {"content": "The action was processed."}}


class ApprovalApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_persists_independent_approval_records_for_each_sensitive_call(self):
        calls = [
            {"id": "first-call", "tool": "sensitive", "arguments": {"value": "first"}},
            {"id": "second-call", "tool": "sensitive", "arguments": {"value": "second"}},
        ]
        orchestration = OrchestrationResult(
            message="Two actions need approval.",
            events=[],
            confirmation_required={"id": "first-call", "tool": "sensitive", "arguments": {"value": "first"}, "description": "Synthetic"},
            pending_context=[{"role": "assistant", "content": "synthetic"}],
            pending_tool_calls=calls,
            pending_approvals=[
                {"id": call["id"], "tool": call["tool"], "arguments": call["arguments"], "description": "Synthetic"}
                for call in calls
            ],
        )
        with (
            patch.object(app_main.orchestrator, "run", new=AsyncMock(return_value=orchestration)),
            patch.object(app_main.memory_policy, "settings", return_value={
                "automatic_memory_enabled": False,
                "suggestions_require_confirmation": False,
            }),
        ):
            response = await app_main.process_chat(app_main.ChatRequest(
                messages=[app_main.ChatMessage(role="user", content="synthetic approval request")]
            ))
        self.assertEqual(len(response.pending_approvals), 2)
        self.assertEqual(response.confirmation_required["id"], response.pending_approvals[0]["id"])
        self.assertNotEqual(response.pending_approvals[0]["id"], response.pending_approvals[1]["id"])
        stored = [app_main.approvals.get(item["id"]) for item in response.pending_approvals]
        self.assertEqual([item["call_id"] for item in stored], ["first-call", "second-call"])
        self.assertEqual([item["tool"] for item in stored], ["sensitive", "sensitive"])

    async def test_execution_failure_is_consumed_and_tool_result_is_persisted(self):
        invoked = []

        async def fail(args):
            invoked.append(args.value)
            return {"success": False, "error": "synthetic execution failure"}

        registry = ToolRegistry()
        registry.register(ToolDefinition(
            "sensitive", "Synthetic sensitive action.", _Arguments, fail,
            PermissionLevel.SENSITIVE,
        ))
        original_orchestrator = app_main.orchestrator
        app_main.orchestrator = Orchestrator(_FinalResponse(), registry)
        try:
            conversation = app_main.conversations.create("Synthetic approval test")
            call = {"id": "synthetic-call", "tool": "sensitive", "arguments": {"value": "test-only"}}
            action = app_main.approvals.create(
                conversation["id"], call["tool"], call["arguments"],
                [{"role": "assistant", "content": "synthetic"}],
                call["id"], [call],
            )

            response = await app_main.resolve_approval(
                action["id"], app_main.ApprovalRequest(approved=True)
            )
            self.assertEqual(response["status"], "failed")
            self.assertEqual(invoked, ["test-only"])
            self.assertEqual(app_main.approvals.get(action["id"])["status"], "approved")
            persisted = app_main.conversations.activity()
            self.assertEqual(json.loads(persisted[0]["result"])["error"], "synthetic execution failure")

            with self.assertRaises(HTTPException) as replay:
                await app_main.resolve_approval(
                    action["id"], app_main.ApprovalRequest(approved=True)
                )
            self.assertEqual(replay.exception.status_code, 409)
            self.assertEqual(invoked, ["test-only"])
        finally:
            app_main.orchestrator = original_orchestrator
    async def test_rejected_approval_is_not_executed(self):
        invoked = []

        async def execute(args):
            invoked.append(args.value)
            return {"success": True}

        registry = ToolRegistry()
        registry.register(ToolDefinition(
            "sensitive", "Synthetic sensitive action.", _Arguments, execute,
            PermissionLevel.SENSITIVE,
        ))
        original_orchestrator = app_main.orchestrator
        app_main.orchestrator = Orchestrator(_FinalResponse(), registry)
        try:
            conversation = app_main.conversations.create("Synthetic rejection test")
            call = {"id": "rejected-call", "tool": "sensitive", "arguments": {"value": "test-only"}}
            action = app_main.approvals.create(
                conversation["id"], call["tool"], call["arguments"], [],
                call["id"], [call],
            )
            response = await app_main.resolve_approval(
                action["id"], app_main.ApprovalRequest(approved=False)
            )
            self.assertEqual(response["status"], "rejected")
            self.assertEqual(app_main.approvals.get(action["id"])["status"], "rejected")
            self.assertEqual(invoked, [])
        finally:
            app_main.orchestrator = original_orchestrator
