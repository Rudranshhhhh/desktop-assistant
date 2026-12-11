from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


PRIORITY_LABELS = {
    1: "low",
    2: "low",
    3: "medium",
    4: "high",
    5: "critical",
}


@dataclass(frozen=True)
class PriorityConfig:
    priority_step_points: float = 12.0
    task_importance_weight: float = 20.0
    project_importance_weight: float = 15.0
    overdue_points: float = 50.0
    within_24_hours_points: float = 40.0
    within_3_days_points: float = 30.0
    within_7_days_points: float = 20.0
    within_14_days_points: float = 10.0
    quick_win_base_points: float = 8.0
    quick_win_minutes_per_point: float = 30.0
    blocked_penalty: float = 100.0
    urgency_threshold_hours: tuple[float, float, float, float] = (
        24.0,
        72.0,
        168.0,
        336.0,
    )

    def __post_init__(self):
        numeric_weights = (
            self.priority_step_points,
            self.task_importance_weight,
            self.project_importance_weight,
            self.overdue_points,
            self.within_24_hours_points,
            self.within_3_days_points,
            self.within_7_days_points,
            self.within_14_days_points,
            self.quick_win_base_points,
            self.quick_win_minutes_per_point,
            self.blocked_penalty,
        )
        if any(weight < 0 for weight in numeric_weights):
            raise ValueError("Priority configuration weights cannot be negative.")
        if self.quick_win_minutes_per_point == 0:
            raise ValueError("The effort scoring interval must be greater than zero.")
        if (
            len(self.urgency_threshold_hours) != 4
            or any(value <= 0 for value in self.urgency_threshold_hours)
            or tuple(sorted(self.urgency_threshold_hours))
            != self.urgency_threshold_hours
        ):
            raise ValueError("Urgency thresholds must be four increasing positive values.")


class PriorityEngine:
    def __init__(self, config: PriorityConfig | None = None):
        self.config = config or PriorityConfig()

    def rank(
        self,
        tasks: list[dict[str, Any]],
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        reference_time = now or datetime.now(timezone.utc)
        if reference_time.tzinfo is None or reference_time.utcoffset() is None:
            raise ValueError("Priority ranking requires a timezone-aware reference time.")

        ranked = []
        for task in tasks:
            result = dict(task)
            score, reasons = self._score(task, reference_time)
            result["priority_score"] = score
            result["priority_level"] = PRIORITY_LABELS.get(
                int(task.get("priority", 3)), "medium"
            )
            result["priority_explanation"] = reasons
            ranked.append(result)

        return sorted(
            ranked,
            key=lambda task: (
                -task["priority_score"],
                task.get("due_at") is None,
                task.get("due_at") or "",
                task.get("id", 0),
            ),
        )

    def _score(
        self,
        task: dict[str, Any],
        reference_time: datetime,
    ) -> tuple[float, list[str]]:
        status = task.get("status", "not_started")
        if status in {"completed", "cancelled"}:
            return -1000.0, ["This task is not active."]

        score = 0.0
        reasons = []
        priority = min(5, max(1, int(task.get("priority", 3))))
        priority_points = (priority - 1) * self.config.priority_step_points
        score += priority_points
        reasons.append(
            f"User-set priority is {PRIORITY_LABELS[priority]} (+{priority_points:g})."
        )

        importance = _bounded_float(task.get("importance"), 0.5)
        importance_points = importance * self.config.task_importance_weight
        score += importance_points
        if importance > 0:
            reasons.append(f"Task importance adds {importance_points:g} points.")

        if task.get("project_id") is not None:
            project_importance = _bounded_float(
                task.get("project_importance"), 0.5
            )
            project_points = project_importance * self.config.project_importance_weight
            score += project_points
            if project_importance > 0:
                reasons.append(f"Project importance adds {project_points:g} points.")

        task_due = _aware_utc(_parse_datetime(task.get("due_at")))
        project_due = _aware_utc(_parse_datetime(task.get("project_target_date")))
        deadline_options = [
            (value, label)
            for value, label in (
                (task_due, "task deadline"),
                (project_due, "project target"),
            )
            if value is not None
        ]
        due_at, deadline_source = (
            min(deadline_options, key=lambda item: item[0])
            if deadline_options
            else (None, "")
        )
        if due_at:
            hours_remaining = (due_at - reference_time).total_seconds() / 3600
            if hours_remaining < 0:
                deadline_points = self.config.overdue_points
                reasons.append(
                    f"The {deadline_source} is overdue (+{deadline_points:g})."
                )
            elif hours_remaining <= self.config.urgency_threshold_hours[0]:
                deadline_points = self.config.within_24_hours_points
                reasons.append(
                    f"The {deadline_source} is within 24 hours (+{deadline_points:g})."
                )
            elif hours_remaining <= self.config.urgency_threshold_hours[1]:
                deadline_points = self.config.within_3_days_points
                reasons.append(
                    f"The {deadline_source} is within 3 days (+{deadline_points:g})."
                )
            elif hours_remaining <= self.config.urgency_threshold_hours[2]:
                deadline_points = self.config.within_7_days_points
                reasons.append(
                    f"The {deadline_source} is within 7 days (+{deadline_points:g})."
                )
            elif hours_remaining <= self.config.urgency_threshold_hours[3]:
                deadline_points = self.config.within_14_days_points
                reasons.append(
                    f"The {deadline_source} is within 14 days (+{deadline_points:g})."
                )
            else:
                deadline_points = 0
            score += deadline_points

        duration = task.get("estimated_duration")
        if duration is not None:
            effort_points = max(
                0.0,
                self.config.quick_win_base_points
                - float(duration) / self.config.quick_win_minutes_per_point,
            )
            score += effort_points
            reasons.append(
                f"Estimated effort ({int(duration)} min) contributes {effort_points:g} points."
            )

        if status == "blocked":
            score -= self.config.blocked_penalty
            reasons.append(f"The task is marked blocked (-{self.config.blocked_penalty:g}).")
        if task.get("has_unmet_dependencies"):
            score -= self.config.blocked_penalty
            reasons.append(
                f"A prerequisite task is incomplete (-{self.config.blocked_penalty:g})."
            )

        return round(score, 2), reasons


def _bounded_float(value: Any, default: float) -> float:
    if value is None:
        return default
    try:
        numeric = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("Priority importance values must be numeric.") from exc
    if not 0.0 <= numeric <= 1.0:
        raise ValueError("Priority importance values must be between 0 and 1.")
    return numeric


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise ValueError("Task deadlines must be timezone-aware datetime values.")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _aware_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
