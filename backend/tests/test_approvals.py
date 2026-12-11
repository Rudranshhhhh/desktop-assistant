import tempfile
import unittest
from pathlib import Path

from app.memory.database import Database
from app.security.approvals import ApprovalStore

TEST_DATABASE_KEY = b"x" * 32


class ApprovalTests(unittest.TestCase):
    def test_claim_is_single_use_and_rejection_does_not_claim(self):
        with tempfile.TemporaryDirectory() as root:
            store = ApprovalStore(Database(str(Path(root) / "db.sqlite3"), TEST_DATABASE_KEY))
            action = store.create(None, "example", {}, [])
            self.assertTrue(store.claim(action["id"]))
            self.assertFalse(store.claim(action["id"]))
            rejected = store.create(None, "example", {}, [])
            self.assertTrue(store.finish(rejected["id"], "rejected"))
            self.assertFalse(store.claim(rejected["id"]))

    def test_expired_approval_cannot_be_claimed(self):
        with tempfile.TemporaryDirectory() as root:
            store = ApprovalStore(Database(str(Path(root) / "db.sqlite3"), TEST_DATABASE_KEY), ttl_seconds=-1)
            action = store.create(None, "example", {}, [], "provider-id", [])
            self.assertEqual(store.get(action["id"])["status"], "expired")
            self.assertFalse(store.claim(action["id"]))

    def test_approval_success_status_and_rejection_status_are_distinct(self):
        with tempfile.TemporaryDirectory() as root:
            store = ApprovalStore(Database(str(Path(root) / "db.sqlite3"), TEST_DATABASE_KEY))
            approved = store.create(None, "open_application", {"name": "code"}, [])
            self.assertTrue(store.claim(approved["id"]))
            self.assertEqual(store.get(approved["id"])["status"], "approved")

            rejected = store.create(None, "open_application", {"name": "code"}, [])
            self.assertTrue(store.finish(rejected["id"], "rejected"))
            self.assertEqual(store.get(rejected["id"])["status"], "rejected")


if __name__ == "__main__":
    unittest.main()
