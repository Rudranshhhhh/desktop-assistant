import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.ai.orchestrator import Orchestrator
from app.memory.database import Database
from app.groq_client import GroqClientError
from app.memory.memory_extractor import (
    MemoryExtractionError,
    MemoryExtractor,
    is_explicit_memory_request,
    is_explicit_task_request,
)
from app.memory.memory_manager import MemoryManager
from app.memory.memory_policy import MemoryPolicy
from app.memory.memory_retriever import MemoryRetriever
from app.memory.schemas import MemoryCandidate
from app.tools.registry import ToolRegistry


TEST_KEY = b"x" * 32


def candidate(**changes):
    values = {
        "category": "preference",
        "memory_type": "preference",
        "title": "Tea",
        "content": "Prefers green tea.",
        "structured_data": {"kind": "tea", "value": "green"},
        "importance": 0.8,
        "confidence": 0.95,
        "source_type": "conversation",
    }
    values.update(changes)
    return MemoryCandidate.model_validate(values)


class MemoryEngineTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.temporary.name) / "memory.db", TEST_KEY)
        self.memories = MemoryManager(self.database)

    def tearDown(self):
        self.temporary.cleanup()

    def test_candidate_saves_once_and_duplicate_is_not_duplicated(self):
        saved = self.memories.process_candidate(
            candidate(), source_conversation_id=None
        )
        duplicate = self.memories.process_candidate(
            candidate(), source_conversation_id=None
        )
        self.assertEqual(saved["status"], "saved")
        self.assertEqual(duplicate["status"], "duplicate")
        self.assertEqual(self.database.fetch_one("SELECT COUNT(*) AS n FROM memories")["n"], 1)

    def test_conflict_requires_confirmation_and_preserves_version(self):
        self.memories.save("preference", "Tea", "Prefers black tea.")
        changed = self.memories.process_candidate(
            candidate(content="Prefers green tea."),
            source_conversation_id=None,
        )
        self.assertEqual(changed["status"], "pending")
        confirmed = self.memories.confirm_pending(changed["pending_id"])
        self.assertEqual(confirmed["content"], "Prefers green tea.")
        versions = self.memories.versions(confirmed["id"])
        self.assertEqual(versions[0]["previous_value"]["content"], "Prefers black tea.")

    def test_sensitive_and_uncertain_candidates_require_confirmation(self):
        sensitive = self.memories.process_candidate(
            candidate(content="Has a medical condition requiring a prescription."),
            source_conversation_id=None,
        )
        uncertain = self.memories.process_candidate(
            candidate(title="Possible preference", confidence=0.4),
            source_conversation_id=None,
        )
        self.assertEqual(sensitive["status"], "pending")
        self.assertEqual(uncertain["status"], "pending")
        self.assertEqual(len(self.memories.list_pending()), 2)

    def test_credential_candidate_is_blocked_without_persisting_its_value(self):
        result = self.memories.process_candidate(
            candidate(content="API key is gsk_abcdefghijklmnopqrstuvwxyz012345"),
            source_conversation_id=None,
        )
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(self.database.fetch_one("SELECT COUNT(*) AS n FROM memories")["n"], 0)
        self.assertEqual(self.database.fetch_one("SELECT COUNT(*) AS n FROM pending_memories")["n"], 0)

    def test_retrieval_uses_fts_and_excludes_expired_or_archived_memories(self):
        self.memories.save("academic", "Database Systems", "Class covers SQL transactions.")
        expired = self.memories.save(
            "academic",
            "Old database class",
            "Class covered SQL indexing.",
            is_temporary=True,
            expires_at=datetime.now(timezone.utc) - timedelta(days=1),
        )
        self.memories.archive(expired["id"])
        results = MemoryRetriever(self.database).retrieve("SQL transactions")
        self.assertEqual([item["title"] for item in results], ["Database Systems"])

    def test_memory_versions_are_written_for_manual_edits(self):
        memory = self.memories.save("preference", "Tea", "Prefers green tea.")
        updated = self.memories.update(memory["id"], {"content": "Prefers herbal tea."})
        self.assertEqual(updated["content"], "Prefers herbal tea.")
        self.assertEqual(len(self.memories.versions(memory["id"])), 1)

    def test_pending_memory_can_be_rejected(self):
        pending = self.memories.process_candidate(
            candidate(requires_confirmation=True),
            source_conversation_id=None,
        )
        self.assertTrue(self.memories.reject_pending(pending["pending_id"]))
        self.assertFalse(self.memories.reject_pending(pending["pending_id"]))
        self.assertEqual(self.database.fetch_one("SELECT COUNT(*) AS n FROM memories")["n"], 0)

    def test_memory_policy_is_configurable_and_persistent(self):
        policy = MemoryPolicy(self.database)
        self.assertEqual(
            policy.settings(),
            {
                "automatic_memory_enabled": True,
                "suggestions_require_confirmation": False,
            },
        )
        policy.update(False, True)
        self.assertEqual(
            policy.settings(),
            {
                "automatic_memory_enabled": False,
                "suggestions_require_confirmation": True,
            },
        )

    def test_explicit_memory_request_detection_does_not_match_negation(self):
        self.assertTrue(is_explicit_memory_request("Please remember that I prefer tea."))
        self.assertFalse(is_explicit_memory_request("Don't remember my temporary guess."))
        self.assertTrue(
            is_explicit_task_request("Remember that I have a DBMS assignment due Friday.")
        )
        self.assertFalse(
            is_explicit_task_request("Don't remember to add that task.")
        )


class ContextIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_orchestrator_receives_only_passed_personal_context(self):
        class FinalResponseClient:
            async def chat(self, messages, tools=None):
                self.messages = messages
                return {"message": {"content": "Done."}}

        client = FinalResponseClient()
        result = await Orchestrator(client, ToolRegistry()).run(
            [{"role": "user", "content": "Plan my day."}],
            personal_context="- [academic; confirmed] Class: 09:00",
        )
        self.assertIn("Class: 09:00", client.messages[0]["content"])
        self.assertNotIn("other private memory", client.messages[0]["content"])
        self.assertEqual(result.message, "Done.")


class ExtractionTests(unittest.IsolatedAsyncioTestCase):
    async def test_structured_task_extraction_uses_validated_weekday(self):
        class FakeClient:
            async def chat(self, messages, response_format=None):
                self.messages = messages
                self.response_format = response_format
                return {
                    "message": {
                        "content": (
                            '{"candidates":[],"tasks":[{"title":"DBMS assignment",'
                            '"description":"","priority":3,"due_weekday":4,'
                            '"due_date":null,"confidence":0.95,'
                            '"requires_confirmation":false}]}'
                        )
                    }
                }

        client = FakeClient()
        extraction = await MemoryExtractor(client).extract(
            "Remember my DBMS assignment is due Friday.",
            explicit_request=True,
        )
        self.assertEqual(extraction.tasks[0].due_weekday, 4)
        self.assertIsNone(extraction.tasks[0].due_date)
        self.assertEqual(client.response_format, {"type": "json_object"})

    async def test_extraction_provider_failure_is_reported_as_memory_error(self):
        class FailedClient:
            async def chat(self, messages, response_format=None):
                raise GroqClientError("provider unavailable")

        with self.assertRaises(MemoryExtractionError):
            await MemoryExtractor(FailedClient()).extract("Remember a task.", True)


if __name__ == "__main__":
    unittest.main()
