import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.security.permissions import PermissionDecision, PermissionLevel, PermissionManager


class PermissionTests(unittest.TestCase):
    def test_sensitive_action_requires_confirmation(self):
        manager = PermissionManager()
        self.assertEqual(
            manager.check(PermissionLevel.SENSITIVE),
            PermissionDecision.CONFIRMATION_REQUIRED,
        )
        self.assertEqual(
            manager.check(PermissionLevel.SENSITIVE, confirmed=True),
            PermissionDecision.ALLOWED,
        )


if __name__ == "__main__":
    unittest.main()
