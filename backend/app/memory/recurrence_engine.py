from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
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


class RecurrenceEngine:
    def expand(
        self,
        event: dict[str, Any],
        range_start: datetime,
        range_end: datetime,
    ) -> list[dict[str, Any]]:
        if (
            range_start.tzinfo is None
            or range_end.tzinfo is None
            or range_end <= range_start
        ):
            raise ValueError("Recurrence expansion requires an aware increasing range.")
        if not event.get("recurrence_rule"):
            return []

        zone = ZoneInfo(event["timezone"])
        base_start = _parse_datetime(event["start_datetime"]).astimezone(zone)
        base_end = _parse_datetime(event["end_datetime"])
        duration = base_end.astimezone(timezone.utc) - base_start.astimezone(timezone.utc)
        interval, weekdays, count_limit, until = _parse_weekly_rule(
            event["recurrence_rule"], base_start, zone
        )
        first_date = base_start.date()
        last_date = range_end.astimezone(zone).date()
        range_start_utc = range_start.astimezone(timezone.utc)
        range_end_utc = range_end.astimezone(timezone.utc)
        first_week = first_date - timedelta(days=first_date.weekday())
        occurrence_count = 0
        occurrences = []

        current_date = first_date
        while current_date <= last_date:
            weeks_since_start = (current_date - first_week).days // 7
            if (
                current_date.weekday() in weekdays
                and weeks_since_start % interval == 0
            ):
                occurrence_count += 1
                if count_limit is not None and occurrence_count > count_limit:
                    break
                local_start = _localize(
                    datetime.combine(current_date, base_start.timetz().replace(tzinfo=None)),
                    zone,
                )
                if local_start is None:
                    current_date += timedelta(days=1)
                    continue
                start_utc = local_start.astimezone(timezone.utc)
                if until is not None and start_utc > until:
                    break
                end_utc = start_utc + duration
                if start_utc < range_end_utc and end_utc > range_start_utc:
                    occurrence = dict(event)
                    occurrence["start_datetime"] = start_utc.isoformat()
                    occurrence["end_datetime"] = end_utc.isoformat()
                    occurrence["occurrence_date"] = current_date.isoformat()
                    occurrences.append(occurrence)
            current_date += timedelta(days=1)
        return occurrences


def _parse_weekly_rule(
    rule: str,
    base_start: datetime,
    zone: ZoneInfo,
) -> tuple[int, set[int], int | None, datetime | None]:
    parts = {}
    for segment in rule.upper().split(";"):
        if "=" not in segment:
            raise ValueError(f"Invalid recurrence rule segment: {segment!r}.")
        key, value = segment.split("=", 1)
        if key in parts:
            raise ValueError(f"Duplicate recurrence rule field: {key}.")
        parts[key] = value
    if parts.get("FREQ") != "WEEKLY":
        raise ValueError("Only weekly event recurrence is currently supported.")
    unsupported = set(parts) - {"FREQ", "BYDAY", "INTERVAL", "COUNT", "UNTIL"}
    if unsupported:
        raise ValueError(
            "Unsupported recurrence rule fields: " + ", ".join(sorted(unsupported))
        )

    try:
        interval = int(parts.get("INTERVAL", "1"))
        count_limit = int(parts["COUNT"]) if "COUNT" in parts else None
    except ValueError as exc:
        raise ValueError("Recurrence interval and count must be integers.") from exc
    if interval < 1 or (count_limit is not None and count_limit < 1):
        raise ValueError("Recurrence interval and count must be positive.")

    if "BYDAY" in parts:
        day_codes = parts["BYDAY"].split(",")
        if not day_codes or any(code not in _WEEKDAYS for code in day_codes):
            raise ValueError("Weekly BYDAY values must be weekday codes such as MO or WE.")
        weekdays = {_WEEKDAYS[code] for code in day_codes}
    else:
        weekdays = {base_start.weekday()}

    until = None
    if "UNTIL" in parts:
        until_value = parts["UNTIL"]
        if re.fullmatch(r"\d{8}", until_value) or re.fullmatch(
            r"\d{4}-\d{2}-\d{2}", until_value
        ):
            date_format = "%Y%m%d" if "-" not in until_value else "%Y-%m-%d"
            until_date = datetime.strptime(until_value, date_format).date()
            until = datetime.combine(until_date, datetime.max.time(), zone).astimezone(
                timezone.utc
            )
        else:
            try:
                until = datetime.fromisoformat(until_value.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError("UNTIL must be an ISO date or datetime.") from exc
            if until.tzinfo is None:
                until = _localize(until, zone)
                if until is None:
                    raise ValueError("UNTIL is not a valid local time.")
            until = until.astimezone(timezone.utc)
    return interval, weekdays, count_limit, until


def _parse_datetime(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Recurring event timestamps must include a timezone.")
    return parsed


def _localize(value: datetime, zone: ZoneInfo) -> datetime | None:
    localized = value.replace(tzinfo=zone)
    round_trip = localized.astimezone(timezone.utc).astimezone(zone)
    if round_trip.replace(tzinfo=None) != value:
        return None
    return localized
