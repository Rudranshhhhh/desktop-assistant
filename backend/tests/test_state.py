import unittest

from app.state import AssistantState


class AssistantStateTests(unittest.TestCase):
    def test_state_transitions_are_shared(self):
        state = AssistantState()
        self.assertEqual(state.get()["state"], "IDLE")
        state.set("EXECUTING", "Running a tool.")
        self.assertEqual(state.get()["message"], "Running a tool.")

    def test_stale_voice_cleanup_cannot_overwrite_approval_state(self):
        state = AssistantState()
        old_generation = state.begin("TRANSCRIBING")
        approval_generation = state.begin("AWAITING_CONFIRMATION", "Approval required.")
        state.finish("IDLE", "", old_generation)
        self.assertEqual(state.get()["state"], "AWAITING_CONFIRMATION")
        self.assertEqual(state.get()["message"], "Approval required.")
        self.assertNotEqual(old_generation, approval_generation)


if __name__ == "__main__":
    unittest.main()
