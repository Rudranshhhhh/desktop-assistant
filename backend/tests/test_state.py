import unittest

from app.state import AssistantState


class AssistantStateTests(unittest.TestCase):
    def test_state_transitions_are_shared(self):
        state = AssistantState()
        self.assertEqual(state.get()["state"], "IDLE")
        state.set("EXECUTING", "Running a tool.")
        self.assertEqual(state.get()["message"], "Running a tool.")


if __name__ == "__main__":
    unittest.main()
