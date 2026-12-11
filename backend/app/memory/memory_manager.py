from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from .database import Database
from .schemas import MemoryCandidate


_WORD_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9'-]{1,39}")
_CREDENTIAL_PATTERN = re.compile(
    r"\b(?:gsk_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{20,})\b"
    r"|\b(?:password|passcode|api key|access token|secret key|one[- ]time code|"
    r"verification code|otp)\s*(?:is|=|:)\s*\S+",
    re.IGNORECASE,
)
_SENSITIVE_PATTERN = re.compile(
    r"\b(?:diagnos(?:is|ed)|medication|prescription|medical condition|health record|"
    r"therapy|depression|anxiety|disability|religion|religious|political affiliation|"
    r"sexual orientation|ethnicity|race|union membership|immigration status|"
    r"criminal history|pregnan(?:t|cy)|hiv|social security number|ssn|passport number|"
    r"bank account|credit card number)\b",
    re.IGNORECASE,
)


def _json_value(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=_json_default)


def _json_default(value: Any):
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    raise TypeError(f"Unsupported JSON value: {type(value).__name__}")


def _memory_payload(memory: dict[str, Any]) -> dict[str, Any]:
    result = dict(memory)
    if isinstance(result.get("structured_data"), str):
        result["structured_data"] = json.loads(result["structured_data"])
    return result


def _snapshot(memory: dict[str, Any]) -> dict[str, Any]:
    return {
        key: _memory_payload(memory).get(key)
        for key in (
            "category",
            "memory_type",
            "key",
            "title",
            "content",
            "structured_data",
            "importance",
            "confidence",
            "source_type",
            "source_id",
            "is_temporary",
            "expires_at",
        )
    }


