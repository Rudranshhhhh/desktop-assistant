from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any


class DatabaseError(RuntimeError):
    pass


class DatabaseUnlockError(DatabaseError):
    pass


def _column_names(connection, table: str) -> set[str]:
    return {
        row[1]
        for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()
    }


def _add_columns(connection, table: str, columns: dict[str, str]) -> None:
    existing = _column_names(connection, table)
    for name, definition in columns.items():
        if name not in existing:
            connection.execute(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {definition}')


def _migration_v1(connection) -> None:
    statements = [
        """CREATE TABLE IF NOT EXISTS conversations (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'tool')),
            content TEXT NOT NULL,
            tool_call_id TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS tool_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id TEXT REFERENCES conversations(id) ON DELETE CASCADE,
            tool TEXT NOT NULL,
            call_id TEXT NOT NULL,
            status TEXT NOT NULL,
            result TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL,
            key TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS preferences (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            description TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS pending_actions (
            id TEXT PRIMARY KEY,
            conversation_id TEXT,
            tool TEXT NOT NULL,
            call_id TEXT NOT NULL DEFAULT '',
            arguments TEXT NOT NULL,
            tool_calls TEXT NOT NULL DEFAULT '[]',
            context TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL CHECK(status IN ('pending', 'approved', 'rejected', 'expired')),
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
    ]
    for statement in statements:
        connection.execute(statement)
    _add_columns(
        connection,
        "pending_actions",
        {
            "context": "TEXT NOT NULL DEFAULT '[]'",
            "call_id": "TEXT NOT NULL DEFAULT ''",
            "tool_calls": "TEXT NOT NULL DEFAULT '[]'",
        },
    )


def _migration_v2(connection) -> None:
    _add_columns(
        connection,
        "memories",
        {
            "memory_type": "TEXT NOT NULL DEFAULT 'fact'",
            "title": "TEXT NOT NULL DEFAULT ''",
            "structured_data": "TEXT NOT NULL DEFAULT '{}'",
            "importance": "REAL NOT NULL DEFAULT 0.5",
            "confidence": "REAL NOT NULL DEFAULT 0.5",
            "source_type": "TEXT NOT NULL DEFAULT 'manual'",
            "source_id": "TEXT",
            "confirmation_status": "TEXT NOT NULL DEFAULT 'confirmed'",
            "is_temporary": "INTEGER NOT NULL DEFAULT 0",
            "expires_at": "TEXT",
            "last_accessed_at": "TEXT",
            "is_archived": "INTEGER NOT NULL DEFAULT 0",
        },
    )
    connection.execute("UPDATE memories SET title = key WHERE title = ''")
    _add_columns(
        connection,
        "projects",
        {
            "status": "TEXT NOT NULL DEFAULT 'active'",
            "start_date": "TEXT",
            "target_date": "TEXT",
            "metadata": "TEXT NOT NULL DEFAULT '{}'",
            "created_at": "TEXT",
        },
    )
    connection.execute(
        "UPDATE projects SET created_at = updated_at WHERE created_at IS NULL"
    )
    statements = [
        """CREATE TABLE IF NOT EXISTS memory_sources (
            id TEXT PRIMARY KEY,
            source_type TEXT NOT NULL,
            source_name TEXT NOT NULL DEFAULT '',
            source_path TEXT,
            content_hash TEXT,
            metadata TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS memory_versions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            memory_id INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
            previous_value TEXT NOT NULL,
            new_value TEXT NOT NULL,
            change_reason TEXT NOT NULL,
            changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS pending_memories (
            id TEXT PRIMARY KEY,
            candidate TEXT NOT NULL,
            reason TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('pending', 'confirmed', 'rejected', 'expired')),
            source_conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL,
            expires_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            priority INTEGER NOT NULL DEFAULT 3 CHECK(priority BETWEEN 1 AND 5),
            status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'in_progress', 'completed', 'cancelled')),
            due_at TEXT,
            estimated_duration INTEGER,
            project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
            source_id TEXT REFERENCES memory_sources(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            completed_at TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            event_type TEXT NOT NULL DEFAULT 'event',
            start_datetime TEXT NOT NULL,
            end_datetime TEXT NOT NULL,
            timezone TEXT NOT NULL DEFAULT 'UTC',
            recurrence_rule TEXT,
            location TEXT NOT NULL DEFAULT '',
            source_id TEXT REFERENCES memory_sources(id) ON DELETE SET NULL,
            timetable_import_id TEXT,
            is_archived INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            path TEXT NOT NULL,
            content_hash TEXT,
            source_id TEXT REFERENCES memory_sources(id) ON DELETE SET NULL,
            extraction_status TEXT NOT NULL DEFAULT 'pending',
            metadata TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS timetable_imports (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            source_id TEXT REFERENCES memory_sources(id) ON DELETE SET NULL,
            status TEXT NOT NULL CHECK(status IN ('preview', 'confirmed', 'rejected', 'archived')),
            preview TEXT NOT NULL,
            timezone TEXT NOT NULL,
            content_hash TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            confirmed_at TEXT
        )""",
        "CREATE INDEX IF NOT EXISTS idx_memories_active ON memories(is_archived, expires_at, updated_at)",
        "CREATE INDEX IF NOT EXISTS idx_memories_source ON memories(source_type, source_id)",
        "CREATE INDEX IF NOT EXISTS idx_memory_versions_memory ON memory_versions(memory_id, changed_at)",
        "CREATE INDEX IF NOT EXISTS idx_pending_memories_status ON pending_memories(status, created_at)",
        "CREATE INDEX IF NOT EXISTS idx_tasks_due ON tasks(status, due_at)",
        "CREATE INDEX IF NOT EXISTS idx_events_start ON events(is_archived, start_datetime)",
        "CREATE INDEX IF NOT EXISTS idx_events_source ON events(source_id)",
        """CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING
            fts5(memory_id UNINDEXED, title, content, category)""",
        """CREATE TRIGGER IF NOT EXISTS memories_fts_insert AFTER INSERT ON memories BEGIN
            INSERT INTO memory_fts(memory_id, title, content, category)
            VALUES (new.id, COALESCE(NULLIF(new.title, ''), new.key), new.content, new.category);
        END""",
        """CREATE TRIGGER IF NOT EXISTS memories_fts_update AFTER UPDATE ON memories BEGIN
            DELETE FROM memory_fts WHERE memory_id = old.id;
            INSERT INTO memory_fts(memory_id, title, content, category)
            VALUES (new.id, COALESCE(NULLIF(new.title, ''), new.key), new.content, new.category);
        END""",
        """CREATE TRIGGER IF NOT EXISTS memories_fts_delete AFTER DELETE ON memories BEGIN
            DELETE FROM memory_fts WHERE memory_id = old.id;
        END""",
    ]
    for statement in statements:
        connection.execute(statement)
    connection.execute(
        """INSERT INTO memory_fts(memory_id, title, content, category)
           SELECT m.id, COALESCE(NULLIF(m.title, ''), m.key), m.content, m.category
           FROM memories m
           WHERE NOT EXISTS (
               SELECT 1 FROM memory_fts f WHERE f.memory_id = m.id
           )"""
    )


def _migration_v3(connection) -> None:
    _add_columns(connection, "pending_memories", {"existing_memory": "TEXT"})


def _migration_v4(connection) -> None:
    _add_columns(
        connection,
        "projects",
        {"importance": "REAL NOT NULL DEFAULT 0.5"},
    )
    previous_sequence = connection.execute(
        "SELECT seq FROM sqlite_sequence WHERE name = 'tasks'"
    ).fetchone()
    connection.execute(
        """CREATE TABLE tasks_phase6 (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            priority INTEGER NOT NULL DEFAULT 3 CHECK(priority BETWEEN 1 AND 5),
            status TEXT NOT NULL DEFAULT 'not_started'
                CHECK(status IN ('inbox', 'not_started', 'in_progress', 'blocked', 'completed', 'cancelled')),
            due_at TEXT,
            estimated_duration INTEGER CHECK(estimated_duration IS NULL OR estimated_duration BETWEEN 1 AND 1440),
            actual_duration INTEGER CHECK(actual_duration IS NULL OR actual_duration BETWEEN 0 AND 1440),
            importance REAL NOT NULL DEFAULT 0.5 CHECK(importance BETWEEN 0 AND 1),
            category TEXT NOT NULL DEFAULT 'general',
            start_at TEXT,
            preferred_window TEXT NOT NULL DEFAULT '{}',
            recurrence_rule TEXT,
            project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
            source_id TEXT REFERENCES memory_sources(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            completed_at TEXT
        )"""
    )
    connection.execute(
        """INSERT INTO tasks_phase6 (
            id, title, description, priority, status, due_at, estimated_duration,
            project_id, source_id, created_at, updated_at, completed_at
        )
        SELECT id, title, description, priority,
            CASE status WHEN 'open' THEN 'not_started' ELSE status END,
            due_at, estimated_duration, project_id, source_id, created_at, updated_at,
            completed_at
        FROM tasks"""
    )
    connection.execute("DROP TABLE tasks")
    connection.execute("ALTER TABLE tasks_phase6 RENAME TO tasks")
    if previous_sequence:
        current_sequence = connection.execute(
            "SELECT seq FROM sqlite_sequence WHERE name = 'tasks'"
        ).fetchone()
        if current_sequence is None:
            connection.execute(
                "INSERT INTO sqlite_sequence(name, seq) VALUES ('tasks', ?)",
                (previous_sequence[0],),
            )
        elif current_sequence[0] < previous_sequence[0]:
            connection.execute(
                "UPDATE sqlite_sequence SET seq = ? WHERE name = 'tasks'",
                (previous_sequence[0],),
            )
    connection.execute(
        """CREATE TABLE task_dependencies (
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            depends_on_task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(task_id, depends_on_task_id),
            CHECK(task_id != depends_on_task_id)
        )"""
    )
    connection.execute(
        "CREATE INDEX idx_tasks_status_due ON tasks(status, due_at)"
    )
    connection.execute(
        "CREATE INDEX idx_task_dependencies_dependency "
        "ON task_dependencies(depends_on_task_id)"
    )


def _migration_v5(connection) -> None:
    connection.execute(
        """CREATE TABLE event_exceptions (
            event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            occurrence_date TEXT NOT NULL,
            is_cancelled INTEGER NOT NULL DEFAULT 0 CHECK(is_cancelled IN (0, 1)),
            title TEXT,
            start_datetime TEXT,
            end_datetime TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(event_id, occurrence_date),
            CHECK((start_datetime IS NULL) = (end_datetime IS NULL))
        )"""
    )
    connection.execute(
        "CREATE INDEX idx_event_exceptions_date ON event_exceptions(occurrence_date)"
    )


def _migration_v6(connection) -> None:
    connection.execute(
        """CREATE TABLE plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_type TEXT NOT NULL CHECK(plan_type IN ('day', 'week')),
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            timezone TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'proposed'
                CHECK(status IN ('proposed', 'approved', 'rejected')),
            summary TEXT NOT NULL DEFAULT '',
            details TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            approved_at TEXT,
            rejected_at TEXT,
            CHECK(end_date >= start_date)
        )"""
    )
    connection.execute(
        """CREATE TABLE planned_time_blocks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
            task_id INTEGER REFERENCES tasks(id) ON DELETE SET NULL,
            task_title TEXT NOT NULL,
            start_datetime TEXT NOT NULL,
            end_datetime TEXT NOT NULL,
            estimated_duration INTEGER NOT NULL CHECK(estimated_duration BETWEEN 1 AND 1440),
            priority_score REAL NOT NULL,
            priority_explanation TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'proposed'
                CHECK(status IN ('proposed', 'scheduled', 'completed', 'skipped')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CHECK(end_datetime > start_datetime),
            UNIQUE(plan_id, task_id)
        )"""
    )
    connection.execute(
        "CREATE INDEX idx_plans_range_status ON plans(start_date, end_date, status)"
    )
    connection.execute(
        "CREATE INDEX idx_planned_blocks_time ON planned_time_blocks(start_datetime, end_datetime)"
    )


def _migration_v7(connection) -> None:
    connection.execute(
        """CREATE TABLE reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            body TEXT NOT NULL DEFAULT '',
            due_at TEXT NOT NULL,
            next_fire_at TEXT,
            timezone TEXT NOT NULL,
            recurrence_rule TEXT,
            task_id INTEGER REFERENCES tasks(id) ON DELETE SET NULL,
            event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,
            status TEXT NOT NULL DEFAULT 'active'
                CHECK(status IN ('active', 'paused', 'completed', 'cancelled')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    connection.execute(
        """CREATE TABLE reminder_deliveries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reminder_id INTEGER NOT NULL REFERENCES reminders(id) ON DELETE CASCADE,
            fire_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK(status IN ('pending', 'claimed', 'delivered', 'dismissed', 'snoozed', 'failed')),
            claimed_at TEXT,
            delivered_at TEXT,
            last_error TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(reminder_id, fire_at)
        )"""
    )
    connection.execute(
        "CREATE INDEX idx_reminders_due ON reminders(status, next_fire_at)"
    )
    connection.execute(
        "CREATE INDEX idx_reminder_deliveries_due "
        "ON reminder_deliveries(status, fire_at)"
    )


MIGRATIONS = {
    1: _migration_v1,
    2: _migration_v2,
    3: _migration_v3,
    4: _migration_v4,
    5: _migration_v5,
    6: _migration_v6,
    7: _migration_v7,
}


class Database:
    def __init__(
        self,
        path: str | Path,
        key: bytes | None = None,
        *,
        encrypted: bool = True,
        initialize: bool = True,
    ):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.encrypted = encrypted
        self.key = key
        if encrypted:
            if not isinstance(key, bytes) or len(key) != 32:
                raise DatabaseError("An unlocked 256-bit database key is required.")
            if self.path.exists() and self.path.stat().st_size == 0:
                raise DatabaseUnlockError("The encrypted database file is empty.")
            try:
                from sqlcipher3 import dbapi2 as sqlcipher
            except ImportError as exc:
                raise DatabaseError(
                    "SQLCipher is unavailable. Install backend requirements before starting JARVIS."
                ) from exc
            self._sqlite = sqlcipher
        else:
            self._sqlite = sqlite3
        if initialize:
            self.initialize()

    def connect(self):
        connection = self._sqlite.connect(str(self.path))
        try:
            if self.encrypted:
                connection.execute(f"PRAGMA key = \"x'{self.key.hex()}'\"")
                connection.execute("PRAGMA cipher_memory_security = ON")
                cipher_version = connection.execute("PRAGMA cipher_version").fetchone()
                if not cipher_version or not cipher_version[0]:
                    raise DatabaseError("The configured SQLite library does not provide SQLCipher.")
                try:
                    connection.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
                except self._sqlite.DatabaseError as exc:
                    raise DatabaseUnlockError(
                        "The encrypted database could not be opened with the protected key."
                    ) from exc
            connection.row_factory = self._sqlite.Row
            connection.execute("PRAGMA foreign_keys = ON")
            return connection
        except Exception:
            connection.close()
            raise

    def initialize(self) -> None:
        with closing(self.connect()) as connection:
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version > max(MIGRATIONS):
                raise DatabaseError(
                    f"Database schema version {version} is newer than this JARVIS build supports."
                )
            while version < max(MIGRATIONS):
                next_version = version + 1
                try:
                    connection.execute("BEGIN IMMEDIATE")
                    MIGRATIONS[next_version](connection)
                    connection.execute(f"PRAGMA user_version = {next_version}")
                    connection.commit()
                except DatabaseError:
                    connection.rollback()
                    raise
                except self._sqlite.Error as exc:
                    connection.rollback()
                    raise DatabaseError(
                        f"Database migration to version {next_version} failed."
                    ) from exc
                except Exception:
                    connection.rollback()
                    raise
                version = next_version

    def execute(self, query: str, parameters: tuple[Any, ...] = ()) -> int:
        with closing(self.connect()) as connection:
            cursor = connection.execute(query, parameters)
            connection.commit()
            if query.lstrip().upper().startswith("INSERT"):
                return cursor.lastrowid
            return cursor.rowcount

    @contextmanager
    def transaction(self):
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def fetch_all(self, query: str, parameters: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with closing(self.connect()) as connection:
            return [dict(row) for row in connection.execute(query, parameters).fetchall()]

    def fetch_one(self, query: str, parameters: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        rows = self.fetch_all(query, parameters)
        return rows[0] if rows else None
