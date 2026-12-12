import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.ai.orchestrator import Orchestrator
from app.security.permissions import PermissionLevel
from app.tools.registry import ToolDefinition, ToolRegistry
from app.memory.database import Database
from app.memory.conversation_store import ConversationStore
from app.security.approvals import ApprovalStore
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


class BatchApprovalClient:
    def __init__(self, calls):
        self.calls = calls
        self.requests = []

    async def chat(self, messages, tools=None):
        self.requests.append(messages)
        if len(self.requests) == 1:
            return {"message": {"role": "assistant", "tool_calls": self.calls}}
        return {"message": {"role": "assistant", "content": "Processed the approved call."}}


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

    def definitions(self, calls):
        invoked = []

        async def sensitive(args: EchoArgs):
            invoked.append(("sensitive", args.value))
            return {"success": True, "value": args.value}

        async def safe(args: EchoArgs):
            invoked.append(("safe", args.value))
            return {"success": True, "value": args.value}

        registry = ToolRegistry()
        registry.register(ToolDefinition("sensitive", "Sensitive action.", EchoArgs, sensitive, PermissionLevel.SENSITIVE))
        registry.register(ToolDefinition("moderate", "Moderate action.", EchoArgs, sensitive, PermissionLevel.MODERATE))
        registry.register(ToolDefinition("safe", "Safe action.", EchoArgs, safe, PermissionLevel.SAFE))
        return Orchestrator(BatchApprovalClient(calls), registry), invoked

    def make_call(self, call_id, name, value):
        return {
            "id": call_id,
            "type": "function",
            "function": {"name": name, "arguments": json.dumps({"value": value})},
        }

    async def test_two_sensitive_calls_are_independently_approved_and_only_selected_call_runs(self):
        calls = [self.make_call("s1", "sensitive", "one"), self.make_call("s2", "sensitive", "two")]
        orchestrator, invoked = self.definitions(calls)
        initial = await orchestrator.run([{"role": "user", "content": "Do both"}])
        self.assertEqual(invoked, [])
        self.assertEqual([item["id"] for item in initial.pending_approvals], ["s1", "s2"])

        with tempfile.TemporaryDirectory() as root:
            store = ApprovalStore(Database(Path(root) / "db.sqlite3", b"x" * 32))
            actions = [store.create(None, item["tool"], item["arguments"], initial.pending_context, item["id"], initial.pending_tool_calls)
                       for item in initial.pending_approvals]
            self.assertTrue(store.claim(actions[0]["id"]))
            first = await orchestrator.resume_pending(
                actions[0]["context"], actions[0]["tool_calls"], actions[0]["call_id"],
                actions[0]["tool"], actions[0]["arguments"],
            )
            self.assertEqual(invoked, [("sensitive", "one")])
            self.assertEqual([event["call_id"] for event in first.events], ["s1"])
            self.assertEqual(store.get(actions[1]["id"])["status"], "pending")

            self.assertTrue(store.claim(actions[1]["id"]))
            second = await orchestrator.resume_pending(
                actions[1]["context"], actions[1]["tool_calls"], actions[1]["call_id"],
                actions[1]["tool"], actions[1]["arguments"],
            )
            self.assertEqual(invoked, [("sensitive", "one"), ("sensitive", "two")])
            self.assertEqual([event["call_id"] for event in second.events], ["s2"])

    async def test_moderate_and_sensitive_actions_have_separate_approval_records(self):
        calls = [
            self.make_call("sensitive-id", "sensitive", "sensitive-value"),
            self.make_call("moderate-id", "moderate", "moderate-value"),
        ]
        orchestrator, invoked = self.definitions(calls)
        initial = await orchestrator.run([{"role": "user", "content": "Do both"}])
        with tempfile.TemporaryDirectory() as root:
            store = ApprovalStore(Database(Path(root) / "db.sqlite3", b"x" * 32))
            actions = [store.create(None, item["tool"], item["arguments"], initial.pending_context,
                                    item["id"], initial.pending_tool_calls)
                       for item in initial.pending_approvals]
            self.assertEqual(len(actions), 2)
            self.assertNotEqual(actions[0]["id"], actions[1]["id"])
            for action in actions:
                self.assertTrue(store.claim(action["id"]))
                await orchestrator.resume_pending(
                    action["context"], action["tool_calls"], action["call_id"],
                    action["tool"], action["arguments"],
                )
        self.assertCountEqual(invoked, [
            ("sensitive", "sensitive-value"),
            ("sensitive", "moderate-value"),
        ])

    async def test_safe_and_sensitive_calls_have_separate_execution_paths(self):
        calls = [self.make_call("safe-id", "safe", "safe-value"), self.make_call("sensitive-id", "sensitive", "secret-action")]
        orchestrator, invoked = self.definitions(calls)
        initial = await orchestrator.run([{"role": "user", "content": "Do both"}])
        self.assertEqual(invoked, [("safe", "safe-value")])
        self.assertEqual([event["call_id"] for event in initial.events], ["safe-id"])

        pending = initial.pending_approvals[0]
        resumed = await orchestrator.resume_pending(
            initial.pending_context, initial.pending_tool_calls, pending["id"],
            pending["tool"], pending["arguments"],
        )
        self.assertEqual(invoked, [("safe", "safe-value"), ("sensitive", "secret-action")])
        self.assertEqual([event["call_id"] for event in resumed.events], ["sensitive-id"])

    async def test_mismatched_id_or_changed_arguments_fail_closed(self):
        calls = [self.make_call("bound-id", "sensitive", "original")]
        orchestrator, invoked = self.definitions(calls)
        initial = await orchestrator.run([{"role": "user", "content": "Do it"}])
        pending = initial.pending_approvals[0]
        mismatch_id = await orchestrator.resume_pending(
            initial.pending_context, initial.pending_tool_calls, "other-id",
            pending["tool"], pending["arguments"],
        )
        mismatch_args = await orchestrator.resume_pending(
            initial.pending_context,
            [{"id": "bound-id", "tool": "sensitive", "arguments": {"value": "changed"}}],
            "bound-id", pending["tool"], pending["arguments"],
        )
        self.assertEqual(invoked, [])
        self.assertEqual(mismatch_id.events, [])
        self.assertEqual(mismatch_args.events, [])

    async def test_rejected_expired_and_replayed_approvals_never_execute(self):
        calls = [self.make_call("guarded-id", "sensitive", "must-not-run")]
        orchestrator, invoked = self.definitions(calls)
        initial = await orchestrator.run([{"role": "user", "content": "Do it"}])
        pending = initial.pending_approvals[0]
        with tempfile.TemporaryDirectory() as root:
            store = ApprovalStore(Database(Path(root) / "db.sqlite3", b"x" * 32))
            rejected = store.create(None, pending["tool"], pending["arguments"], initial.pending_context,
                                    pending["id"], initial.pending_tool_calls)
            self.assertTrue(store.finish(rejected["id"], "rejected"))
            self.assertFalse(store.claim(rejected["id"]))

            expired_store = ApprovalStore(store.database, ttl_seconds=-1)
            expired = expired_store.create(None, pending["tool"], pending["arguments"], initial.pending_context,
                                           pending["id"], initial.pending_tool_calls)
            self.assertEqual(expired_store.get(expired["id"])["status"], "expired")
            self.assertFalse(expired_store.claim(expired["id"]))

            replay = store.create(None, pending["tool"], pending["arguments"], initial.pending_context,
                                  pending["id"], initial.pending_tool_calls)
            self.assertTrue(store.claim(replay["id"]))
            self.assertFalse(store.claim(replay["id"]))
        self.assertEqual(invoked, [])

    async def test_failed_tool_result_is_returned_for_persistence_and_approval_stays_consumed(self):
        calls = [self.make_call("failure-id", "sensitive", "fails")]
        orchestrator, invoked = self.definitions(calls)
        tool = orchestrator.registry.get("sensitive")
        async def fail(args):
            invoked.append(("sensitive", args.value))
            return {"success": False, "error": "synthetic failure"}

        orchestrator.registry._tools["sensitive"] = ToolDefinition(
            tool.name, tool.description, tool.args_model, fail, tool.permission
        )
        initial = await orchestrator.run([{"role": "user", "content": "Do it"}])
        pending = initial.pending_approvals[0]

        with tempfile.TemporaryDirectory() as root:
            database = Database(Path(root) / "db.sqlite3", b"x" * 32)
            store = ApprovalStore(database)
            action = store.create(None, pending["tool"], pending["arguments"], initial.pending_context,
                                  pending["id"], initial.pending_tool_calls)
            self.assertTrue(store.claim(action["id"]))
            result = await orchestrator.resume_pending(
                action["context"], action["tool_calls"], action["call_id"],
                action["tool"], action["arguments"],
            )
            conversations = ConversationStore(database)
            conversation_id = conversations.create()["id"]
            for event in result.events:
                conversations.add_tool_event(conversation_id, event)
            stored = conversations.activity()
            self.assertEqual(json.loads(stored[0]["result"])["error"], "synthetic failure")
            self.assertEqual(store.get(action["id"])["status"], "approved")
            self.assertFalse(store.claim(action["id"]))
        self.assertEqual(invoked, [("sensitive", "fails")])


if __name__ == "__main__":
    unittest.main()
