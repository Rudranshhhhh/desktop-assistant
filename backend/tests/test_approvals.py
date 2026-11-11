import tempfile
import unittest
from pathlib import Path

from app.memory.database import Database
from app.security.approvals import ApprovalStore


class ApprovalTests(unittest.TestCase):
    def test_claim_is_single_use_and_rejection_does_not_claim(self):
        with tempfile.TemporaryDirectory() as root:
            store = ApprovalStore(Database(str(Path(root) / "db.sqlite3")))
            action = store.create(None, "example", {}, [])
            self.assertTrue(store.claim(action["id"]))
            self.assertFalse(store.claim(action["id"]))
            rejected = store.create(None, "example", {}, [])
            self.assertTrue(store.finish(rejected["id"], "rejected"))
            self.assertFalse(store.claim(rejected["id"]))


if __name__ == "__main__":
    unittest.main()
