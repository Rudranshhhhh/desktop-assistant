from __future__ import annotations

from ..memory.database import Database


class MemoryPolicy:
    AUTO_MEMORY_KEY = "memory:auto_enabled"
    CONFIRMATION_KEY = "memory:require_confirmation"

    def __init__(self, database: Database):
        self.database = database

    def settings(self) -> dict[str, bool]:
        values = {
            row["key"]: row["value"]
            for row in self.database.fetch_all(
                "SELECT key, value FROM preferences WHERE key IN (?, ?)",
                (self.AUTO_MEMORY_KEY, self.CONFIRMATION_KEY),
            )
        }
        return {
            "automatic_memory_enabled": values.get(self.AUTO_MEMORY_KEY, "1") == "1",
            "suggestions_require_confirmation": values.get(self.CONFIRMATION_KEY, "0") == "1",
        }

    def update(
        self,
        automatic_memory_enabled: bool,
        suggestions_require_confirmation: bool,
    ) -> dict[str, bool]:
        with self.database.transaction() as connection:
            for key, enabled in (
                (self.AUTO_MEMORY_KEY, automatic_memory_enabled),
                (self.CONFIRMATION_KEY, suggestions_require_confirmation),
            ):
                connection.execute(
                    "INSERT INTO preferences(key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                    "updated_at = CURRENT_TIMESTAMP",
                    (key, "1" if enabled else "0"),
                )
        return self.settings()
