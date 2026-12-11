from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from .database import Database


_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9'-]{1,39}")


class MemoryRetriever:
    def __init__(self, database: Database, max_results: int = 5, max_context_characters: int = 2400):
        self.database = database
        self.max_results = max(1, min(max_results, 10))
        self.max_context_characters = max_context_characters

    def retrieve(self, query: str, limit: int | None = None) -> list[dict[str, Any]]:
        terms = [term.replace('"', "") for term in _TOKEN.findall(query)]
        if not terms:
            return []
        match = " OR ".join(f'"{term}"' for term in terms)
        now = datetime.now(timezone.utc).isoformat()
        maximum = max(1, min(limit or self.max_results, self.max_results))
        rows = self.database.fetch_all(
            """SELECT m.*, bm25(memory_fts) AS lexical_rank
               FROM memory_fts
               JOIN memories m ON m.id = memory_fts.memory_id
               WHERE memory_fts MATCH ?
                 AND m.is_archived = 0
                 AND (m.expires_at IS NULL OR m.expires_at > ?)
               ORDER BY bm25(memory_fts), m.importance DESC, m.updated_at DESC
               LIMIT ?""",
            (match, now, maximum * 4),
        )
        ranked = []
        count = max(1, len(rows))
        current = datetime.now(timezone.utc)
        for rank, row in enumerate(rows):
            item = dict(row)
            try:
                updated = datetime.fromisoformat(item["updated_at"])
                if updated.tzinfo is None:
                    updated = updated.replace(tzinfo=timezone.utc)
                age_days = max(0, (current - updated.astimezone(timezone.utc)).days)
            except (TypeError, ValueError):
                age_days = 365
            recency = 1 / (1 + age_days / 30)
            lexical = 1 - rank / count
            item["relevance"] = (
                lexical * 0.6
                + float(item["importance"]) * 0.2
                + float(item["confidence"]) * 0.15
                + recency * 0.05
            )
            item["structured_data"] = json.loads(item["structured_data"])
            item.pop("lexical_rank", None)
            ranked.append(item)
        ranked.sort(key=lambda item: item["relevance"], reverse=True)
        selected = ranked[:maximum]
        if selected:
            with self.database.transaction() as connection:
                connection.executemany(
                    "UPDATE memories SET last_accessed_at = CURRENT_TIMESTAMP WHERE id = ?",
                    [(item["id"],) for item in selected],
                )
        return selected

    def context_text(self, query: str) -> str:
        records = self.retrieve(query)
        if not records:
            return ""
        lines = []
        remaining = self.max_context_characters
        for record in records:
            line = (
                f"- [{record['category']}; confirmed; source={record['source_type']}] "
                f"{record['title']}: {record['content']}"
            )
            if record["structured_data"]:
                structured = json.dumps(record["structured_data"], ensure_ascii=False)
                line += f" ({structured})"
            line = line[:remaining]
            if not line:
                break
            lines.append(line)
            remaining -= len(line) + 1
            if remaining <= 0:
                break
        return "\n".join(lines)
