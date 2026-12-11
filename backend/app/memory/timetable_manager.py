from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from .database import Database
from .schemas import TimetableEvent, TimetablePreview


_DAY_NAMES = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}
_WEEKDAY_CODES = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")


class TimetableManager:
    def __init__(self, database: Database):
        self.database = database

    @staticmethod
    def parse_csv(text: str) -> list[TimetableEvent]:
        import csv
        import io

        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise ValueError("CSV timetable must have a header row.")
        columns = {name.strip().lower(): name for name in reader.fieldnames if name}
        required = ("day", "subject", "start_time", "end_time")
        if any(name not in columns for name in required):
            raise ValueError(
                "CSV requires day, subject, start_time, and end_time columns."
            )
        events = []
        for line, row in enumerate(reader, start=2):
            day_name = (row.get(columns["day"]) or "").strip().lower()
            if day_name not in _DAY_NAMES:
                raise ValueError(f"CSV line {line} has an unknown day of week.")
            title = (row.get(columns["subject"]) or "").strip()
            if not title:
                raise ValueError(f"CSV line {line} is missing a subject.")
            events.append(
                TimetableEvent(
                    title=title,
                    day_of_week=_DAY_NAMES[day_name],
                    start_time=_normalize_time(row.get(columns["start_time"]) or ""),
                    end_time=_normalize_time(row.get(columns["end_time"]) or ""),
                    location=(row.get(columns.get("room", "")) or "").strip(),
                )
            )
        if not events:
            raise ValueError("CSV timetable contains no class sessions.")
        return events

    def create_preview(
        self,
        *,
        title: str,
        timezone_name: str,
        events: list[TimetableEvent],
        source_name: str = "Manual timetable entry",
        source_path: str | None = None,
        content_hash: str | None = None,
    ) -> dict[str, Any]:
        preview = TimetablePreview(
            title=title.strip(),
            timezone=timezone_name,
            events=events,
        )
        _validate_overlaps(preview.events)
        normalized_json = json.dumps(
            preview.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
        )
        digest = hashlib.sha256(normalized_json.encode("utf-8")).hexdigest()
        source_digest = content_hash or digest
        if self.database.fetch_one(
            "SELECT id FROM timetable_imports WHERE content_hash = ? "
            "AND status != 'rejected'",
            (digest,),
        ):
            raise ValueError("This timetable has already been imported.")

        import_id = str(uuid.uuid4())
        with self.database.transaction() as connection:
            connection.execute(
                "INSERT INTO memory_sources(id, source_type, source_name, source_path, "
                "content_hash, metadata) VALUES (?, 'timetable_import', ?, ?, ?, '{}')",
                (import_id, source_name, source_path, source_digest),
            )
            connection.execute(
                "INSERT INTO timetable_imports(id, title, source_id, status, preview, "
                "timezone, content_hash) VALUES (?, ?, ?, 'preview', ?, ?, ?)",
                (
                    import_id,
                    preview.title,
                    import_id,
                    preview.model_dump_json(),
                    preview.timezone,
                    digest,
                ),
            )
        return self.preview(import_id)

    def preview(self, import_id: str) -> dict[str, Any] | None:
        record = self.database.fetch_one(
            "SELECT * FROM timetable_imports WHERE id = ?", (import_id,)
        )
        if record:
            record["preview"] = TimetablePreview.model_validate_json(
                record["preview"]
            ).model_dump(mode="json")
            record["source"] = self.database.fetch_one(
                "SELECT source_type, source_name, source_path, created_at "
                "FROM memory_sources WHERE id = ?",
                (record["source_id"],),
            )
        return record

    def pending_previews(self) -> list[dict[str, Any]]:
        return [
            self.preview(row["id"])
            for row in self.database.fetch_all(
                "SELECT id FROM timetable_imports WHERE status = 'preview' "
                "ORDER BY created_at DESC"
            )
        ]

    def imports(self, include_archived: bool = False) -> list[dict[str, Any]]:
        clause = "" if include_archived else "WHERE status != 'archived'"
        return [
            self.preview(row["id"])
            for row in self.database.fetch_all(
                f"SELECT id FROM timetable_imports {clause} ORDER BY created_at DESC"
            )
        ]

    def update_preview(
        self, import_id: str, preview: TimetablePreview
    ) -> dict[str, Any] | None:
        _validate_overlaps(preview.events)
        updated = self.database.execute(
            "UPDATE timetable_imports SET title = ?, preview = ?, timezone = ? "
            "WHERE id = ? AND status = 'preview'",
            (
                preview.title,
                preview.model_dump_json(),
                preview.timezone,
                import_id,
            ),
        )
        return self.preview(import_id) if updated else None

    def confirm(self, import_id: str, replace_import_id: str | None = None) -> dict[str, Any]:
        record = self.database.fetch_one(
            "SELECT * FROM timetable_imports WHERE id = ? AND status = 'preview'",
            (import_id,),
        )
        if not record:
            raise ValueError("Timetable preview is missing or already resolved.")
        preview = TimetablePreview.model_validate_json(record["preview"])
        if replace_import_id:
            old = self.database.fetch_one(
                "SELECT id FROM timetable_imports WHERE id = ? AND status = 'confirmed'",
                (replace_import_id,),
            )
            if not old:
                raise ValueError("The timetable selected for replacement was not found.")

        existing_events = self.database.fetch_all(
            "SELECT e.* FROM events e WHERE e.is_archived = 0 "
            "AND e.recurrence_rule IS NOT NULL"
        )
        replace_id = replace_import_id or ""
        conflicts = _existing_conflicts(preview, existing_events, replace_id)
        if conflicts:
            raise ValueError(
                "This timetable overlaps existing recurring events. Archive or replace "
                "the conflicting timetable before confirming."
            )

        zone = ZoneInfo(preview.timezone)
        now = datetime.now(zone)
        with self.database.transaction() as connection:
            if replace_import_id:
                connection.execute(
                    "UPDATE events SET is_archived = 1, updated_at = CURRENT_TIMESTAMP "
                    "WHERE timetable_import_id = ?",
                    (replace_import_id,),
                )
                connection.execute(
                    "UPDATE timetable_imports SET status = 'archived' WHERE id = ?",
                    (replace_import_id,),
                )
            for event in preview.events:
                start_date = now.date() + timedelta(
                    days=(event.day_of_week - now.weekday()) % 7
                )
                start_time = time.fromisoformat(event.start_time)
                end_time = time.fromisoformat(event.end_time)
                start = datetime.combine(start_date, start_time, zone)
                if start <= now:
                    start += timedelta(days=7)
                end = datetime.combine(start.date(), end_time, zone)
                connection.execute(
                    "INSERT INTO events(title, description, event_type, start_datetime, "
                    "end_datetime, timezone, recurrence_rule, location, source_id, "
                    "timetable_import_id) VALUES (?, ?, 'class', ?, ?, ?, ?, ?, ?, ?)",
                    (
                        event.title,
                        event.description,
                        start.astimezone(timezone.utc).isoformat(),
                        end.astimezone(timezone.utc).isoformat(),
                        preview.timezone,
                        f"FREQ=WEEKLY;BYDAY={_WEEKDAY_CODES[event.day_of_week]}",
                        event.location,
                        record["source_id"],
                        import_id,
                    ),
                )
            connection.execute(
                "UPDATE timetable_imports SET status = 'confirmed', "
                "confirmed_at = CURRENT_TIMESTAMP WHERE id = ?",
                (import_id,),
            )
        return {
            "import_id": import_id,
            "status": "confirmed",
            "event_count": len(preview.events),
        }

    def archive(self, import_id: str) -> bool:
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "UPDATE timetable_imports SET status = 'archived' "
                "WHERE id = ? AND status IN ('preview', 'confirmed')",
                (import_id,),
            )
            if cursor.rowcount:
                connection.execute(
                    "UPDATE events SET is_archived = 1, updated_at = CURRENT_TIMESTAMP "
                    "WHERE timetable_import_id = ?",
                    (import_id,),
                )
            return cursor.rowcount > 0