class MemoryManager:
    def __init__(self, database: Database, confirmation_ttl_days: int = 14):
        self.database = database
        self.confirmation_ttl_days = confirmation_ttl_days

    @staticmethod
    def _active_filter() -> str:
        return "(expires_at IS NULL OR expires_at > ?)"

    def list(
        self,
        query: str = "",
        category: str | None = None,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        clauses = []
        parameters: list[Any] = []
        if not include_archived:
            clauses.append("is_archived = 0")
        clauses.append(self._active_filter())
        parameters.append(datetime.now(timezone.utc).isoformat())
        if category:
            clauses.append("category = ?")
            parameters.append(category)
        where = f" WHERE {' AND '.join(clauses)}"
        if query.strip():
            terms = [term.replace('"', "") for term in _WORD_PATTERN.findall(query)]
            if not terms:
                return []
            match = " OR ".join(f'"{term}"' for term in terms)
            results = self.database.fetch_all(
                "SELECT memories.* FROM memory_fts JOIN memories "
                "ON memories.id = memory_fts.memory_id "
                f"{where} AND memory_fts MATCH ? "
                "ORDER BY bm25(memory_fts), memories.importance DESC, memories.updated_at DESC",
                tuple(parameters + [match]),
            )
        else:
            results = self.database.fetch_all(
                f"SELECT * FROM memories{where} ORDER BY updated_at DESC",
                tuple(parameters),
            )
        return [_memory_payload(memory) for memory in results]

    def save(
        self,
        category: str,
        key: str,
        content: str,
        *,
        memory_type: str = "fact",
        structured_data: dict[str, Any] | None = None,
        importance: float = 0.5,
        confidence: float = 1.0,
        source_type: str = "manual",
        source_id: str | None = None,
        is_temporary: bool = False,
        expires_at: datetime | str | None = None,
        change_reason: str = "Updated by the user.",
    ) -> dict[str, Any]:
        values = self._normalize_values(
            category,
            key,
            content,
            memory_type,
            structured_data or {},
            importance,
            confidence,
            source_type,
            source_id,
            is_temporary,
            expires_at,
        )
        with self.database.transaction() as connection:
            memory_id = self._save_in_transaction(connection, values, change_reason)
        return self.get(memory_id)

    @staticmethod
    def _normalize_values(
        category: str,
        key: str,
        content: str,
        memory_type: str,
        structured_data: dict[str, Any],
        importance: float,
        confidence: float,
        source_type: str,
        source_id: str | None,
        is_temporary: bool,
        expires_at: datetime | str | None,
    ) -> dict[str, Any]:
        key = key.strip()
        content = content.strip()
        if not category.strip() or not key or not content:
            raise ValueError("Memory category, title, and content are required.")
        if _CREDENTIAL_PATTERN.search(f"{key}\n{content}\n{_json_value(structured_data)}"):
            raise ValueError("Credentials and access tokens cannot be saved as memory.")
        if not 0 <= importance <= 1 or not 0 <= confidence <= 1:
            raise ValueError("Memory importance and confidence must be between zero and one.")
        if isinstance(expires_at, datetime):
            if expires_at.tzinfo is None:
                raise ValueError("Memory expiration must include a timezone.")
            expires_at = expires_at.astimezone(timezone.utc).isoformat()
        if is_temporary and expires_at is None:
            expires_at = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
        if not is_temporary and expires_at is not None:
            raise ValueError("Only temporary memories can have an expiration.")
        return {
            "category": category,
            "memory_type": memory_type,
            "key": key,
            "title": key,
            "content": content,
            "structured_data": _json_value(structured_data),
            "importance": float(importance),
            "confidence": float(confidence),
            "source_type": source_type,
            "source_id": source_id,
            "is_temporary": int(is_temporary),
            "expires_at": expires_at,
        }

    def _save_in_transaction(self, connection, values: dict[str, Any], reason: str) -> int:
        existing = connection.execute(
            "SELECT * FROM memories WHERE category = ? AND lower(key) = lower(?) "
            "ORDER BY id LIMIT 1",
            (values["category"], values["key"]),
        ).fetchone()
        if existing:
            existing_data = dict(existing)
            if (
                existing_data["content"] == values["content"]
                and existing_data["structured_data"] == values["structured_data"]
                and not existing_data["is_archived"]
            ):
                return int(existing_data["id"])
            connection.execute(
                "INSERT INTO memory_versions(memory_id, previous_value, new_value, change_reason) "
                "VALUES (?, ?, ?, ?)",
                (
                    existing_data["id"],
                    _json_value(_snapshot(existing_data)),
                    _json_value(values),
                    reason,
                ),
            )
            assignments = ", ".join(f'"{name}" = ?' for name in values)
            connection.execute(
                f"UPDATE memories SET {assignments}, updated_at = CURRENT_TIMESTAMP, "
                "is_archived = 0 WHERE id = ?",
                (*values.values(), existing_data["id"]),
            )
            return int(existing_data["id"])
        columns = ", ".join(f'"{name}"' for name in values)
        placeholders = ", ".join("?" for _ in values)
        cursor = connection.execute(
            f"INSERT INTO memories ({columns}) VALUES ({placeholders})",
            tuple(values.values()),
        )
        return int(cursor.lastrowid)

    def process_candidate(
        self,
        candidate: MemoryCandidate,
        *,
        source_conversation_id: str | None,
        require_confirmation: bool = False,
        force_confirmation: bool = False,
    ) -> dict[str, Any]:
        candidate_json = candidate.model_dump_json()
        if _CREDENTIAL_PATTERN.search(candidate_json):
            return {
                "status": "blocked",
                "reason": "Credentials and access tokens cannot be saved as memory.",
            }
        values = self._normalize_values(
            candidate.category,
            candidate.title,
            candidate.content,
            candidate.memory_type,
            candidate.structured_data,
            candidate.importance,
            candidate.confidence,
            "explicit_instruction" if candidate.explicit_request else candidate.source_type,
            source_conversation_id or candidate.source_id,
            candidate.is_temporary,
            candidate.expires_at,
        )
        with self.database.transaction() as connection:
            existing = connection.execute(
                "SELECT * FROM memories WHERE category = ? AND lower(key) = lower(?) "
                "AND is_archived = 0 ORDER BY id LIMIT 1",
                (values["category"], values["key"]),
            ).fetchone()
            if existing and (
                existing["content"] == values["content"]
                and existing["structured_data"] == values["structured_data"]
            ):
                return {"status": "duplicate", "memory": _memory_payload(dict(existing))}

            conflict = existing is not None
            sensitive = (
                candidate.sensitivity == "sensitive"
                or bool(_SENSITIVE_PATTERN.search(candidate_json))
            )
            needs_confirmation = (
                force_confirmation
                or require_confirmation
                or candidate.requires_confirmation
                or sensitive
                or candidate.confidence < 0.75
                or candidate.importance < 0.5
                or conflict
            )
            if needs_confirmation:
                if conflict:
                    reason = "This differs from an existing memory. Review it before updating."
                elif sensitive:
                    reason = "Sensitive personal information requires your approval."
                elif candidate.confidence < 0.75:
                    reason = "JARVIS is uncertain about this information."
                else:
                    reason = "Review this suggested memory before it is saved."
                pending_id = str(uuid.uuid4())
                candidate_data = candidate.model_dump(mode="json")
                candidate_data["source_id"] = source_conversation_id or candidate.source_id
                connection.execute(
                    "INSERT INTO pending_memories(id, candidate, reason, status, "
                    "source_conversation_id, expires_at, existing_memory) "
                    "VALUES (?, ?, ?, 'pending', ?, ?, ?)",
                    (
                        pending_id,
                        _json_value(candidate_data),
                        reason,
                        source_conversation_id,
                        (
                            datetime.now(timezone.utc)
                            + timedelta(days=self.confirmation_ttl_days)
                        ).isoformat(),
                        _json_value(_snapshot(dict(existing))) if conflict else None,
                    ),
                )
                return {
                    "status": "pending",
                    "pending_id": pending_id,
                    "reason": reason,
                    "candidate": candidate_data,
                }
            memory_id = self._save_in_transaction(
                connection, values, "Automatically saved from a conversation."
            )
        return {"status": "saved", "memory": self.get(memory_id)}

    def confirm_pending(self, pending_id: str) -> dict[str, Any] | None:
        with self.database.transaction() as connection:
            row = connection.execute(
                "SELECT * FROM pending_memories WHERE id = ? AND status = 'pending'",
                (pending_id,),
            ).fetchone()
            if not row:
                return None
            if row["expires_at"] and row["expires_at"] <= datetime.now(timezone.utc).isoformat():
                connection.execute(
                    "UPDATE pending_memories SET status = 'expired' WHERE id = ?",
                    (pending_id,),
                )
                return None
            candidate = MemoryCandidate.model_validate(json.loads(row["candidate"]))
            values = self._normalize_values(
                candidate.category,
                candidate.title,
                candidate.content,
                candidate.memory_type,
                candidate.structured_data,
                candidate.importance,
                candidate.confidence,
                "explicit_instruction" if candidate.explicit_request else candidate.source_type,
                row["source_conversation_id"] or candidate.source_id,
                candidate.is_temporary,
                candidate.expires_at,
            )
            memory_id = self._save_in_transaction(
                connection, values, "Approved from the pending memory review."
            )
            connection.execute(
                "UPDATE pending_memories SET status = 'confirmed' WHERE id = ?",
                (pending_id,),
            )
        return self.get(memory_id)

    def reject_pending(self, pending_id: str) -> bool:
        return self.database.execute(
            "UPDATE pending_memories SET status = 'rejected' "
            "WHERE id = ? AND status = 'pending'",
            (pending_id,),
        ) > 0

    def list_pending(self) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc).isoformat()
        self.database.execute(
            "UPDATE pending_memories SET status = 'expired' "
            "WHERE status = 'pending' AND expires_at IS NOT NULL AND expires_at <= ?",
            (now,),
        )
        records = self.database.fetch_all(
            "SELECT * FROM pending_memories WHERE status = 'pending' ORDER BY created_at DESC"
        )
        for record in records:
            record["candidate"] = json.loads(record["candidate"])
            record["existing_memory"] = (
                json.loads(record["existing_memory"])
                if record.get("existing_memory")
                else None
            )
        return records

    def update_pending(self, pending_id: str, candidate: MemoryCandidate) -> bool:
        self._normalize_values(
            candidate.category,
            candidate.title,
            candidate.content,
            candidate.memory_type,
            candidate.structured_data,
            candidate.importance,
            candidate.confidence,
            candidate.source_type,
            candidate.source_id,
            candidate.is_temporary,
            candidate.expires_at,
        )
        return self.database.execute(
            "UPDATE pending_memories SET candidate = ?, "
            "reason = 'Edited for review by the user.' "
            "WHERE id = ? AND status = 'pending'",
            (candidate.model_dump_json(), pending_id),
        ) > 0

    def get(self, memory_id: int) -> dict[str, Any] | None:
        row = self.database.fetch_one("SELECT * FROM memories WHERE id = ?", (memory_id,))
        return _memory_payload(row) if row else None

    def update(self, memory_id: int, values: dict[str, Any]) -> dict[str, Any] | None:
        with self.database.transaction() as connection:
            existing = connection.execute(
                "SELECT * FROM memories WHERE id = ?", (memory_id,)
            ).fetchone()
            if not existing:
                return None
            old = dict(existing)
            updated = {
                **_snapshot(old),
                **{key: value for key, value in values.items() if value is not None},
            }
            edited_key = values.get("key") or values.get("title") or updated["key"]
            normalized = self._normalize_values(
                updated["category"],
                edited_key,
                updated["content"],
                updated["memory_type"],
                updated["structured_data"],
                updated["importance"],
                updated["confidence"],
                updated["source_type"],
                updated["source_id"],
                bool(updated["is_temporary"]),
                updated["expires_at"],
            )
            if _snapshot(old) != {
                **normalized,
                "structured_data": json.loads(normalized["structured_data"]),
            }:
                connection.execute(
                    "INSERT INTO memory_versions(memory_id, previous_value, new_value, change_reason) "
                    "VALUES (?, ?, ?, ?)",
                    (
                        memory_id,
                        _json_value(_snapshot(old)),
                        _json_value(normalized),
                        "Edited in the memory dashboard.",
                    ),
                )
                assignments = ", ".join(f'"{name}" = ?' for name in normalized)
                connection.execute(
                    f"UPDATE memories SET {assignments}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (*normalized.values(), memory_id),
                )
        return self.get(memory_id)

    def delete(self, memory_id: int) -> bool:
        return self.database.execute("DELETE FROM memories WHERE id = ?", (memory_id,)) > 0

    def archive(self, memory_id: int, archived: bool = True) -> bool:
        return self.database.execute(
            "UPDATE memories SET is_archived = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (int(archived), memory_id),
        ) > 0

    def versions(self, memory_id: int) -> list[dict[str, Any]]:
        versions = self.database.fetch_all(
            "SELECT * FROM memory_versions WHERE memory_id = ? ORDER BY changed_at DESC, id DESC",
            (memory_id,),
        )
        for version in versions:
            version["previous_value"] = json.loads(version["previous_value"])
            version["new_value"] = json.loads(version["new_value"])
        return versions

    def context(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        memories = self.list(query)[:max(1, min(limit, 10))]
        for memory in memories:
            self.database.execute(
                "UPDATE memories SET last_accessed_at = CURRENT_TIMESTAMP WHERE id = ?",
                (memory["id"],),
            )
        return memories
