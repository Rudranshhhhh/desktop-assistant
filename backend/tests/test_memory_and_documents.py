import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.memory.database import Database
from app.memory.conversation_store import ConversationStore
from app.memory.document_reader import chunks, ensure_approved_path, extract_text
from app.memory.memory_manager import MemoryManager


class PersistenceTests(unittest.TestCase):
    def test_conversation_and_memory_survive_store_reopen(self):
        with tempfile.TemporaryDirectory() as root:
            path = str(Path(root) / "jarvis.sqlite3")
            first = Database(path)
            conversations = ConversationStore(first)
            created = conversations.create("Phoenix")
            conversations.add_message(created["id"], "user", "Hello")
            MemoryManager(first).save("project", "Phoenix", "A self-healing system.")

            second = Database(path)
            loaded = ConversationStore(second).get(created["id"])
            self.assertEqual(loaded["messages"][0]["content"], "Hello")
            self.assertEqual(MemoryManager(second).context("Phoenix")[0]["content"], "A self-healing system.")


class DocumentTests(unittest.TestCase):
    def test_text_extraction_and_approved_path(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "notes.md"
            path.write_text("# JARVIS\nhello", encoding="utf-8")
            self.assertIn("hello", extract_text(str(path)))
            self.assertEqual(ensure_approved_path(str(path), root), path.resolve())
            self.assertEqual(chunks("abcdef", 3), ["abc", "def"])


if __name__ == "__main__":
    unittest.main()