def _normalize_time(value: str) -> str:
    raw = value.strip().upper().replace(".", "")
    for pattern in (
        "%H:%M",
        "%H:%M:%S",
        "%I:%M %p",
        "%I %p",
        "%I:%M%p",
        "%I%p",
    ):
        try:
            return datetime.strptime(raw, pattern).strftime("%H:%M")
        except ValueError:
            continue
    raise ValueError(f"Invalid timetable time: {value!r}. Use 24-hour or AM/PM time.")


def _validate_overlaps(events: list[TimetableEvent]) -> None:
    by_day: dict[int, list[TimetableEvent]] = {}
    for event in events:
        by_day.setdefault(event.day_of_week, []).append(event)
    for day_events in by_day.values():
        ordered = sorted(day_events, key=lambda event: event.start_time)
        for previous, current in zip(ordered, ordered[1:]):
            if current.start_time < previous.end_time:
                raise ValueError(
                    f"Timetable classes overlap on {_weekday_name(current.day_of_week)}."
                )


def _existing_conflicts(
    preview: TimetablePreview,
    existing_events: list[dict[str, Any]],
    replace_import_id: str,
) -> list[str]:
    conflicts = []
    for proposed in preview.events:
        for existing in existing_events:
            if existing["timetable_import_id"] == replace_import_id:
                continue
            rule = existing.get("recurrence_rule") or ""
            day = next(
                (index for index, code in enumerate(_WEEKDAY_CODES) if f"BYDAY={code}" in rule),
                None,
            )
            if day != proposed.day_of_week or existing["timezone"] != preview.timezone:
                continue
            zone = ZoneInfo(existing["timezone"])
            start = datetime.fromisoformat(existing["start_datetime"]).astimezone(zone).strftime("%H:%M")
            end = datetime.fromisoformat(existing["end_datetime"]).astimezone(zone).strftime("%H:%M")
            if proposed.start_time < end and start < proposed.end_time:
                conflicts.append(existing["title"])
    return conflicts


def _weekday_name(day: int) -> str:
    return tuple(_DAY_NAMES.keys())[day]
