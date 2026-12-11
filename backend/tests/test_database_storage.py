import hashlib
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.memory.database import Database, DatabaseUnlockError, MIGRATIONS
from app.memory.key_protection import DPAPIKeyProvider
from app.memory.life_manager import LifeManager
from app.memory.storage import MigrationError, open_application_database


TEST_KEY = b"x" * 32


class TestKeyProvider:
    def __init__(self):
        self.key = None

    def load_key(self):
        return self.key

    def create_key(self):
        self.key = TEST_KEY
        return self.key


def create_legacy_database(path):
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE conversations (
            id TEXT PRIMARY KEY, title TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'tool')),
            content TEXT NOT NULL, tool_call_id TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE tool_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id TEXT REFERENCES conversations(id) ON DELETE CASCADE,
            tool TEXT NOT NULL, call_id TEXT NOT NULL, status TEXT NOT NULL,
            result TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT NOT NULL,
            key TEXT NOT NULL, content TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE preferences (
            key TEXT PRIMARY KEY, value TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL,
            description TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE pending_actions (
            id TEXT PRIMARY KEY, conversation_id TEXT, tool TEXT NOT NULL,
            arguments TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('pending', 'approved', 'rejected', 'expired')),
            expires_at TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO conversations(id, title) VALUES ('conversation-1', 'Study');
        INSERT INTO messages(conversation_id, role, content) VALUES
            ('conversation-1', 'user', 'I have a class on Monday.');
        INSERT INTO memories(category, key, content) VALUES
            ('preference', 'study time', 'Mornings');
        INSERT INTO preferences(key, value) VALUES ('voice:input_enabled', '1');
        INSERT INTO projects(name, description) VALUES ('JARVIS', 'Personal assistant');
        INSERT INTO pending_actions(id, tool, arguments, status, expires_at)
            VALUES ('approval-1', 'open_application', '{}', 'pending', '2099-01-01T00:00:00+00:00');
        INSERT INTO tool_events(tool, call_id, status, result)
            VALUES ('get_system_info', 'call-1', 'completed', '{"success":true}');
        """
    )
    connection.commit()
    connection.close()


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class EncryptedDatabaseTests(unittest.TestCase):
    def test_database_is_encrypted_and_rejects_an_incorrect_key(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "jarvis.db"
            database = Database(path, TEST_KEY)
            database.execute(
                "INSERT INTO memories(category, key, content) VALUES (?, ?, ?)",
                ("preference", "tea", "green"),
            )
            with closing(sqlite3.connect(path)) as unencrypted:
                with self.assertRaises(sqlite3.DatabaseError):
                    unencrypted.execute("SELECT * FROM memories").fetchall()
            with self.assertRaises(DatabaseUnlockError):
                Database(path, b"y" * 32, initialize=False).connect()

    def test_phase6_migration_preserves_tasks_and_extends_task_schema(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "phase6.db"
            database = Database(path, TEST_KEY, initialize=False)
            with database.transaction() as connection:
                for version in (1, 2, 3):
                    MIGRATIONS[version](connection)
                    connection.execute(f"PRAGMA user_version = {version}")
                connection.execute(
                    "INSERT INTO projects(name, description) VALUES ('JARVIS', 'Assistant')"
                )
                connection.execute(
                    "INSERT INTO tasks(id, title, description, priority, status, due_at, "
                    "estimated_duration, project_id) "
                    "VALUES (10, 'Legacy task', 'Keep this', 4, 'open', "
                    "'2030-01-01T10:00:00+00:00', 90, 1)"
                )
                connection.execute(
                    "UPDATE sqlite_sequence SET seq = 42 WHERE name = 'tasks'"
                )

            database.initialize()
            task = database.fetch_one("SELECT * FROM tasks WHERE id = 10")
            self.assertEqual(task["status"], "not_started")
            self.assertEqual(task["title"], "Legacy task")
            self.assertEqual(task["estimated_duration"], 90)
            self.assertEqual(task["importance"], 0.5)
            self.assertEqual(
                database.fetch_one("SELECT importance FROM projects")["importance"],
                0.5,
            )
            self.assertEqual(database.fetch_one("PRAGMA user_version")["user_version"], 7)
            self.assertEqual(database.fetch_all("PRAGMA foreign_key_check"), [])
            self.assertEqual(database.fetch_one("PRAGMA integrity_check")["integrity_check"], "ok")

            created = LifeManager(database).create_task(
                {
                    "title": "New task",
                    "description": "",
                    "priority": 3,
                    "status": "inbox",
                    "due_at": None,
                    "estimated_duration": None,
                    "project_id": None,
                }
            )
            self.assertGreater(created["id"], 42)

    def test_legacy_migration_verifies_backup_and_preserves_original(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            legacy = root / "legacy" / "jarvis.sqlite3"
            legacy.parent.mkdir()
            create_legacy_database(legacy)
            original_hash = sha256(legacy)
            data_directory = root / "LocalAppData" / "JARVIS" / "data"

            with patch("app.memory.storage.restrict_file_access"):
                database, status = open_application_database(
                    str(data_directory),
                    key_provider=TestKeyProvider(),
                    legacy_path=legacy,
                )

            self.assertTrue(status.encrypted)
            self.assertEqual(sha256(legacy), original_hash)
            self.assertNotEqual(database.path, legacy)
            self.assertEqual(database.fetch_one("SELECT COUNT(*) AS n FROM messages")["n"], 1)
            self.assertEqual(database.fetch_one("SELECT COUNT(*) AS n FROM memories")["n"], 1)
            self.assertEqual(database.fetch_one("SELECT COUNT(*) AS n FROM documents")["n"], 0)
            self.assertTrue(Path(status.recovery_backup_path).is_file())
            backup = Database(status.recovery_backup_path, TEST_KEY, initialize=False)
            self.assertEqual(backup.fetch_one("SELECT COUNT(*) AS n FROM conversations")["n"], 1)

    def test_failed_migration_uses_separate_plaintext_fallback(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            legacy = root / "legacy.sqlite3"
            create_legacy_database(legacy)
            original_hash = sha256(legacy)

            with (
                patch("app.memory.storage.restrict_file_access"),
                patch("app.memory.storage._verify_migration", side_effect=MigrationError("test failure")),
            ):
                database, status = open_application_database(
                    str(root / "data"),
                    key_provider=TestKeyProvider(),
                    legacy_path=legacy,
                )
            self.assertFalse(status.encrypted)
            self.assertFalse(database.encrypted)
            self.assertNotEqual(database.path, legacy)
            self.assertTrue(status.warning)
            self.assertEqual(sha256(legacy), original_hash)

    def test_existing_database_gets_a_fresh_recovery_snapshot_on_reopen(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            legacy = root / "legacy.sqlite3"
            create_legacy_database(legacy)
            data_directory = root / "data"
            provider = TestKeyProvider()
            with patch("app.memory.storage.restrict_file_access"):
                database, first_status = open_application_database(
                    str(data_directory),
                    key_provider=provider,
                    legacy_path=legacy,
                )
                database.execute(
                    "INSERT INTO memories(category, key, content) VALUES (?, ?, ?)",
                    ("preference", "after startup", "new value"),
                )
                reopened, second_status = open_application_database(
                    str(data_directory),
                    key_provider=provider,
                    legacy_path=legacy,
                )

            self.assertNotEqual(
                first_status.recovery_backup_path,
                second_status.recovery_backup_path,
            )
            backup = Database(
                second_status.recovery_backup_path, TEST_KEY, initialize=False
            )
            self.assertEqual(
                backup.fetch_one(
                    "SELECT COUNT(*) AS n FROM memories WHERE key = ?",
                    ("after startup",),
                )["n"],
                1,
            )
            self.assertEqual(reopened.fetch_one("SELECT COUNT(*) AS n FROM memories")["n"], 2)

    @unittest.skipUnless(sys.platform == "win32", "DPAPI is Windows-only.")
    def test_dpapi_protects_and_recovers_the_random_key(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "database.key.dpapi"
            with patch("app.memory.windows_permissions.restrict_file_access"):
                provider = DPAPIKeyProvider(path)
                key = provider.create_key()
            self.assertEqual(len(key), 32)
            self.assertNotEqual(path.read_bytes(), key)
            self.assertEqual(provider.load_key(), key)


if __name__ == "__main__":
    unittest.main()
