from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo


class AvailabilityEngine:
    def day_bounds(
        self,
        day: date,
        timezone_name: str,
        preferences: dict[str, Any] | None = None,
    ) -> tuple[datetime, datetime]:
        zone = ZoneInfo(timezone_name)
        settings = preferences or {}
        if settings.get("work_start") and settings.get("work_end"):
            start_naive = datetime.combine(
                day, time.fromisoformat(settings["work_start"])
            )
            end_naive = datetime.combine(
                day, time.fromisoformat(settings["work_end"])
            )
        else:
            start_naive = datetime.combine(
                day,
                time.fromisoformat(
                    settings.get("default_planning_start", "09:00")
                ),
            )
            end_naive = datetime.combine(
                day,
                time.fromisoformat(
                    settings.get("default_planning_end", "21:00")
                ),
            )
        start = _localize(start_naive, zone)
        end = _localize(end_naive, zone)
        if start is None or end is None or end <= start:
            raise ValueError(f"No valid local availability window exists for {day}.")
        return start.astimezone(timezone.utc), end.astimezone(timezone.utc)

    def calculate_day(
        self,
        day: date,
        events: list[dict[str, Any]],
        timezone_name: str,
        preferences: dict[str, Any] | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        settings = preferences or {}
        zone = ZoneInfo(timezone_name)
        start, end = self.day_bounds(day, timezone_name, settings)
        reference_time = now or datetime.now(timezone.utc)
        if reference_time.tzinfo is None or reference_time.utcoffset() is None:
            raise ValueError("Availability calculations require an aware current time.")
        local_today = reference_time.astimezone(zone).date()
        if day < local_today:
            start = end
        elif day == local_today:
            start = min(end, max(start, reference_time.astimezone(timezone.utc)))
        working_days = settings.get("working_days")
        outside_workdays = working_days is not None and day.weekday() not in working_days

        busy_intervals = []
        busy_events = []
        default_before = int(settings.get("buffer_before_minutes", 0))
        default_after = int(settings.get("buffer_after_minutes", 0))
        for event in events:
            event_start = _parse_datetime(event["start_datetime"]).astimezone(
                timezone.utc
            )
            event_end = _parse_datetime(event["end_datetime"]).astimezone(
                timezone.utc
            )
            if event_end <= event_start:
                raise ValueError(f"Event {event.get('id')} has an invalid time range.")
            before = timedelta(
                minutes=int(event.get("buffer_before_minutes", default_before))
            )
            after = timedelta(
                minutes=int(event.get("buffer_after_minutes", default_after))
            )
            buffered_start = max(start, event_start - before)
            buffered_end = min(end, event_end + after)
            if buffered_start < buffered_end:
                busy_intervals.append((buffered_start, buffered_end))
            if event_start < end and event_end > start:
                busy_events.append(
                    {
                        "id": event.get("id"),
                        "occurrence_date": event.get("occurrence_date"),
                        "title": event.get("title", ""),
                        "start": event_start.astimezone(zone).isoformat(),
                        "end": event_end.astimezone(zone).isoformat(),
                    }
                )

        for pause in settings.get("breaks", []):
            if day.weekday() not in pause.get("days", range(7)):
                continue
            pause_start = _localize(
                datetime.combine(day, time.fromisoformat(pause["start_time"])),
                zone,
            )
            if pause_start is None:
                continue
            pause_start_utc = pause_start.astimezone(timezone.utc)
            pause_end_utc = pause_start_utc + timedelta(
                minutes=int(pause["duration_minutes"])
            )
            clipped_start = max(start, pause_start_utc)
            clipped_end = min(end, pause_end_utc)
            if clipped_start < clipped_end:
                busy_intervals.append((clipped_start, clipped_end))

        merged = _merge_intervals(busy_intervals)
        free = []
        if not outside_workdays:
            cursor = start
            for busy_start, busy_end in merged:
                if cursor < busy_start:
                    free.append((cursor, busy_start))
                cursor = max(cursor, busy_end)
            if cursor < end:
                free.append((cursor, end))
        return self._result(
            day, zone, start, end, merged, free, settings, outside_workdays, busy_events
        )

    def find_slot(
        self,
        start_date: date,
        end_date: date,
        duration_minutes: int,
        events_by_date: dict[date, list[dict[str, Any]]],
        timezone_name: str,
        preferences: dict[str, Any] | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any] | None:
        day = start_date
        required = timedelta(minutes=duration_minutes)
        while day <= end_date:
            result = self.calculate_day(
                day,
                events_by_date.get(day, []),
                timezone_name,
                preferences,
                now,
            )
            for window in result["free_windows"]:
                window_start_local = datetime.fromisoformat(window["start"])
                window_end_local = datetime.fromisoformat(window["end"])
                window_start = window_start_local.astimezone(timezone.utc)
                window_end = window_end_local.astimezone(timezone.utc)
                if window_end - window_start >= required:
                    slot_end = (window_start + required).astimezone(
                        ZoneInfo(timezone_name)
                    )
                    return {
                        "date": day.isoformat(),
                        "start": window_start.astimezone(ZoneInfo(timezone_name)).isoformat(),
                        "end": slot_end.isoformat(),
                        "duration_minutes": duration_minutes,
                    }
            day += timedelta(days=1)
        return None

    def _result(
        self,
        day: date,
        zone: ZoneInfo,
        start: datetime,
        end: datetime,
        busy: list[tuple[datetime, datetime]],
        free: list[tuple[datetime, datetime]],
        preferences: dict[str, Any],
        non_workday: bool,
        busy_events: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        work_hours_configured = bool(
            preferences.get("work_start") and preferences.get("work_end")
        )
        free_windows = [
            {
                "start": window_start.astimezone(zone).isoformat(),
                "end": window_end.astimezone(zone).isoformat(),
                "duration_minutes": int(
                    (window_end - window_start).total_seconds() // 60
                ),
            }
            for window_start, window_end in free
        ]
        available_minutes = sum(
            item["duration_minutes"] for item in free_windows
        )
        return {
            "date": day.isoformat(),
            "timezone": zone.key,
            "window_start": start.astimezone(zone).isoformat(),
            "window_end": end.astimezone(zone).isoformat(),
            "working_hours_configured": work_hours_configured,
            "availability_window_source": (
                "configured_work_hours"
                if work_hours_configured
                else "default_planning_window"
            ),
            "is_working_day": not non_workday,
            "free_windows": free_windows,
            "busy_events": busy_events or [],
            "available_minutes": available_minutes,
            "busy_minutes": sum(
                int((busy_end - busy_start).total_seconds() // 60)
                for busy_start, busy_end in busy
            ),
        }


def _merge_intervals(
    intervals: list[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    merged = []
    for start, end in sorted(intervals, key=lambda interval: interval[0]):
        if not merged or start > merged[-1][1]:
            merged.append((start, end))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
    return merged


def _parse_datetime(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Availability event times must include a timezone.")
    return parsed


def _localize(value: datetime, zone: ZoneInfo) -> datetime | None:
    localized = value.replace(tzinfo=zone)
    round_trip = localized.astimezone(timezone.utc).astimezone(zone)
    if round_trip.replace(tzinfo=None) != value:
        return None
    return localized
