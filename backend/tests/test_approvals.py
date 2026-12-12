import tempfile
import threading
import unittest
from pathlib import Path

from app.memory.database import Database
from app.security.approvals import ApprovalStore

TEST_DATABASE_KEY = b"x" * 32


class ApprovalTests(unittest.TestCase):
    def create(self, store, *, call_id="provider-1", tool="example", arguments=None, tool_calls=None):
        arguments = arguments or {"value": "original"}
        tool_calls = tool_calls or [{"id": call_id, "tool": tool, "arguments": arguments}]
        return store.create(None, tool, arguments, [], call_id, tool_calls)

    def test_claim_is_single_use_and_rejection_does_not_claim(self):
        with tempfile.TemporaryDirectory() as root:
            store = ApprovalStore(Database(str(Path(root) / "db.sqlite3"), TEST_DATABASE_KEY))
            action = self.create(store)
            self.assertTrue(store.claim(action["id"]))
            self.assertFalse(store.claim(action["id"]))
            rejected = self.create(store, call_id="provider-2")
            self.assertTrue(store.finish(rejected["id"], "rejected"))
            self.assertFalse(store.claim(rejected["id"]))

    def test_expired_approval_cannot_be_claimed(self):
        with tempfile.TemporaryDirectory() as root:
            store = ApprovalStore(Database(str(Path(root) / "db.sqlite3"), TEST_DATABASE_KEY), ttl_seconds=-1)
            action = self.create(store, call_id="provider-id")
            self.assertEqual(store.get(action["id"])["status"], "expired")
            self.assertFalse(store.claim(action["id"]))

    def test_approval_success_status_and_rejection_status_are_distinct(self):
        with tempfile.TemporaryDirectory() as root:
            store = ApprovalStore(Database(str(Path(root) / "db.sqlite3"), TEST_DATABASE_KEY))
            approved = self.create(store, tool="open_application", arguments={"value": "code"})
            self.assertTrue(store.claim(approved["id"]))
            self.assertEqual(store.get(approved["id"])["status"], "approved")

            rejected = self.create(store, call_id="provider-2", tool="open_application", arguments={"value": "code"})
            self.assertTrue(store.finish(rejected["id"], "rejected"))
            self.assertEqual(store.get(rejected["id"])["status"], "rejected")

    def test_concurrent_claims_are_atomic_and_single_use(self):
        with tempfile.TemporaryDirectory() as root:
            store = ApprovalStore(Database(str(Path(root) / "db.sqlite3"), TEST_DATABASE_KEY))
            action = self.create(store)
            barrier = threading.Barrier(3)
            outcomes = []

            def claim():
                barrier.wait()
                outcomes.append(store.claim(action["id"]))

            workers = [threading.Thread(target=claim) for _ in range(2)]
            for worker in workers:
                worker.start()
            barrier.wait()
            for worker in workers:
                worker.join(timeout=10)
            self.assertEqual(sorted(outcomes), [False, True])

    def test_approval_record_rejects_mismatched_tool_or_arguments(self):
        with tempfile.TemporaryDirectory() as root:
            store = ApprovalStore(Database(str(Path(root) / "db.sqlite3"), TEST_DATABASE_KEY))
            with self.assertRaises(ValueError):
                store.create(None, "other", {"value": "original"}, [], "provider-1", [
                    {"id": "provider-1", "tool": "example", "arguments": {"value": "original"}}
                ])
            with self.assertRaises(ValueError):
                store.create(None, "example", {"value": "changed"}, [], "provider-1", [
                    {"id": "provider-1", "tool": "example", "arguments": {"value": "original"}}
                ])


if __name__ == "__main__":
    unittest.main()
