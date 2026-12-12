from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo


class PlanningEngine:
    def allocate(
        self,
        tasks: list[dict[str, Any]],
        availability_by_day: list[dict[str, Any]],
        task_buffer_minutes: int = 10,
        daily_limit_minutes: int = 240,
    ) -> dict[str, list[dict[str, Any]]]:
        windows_by_day = []
        for day in availability_by_day:
            windows = [
                [
                    _parse_datetime(window["start"]).astimezone(timezone.utc),
                    _parse_datetime(window["end"]).astimezone(timezone.utc),
                ]
                for window in day["free_windows"]
            ]
            windows_by_day.append(
                {
                    "date": day["date"],
                    "timezone": day.get("timezone", "UTC"),
                    "windows": windows,
                }
            )

        used_minutes = [0] * len(windows_by_day)
        blocks = []
        unscheduled = []
        blocked = []
        buffer = timedelta(minutes=task_buffer_minutes)

        for task in tasks:
            task_summary = {
                "task_id": task["id"],
                "title": task["title"],
                "priority_score": task["priority_score"],
                "priority_explanation": task["priority_explanation"],
            }
            if task["status"] == "blocked" or task.get("has_unmet_dependencies"):
                blocked.append(
                    {
                        **task_summary,
                        "reason": (
                            "Task is marked blocked."
                            if task["status"] == "blocked"
                            else "A prerequisite task is incomplete."
                        ),
                    }
                )
                continue
            duration = task.get("estimated_duration")
            if duration is None:
                unscheduled.append(
                    {**task_summary, "reason": "Estimated duration is missing."}
                )
                continue

            due_at = _parse_optional_datetime(task.get("due_at"))
            start_at = _parse_optional_datetime(task.get("start_at"))
            preferred_window = task.get("preferred_window") or {}
            preferred_days = set(preferred_window.get("days") or [])
            placed = False
            for day_index, day in enumerate(windows_by_day):
                if used_minutes[day_index] + duration > daily_limit_minutes:
                    continue
                day_date = date.fromisoformat(day["date"])
                if preferred_days and day_date.weekday() not in preferred_days:
                    continue
                preferred_bounds = _preferred_bounds(
                    preferred_window,
                    day_date,
                    day.get("timezone", "UTC"),
                )
                if preferred_bounds is False:
                    continue
                for window in day["windows"]:
                    start = max(window[0], start_at.astimezone(timezone.utc)) if start_at else window[0]
                    end_limit = window[1]
                    if preferred_bounds:
                        start = max(start, preferred_bounds[0])
                        end_limit = min(end_limit, preferred_bounds[1])
                    end = start + timedelta(minutes=duration)
                    if end > end_limit:
                        continue
                    if due_at and end > due_at.astimezone(timezone.utc):
                        continue
                    blocks.append(
                        {
                            **task_summary,
                            "date": day["date"],
                            "start_datetime": start.isoformat(),
                            "end_datetime": end.isoformat(),
                            "estimated_duration": duration,
                        }
                    )
                    used_minutes[day_index] += duration
                    window[0] = end + buffer
                    placed = True
                    break
                if placed:
                    break

            if not placed:
                unscheduled.append(
                    {
                        **task_summary,
                        "reason": _unscheduled_reason(
                            task,
                            due_at,
                            start_at,
                            preferred_window,
                            availability_by_day,
                            daily_limit_minutes,
                        ),
                    }
                )

        return {
            "blocks": blocks,
            "unscheduled": unscheduled,
            "blocked": blocked,
        }


def _unscheduled_reason(
    task: dict[str, Any],
    due_at: datetime | None,
    start_at: datetime | None,
    preferred_window: dict[str, Any],
    availability_by_day: list[dict[str, Any]],
    daily_limit_minutes: int,
) -> str:
    if task.get("estimated_duration", 0) > daily_limit_minutes:
        return "Estimated duration exceeds the daily planning limit."
    if availability_by_day:
        first_start = _parse_datetime(
            availability_by_day[0]["window_start"]
        ).astimezone(timezone.utc)
        final_end = _parse_datetime(
            availability_by_day[-1]["window_end"]
        ).astimezone(timezone.utc)
        if due_at and due_at.astimezone(timezone.utc) < first_start:
            return "Deadline has already passed or precedes the available planning period."
        if start_at and start_at.astimezone(timezone.utc) >= final_end:
            return "Task start date falls after the available planning period."
        preferred_days = set(preferred_window.get("days") or [])
        if preferred_days and not any(
            date.fromisoformat(day["date"]).weekday() in preferred_days
            for day in availability_by_day
        ):
            return "No day in the planning period matches the preferred scheduling days."
        constraints = []
        if start_at:
            constraints.append("the task's earliest start time")
        if preferred_window.get("start_time"):
            constraints.append("the preferred scheduling window")
        if due_at:
            constraints.append("the deadline")
        if constraints:
            return (
                "No available window fits the estimated duration while respecting "
                + ", ".join(constraints)
                + "."
            )
        if due_at:
            return "No available window fits the estimated duration before the deadline."
        if preferred_days:
            return "No available window fits the estimated duration on a preferred day."
        if start_at:
            return "No available window fits the estimated duration after the task's start time."
    if task.get("estimated_duration") is not None:
        return "No available window fits the estimated duration and scheduling constraints."
    return "No available window fits the estimated duration."


def _parse_optional_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    return _parse_datetime(value)


def _parse_datetime(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Planning timestamps must include a timezone.")
    return parsed


def _preferred_bounds(
    preferred_window: dict[str, Any],
    day: date,
    timezone_name: str,
) -> tuple[datetime, datetime] | None | bool:
    start_time = preferred_window.get("start_time")
    end_time = preferred_window.get("end_time")
    if not start_time and not end_time:
        return None
    if not start_time or not end_time:
        raise ValueError("Preferred task windows require both start and end times.")

    zone = ZoneInfo(timezone_name)
    start_local = datetime.combine(day, time.fromisoformat(start_time), tzinfo=zone)
    end_local = datetime.combine(day, time.fromisoformat(end_time), tzinfo=zone)
    if not _is_valid_local_time(start_local, zone) or not _is_valid_local_time(
        end_local, zone
    ):
        return False
    return (
        start_local.astimezone(timezone.utc),
        end_local.astimezone(timezone.utc),
    )


def _is_valid_local_time(value: datetime, zone: ZoneInfo) -> bool:
    round_trip = value.astimezone(timezone.utc).astimezone(zone)
    return round_trip.replace(tzinfo=None) == value.replace(tzinfo=None)
