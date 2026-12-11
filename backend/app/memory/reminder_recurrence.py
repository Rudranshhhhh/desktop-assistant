from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo


_WEEKDAYS = {
    "MO": 0,
    "TU": 1,
    "WE": 2,
    "TH": 3,
    "FR": 4,
    "SA": 5,
    "SU": 6,
}


class ReminderRecurrence:
    def validate(self, rule: str, timezone_name: str, base: datetime) -> None:
        self._parse(rule, timezone_name, base)

    def next_after(
        self,
        rule: str,
        timezone_name: str,
        base: datetime,
        after: datetime,
    ) -> datetime:
        zone = ZoneInfo(timezone_name)
        local_base = _aware(base).astimezone(zone)
        after_utc = _aware(after).astimezone(timezone.utc)
        frequency, interval, weekdays = self._parse(rule, timezone_name, base)
        base_date = local_base.date()
        start_date = max(base_date, after_utc.astimezone(zone).date())
        last_date = start_date + timedelta(days=3660)

        current_date = start_date
        while current_date <= last_date:
            days_since_base = (current_date - base_date).days
            week_offset = (
                current_date - timedelta(days=current_date.weekday())
                - (base_date - timedelta(days=base_date.weekday()))
            ).days // 7
            valid = (
                days_since_base % interval == 0
                if frequency == "DAILY"
                else current_date.weekday() in weekdays and week_offset % interval == 0
            )
            if valid:
                candidate = _localize(
                    datetime.combine(current_date, local_base.timetz().replace(tzinfo=None)),
                    zone,
                )
                if candidate and candidate.astimezone(timezone.utc) > after_utc:
                    return candidate.astimezone(timezone.utc)
            current_date += timedelta(days=1)
        raise ValueError("No valid future reminder occurrence found within ten years.")

    @staticmethod
    def _parse(
        rule: str,
        timezone_name: str,
        base: datetime,
    ) -> tuple[str, int, set[int]]:
        ZoneInfo(timezone_name)
        local_base = _aware(base).astimezone(ZoneInfo(timezone_name))
        parts = {}
        for segment in rule.upper().split(";"):
            if "=" not in segment:
                raise ValueError(f"Invalid reminder recurrence segment: {segment!r}.")
            key, value = segment.split("=", 1)
            if key in parts:
                raise ValueError(f"Duplicate reminder recurrence field: {key}.")
            parts[key] = value
        frequency = parts.get("FREQ")
        if frequency not in {"DAILY", "WEEKLY"}:
            raise ValueError("Reminder recurrence must use FREQ=DAILY or FREQ=WEEKLY.")
        if set(parts) - {"FREQ", "INTERVAL", "BYDAY"}:
            raise ValueError("Unsupported reminder recurrence field.")
        if frequency == "DAILY" and "BYDAY" in parts:
            raise ValueError("BYDAY is only supported for weekly reminders.")
        try:
            interval = int(parts.get("INTERVAL", "1"))
        except ValueError as exc:
            raise ValueError("Reminder recurrence INTERVAL must be an integer.") from exc
        if interval < 1:
            raise ValueError("Reminder recurrence INTERVAL must be positive.")
        if frequency == "WEEKLY" and "BYDAY" in parts:
            codes = parts["BYDAY"].split(",")
            if not codes or any(code not in _WEEKDAYS for code in codes):
                raise ValueError("Weekly reminder BYDAY values must be weekday codes.")
            weekdays = {_WEEKDAYS[code] for code in codes}
        else:
            weekdays = {local_base.weekday()}
        return frequency, interval, weekdays


def _aware(value: Any) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Reminder recurrence times must include a timezone.")
    return parsed


def _localize(value: datetime, zone: ZoneInfo) -> datetime | None:
    localized = value.replace(tzinfo=zone)
    if localized.astimezone(timezone.utc).astimezone(zone).replace(
        tzinfo=None
    ) != value:
        return None
    return localized
