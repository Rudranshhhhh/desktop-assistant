from __future__ import annotations

import json
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from .database import Database
from .priority_engine import PriorityEngine
from .recurrence_engine import RecurrenceEngine
from .schemas import ExtractedTaskCandidate


class LifeManager:
    def __init__(self, database: Database):
        self.database = database
        self.priority_engine = PriorityEngine()
        self.recurrence_engine = RecurrenceEngine()

    def projects(self, status: str | None = None) -> list[dict[str, Any]]:
        if status:
            rows = self.database.fetch_all(
                "SELECT * FROM projects WHERE status = ? ORDER BY updated_at DESC",
                (status,),
            )
        else:
            rows = self.database.fetch_all(
                "SELECT * FROM projects ORDER BY updated_at DESC"
            )
        for row in rows:
            row["metadata"] = json.loads(row["metadata"] or "{}")
        return rows

    def project_summary(self, project_id: int) -> dict[str, Any] | None:
        project = next(
            (item for item in self.projects() if item["id"] == project_id),
            None,
        )
        if project is None:
            return None
        project_tasks = [
            task for task in self.tasks()
            if task["project_id"] == project_id
        ]
        tracked_tasks = [
            task for task in project_tasks if task["status"] != "cancelled"
        ]
        completed = [
            task for task in tracked_tasks if task["status"] == "completed"
        ]
        active = [
            task for task in tracked_tasks
            if task["status"] not in {"completed", "cancelled"}
        ]
        active.sort(key=lambda task: (task["due_at"] is None, task["due_at"] or ""))
        now = datetime.now(timezone.utc)
        preferences = self.schedule_preferences() or {}
        configured_timezone = preferences.get("timezone")

        def normalized_deadline(task: dict[str, Any]) -> datetime | None:
            if not task["due_at"]:
                return None
            due_at = datetime.fromisoformat(task["due_at"])
            if due_at.tzinfo is None or due_at.utcoffset() is None:
                if not configured_timezone:
                    return None
                due_at = due_at.replace(tzinfo=ZoneInfo(configured_timezone))
            return due_at.astimezone(timezone.utc)

        dated_active = [(task, normalized_deadline(task)) for task in active]
        overdue = [
            task for task, due_at in dated_active
            if due_at is not None and due_at < now
        ]
        upcoming = [
            task for task, due_at in dated_active
            if due_at is not None and due_at >= now
        ]
        unclassified_deadlines = [
            task for task, due_at in dated_active
            if task["due_at"] and due_at is None
        ]
        recommended = next(
            (
                task for task in self.prioritized_tasks()
                if task["project_id"] == project_id
            ),
            None,
        )
        recent_activity = sorted(
            project_tasks,
            key=lambda task: task.get("updated_at") or "",
            reverse=True,
        )[:5]
        return {
            "project": project,
            "active_tasks": active,
            "completed_task_count": len(completed),
            "cancelled_task_count": sum(
                task["status"] == "cancelled" for task in project_tasks
            ),
            "task_count": len(tracked_tasks),
            "progress_percent": (
                round(len(completed) * 100 / len(tracked_tasks), 1)
                if tracked_tasks
                else None
            ),
            "overdue_tasks": overdue,
            "upcoming_deadlines": upcoming,
            "unclassified_deadlines": unclassified_deadlines,
            "recent_activity": recent_activity,
            "next_recommended_action": recommended,
        }

    def create_project(self, values: dict[str, Any]) -> dict[str, Any]:
        name = values["name"].strip()
        if self.database.fetch_one("SELECT id FROM projects WHERE name = ?", (name,)):
            raise ValueError("A project with this name already exists.")
        cursor = self.database.execute(
            "INSERT INTO projects(name, description, status, importance, start_date, "
            "target_date, metadata, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (
                name,
                values["description"],
                values["status"],
                values.get("importance", 0.5),
                _iso(values["start_date"]),
                _iso(values["target_date"]),
                json.dumps(values["metadata"], ensure_ascii=False),
            ),
        )
        row = self.database.fetch_one("SELECT * FROM projects WHERE id = ?", (cursor,))
        row["metadata"] = json.loads(row["metadata"] or "{}")
        return row

    def update_project(self, project_id: int, values: dict[str, Any]) -> dict[str, Any] | None:
        if not self.database.fetch_one("SELECT id FROM projects WHERE id = ?", (project_id,)):
            return None
        name = values["name"].strip()
        duplicate = self.database.fetch_one(
            "SELECT id FROM projects WHERE name = ? AND id != ?",
            (name, project_id),
        )
        if duplicate:
            raise ValueError("A project with this name already exists.")
        self.database.execute(
            "UPDATE projects SET name = ?, description = ?, status = ?, importance = ?, "
            "start_date = ?, target_date = ?, metadata = ?, updated_at = CURRENT_TIMESTAMP "
            "WHERE id = ?",
            (
                name,
                values["description"],
                values["status"],
                values.get("importance", 0.5),
                _iso(values["start_date"]),
                _iso(values["target_date"]),
                json.dumps(values["metadata"], ensure_ascii=False),
                project_id,
            ),
        )
        row = self.database.fetch_one("SELECT * FROM projects WHERE id = ?", (project_id,))
        row["metadata"] = json.loads(row["metadata"] or "{}")
        return row

    def tasks(self, status: str | None = None) -> list[dict[str, Any]]:
        if status:
            rows = self.database.fetch_all(
                "SELECT * FROM tasks WHERE status = ? ORDER BY due_at IS NULL, due_at",
                (status,),
            )
        else:
            rows = self.database.fetch_all(
                "SELECT * FROM tasks ORDER BY due_at IS NULL, due_at, created_at DESC"
            )
        return [_task_result(row) for row in rows]

    def prioritized_tasks(self) -> list[dict[str, Any]]:
        rows = self.database.fetch_all(
            """SELECT tasks.*,
                COALESCE(projects.importance, 0.5) AS project_importance,
                projects.target_date AS project_target_date,
                EXISTS(
                    SELECT 1 FROM task_dependencies
                    JOIN tasks prerequisite ON prerequisite.id = task_dependencies.depends_on_task_id
                    WHERE task_dependencies.task_id = tasks.id
                    AND prerequisite.status != 'completed'
                ) AS has_unmet_dependencies
            FROM tasks
            LEFT JOIN projects ON projects.id = tasks.project_id
            WHERE tasks.status IN ('inbox', 'not_started', 'in_progress', 'blocked')
            """
        )
        ranked = self.priority_engine.rank([_task_result(row) for row in rows])
        return ranked

    def create_task(self, values: dict[str, Any]) -> dict[str, Any]:
        source_id = values.get("source_id")
        if values["project_id"] and not self.database.fetch_one(
            "SELECT id FROM projects WHERE id = ?", (values["project_id"],)
        ):
            raise ValueError("Task project does not exist.")
        if source_id and not self.database.fetch_one(
            "SELECT id FROM memory_sources WHERE id = ?", (source_id,)
        ):
            raise ValueError("Task source does not exist.")
        preferred_window = values.get("preferred_window")
        if hasattr(preferred_window, "model_dump"):
            preferred_window = preferred_window.model_dump(exclude_none=True)
        cursor = self.database.execute(
            "INSERT INTO tasks(title, description, priority, status, due_at, "
            "estimated_duration, actual_duration, importance, category, start_at, "
            "preferred_window, recurrence_rule, project_id, source_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                values["title"].strip(),
                values["description"],
                values["priority"],
                values["status"],
                _iso(values["due_at"]),
                values["estimated_duration"],
                values.get("actual_duration"),
                values.get("importance", 0.5),
                values.get("category", "general").strip(),
                _iso(values.get("start_at")),
                json.dumps(preferred_window or {}, ensure_ascii=False),
                values.get("recurrence_rule"),
                values["project_id"],
                source_id,
            ),
        )
        return _task_result(
            self.database.fetch_one("SELECT * FROM tasks WHERE id = ?", (cursor,))
        )

    def create_extracted_task(
        self,
        candidate: ExtractedTaskCandidate,
        conversation_id: str,
        timezone_name: str,
    ) -> tuple[bool, dict[str, Any]]:
        zone = ZoneInfo(timezone_name)
        due_date = candidate.due_date
        if due_date is None and candidate.due_weekday is not None:
            local_today = datetime.now(zone).date()
            delta = (candidate.due_weekday - local_today.weekday()) % 7
            due_date = local_today + timedelta(days=delta)
        due_at = (
            datetime.combine(due_date, time(23, 59), zone)
            .astimezone(timezone.utc)
            .isoformat()
            if due_date
            else None
        )
        with self.database.transaction() as connection:
            duplicate = connection.execute(
                "SELECT * FROM tasks WHERE lower(title) = lower(?) AND status IN "
                "('inbox', 'not_started', 'in_progress', 'blocked') "
                "AND due_at IS ? ORDER BY id LIMIT 1",
                (candidate.title, due_at),
            ).fetchone()
            if duplicate:
                return False, _task_result(dict(duplicate))
            source_id = str(uuid.uuid4())
            connection.execute(
                "INSERT INTO memory_sources(id, source_type, source_name, metadata) "
                "VALUES (?, 'conversation', 'Conversation task extraction', ?)",
                (
                    source_id,
                    json.dumps({"conversation_id": conversation_id}),
                ),
            )
            cursor = connection.execute(
                "INSERT INTO tasks(title, description, priority, status, due_at, "
                "estimated_duration, source_id) "
                "VALUES (?, ?, ?, 'not_started', ?, ?, ?)",
                (
                    candidate.title,
                    candidate.description,
                    candidate.priority,
                    due_at,
                    candidate.estimated_duration,
                    source_id,
                ),
            )
            task = connection.execute(
                "SELECT * FROM tasks WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
            return True, _task_result(dict(task))

    def update_task(self, task_id: int, values: dict[str, Any]) -> dict[str, Any] | None:
        if not self.database.fetch_one("SELECT id FROM tasks WHERE id = ?", (task_id,)):
            return None
        project_id = values.get("project_id")
        if project_id and not self.database.fetch_one(
            "SELECT id FROM projects WHERE id = ?", (project_id,)
        ):
            raise ValueError("Task project does not exist.")
        source_id = values.get("source_id")
        if source_id and not self.database.fetch_one(
            "SELECT id FROM memory_sources WHERE id = ?", (source_id,)
        ):
            raise ValueError("Task source does not exist.")
        current = self.database.fetch_one(
            "SELECT completed_at FROM tasks WHERE id = ?", (task_id,)
        )
        completed_at = current["completed_at"]
        if values["status"] == "completed" and not completed_at:
            completed_at = datetime.now(timezone.utc).isoformat()
        elif values["status"] != "completed":
            completed_at = None
        preferred_window = values.get("preferred_window")
        if hasattr(preferred_window, "model_dump"):
            preferred_window = preferred_window.model_dump(exclude_none=True)
        self.database.execute(
            "UPDATE tasks SET title = ?, description = ?, priority = ?, status = ?, "
            "due_at = ?, estimated_duration = ?, actual_duration = ?, importance = ?, "
            "category = ?, start_at = ?, preferred_window = ?, recurrence_rule = ?, "
            "project_id = ?, source_id = ?, "
            "completed_at = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (
                values["title"].strip(),
                values["description"],
                values["priority"],
                values["status"],
                _iso(values["due_at"]),
                values["estimated_duration"],
                values.get("actual_duration"),
                values.get("importance", 0.5),
                values.get("category", "general").strip(),
                _iso(values.get("start_at")),
                json.dumps(preferred_window or {}, ensure_ascii=False),
                values.get("recurrence_rule"),
                project_id,
                source_id,
                completed_at,
                task_id,
            ),
        )
        return _task_result(
            self.database.fetch_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        )

    def complete_task(self, task_id: int) -> dict[str, Any] | None:
        changed = self.database.execute(
            "UPDATE tasks SET status = 'completed', completed_at = ?, "
            "updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status != 'completed'",
            (datetime.now(timezone.utc).isoformat(), task_id),
        )
        if not changed and not self.database.fetch_one(
            "SELECT id FROM tasks WHERE id = ?", (task_id,)
        ):
            return None
        return _task_result(
            self.database.fetch_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        )

    def add_task_dependency(self, task_id: int, depends_on_task_id: int) -> dict[str, int]:
        if task_id == depends_on_task_id:
            raise ValueError("A task cannot depend on itself.")
        with self.database.transaction() as connection:
            task_ids = {
                row["id"]
                for row in connection.execute(
                    "SELECT id FROM tasks WHERE id IN (?, ?)",
                    (task_id, depends_on_task_id),
                ).fetchall()
            }
            if task_ids != {task_id, depends_on_task_id}:
                raise ValueError("Both tasks must exist.")
            cycle = connection.execute(
                """WITH RECURSIVE prerequisites(task_id) AS (
                    SELECT depends_on_task_id FROM task_dependencies WHERE task_id = ?
                    UNION
                    SELECT dependency.depends_on_task_id
                    FROM task_dependencies dependency
                    JOIN prerequisites prior ON dependency.task_id = prior.task_id
                )
                SELECT 1 FROM prerequisites WHERE task_id = ? LIMIT 1""",
                (depends_on_task_id, task_id),
            ).fetchone()
            if cycle:
                raise ValueError("This dependency would create a task cycle.")
            connection.execute(
                "INSERT INTO task_dependencies(task_id, depends_on_task_id) "
                "VALUES (?, ?)",
                (task_id, depends_on_task_id),
            )
        return {"task_id": task_id, "depends_on_task_id": depends_on_task_id}

    def events(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[dict[str, Any]]:
        lower = start or datetime.now(timezone.utc)
        upper = end or lower + timedelta(days=30)
        if lower.tzinfo is None or upper.tzinfo is None or upper <= lower:
            raise ValueError("Event range must use timezone-aware increasing datetimes.")
        lower_utc = _iso(lower)
        upper_utc = _iso(upper)
        rows = self.database.fetch_all(
            """SELECT * FROM events
            WHERE is_archived = 0 AND (
                (start_datetime <= ? AND (recurrence_rule IS NOT NULL OR end_datetime >= ?))
                OR EXISTS(
                    SELECT 1 FROM event_exceptions exception
                    WHERE exception.event_id = events.id
                    AND exception.start_datetime IS NOT NULL
                    AND exception.start_datetime < ?
                    AND exception.end_datetime > ?
                )
            ) """
            "ORDER BY start_datetime",
            (upper_utc, lower_utc, upper_utc, lower_utc),
        )
        exceptions_by_event: dict[int, dict[str, dict[str, Any]]] = {}
        for exception in self.database.fetch_all("SELECT * FROM event_exceptions"):
            exceptions_by_event.setdefault(exception["event_id"], {})[
                exception["occurrence_date"]
            ] = exception
        upcoming = []
        for row in rows:
            if row["recurrence_rule"]:
                occurrences = self.recurrence_engine.expand(row, lower, upper)
                seen_dates = {item["occurrence_date"] for item in occurrences}
                for occurrence_key, exception in exceptions_by_event.get(
                    row["id"], {}
                ).items():
                    if (
                        occurrence_key not in seen_dates
                        and not exception["is_cancelled"]
                        and exception["start_datetime"]
                    ):
                        modified_start = datetime.fromisoformat(
                            exception["start_datetime"]
                        )
                        modified_end = datetime.fromisoformat(
                            exception["end_datetime"]
                        )
                        if modified_start < upper and modified_end > lower:
                            modified = dict(row)
                            modified["occurrence_date"] = occurrence_key
                            modified["start_datetime"] = exception["start_datetime"]
                            modified["end_datetime"] = exception["end_datetime"]
                            modified["has_exception"] = True
                            if exception["title"]:
                                modified["title"] = exception["title"]
                            occurrences.append(modified)
            else:
                occurrence = dict(row)
                occurrence["occurrence_date"] = datetime.fromisoformat(
                    row["start_datetime"]
                ).astimezone(ZoneInfo(row["timezone"])).date().isoformat()
                occurrences = [occurrence]
            for occurrence in occurrences:
                exception = exceptions_by_event.get(row["id"], {}).get(
                    occurrence["occurrence_date"]
                )
                if exception and exception["is_cancelled"]:
                    continue
                if exception:
                    if exception["title"]:
                        occurrence["title"] = exception["title"]
                    if exception["start_datetime"]:
                        occurrence["start_datetime"] = exception["start_datetime"]
                        occurrence["end_datetime"] = exception["end_datetime"]
                    occurrence["has_exception"] = True
                start_at = datetime.fromisoformat(occurrence["start_datetime"])
                end_at = datetime.fromisoformat(occurrence["end_datetime"])
                if start_at < upper and end_at > lower:
                    upcoming.append(occurrence)
        return sorted(upcoming, key=lambda event: event["start_datetime"])

    def create_event_exception(
        self,
        event_id: int,
        occurrence_date: date,
        values: dict[str, Any],
    ) -> dict[str, Any]:
        event = self.database.fetch_one(
            "SELECT * FROM events WHERE id = ? AND is_archived = 0", (event_id,)
        )
        if not event:
            raise ValueError("Event not found.")
        if not event["recurrence_rule"]:
            raise ValueError("Exceptions can only be added to recurring events.")
        zone = ZoneInfo(event["timezone"])
        local_start = datetime.combine(
            occurrence_date - timedelta(days=1), time.min, zone
        )
        local_end = datetime.combine(
            occurrence_date + timedelta(days=2), time.min, zone
        )
        matches = self.recurrence_engine.expand(
            event,
            local_start.astimezone(timezone.utc),
            local_end.astimezone(timezone.utc),
        )
        if not any(item["occurrence_date"] == occurrence_date.isoformat() for item in matches):
            raise ValueError("The selected date is not an occurrence of this event.")
        self.database.execute(
            """INSERT INTO event_exceptions(
                event_id, occurrence_date, is_cancelled, title, start_datetime,
                end_datetime, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(event_id, occurrence_date) DO UPDATE SET
                is_cancelled = excluded.is_cancelled,
                title = excluded.title,
                start_datetime = excluded.start_datetime,
                end_datetime = excluded.end_datetime,
                updated_at = CURRENT_TIMESTAMP""",
            (
                event_id,
                occurrence_date.isoformat(),
                int(values["cancelled"]),
                values.get("title"),
                _iso(values.get("start_datetime")),
                _iso(values.get("end_datetime")),
            ),
        )
        return self.database.fetch_one(
            "SELECT * FROM event_exceptions WHERE event_id = ? AND occurrence_date = ?",
            (event_id, occurrence_date.isoformat()),
        )

    def delete_event_exception(self, event_id: int, occurrence_date: date) -> bool:
        return self.database.execute(
            "DELETE FROM event_exceptions WHERE event_id = ? AND occurrence_date = ?",
            (event_id, occurrence_date.isoformat()),
        ) > 0

    def schedule_preferences(self) -> dict[str, Any] | None:
        row = self.database.fetch_one(
            "SELECT value FROM preferences WHERE key = 'life:schedule_preferences'"
        )
        return json.loads(row["value"]) if row else None

    def update_schedule_preferences(self, values: dict[str, Any]) -> dict[str, Any]:
        if hasattr(values, "model_dump"):
            values = values.model_dump()
        serialized = json.dumps(values, ensure_ascii=False)
        self.database.execute(
            """INSERT INTO preferences(key, value, updated_at)
            VALUES ('life:schedule_preferences', ?, CURRENT_TIMESTAMP)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value, updated_at = CURRENT_TIMESTAMP""",
            (serialized,),
        )
        return values

    def context_text(
        self,
        query: str,
        limit: int = 5,
        now: datetime | None = None,
    ) -> str:
        lowered = query.casefold()
        date_query = any(word in lowered for word in ("today", "tomorrow", "week", "free"))
        needs_tasks = date_query or any(
            word in lowered for word in ("task", "deadline", "assignment")
        )
        needs_events = date_query or any(
            word in lowered for word in ("class", "timetable", "schedule", "event")
        )
        needs_projects = "project" in lowered
        if not (needs_tasks or needs_events or needs_projects):
            return ""
        reference_time = now or datetime.now(timezone.utc)
        if reference_time.tzinfo is None or reference_time.utcoffset() is None:
            raise ValueError("Life-management context requires an aware current time.")
        until = reference_time + timedelta(days=7)
        lines = []
        if needs_tasks:
            tasks = self.database.fetch_all(
                "SELECT title, description, due_at, status FROM tasks "
                "WHERE status IN ('inbox', 'not_started', 'in_progress', 'blocked') "
                "AND due_at >= ? AND due_at <= ? "
                "ORDER BY due_at LIMIT ?",
                (reference_time.isoformat(), until.isoformat(), limit),
            )
            lines.extend(
                f"- Task: {row['title']} (due {row['due_at']}; {row['status']})"
                for row in tasks
            )
        if needs_events:
            events = self.events(reference_time, until)
            seen_occurrences = set()
            for row in events:
                occurrence_key = (
                    row["id"],
                    row.get("occurrence_date"),
                    row["start_datetime"],
                    row["end_datetime"],
                )
                if occurrence_key in seen_occurrences:
                    continue
                seen_occurrences.add(occurrence_key)
                zone = ZoneInfo(row["timezone"])
                start = datetime.fromisoformat(row["start_datetime"]).astimezone(zone)
                end = datetime.fromisoformat(row["end_datetime"]).astimezone(zone)
                lines.append(
                    f"- Event: {row['title']} at {start.isoformat()} to {end.isoformat()}"
                    + (f" ({row['location']})" if row["location"] else "")
                )
        if needs_projects:
            projects = self.database.fetch_all(
                "SELECT name, description, status, target_date FROM projects "
                "WHERE status IN ('active', 'paused') ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            )
            lines.extend(
                f"- Project: {row['name']} ({row['status']})"
                + (f"; target {row['target_date']}" if row["target_date"] else "")
                for row in projects
            )
        return "\n".join(lines[:limit * 2])

    def create_event(self, values: dict[str, Any]) -> dict[str, Any]:
        source_id = values["source_id"]
        if source_id and not self.database.fetch_one(
            "SELECT id FROM memory_sources WHERE id = ?", (source_id,)
        ):
            raise ValueError("Event source does not exist.")
        cursor = self.database.execute(
            "INSERT INTO events(title, description, event_type, start_datetime, "
            "end_datetime, timezone, recurrence_rule, location, source_id, "
            "timetable_import_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                values["title"].strip(),
                values["description"],
                values["event_type"],
                _iso(values["start_datetime"]),
                _iso(values["end_datetime"]),
                values["timezone"],
                values["recurrence_rule"],
                values["location"],
                source_id,
                values["timetable_import_id"],
            ),
        )
        return self.database.fetch_one("SELECT * FROM events WHERE id = ?", (cursor,))

    def update_event(self, event_id: int, values: dict[str, Any]) -> dict[str, Any] | None:
        if not self.database.fetch_one(
            "SELECT id FROM events WHERE id = ? AND is_archived = 0", (event_id,)
        ):
            return None
        source_id = values["source_id"]
        if source_id and not self.database.fetch_one(
            "SELECT id FROM memory_sources WHERE id = ?", (source_id,)
        ):
            raise ValueError("Event source does not exist.")
        self.database.execute(
            "UPDATE events SET title = ?, description = ?, event_type = ?, "
            "start_datetime = ?, end_datetime = ?, timezone = ?, recurrence_rule = ?, "
            "location = ?, source_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (
                values["title"].strip(),
                values["description"],
                values["event_type"],
                _iso(values["start_datetime"]),
                _iso(values["end_datetime"]),
                values["timezone"],
                values["recurrence_rule"],
                values["location"],
                source_id,
                event_id,
            ),
        )
        return self.database.fetch_one("SELECT * FROM events WHERE id = ?", (event_id,))

    def delete_task(self, task_id: int) -> bool:
        return self.database.execute("DELETE FROM tasks WHERE id = ?", (task_id,)) > 0

    def delete_project(self, project_id: int) -> bool:
        return self.database.execute("DELETE FROM projects WHERE id = ?", (project_id,)) > 0

    def delete_event(self, event_id: int) -> bool:
        return self.database.execute(
            "UPDATE events SET is_archived = 1, updated_at = CURRENT_TIMESTAMP "
            "WHERE id = ? AND is_archived = 0",
            (event_id,),
        ) > 0


def _iso(value: datetime | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("Datetime values must include a timezone.")
        return value.astimezone(timezone.utc).isoformat()
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Datetime values must include a timezone.")
    return parsed.astimezone(timezone.utc).isoformat()


def _task_result(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    result = dict(row)
    preferred_window = result.get("preferred_window")
    if isinstance(preferred_window, str):
        try:
            result["preferred_window"] = json.loads(preferred_window or "{}")
        except json.JSONDecodeError:
            result["preferred_window"] = {}
    return result
