from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


MemoryCategory = Literal[
    "personal",
    "academic",
    "preference",
    "routine",
    "project",
    "decision",
    "knowledge",
    "other",
]


class MemoryCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: MemoryCategory
    memory_type: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=4000)
    structured_data: dict = Field(default_factory=dict)
    importance: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    source_type: Literal[
        "conversation",
        "explicit_instruction",
        "document",
        "timetable_import",
        "manual",
        "integration",
    ] = "conversation"
    source_id: str | None = Field(default=None, max_length=200)
    requires_confirmation: bool = False
    sensitivity: Literal["low", "sensitive"] = "low"
    is_temporary: bool = False
    expires_at: datetime | None = None
    explicit_request: bool = False

    @field_validator("title", "content", mode="before")
    @classmethod
    def trim_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_expiration(self):
        if self.expires_at and self.expires_at.tzinfo is None:
            raise ValueError("expires_at must include a timezone.")
        if self.expires_at and not self.is_temporary:
            raise ValueError("expires_at is only valid for a temporary memory.")
        return self


class ExtractedTaskCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    priority: int = Field(default=3, ge=1, le=5)
    estimated_duration: int | None = Field(default=None, ge=1, le=1440)
    due_weekday: int | None = Field(default=None, ge=0, le=6)
    due_date: date | None = None
    confidence: float = Field(ge=0, le=1)
    requires_confirmation: bool = False

    @field_validator("title", "description", mode="before")
    @classmethod
    def trim_task_text(cls, value):
        return value.strip() if isinstance(value, str) else value


class MemoryExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidates: list[MemoryCandidate] = Field(default_factory=list, max_length=5)
    tasks: list[ExtractedTaskCandidate] = Field(default_factory=list, max_length=3)


class MemoryRequest(BaseModel):
    category: MemoryCategory
    key: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=12000)
    memory_type: str = Field(default="fact", min_length=1, max_length=40)
    structured_data: dict = Field(default_factory=dict)
    importance: float = Field(default=0.5, ge=0, le=1)
    confidence: float = Field(default=1, ge=0, le=1)
    source_type: Literal["manual", "explicit_instruction"] = "manual"
    is_temporary: bool = False
    expires_at: datetime | None = None

    @model_validator(mode="after")
    def validate_expiration(self):
        if self.expires_at and self.expires_at.tzinfo is None:
            raise ValueError("expires_at must include a timezone.")
        if self.expires_at and not self.is_temporary:
            raise ValueError("expires_at is only valid for a temporary memory.")
        return self


class MemoryUpdateRequest(BaseModel):
    category: MemoryCategory | None = None
    key: str | None = Field(default=None, min_length=1, max_length=120)
    content: str | None = Field(default=None, min_length=1, max_length=12000)
    memory_type: str | None = Field(default=None, min_length=1, max_length=40)
    structured_data: dict | None = None
    importance: float | None = Field(default=None, ge=0, le=1)
    confidence: float | None = Field(default=None, ge=0, le=1)
    is_temporary: bool | None = None
    expires_at: datetime | None = None

    @model_validator(mode="after")
    def validate_expiration(self):
        if self.expires_at and self.expires_at.tzinfo is None:
            raise ValueError("expires_at must include a timezone.")
        if self.expires_at and self.is_temporary is False:
            raise ValueError("Only temporary memories can have an expiration.")
        return self


class MemoryPolicyRequest(BaseModel):
    automatic_memory_enabled: bool
    suggestions_require_confirmation: bool


class ProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=4000)
    status: Literal["active", "paused", "completed", "archived"] = "active"
    importance: float = Field(default=0.5, ge=0, le=1)
    start_date: datetime | None = None
    target_date: datetime | None = None
    metadata: dict = Field(default_factory=dict)


class PreferredWindow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: list[int] = Field(default_factory=list, max_length=7)
    start_time: str | None = None
    end_time: str | None = None

    @field_validator("days")
    @classmethod
    def valid_days(cls, value):
        if any(day < 0 or day > 6 for day in value) or len(set(value)) != len(value):
            raise ValueError("days must contain unique weekday numbers from 0 to 6.")
        return value

    @field_validator("start_time", "end_time")
    @classmethod
    def valid_time(cls, value):
        if value is not None:
            try:
                datetime.strptime(value, "%H:%M")
            except ValueError as exc:
                raise ValueError("Times must use HH:MM format.") from exc
        return value

    @model_validator(mode="after")
    def valid_window(self):
        if (self.start_time is None) != (self.end_time is None):
            raise ValueError("Both start_time and end_time are required for a time window.")
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time.")
        return self


class TaskRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    priority: int = Field(default=3, ge=1, le=5)
    status: Literal[
        "inbox", "not_started", "in_progress", "blocked", "completed", "cancelled"
    ] = "not_started"
    due_at: datetime | None = None
    estimated_duration: int | None = Field(default=None, ge=1, le=1440)
    actual_duration: int | None = Field(default=None, ge=0, le=1440)
    importance: float = Field(default=0.5, ge=0, le=1)
    category: str = Field(default="general", min_length=1, max_length=80)
    start_at: datetime | None = None
    preferred_window: PreferredWindow | None = None
    recurrence_rule: str | None = Field(default=None, max_length=500)
    project_id: int | None = Field(default=None, ge=1)
    source_id: str | None = Field(default=None, max_length=200)

    @field_validator("title", "category", mode="before")
    @classmethod
    def trim_task_fields(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def aware_task_dates(self):
        for field_name in ("due_at", "start_at"):
            value = getattr(self, field_name)
            if value and (value.tzinfo is None or value.utcoffset() is None):
                raise ValueError(f"{field_name} must include a timezone.")
        return self


class EventRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    event_type: str = Field(default="event", min_length=1, max_length=40)
    start_datetime: datetime
    end_datetime: datetime
    timezone: str = Field(default="UTC", min_length=1, max_length=80)
    recurrence_rule: str | None = Field(default=None, max_length=500)
    location: str = Field(default="", max_length=300)
    source_id: str | None = Field(default=None, max_length=200)
    timetable_import_id: str | None = Field(default=None, max_length=100)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Unknown timezone.") from exc
        return value

    @model_validator(mode="after")
    def valid_interval(self):
        if self.start_datetime.tzinfo is None or self.end_datetime.tzinfo is None:
            raise ValueError("Event datetimes must include a timezone.")
        if self.end_datetime <= self.start_datetime:
            raise ValueError("end_datetime must be after start_datetime.")
        return self


class EventExceptionRequest(BaseModel):
    cancelled: bool = False
    title: str | None = Field(default=None, min_length=1, max_length=200)
    start_datetime: datetime | None = None
    end_datetime: datetime | None = None

    @model_validator(mode="after")
    def valid_exception(self):
        if (self.start_datetime is None) != (self.end_datetime is None):
            raise ValueError("Both exception start and end times are required.")
        if self.start_datetime:
            if (
                self.start_datetime.tzinfo is None
                or self.end_datetime.tzinfo is None
                or self.end_datetime <= self.start_datetime
            ):
                raise ValueError("Exception times must be timezone-aware and increasing.")
        if self.cancelled and (
            self.title is not None or self.start_datetime is not None
        ):
            raise ValueError("A cancelled occurrence cannot also be modified.")
        if not self.cancelled and self.title is None and self.start_datetime is None:
            raise ValueError("An exception must cancel or modify the occurrence.")
        return self


class RecurringBreak(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: list[int] = Field(default_factory=lambda: list(range(7)), max_length=7)
    start_time: str
    duration_minutes: int = Field(ge=1, le=240)

    @field_validator("start_time")
    @classmethod
    def valid_break_time(cls, value):
        try:
            datetime.strptime(value, "%H:%M")
        except ValueError as exc:
            raise ValueError("Break start_time must use HH:MM format.") from exc
        return value

    @field_validator("days")
    @classmethod
    def valid_break_days(cls, value):
        if any(day < 0 or day > 6 for day in value) or len(set(value)) != len(value):
            raise ValueError("Break days must be unique weekday numbers from 0 to 6.")
        return value


class SchedulePreferences(BaseModel):
    timezone: str = Field(min_length=1, max_length=80)
    working_days: list[int] | None = Field(default=None, max_length=7)
    work_start: str | None = None
    work_end: str | None = None
    default_planning_start: str = "09:00"
    default_planning_end: str = "21:00"
    buffer_before_minutes: int = Field(default=0, ge=0, le=180)
    buffer_after_minutes: int = Field(default=0, ge=0, le=180)
    task_buffer_minutes: int = Field(default=10, ge=0, le=60)
    planning_daily_limit_minutes: int = Field(default=240, ge=30, le=720)
    breaks: list[RecurringBreak] = Field(default_factory=list, max_length=20)

    @field_validator("timezone")
    @classmethod
    def valid_schedule_timezone(cls, value):
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Unknown timezone.") from exc
        return value

    @field_validator(
        "work_start", "work_end", "default_planning_start", "default_planning_end"
    )
    @classmethod
    def valid_work_time(cls, value):
        if value is not None:
            try:
                datetime.strptime(value, "%H:%M")
            except ValueError as exc:
                raise ValueError("Working times must use HH:MM format.") from exc
        return value

    @field_validator("working_days")
    @classmethod
    def valid_working_days(cls, value):
        if value is not None and (
            any(day < 0 or day > 6 for day in value)
            or len(set(value)) != len(value)
        ):
            raise ValueError("Working days must be unique weekday numbers from 0 to 6.")
        return value

    @model_validator(mode="after")
    def valid_working_window(self):
        if (self.work_start is None) != (self.work_end is None):
            raise ValueError("Both work_start and work_end must be configured together.")
        if self.work_start and self.work_end and self.work_end <= self.work_start:
            raise ValueError("Working hours must end after they start on the same day.")
        if self.default_planning_end <= self.default_planning_start:
            raise ValueError("Default planning hours must end after they start.")
        return self


class FindSlotRequest(BaseModel):
    start_date: date
    end_date: date
    duration_minutes: int = Field(ge=1, le=1440)
    timezone: str = Field(min_length=1, max_length=80)

    @field_validator("timezone")
    @classmethod
    def valid_slot_timezone(cls, value):
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Unknown timezone.") from exc
        return value

    @model_validator(mode="after")
    def valid_slot_range(self):
        if self.end_date < self.start_date:
            raise ValueError("end_date must not precede start_date.")
        if (self.end_date - self.start_date).days > 365:
            raise ValueError("The search range cannot exceed 366 days.")
        return self


class PlanningRequest(BaseModel):
    start_date: date
    timezone: str = Field(min_length=1, max_length=80)
    requested_task_ids: list[int] | None = Field(default=None, max_length=100)

    @field_validator("timezone")
    @classmethod
    def valid_planning_timezone(cls, value):
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Unknown timezone.") from exc
        return value

    @field_validator("requested_task_ids")
    @classmethod
    def unique_requested_tasks(cls, value):
        if value is not None and len(set(value)) != len(value):
            raise ValueError("requested_task_ids must be unique.")
        return value


class PlanBlockMoveRequest(BaseModel):
    start_datetime: datetime

    @field_validator("start_datetime")
    @classmethod
    def aware_start(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Plan block start must include a timezone.")
        return value


class ReminderRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=1000)
    due_at: datetime
    timezone: str = Field(min_length=1, max_length=80)
    recurrence_rule: str | None = Field(default=None, max_length=200)
    task_id: int | None = Field(default=None, ge=1)
    event_id: int | None = Field(default=None, ge=1)

    @field_validator("title", mode="before")
    @classmethod
    def trim_reminder_title(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("timezone")
    @classmethod
    def valid_reminder_timezone(cls, value):
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Unknown timezone.") from exc
        return value

    @model_validator(mode="after")
    def valid_reminder(self):
        if self.due_at.tzinfo is None or self.due_at.utcoffset() is None:
            raise ValueError("Reminder due_at must include a timezone.")
        if self.task_id is not None and self.event_id is not None:
            raise ValueError("A reminder can link to a task or event, not both.")
        return self


class ReminderUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    body: str | None = Field(default=None, max_length=1000)
    due_at: datetime | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=80)
    recurrence_rule: str | None = Field(default=None, max_length=200)
    task_id: int | None = Field(default=None, ge=1)
    event_id: int | None = Field(default=None, ge=1)

    @field_validator("timezone")
    @classmethod
    def valid_updated_reminder_timezone(cls, value):
        if value is not None:
            try:
                ZoneInfo(value)
            except ZoneInfoNotFoundError as exc:
                raise ValueError("Unknown timezone.") from exc
        return value

    @model_validator(mode="after")
    def aware_updated_reminder(self):
        if self.due_at and (
            self.due_at.tzinfo is None or self.due_at.utcoffset() is None
        ):
            raise ValueError("Reminder due_at must include a timezone.")
        if self.task_id is not None and self.event_id is not None:
            raise ValueError("A reminder can link to a task or event, not both.")
        return self


class SnoozeRequest(BaseModel):
    minutes: int = Field(ge=1, le=10080)


class ReminderSettingsRequest(BaseModel):
    enabled: bool


class ReminderFailureRequest(BaseModel):
    error: str = Field(min_length=1, max_length=1000)


class TimetableEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    day_of_week: int = Field(ge=0, le=6)
    start_time: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    end_time: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    location: str = Field(default="", max_length=300)
    description: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def valid_times(self):
        if self.end_time <= self.start_time:
            raise ValueError("Timetable end time must be after start time.")
        return self


class TimetablePreview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    timezone: str = Field(min_length=1, max_length=80)
    events: list[TimetableEvent] = Field(min_length=1, max_length=50)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Unknown timezone.") from exc
        return value
