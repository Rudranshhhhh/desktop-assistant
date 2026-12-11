from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any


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
            windows_by_day.append({"date": day["date"], "windows": windows})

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
            placed = False
            for day_index, day in enumerate(windows_by_day):
                if used_minutes[day_index] + duration > daily_limit_minutes:
                    continue
                for window in day["windows"]:
                    start = window[0]
                    end = start + timedelta(minutes=duration)
                    if start + timedelta(minutes=duration) > window[1]:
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
    availability_by_day: list[dict[str, Any]],
    daily_limit_minutes: int,
) -> str:
    if due_at and availability_by_day:
        final_day = datetime.fromisoformat(
            availability_by_day[-1]["window_end"]
        ).astimezone(timezone.utc)
        if due_at.astimezone(timezone.utc) < datetime.fromisoformat(
            availability_by_day[0]["window_start"]
        ).astimezone(timezone.utc):
            return "Deadline has already passed."
        if due_at.astimezone(timezone.utc) > final_day:
            return (
                "No single available window fits the estimated duration "
                "within the planning period."
            )
        return "No available window fits the estimated duration before the deadline."
    if task.get("estimated_duration", 0) > daily_limit_minutes:
        return "Estimated duration exceeds the daily planning limit."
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
