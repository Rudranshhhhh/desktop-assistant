from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..memory.availability_engine import AvailabilityEngine
from ..memory.life_manager import LifeManager
from ..memory.planning_manager import PlanningManager
from ..memory.reminder_manager import ReminderManager
from ..memory.schemas import TaskRequest
from ..security.permissions import PermissionLevel
from .registry import ToolDefinition


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ListTasksArgs(ToolArgs):
    status: Literal[
        "inbox", "not_started", "in_progress", "blocked", "completed", "cancelled"
    ] | None = None


class CreateTaskArgs(ToolArgs):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    priority: int = Field(default=3, ge=1, le=5)
    due_date: date | None = None
    due_at: datetime | None = None
    estimated_duration: int | None = Field(default=None, ge=1, le=1440)
    actual_duration: int | None = Field(default=None, ge=0, le=1440)
    project_id: int | None = Field(default=None, ge=1)
    category: str = Field(default="general", min_length=1, max_length=80)
    timezone: str | None = Field(default=None, min_length=1, max_length=80)

    @field_validator("due_at")
    @classmethod
    def aware_due_at(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("due_at must include a timezone.")
        return value

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        return _valid_timezone(value)

    @model_validator(mode="after")
    def one_due_value(self):
        if self.due_date is not None and self.due_at is not None:
            raise ValueError("Provide either due_date or due_at, not both.")
        return self


class UpdateTaskArgs(ToolArgs):
    task_id: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    priority: int | None = Field(default=None, ge=1, le=5)
    status: Literal[
        "inbox", "not_started", "in_progress", "blocked", "completed", "cancelled"
    ] | None = None
    due_at: datetime | None = None
    estimated_duration: int | None = Field(default=None, ge=1, le=1440)
    actual_duration: int | None = Field(default=None, ge=0, le=1440)
    project_id: int | None = Field(default=None, ge=1)

    @field_validator("due_at")
    @classmethod
    def aware_due_at(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("due_at must include a timezone.")
        return value


class TaskIdArgs(ToolArgs):
    task_id: int = Field(ge=1)


class DateRangeArgs(ToolArgs):
    start_date: date
    end_date: date
    timezone: str | None = Field(default=None, min_length=1, max_length=80)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        return _valid_timezone(value)

    @model_validator(mode="after")
    def valid_range(self):
        if self.end_date < self.start_date:
            raise ValueError("end_date must not precede start_date.")
        if (self.end_date - self.start_date).days > 365:
            raise ValueError("The search range cannot exceed 366 days.")
        return self


class AvailabilityArgs(ToolArgs):
    day: date
    timezone: str | None = Field(default=None, min_length=1, max_length=80)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        return _valid_timezone(value)


class WeekAvailabilityArgs(ToolArgs):
    week_start: date
    timezone: str | None = Field(default=None, min_length=1, max_length=80)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        return _valid_timezone(value)


class FindSlotArgs(DateRangeArgs):
    duration_minutes: int = Field(ge=1, le=1440)


class PlanArgs(ToolArgs):
    start_date: date
    timezone: str | None = Field(default=None, min_length=1, max_length=80)
    requested_task_ids: list[int] | None = Field(default=None, max_length=100)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        return _valid_timezone(value)

    @field_validator("requested_task_ids")
    @classmethod
    def unique_tasks(cls, value):
        if value is not None and len(value) != len(set(value)):
            raise ValueError("requested_task_ids must be unique.")
        return value


class ProjectListArgs(ToolArgs):
    status: Literal["active", "paused", "completed", "archived"] | None = None


class ProjectSummaryArgs(ToolArgs):
    project_id: int = Field(ge=1)


class ReminderArgs(ToolArgs):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=1000)
    due_at: datetime
    timezone: str | None = Field(default=None, min_length=1, max_length=80)
    recurrence_rule: str | None = Field(default=None, max_length=200)
    task_id: int | None = Field(default=None, ge=1)
    event_id: int | None = Field(default=None, ge=1)

    @field_validator("due_at")
    @classmethod
    def aware_due_at(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("due_at must include a timezone.")
        return value

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        return _valid_timezone(value)

    @model_validator(mode="after")
    def one_linked_item(self):
        if self.task_id is not None and self.event_id is not None:
            raise ValueError("A reminder can link to a task or event, not both.")
        return self


class ReminderIdArgs(ToolArgs):
    reminder_id: int = Field(ge=1)


class ApprovePlanArgs(ToolArgs):
    plan_id: int = Field(ge=1)


class MovePlanBlockArgs(ToolArgs):
    plan_id: int = Field(ge=1)
    block_id: int = Field(ge=1)
    start_datetime: datetime

    @field_validator("start_datetime")
    @classmethod
    def aware_start(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("start_datetime must include a timezone.")
        return value


def build_definitions(
    life: LifeManager,
    availability: AvailabilityEngine,
    planning: PlanningManager,
    reminders: ReminderManager,
    wake_reminder_scheduler: Callable[[], None] | None = None,
) -> list[ToolDefinition]:
    async def list_tasks(args: ListTasksArgs) -> dict[str, Any]:
        tasks = life.prioritized_tasks() if args.status is None else life.tasks(args.status)
        return {"success": True, "tasks": tasks}

    async def create_task(args: CreateTaskArgs) -> dict[str, Any]:
        values = TaskRequest(
            title=args.title,
            description=args.description,
            priority=args.priority,
            due_at=(
                datetime.combine(args.due_date, time(23, 59), ZoneInfo(_timezone(life, args.timezone)))
                if args.due_date
                else args.due_at
            ),
            estimated_duration=args.estimated_duration,
            project_id=args.project_id,
            category=args.category,
        )
        task_values = values.model_dump()
        due_key = _due_key(task_values["due_at"])
        duplicate = next(
            (
                task for task in life.tasks()
                if task["status"] in {"inbox", "not_started", "in_progress", "blocked"}
                and task["title"].casefold() == task_values["title"].casefold()
                and task["project_id"] == task_values["project_id"]
                and _due_key(task["due_at"]) == due_key
            ),
            None,
        )
        if duplicate:
            return {"success": True, "task": duplicate, "duplicate": True}
        return {
            "success": True,
            "task": life.create_task(task_values),
            "duplicate": False,
        }

    async def update_task(args: UpdateTaskArgs) -> dict[str, Any]:
        current = next((task for task in life.tasks() if task["id"] == args.task_id), None)
        if current is None:
            return {"success": False, "error": "Task not found."}
        values = {
            "title": current["title"],
            "description": current["description"],
            "priority": current["priority"],
            "status": current["status"],
            "due_at": current["due_at"],
            "estimated_duration": current["estimated_duration"],
            "actual_duration": current["actual_duration"],
            "importance": current["importance"],
            "category": current["category"],
            "start_at": current["start_at"],
            "preferred_window": current["preferred_window"],
            "recurrence_rule": current["recurrence_rule"],
            "project_id": current["project_id"],
            "source_id": current["source_id"],
        }
        for field in args.model_fields_set - {"task_id"}:
            values[field] = getattr(args, field)
        updated = life.update_task(args.task_id, TaskRequest.model_validate(values).model_dump())
        return {"success": bool(updated), "task": updated}

    async def complete_task(args: TaskIdArgs) -> dict[str, Any]:
        task = life.complete_task(args.task_id)
        return {"success": task is not None, "task": task}

    async def delete_task(args: TaskIdArgs) -> dict[str, Any]:
        deleted = life.delete_task(args.task_id)
        return {"success": deleted, "deleted": deleted}

    async def deadlines(args: DateRangeArgs) -> dict[str, Any]:
        zone = ZoneInfo(_timezone(life, args.timezone))
        end_exclusive = datetime.combine(
            args.end_date + timedelta(days=1),
            time.min,
            zone,
        )
        deadline_tasks = [
            task for task in life.tasks()
            if task["status"] not in {"completed", "cancelled"}
            and task["due_at"]
            and datetime.fromisoformat(task["due_at"]).astimezone(zone) < end_exclusive
            and datetime.fromisoformat(task["due_at"]).astimezone(zone).date() >= args.start_date
        ]
        deadline_tasks.sort(key=lambda task: task["due_at"])
        deadline_projects = []
        for project in life.projects():
            if project["status"] not in {"active", "paused"} or not project["target_date"]:
                continue
            target = datetime.fromisoformat(project["target_date"])
            target_day = (
                target.astimezone(zone).date()
                if target.tzinfo is not None
                else target.date()
            )
            if args.start_date <= target_day <= args.end_date:
                deadline_projects.append(project)
        return {
            "success": True,
            "tasks": deadline_tasks,
            "projects": deadline_projects,
        }

    async def day_availability(args: AvailabilityArgs) -> dict[str, Any]:
        timezone_name = _timezone(life, args.timezone)
        return {
            "success": True,
            "availability": availability_days(
                args.day, args.day, timezone_name
            )[0],
        }

    def availability_days(
        start_date: date,
        end_date: date,
        timezone_name: str,
    ) -> list[dict[str, Any]]:
        preferences = life.schedule_preferences() or {}
        calendar = calendar_for_dates(
            start_date, end_date, timezone_name, preferences
        )
        return [
            availability.calculate_day(
                start_date + timedelta(days=index),
                calendar,
                timezone_name,
                preferences,
            )
            for index in range((end_date - start_date).days + 1)
        ]

    def calendar_for_dates(
        start_date: date,
        end_date: date,
        timezone_name: str,
        preferences: dict[str, Any],
    ) -> list[dict[str, Any]]:
        first_start, _ = availability.day_bounds(
            start_date, timezone_name, preferences
        )
        _, last_end = availability.day_bounds(
            end_date, timezone_name, preferences
        )
        return planning.calendar_events(first_start, last_end)

    async def week_availability(args: WeekAvailabilityArgs) -> dict[str, Any]:
        timezone_name = _timezone(life, args.timezone)
        days = availability_days(
            args.week_start,
            args.week_start + timedelta(days=6),
            timezone_name,
        )
        return {
            "success": True,
            "days": days,
            "available_minutes": sum(day["available_minutes"] for day in days),
        }

    async def find_time_slot(args: FindSlotArgs) -> dict[str, Any]:
        timezone_name = _timezone(life, args.timezone)
        preferences = life.schedule_preferences() or {}
        calendar = calendar_for_dates(
            args.start_date,
            args.end_date,
            timezone_name,
            preferences,
        )
        events_by_date = {
            args.start_date + timedelta(days=index): calendar
            for index in range((args.end_date - args.start_date).days + 1)
        }
        slot = availability.find_slot(
            args.start_date,
            args.end_date,
            args.duration_minutes,
            events_by_date,
            timezone_name,
            preferences,
        )
        return {"success": True, "slot": slot}

    async def upcoming_events(args: DateRangeArgs) -> dict[str, Any]:
        timezone_name = _timezone(life, args.timezone)
        zone = ZoneInfo(timezone_name)
        start = datetime.combine(args.start_date, time.min, zone)
        end = datetime.combine(args.end_date + timedelta(days=1), time.min, zone)
        return {"success": True, "events": planning.calendar_events(start, end)}

    async def plan_day(args: PlanArgs) -> dict[str, Any]:
        return {
            "success": True,
            "plan": planning.propose(
                "day", args.start_date, _timezone(life, args.timezone), args.requested_task_ids
            ),
        }

    async def plan_week(args: PlanArgs) -> dict[str, Any]:
        return {
            "success": True,
            "plan": planning.propose(
                "week", args.start_date, _timezone(life, args.timezone), args.requested_task_ids
            ),
        }

    async def list_projects(args: ProjectListArgs) -> dict[str, Any]:
        return {"success": True, "projects": life.projects(args.status)}

    async def project_summary(args: ProjectSummaryArgs) -> dict[str, Any]:
        summary = life.project_summary(args.project_id)
        if summary is None:
            return {"success": False, "error": "Project not found."}
        return {"success": True, **summary}

    async def create_reminder(args: ReminderArgs) -> dict[str, Any]:
        timezone_name = _timezone(life, args.timezone)
        values = args.model_dump()
        values["timezone"] = timezone_name
        reminder = reminders.create(values)
        if wake_reminder_scheduler:
            wake_reminder_scheduler()
        return {"success": True, "reminder": reminder}

    async def cancel_reminder(args: ReminderIdArgs) -> dict[str, Any]:
        cancelled = reminders.cancel(args.reminder_id)
        if cancelled and wake_reminder_scheduler:
            wake_reminder_scheduler()
        return {"success": cancelled, "cancelled": cancelled}

    async def approve_plan(args: ApprovePlanArgs) -> dict[str, Any]:
        plan = planning.approve(args.plan_id)
        return {"success": plan is not None, "plan": plan}

    async def move_plan_block(args: MovePlanBlockArgs) -> dict[str, Any]:
        plan = planning.move_block(
            args.plan_id,
            args.block_id,
            args.start_datetime,
        )
        return {"success": plan is not None, "plan": plan}

    return [
        ToolDefinition("list_tasks", "List real tasks, optionally filtered by status. Use prioritized results when no status is specified.", ListTasksArgs, list_tasks, PermissionLevel.SAFE),
        ToolDefinition("create_task", "Create a task from an explicit user request. Do not infer an ambiguous deadline or duration; ask a concise question when needed. A date-only deadline is stored at 11:59 PM in the configured local timezone.", CreateTaskArgs, create_task, PermissionLevel.SAFE),
        ToolDefinition("update_task", "Update a task's provided fields. Confirm unclear dates; rescheduling or changing a task requires user confirmation.", UpdateTaskArgs, update_task, PermissionLevel.MODERATE),
        ToolDefinition("complete_task", "Mark a task completed when the user explicitly says it is done.", TaskIdArgs, complete_task, PermissionLevel.SAFE),
        ToolDefinition("delete_task", "Permanently delete a task. Always require explicit confirmation.", TaskIdArgs, delete_task, PermissionLevel.SENSITIVE),
        ToolDefinition("get_deadlines", "Retrieve active tasks due in a date range. Never invent deadline data.", DateRangeArgs, deadlines, PermissionLevel.SAFE),
        ToolDefinition("get_availability", "Calculate actual free windows from calendar events, approved planned task blocks, working hours, breaks, and buffers.", AvailabilityArgs, day_availability, PermissionLevel.SAFE),
        ToolDefinition("get_week_availability", "Calculate actual free time for seven days from real events, approved task blocks, working hours, breaks, and buffers.", WeekAvailabilityArgs, week_availability, PermissionLevel.SAFE),
        ToolDefinition("find_time_slot", "Find the earliest uninterrupted free window of the requested duration within a date range. Return no slot rather than guessing.", FindSlotArgs, find_time_slot, PermissionLevel.SAFE),
        ToolDefinition("get_upcoming_events", "Retrieve real events and approved planned task blocks for a date range.", DateRangeArgs, upcoming_events, PermissionLevel.SAFE),
        ToolDefinition("plan_day", "Generate a daily schedule proposal from real commitments and task data. This only creates a proposal; do not claim it is committed.", PlanArgs, plan_day, PermissionLevel.SAFE),
        ToolDefinition("plan_week", "Generate a weekly schedule proposal from real commitments and task data. This only creates a proposal; do not claim it is committed.", PlanArgs, plan_week, PermissionLevel.SAFE),
        ToolDefinition("list_projects", "List real projects and their current status.", ProjectListArgs, list_projects, PermissionLevel.SAFE),
        ToolDefinition("get_project_summary", "Summarize a project from its actual task and deadline records. Report progress only when task data exists.", ProjectSummaryArgs, project_summary, PermissionLevel.SAFE),
        ToolDefinition("create_reminder", "Create a persistent reminder. The due time and timezone must be clear; ask rather than guessing.", ReminderArgs, create_reminder, PermissionLevel.SAFE),
        ToolDefinition("cancel_reminder", "Cancel a persistent reminder. Require explicit user confirmation before cancellation.", ReminderIdArgs, cancel_reminder, PermissionLevel.SENSITIVE),
        ToolDefinition("approve_plan", "Commit a proposed schedule after the user explicitly approves it. Plan approval requires confirmation.", ApprovePlanArgs, approve_plan, PermissionLevel.MODERATE),
        ToolDefinition("move_plan_block", "Move a block within a proposed schedule. The new start time must be clear and the change requires confirmation.", MovePlanBlockArgs, move_plan_block, PermissionLevel.MODERATE),
    ]


def _timezone(life: LifeManager, supplied: str | None) -> str:
    if supplied:
        return supplied
    preferences = life.schedule_preferences() or {}
    timezone_name = preferences.get("timezone")
    if not timezone_name:
        raise ValueError("Configure the local timezone in Schedule settings before using calendar or reminder actions.")
    return timezone_name


def _valid_timezone(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        ZoneInfo(value)
    except ZoneInfoNotFoundError as exc:
        raise ValueError("Unknown timezone.") from exc
    return value


def _due_key(value: datetime | str | None) -> str | None:
    if value is None:
        return None
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return parsed.isoformat()
    return parsed.astimezone(timezone.utc).isoformat()
