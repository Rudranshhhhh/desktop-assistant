from __future__ import annotations

from typing import Any

from .database import Database


class MemoryManager:
    def __init__(self, database: Database):
        self.database = database

    def list(self, query: str = "", category: str | None = None) -> list[dict[str, Any]]:
        clauses = []
        parameters: list[str] = []
        if query.strip():
            clauses.append("(key LIKE ? OR content LIKE ?)")
            pattern = f"%{query.strip()}%"
            parameters.extend([pattern, pattern])
        if category:
            clauses.append("category = ?")
            parameters.append(category)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        return self.database.fetch_all(
            f"SELECT * FROM memories{where} ORDER BY updated_at DESC",
            tuple(parameters),
        )

    def save(self, category: str, key: str, content: str) -> dict[str, Any]:
        existing = self.database.fetch_one(
            "SELECT id FROM memories WHERE category = ? AND key = ?",
            (category, key),
        )
        if existing:
            self.database.execute(
                "UPDATE memories SET content = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (content, existing["id"]),
            )
            return self.get(existing["id"])
        memory_id = self.database.execute(
            "INSERT INTO memories (category, key, content) VALUES (?, ?, ?)",
            (category, key, content),
        )
        return self.get(memory_id)

    def get(self, memory_id: int) -> dict[str, Any] | None:
        return self.database.fetch_one("SELECT * FROM memories WHERE id = ?", (memory_id,))

    def delete(self, memory_id: int) -> bool:
        return self.database.execute("DELETE FROM memories WHERE id = ?", (memory_id,)) > 0

    def context(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        return self.list(query, None)[:limit]
