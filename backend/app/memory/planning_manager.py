from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from .availability_engine import AvailabilityEngine
from .database import Database
from .life_manager import LifeManager
from .planning_engine import PlanningEngine


class PlanningManager:
    def __init__(
        self,
        database: Database,
        life_manager: LifeManager,
        availability_engine: AvailabilityEngine,
        planning_engine: PlanningEngine | None = None,
    ):
        self.database = database
        self.life_manager = life_manager
        self.availability_engine = availability_engine
        self.planning_engine = planning_engine or PlanningEngine()

    def propose(
        self,
        plan_type: str,
        start_date: date,
        timezone_name: str,
        requested_task_ids: list[int] | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        if plan_type not in {"day", "week"}:
            raise ValueError("Plan type must be day or week.")
        end_date = start_date + timedelta(days=6 if plan_type == "week" else 0)
        preferences = self._preferences(timezone_name)
        planning_preferences = self._planning_preferences(preferences)
        days = [
            start_date + timedelta(days=index)
            for index in range((end_date - start_date).days + 1)
        ]
        range_start, _ = self.availability_engine.day_bounds(
            days[0], timezone_name, planning_preferences
        )
        _, range_end = self.availability_engine.day_bounds(
            days[-1], timezone_name, planning_preferences
        )

        with self.database.transaction() as connection:
            overlap = connection.execute(
                """SELECT id FROM plans
                WHERE status = 'proposed'
                AND start_date <= ? AND end_date >= ?
                LIMIT 1""",
                (end_date.isoformat(), start_date.isoformat()),
            ).fetchone()
            if overlap:
                raise ValueError(
                    "Another proposed plan overlaps this period; approve or reject it first."
                )

        events = self._calendar_events(range_start, range_end)
        reference_time = now or datetime.now(timezone.utc)
        if reference_time.tzinfo is None or reference_time.utcoffset() is None:
            raise ValueError("Planning requires an aware current time.")
        availability = [
            self.availability_engine.calculate_day(
                day,
                events,
                timezone_name,
                planning_preferences,
                reference_time,
            )
            for day in days
        ]
        tasks = self.life_manager.prioritized_tasks()
        if requested_task_ids is not None:
            active_by_id = {task["id"]: task for task in tasks}
            missing = set(requested_task_ids) - set(active_by_id)
            if missing:
                raise ValueError(
                    "Requested tasks are not active: "
                    + ", ".join(str(task_id) for task_id in sorted(missing))
                )
            tasks = [active_by_id[task_id] for task_id in requested_task_ids]

        scheduled_task_ids = self._scheduled_task_ids(range_start, range_end)
        already_scheduled = [
            {
                "task_id": task["id"],
                "title": task["title"],
                "reason": "Already scheduled in an approved plan during this period.",
            }
            for task in tasks
            if task["id"] in scheduled_task_ids
        ]
        tasks = [
            task for task in tasks if task["id"] not in scheduled_task_ids
        ]
        allocation = self.planning_engine.allocate(
            tasks,
            availability,
            int(preferences.get("task_buffer_minutes", 10)),
            int(preferences.get("planning_daily_limit_minutes", 240)),
        )
        details = {
            "unscheduled": allocation["unscheduled"],
            "blocked": allocation["blocked"],
            "already_scheduled": already_scheduled,
            "available_minutes": sum(
                day["available_minutes"] for day in availability
            ),
            "scheduled_minutes": sum(
                block["estimated_duration"] for block in allocation["blocks"]
            ),
            "planning_window_source": (
                "configured"
                if preferences.get("work_start")
                else "default_estimate"
            ),
        }
        window_note = (
            f" using the configured {preferences['work_start']}–{preferences['work_end']} window."
            if preferences.get("work_start")
            else (
                " using the default planning window "
                f"{preferences['default_planning_start']}–"
                f"{preferences['default_planning_end']}."
            )
        )
        summary = (
            f"Proposed {len(allocation['blocks'])} task block(s); "
            f"{len(allocation['unscheduled']) + len(already_scheduled)} task(s) "
            f"remain unscheduled.{window_note}"
        )

        with self.database.transaction() as connection:
            overlap = connection.execute(
                """SELECT id FROM plans
                WHERE status = 'proposed'
                AND start_date <= ? AND end_date >= ?
                LIMIT 1""",
                (end_date.isoformat(), start_date.isoformat()),
            ).fetchone()
            if overlap:
                raise ValueError(
                    "Another proposed plan overlaps this period; approve or reject it first."
                )
            cursor = connection.execute(
                """INSERT INTO plans(
                    plan_type, start_date, end_date, timezone, status, summary, details
                ) VALUES (?, ?, ?, ?, 'proposed', ?, ?)""",
                (
                    plan_type,
                    start_date.isoformat(),
                    end_date.isoformat(),
                    timezone_name,
                    summary,
                    json.dumps(details, ensure_ascii=False),
                ),
            )
            plan_id = cursor.lastrowid
            for block in allocation["blocks"]:
                connection.execute(
                    """INSERT INTO planned_time_blocks(
                        plan_id, task_id, task_title, start_datetime, end_datetime,
                        estimated_duration, priority_score, priority_explanation
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        plan_id,
                        block["task_id"],
                        block["title"],
                        block["start_datetime"],
                        block["end_datetime"],
                        block["estimated_duration"],
                        block["priority_score"],
                        json.dumps(
                            block["priority_explanation"], ensure_ascii=False
                        ),
                    ),
                )
        return self.get_plan(plan_id)

    def get_plan(self, plan_id: int) -> dict[str, Any] | None:
        plan = self.database.fetch_one("SELECT * FROM plans WHERE id = ?", (plan_id,))
        if not plan:
            return None
        plan["details"] = json.loads(plan["details"] or "{}")
        blocks = self.database.fetch_all(
            "SELECT * FROM planned_time_blocks WHERE plan_id = ? ORDER BY start_datetime",
            (plan_id,),
        )
        for block in blocks:
            block["priority_explanation"] = json.loads(
                block["priority_explanation"] or "[]"
            )
            block["date"] = datetime.fromisoformat(
                block["start_datetime"]
            ).astimezone(ZoneInfo(plan["timezone"])).date().isoformat()
        plan["blocks"] = blocks
        return plan

    def plan_for_date(self, plan_type: str, requested_date: date) -> dict[str, Any] | None:
        plan = self.database.fetch_one(
            """SELECT id FROM plans WHERE plan_type = ?
            AND start_date <= ? AND end_date >= ?
            ORDER BY created_at DESC LIMIT 1""",
            (plan_type, requested_date.isoformat(), requested_date.isoformat()),
        )
        return self.get_plan(plan["id"]) if plan else None

    def approve(self, plan_id: int) -> dict[str, Any] | None:
        plan = self.get_plan(plan_id)
        if not plan:
            return None
        if plan["status"] != "proposed":
            raise ValueError("Only proposed plans can be approved.")
        self._validate_plan_blocks(plan)
        with self.database.transaction() as connection:
            current = connection.execute(
                "SELECT status FROM plans WHERE id = ?", (plan_id,)
            ).fetchone()
            if not current or current["status"] != "proposed":
                raise ValueError("The plan is no longer awaiting approval.")
            connection.execute(
                "UPDATE plans SET status = 'approved', approved_at = ?, "
                "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (datetime.now(timezone.utc).isoformat(), plan_id),
            )
            connection.execute(
                "UPDATE planned_time_blocks SET status = 'scheduled' WHERE plan_id = ?",
                (plan_id,),
            )
        return self.get_plan(plan_id)

    def reject(self, plan_id: int) -> dict[str, Any] | None:
        with self.database.transaction() as connection:
            row = connection.execute(
                "SELECT status FROM plans WHERE id = ?", (plan_id,)
            ).fetchone()
            if not row:
                return None
            if row["status"] != "proposed":
                raise ValueError("Only proposed plans can be rejected.")
            connection.execute(
                "UPDATE plans SET status = 'rejected', rejected_at = ?, "
                "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (datetime.now(timezone.utc).isoformat(), plan_id),
            )
        return self.get_plan(plan_id)

    def move_block(
        self,
        plan_id: int,
        block_id: int,
        start_datetime: datetime,
    ) -> dict[str, Any] | None:
        plan = self.get_plan(plan_id)
        if not plan:
            return None
        if plan["status"] != "proposed":
            raise ValueError("Only blocks in proposed plans can be moved.")
        block = next(
            (item for item in plan["blocks"] if item["id"] == block_id),
            None,
        )
        if not block:
            return None
        if start_datetime.tzinfo is None or start_datetime.utcoffset() is None:
            raise ValueError("Plan block start must include a timezone.")
        start = start_datetime.astimezone(timezone.utc)
        end = start + timedelta(minutes=block["estimated_duration"])
        start_date = date.fromisoformat(plan["start_date"])
        end_date = date.fromisoformat(plan["end_date"])
        preferences = self._preferences(plan["timezone"])
        planning_preferences = self._planning_preferences(preferences)
        range_start, _ = self.availability_engine.day_bounds(
            start_date, plan["timezone"], planning_preferences
        )
        _, range_end = self.availability_engine.day_bounds(
            end_date, plan["timezone"], planning_preferences
        )
        calendar = self._calendar_events(range_start, range_end, plan_id)
        task_buffer = timedelta(
            minutes=int(preferences.get("task_buffer_minutes", 10))
        )
        for other in plan["blocks"]:
            if other["id"] == block_id:
                continue
            other_start = _parse_datetime(other["start_datetime"])
            other_end = _parse_datetime(other["end_datetime"])
            if start < other_end + task_buffer and end + task_buffer > other_start:
                raise ValueError(
                    f"Proposed block conflicts with task '{other['task_title']}' or its buffer."
                )
        self._ensure_no_conflicts(
            start,
            end,
            calendar,
            [
                other
                for other in plan["blocks"]
                if other["id"] != block_id
            ],
        )
        if start < range_start or end > range_end:
            raise ValueError("A proposed block must remain inside its plan period.")
        self._assert_window_fit(
            start, end, plan["timezone"], planning_preferences, calendar
        )
        self.database.execute(
            "UPDATE planned_time_blocks SET start_datetime = ?, end_datetime = ? "
            "WHERE id = ? AND plan_id = ?",
            (start.isoformat(), end.isoformat(), block_id, plan_id),
        )
        return self.get_plan(plan_id)

    def _validate_plan_blocks(self, plan: dict[str, Any]) -> None:
        start_date = date.fromisoformat(plan["start_date"])
        end_date = date.fromisoformat(plan["end_date"])
        preferences = self._preferences(plan["timezone"])
        planning_preferences = self._planning_preferences(preferences)
        range_start, _ = self.availability_engine.day_bounds(
            start_date, plan["timezone"], planning_preferences
        )
        _, range_end = self.availability_engine.day_bounds(
            end_date, plan["timezone"], planning_preferences
        )
        calendar = self._calendar_events(range_start, range_end, plan["id"])
        blocks = plan["blocks"]
        ordered = sorted(blocks, key=lambda item: item["start_datetime"])
        previous_end = None
        active_tasks = {
            task["id"]: task for task in self.life_manager.prioritized_tasks()
        }
        zone = ZoneInfo(plan["timezone"])
        minutes_by_day: dict[str, int] = {}
        blocks_by_day: dict[str, list[dict[str, Any]]] = {}
        for block in ordered:
            start = _parse_datetime(block["start_datetime"])
            end = _parse_datetime(block["end_datetime"])
            if start < range_start or end > range_end:
                raise ValueError("A proposed block falls outside its plan period.")
            if previous_end and start < previous_end:
                raise ValueError("Proposed plan blocks overlap each other.")
            previous_end = end
            self._ensure_no_conflicts(start, end, calendar, [])
            if block["task_id"] is None:
                raise ValueError(f"Task '{block['task_title']}' no longer exists.")
            task = active_tasks.get(block["task_id"])
            if not task:
                raise ValueError(f"Task '{block['task_title']}' is no longer active.")
            if task.get("has_unmet_dependencies") or task["status"] == "blocked":
                raise ValueError(f"Task '{block['task_title']}' is now blocked.")
            if task["estimated_duration"] != block["estimated_duration"]:
                raise ValueError(
                    f"Task '{block['task_title']}' effort changed; regenerate the plan."
                )
            due_at = _parse_optional_datetime(task.get("due_at"))
            if due_at and end > due_at.astimezone(timezone.utc):
                raise ValueError(
                    f"Task '{block['task_title']}' would be scheduled after its deadline."
                )
            local_start = start.astimezone(zone)
            local_end = end.astimezone(zone)
            if local_start.date() != local_end.date():
                raise ValueError("A planned task block cannot cross local midnight.")
            self._assert_window_fit(
                start,
                end,
                plan["timezone"],
                planning_preferences,
                calendar,
            )
            day_key = local_start.date().isoformat()
            minutes_by_day[day_key] = (
                minutes_by_day.get(day_key, 0) + block["estimated_duration"]
            )
            blocks_by_day.setdefault(day_key, []).append(block)
        daily_limit = int(
            planning_preferences.get("planning_daily_limit_minutes", 240)
        )
        task_buffer = timedelta(
            minutes=int(planning_preferences.get("task_buffer_minutes", 10))
        )
        for day_key, day_blocks in blocks_by_day.items():
            if minutes_by_day[day_key] > daily_limit:
                raise ValueError(
                    f"Planned work on {day_key} exceeds the daily planning limit."
                )
            day_blocks.sort(key=lambda item: item["start_datetime"])
            for previous, current in zip(day_blocks, day_blocks[1:]):
                if _parse_datetime(current["start_datetime"]) < (
                    _parse_datetime(previous["end_datetime"]) + task_buffer
                ):
                    raise ValueError(
                        f"Planned tasks on {day_key} do not include the required buffer."
                    )

    def _calendar_events(
        self,
        start: datetime,
        end: datetime,
        exclude_plan_id: int | None = None,
    ) -> list[dict[str, Any]]:
        events = self.life_manager.events(start, end)
        query = """SELECT blocks.id, blocks.task_title AS title,
                blocks.start_datetime, blocks.end_datetime
            FROM planned_time_blocks blocks
            JOIN plans ON plans.id = blocks.plan_id
            WHERE plans.status = 'approved' AND blocks.status = 'scheduled'
            AND blocks.start_datetime < ? AND blocks.end_datetime > ?"""
        parameters: tuple[Any, ...] = (end.isoformat(), start.isoformat())
        if exclude_plan_id is not None:
            query += " AND plans.id != ?"
            parameters += (exclude_plan_id,)
        schedule_preferences = self.life_manager.schedule_preferences() or {}
        task_buffer = int(schedule_preferences.get("task_buffer_minutes", 10))
        for block in self.database.fetch_all(query, parameters):
            events.append(
                {
                    "id": f"plan-{block['id']}",
                    "title": block["title"],
                    "start_datetime": block["start_datetime"],
                    "end_datetime": block["end_datetime"],
                    "buffer_before_minutes": task_buffer,
                    "buffer_after_minutes": task_buffer,
                }
            )
        return events

    def calendar_events(
        self,
        start: datetime,
        end: datetime,
    ) -> list[dict[str, Any]]:
        return sorted(
            self._calendar_events(start, end),
            key=lambda event: event["start_datetime"],
        )

    def _scheduled_task_ids(self, start: datetime, end: datetime) -> set[int]:
        return {
            row["task_id"]
            for row in self.database.fetch_all(
                """SELECT DISTINCT blocks.task_id
                FROM planned_time_blocks blocks
                JOIN plans ON plans.id = blocks.plan_id
                WHERE plans.status = 'approved' AND blocks.status = 'scheduled'
                AND blocks.task_id IS NOT NULL
                AND blocks.start_datetime < ? AND blocks.end_datetime > ?""",
                (end.isoformat(), start.isoformat()),
            )
        }

    def _assert_window_fit(
        self,
        start: datetime,
        end: datetime,
        timezone_name: str,
        preferences: dict[str, Any],
        calendar: list[dict[str, Any]],
    ) -> None:
        zone = ZoneInfo(timezone_name)
        local_start = start.astimezone(zone)
        local_end = end.astimezone(zone)
        if local_start.date() != local_end.date():
            raise ValueError("A planned task block cannot cross local midnight.")
        availability = self.availability_engine.calculate_day(
            local_start.date(),
            calendar,
            timezone_name,
            preferences,
        )
        for window in availability["free_windows"]:
            window_start = _parse_datetime(window["start"])
            window_end = _parse_datetime(window["end"])
            if start >= window_start and end <= window_end:
                return
        raise ValueError(
            "The proposed block does not fit an available working-time window."
        )

    def _preferences(self, timezone_name: str) -> dict[str, Any]:
        preferences = self.life_manager.schedule_preferences() or {}
        defaults = {
            "timezone": timezone_name,
            "working_days": None,
            "work_start": None,
            "work_end": None,
            "default_planning_start": "09:00",
            "default_planning_end": "21:00",
            "buffer_before_minutes": 0,
            "buffer_after_minutes": 0,
            "task_buffer_minutes": 10,
            "planning_daily_limit_minutes": 240,
            "breaks": [],
        }
        defaults.update(preferences)
        defaults["timezone"] = timezone_name
        return defaults

    @staticmethod
    def _planning_preferences(preferences: dict[str, Any]) -> dict[str, Any]:
        planning_preferences = dict(preferences)
        if not planning_preferences.get("work_start"):
            planning_preferences["work_start"] = preferences[
                "default_planning_start"
            ]
            planning_preferences["work_end"] = preferences["default_planning_end"]
        return planning_preferences

    @staticmethod
    def _ensure_no_conflicts(
        start: datetime,
        end: datetime,
        events: list[dict[str, Any]],
        other_blocks: list[dict[str, Any]],
    ) -> None:
        for event in events:
            event_start = _parse_datetime(event["start_datetime"])
            event_end = _parse_datetime(event["end_datetime"])
            if start < event_end and end > event_start:
                raise ValueError(
                    f"Proposed block conflicts with '{event.get('title', 'an event')}'."
                )
        for block in other_blocks:
            block_start = _parse_datetime(block["start_datetime"])
            block_end = _parse_datetime(block["end_datetime"])
            if start < block_end and end > block_start:
                raise ValueError(
                    f"Proposed block conflicts with task '{block['task_title']}'."
                )


def _parse_datetime(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Planning timestamps must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _parse_optional_datetime(value: str | datetime | None) -> datetime | None:
    return _parse_datetime(value) if value is not None else None
