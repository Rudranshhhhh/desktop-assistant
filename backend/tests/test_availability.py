import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.memory.availability_engine import AvailabilityEngine
from app.memory.database import Database
from app.memory.life_manager import LifeManager
from app.memory.recurrence_engine import RecurrenceEngine


TEST_KEY = b"x" * 32


class AvailabilityEngineTests(unittest.TestCase):
    def setUp(self):
        self.engine = AvailabilityEngine()

    def test_merges_overlapping_events_and_applies_buffers(self):
        day = date(2026, 4, 6)
        zone = ZoneInfo("America/Los_Angeles")
        events = [
            {
                "id": 1,
                "title": "Class",
                "start_datetime": datetime(2026, 4, 6, 16, tzinfo=timezone.utc).isoformat(),
                "end_datetime": datetime(2026, 4, 6, 18, tzinfo=timezone.utc).isoformat(),
            },
            {
                "id": 2,
                "title": "Meeting",
                "start_datetime": datetime(2026, 4, 6, 17, tzinfo=timezone.utc).isoformat(),
                "end_datetime": datetime(2026, 4, 6, 19, tzinfo=timezone.utc).isoformat(),
            },
        ]
        result = self.engine.calculate_day(
            day,
            events,
            zone.key,
            {
                "work_start": "08:00",
                "work_end": "18:00",
                "buffer_before_minutes": 15,
                "buffer_after_minutes": 30,
            },
            datetime(2026, 4, 6, 7, tzinfo=zone),
        )
        self.assertEqual(len(result["free_windows"]), 2)
        self.assertEqual(result["free_windows"][0]["end"], "2026-04-06T08:45:00-07:00")
        self.assertEqual(result["available_minutes"], 45 + 330)
        self.assertEqual(len(result["busy_events"]), 2)

    def test_overnight_event_reduces_the_following_local_day(self):
        zone = ZoneInfo("UTC")
        event = {
            "id": 1,
            "title": "Overnight",
            "start_datetime": datetime(2026, 4, 5, 23, tzinfo=zone).isoformat(),
            "end_datetime": datetime(2026, 4, 6, 2, tzinfo=zone).isoformat(),
        }
        result = self.engine.calculate_day(
            date(2026, 4, 6),
            [event],
            "UTC",
            {"work_start": "00:00", "work_end": "23:59"},
            datetime(2026, 4, 6, 0, tzinfo=zone),
        )
        self.assertEqual(result["free_windows"][0]["start"], "2026-04-06T02:00:00+00:00")
        self.assertEqual(result["available_minutes"], 21 * 60 + 59)

    def test_daylight_saving_transition_uses_actual_window_duration(self):
        result = self.engine.calculate_day(
            date(2024, 3, 10),
            [],
            "America/New_York",
            {"work_start": "00:00", "work_end": "12:00"},
            datetime(2024, 3, 10, 0, tzinfo=ZoneInfo("America/New_York")),
        )
        self.assertEqual(result["available_minutes"], 11 * 60)
        self.assertEqual(result["window_start"], "2024-03-10T00:00:00-05:00")
        self.assertEqual(result["window_end"], "2024-03-10T12:00:00-04:00")

    def test_find_slot_uses_real_elapsed_time(self):
        engine = AvailabilityEngine()
        zone = ZoneInfo("America/New_York")
        slot = engine.find_slot(
            date(2024, 3, 10),
            date(2024, 3, 10),
            90,
            {date(2024, 3, 10): []},
            "America/New_York",
            {"work_start": "09:00", "work_end": "17:00"},
            datetime(2024, 3, 10, 8, 0, tzinfo=zone),
        )
        self.assertEqual(slot["duration_minutes"], 90)
        start = datetime.fromisoformat(slot["start"]).astimezone(timezone.utc)
        end = datetime.fromisoformat(slot["end"]).astimezone(timezone.utc)
        self.assertEqual(end - start, timedelta(minutes=90))

    def test_current_day_clips_elapsed_morning_hours(self):
        zone = ZoneInfo("America/Los_Angeles")
        day = date(2026, 4, 6)
        result = self.engine.calculate_day(
            day,
            [],
            zone.key,
            {"work_start": "09:00", "work_end": "17:00"},
            datetime(2026, 4, 6, 12, 30, tzinfo=zone),
        )
        self.assertEqual(result["free_windows"][0]["start"], "2026-04-06T12:30:00-07:00")
        self.assertEqual(result["available_minutes"], 270)

    def test_current_time_inside_event_does_not_restore_busy_time(self):
        zone = ZoneInfo("UTC")
        event = {
            "id": 1,
            "title": "Ongoing",
            "start_datetime": datetime(2026, 4, 6, 11, tzinfo=zone).isoformat(),
            "end_datetime": datetime(2026, 4, 6, 13, tzinfo=zone).isoformat(),
        }
        result = self.engine.calculate_day(
            date(2026, 4, 6),
            [event],
            zone.key,
            {"work_start": "09:00", "work_end": "17:00"},
            datetime(2026, 4, 6, 11, 30, tzinfo=zone),
        )
        self.assertEqual(result["free_windows"][0]["start"], "2026-04-06T13:00:00+00:00")
        self.assertEqual(result["available_minutes"], 240)

    def test_no_remaining_workday_availability(self):
        zone = ZoneInfo("UTC")
        result = self.engine.calculate_day(
            date(2026, 4, 6),
            [],
            zone.key,
            {"work_start": "09:00", "work_end": "17:00"},
            datetime(2026, 4, 6, 18, tzinfo=zone),
        )
        self.assertEqual(result["free_windows"], [])
        self.assertEqual(result["available_minutes"], 0)

    def test_future_day_is_not_clipped_to_current_time(self):
        zone = ZoneInfo("UTC")
        result = self.engine.calculate_day(
            date(2026, 4, 7),
            [],
            zone.key,
            {"work_start": "09:00", "work_end": "17:00"},
            datetime(2026, 4, 6, 12, tzinfo=zone),
        )
        self.assertEqual(result["free_windows"][0]["start"], "2026-04-07T09:00:00+00:00")
        self.assertEqual(result["available_minutes"], 480)

    def test_current_time_is_converted_to_requested_timezone(self):
        zone = ZoneInfo("America/Los_Angeles")
        result = self.engine.calculate_day(
            date(2026, 4, 6),
            [],
            zone.key,
            {"work_start": "09:00", "work_end": "17:00"},
            datetime(2026, 4, 6, 17, 30, tzinfo=timezone.utc),
        )
        self.assertEqual(result["free_windows"][0]["start"], "2026-04-06T10:30:00-07:00")

    def test_current_day_slot_search_never_returns_elapsed_time(self):
        zone = ZoneInfo("UTC")
        today = date(2026, 4, 6)
        now = datetime(2026, 4, 6, 15, tzinfo=zone)
        slot = self.engine.find_slot(
            today,
            today,
            60,
            {today: []},
            zone.key,
            {"work_start": "09:00", "work_end": "17:00"},
            now,
        )
        self.assertEqual(slot["start"], "2026-04-06T15:00:00+00:00")

    def test_partial_work_hours_are_reported_as_using_fallback(self):
        zone = ZoneInfo("UTC")
        result = self.engine.calculate_day(
            date(2026, 4, 6),
            [],
            zone.key,
            {
                "work_start": "08:00",
                "work_end": None,
                "default_planning_start": "10:00",
                "default_planning_end": "18:00",
            },
            datetime(2026, 4, 6, 0, tzinfo=zone),
        )
        self.assertFalse(result["working_hours_configured"])
        self.assertEqual(
            result["availability_window_source"],
            "default_planning_window",
        )
        self.assertEqual(result["window_start"], "2026-04-06T10:00:00+00:00")


class RecurrenceEngineTests(unittest.TestCase):
    def setUp(self):
        self.engine = RecurrenceEngine()
        self.zone = ZoneInfo("America/New_York")

    def test_weekly_event_preserves_local_time_across_dst(self):
        event = {
            "id": 1,
            "title": "Class",
            "timezone": self.zone.key,
            "start_datetime": datetime(2024, 3, 3, 9, tzinfo=self.zone).isoformat(),
            "end_datetime": datetime(2024, 3, 3, 10, tzinfo=self.zone).isoformat(),
            "recurrence_rule": "FREQ=WEEKLY;BYDAY=SU",
        }
        occurrences = self.engine.expand(
            event,
            datetime(2024, 3, 10, tzinfo=self.zone),
            datetime(2024, 3, 11, tzinfo=self.zone),
        )
        self.assertEqual(len(occurrences), 1)
        local_start = datetime.fromisoformat(occurrences[0]["start_datetime"]).astimezone(
            self.zone
        )
        self.assertEqual(local_start.hour, 9)
        self.assertEqual(local_start.utcoffset(), timedelta(hours=-4))

    def test_weekly_occurrence_in_nonexistent_spring_time_is_skipped(self):
        event = {
            "id": 1,
            "title": "Early class",
            "timezone": self.zone.key,
            "start_datetime": datetime(2024, 3, 3, 2, 30, tzinfo=self.zone).isoformat(),
            "end_datetime": datetime(2024, 3, 3, 3, 30, tzinfo=self.zone).isoformat(),
            "recurrence_rule": "FREQ=WEEKLY;BYDAY=SU",
        }
        occurrences = self.engine.expand(
            event,
            datetime(2024, 3, 10, tzinfo=self.zone),
            datetime(2024, 3, 11, tzinfo=self.zone),
        )
        self.assertEqual(occurrences, [])


class EventExceptionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.temporary.name) / "events.db", TEST_KEY)
        self.life = LifeManager(self.database)
        self.zone = ZoneInfo("America/New_York")
        self.event = self.life.create_event(
            {
                "title": "Weekly class",
                "description": "",
                "event_type": "class",
                "start_datetime": datetime(2026, 4, 6, 9, tzinfo=self.zone),
                "end_datetime": datetime(2026, 4, 6, 10, tzinfo=self.zone),
                "timezone": self.zone.key,
                "recurrence_rule": "FREQ=WEEKLY;BYDAY=MO",
                "location": "",
                "source_id": None,
                "timetable_import_id": None,
            }
        )

    def tearDown(self):
        self.temporary.cleanup()

    def test_cancelled_occurrence_is_removed_from_schedule(self):
        self.life.create_event_exception(
            self.event["id"],
            date(2026, 4, 13),
            {"cancelled": True},
        )
        events = self.life.events(
            datetime(2026, 4, 13, tzinfo=self.zone),
            datetime(2026, 4, 14, tzinfo=self.zone),
        )
        self.assertEqual(events, [])

    def test_exception_requires_an_actual_recurrence_date(self):
        with self.assertRaisesRegex(ValueError, "not an occurrence"):
            self.life.create_event_exception(
                self.event["id"],
                date(2026, 4, 14),
                {"cancelled": True},
            )

    def test_rescheduled_occurrence_is_returned_on_its_new_date(self):
        self.life.create_event_exception(
            self.event["id"],
            date(2026, 4, 13),
            {
                "cancelled": False,
                "title": "Rescheduled class",
                "start_datetime": datetime(2026, 4, 14, 11, tzinfo=self.zone),
                "end_datetime": datetime(2026, 4, 14, 12, tzinfo=self.zone),
            },
        )
        events = self.life.events(
            datetime(2026, 4, 14, tzinfo=self.zone),
            datetime(2026, 4, 15, tzinfo=self.zone),
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["occurrence_date"], "2026-04-13")
        self.assertEqual(events[0]["title"], "Rescheduled class")

    def test_chat_context_and_availability_share_canonical_occurrences(self):
        multi_day = self.life.create_event(
            {
                "title": "Overnight lab",
                "description": "",
                "event_type": "class",
                "start_datetime": datetime(2026, 4, 6, 23, tzinfo=self.zone),
                "end_datetime": datetime(2026, 4, 7, 2, tzinfo=self.zone),
                "timezone": self.zone.key,
                "recurrence_rule": "FREQ=WEEKLY;BYDAY=MO",
                "location": "",
                "source_id": None,
                "timetable_import_id": None,
            }
        )
        self.life.create_event_exception(
            self.event["id"],
            date(2026, 4, 6),
            {"cancelled": True},
        )
        self.life.create_event_exception(
            self.event["id"],
            date(2026, 4, 13),
            {
                "cancelled": False,
                "title": "Rescheduled class",
                "start_datetime": datetime(2026, 4, 12, 12, tzinfo=self.zone),
                "end_datetime": datetime(2026, 4, 12, 13, tzinfo=self.zone),
            },
        )
        reference = datetime(2026, 4, 6, 0, tzinfo=self.zone)
        until = reference + timedelta(days=7)
        occurrences = self.life.events(reference, until)
        context = self.life.context_text("show my schedule this week", now=reference)

        self.assertEqual(len(occurrences), 2)
        self.assertEqual(
            len({(event["id"], event["occurrence_date"]) for event in occurrences}),
            len(occurrences),
        )
        self.assertTrue(any(event["id"] == multi_day["id"] for event in occurrences))
        self.assertTrue(any(event["title"] == "Rescheduled class" for event in occurrences))
        self.assertFalse(any(event["title"] == "Weekly class" for event in occurrences))
        for event in occurrences:
            start = datetime.fromisoformat(event["start_datetime"]).astimezone(self.zone)
            end = datetime.fromisoformat(event["end_datetime"]).astimezone(self.zone)
            self.assertIn(
                f"Event: {event['title']} at {start.isoformat()} to {end.isoformat()}",
                context,
            )

        availability_occurrences = {}
        for offset in range(7):
            day = date(2026, 4, 6) + timedelta(days=offset)
            day_result = AvailabilityEngine().calculate_day(
                day,
                occurrences,
                self.zone.key,
                {"work_start": "00:00", "work_end": "23:59"},
                reference,
            )
            for busy_event in day_result["busy_events"]:
                key = (
                    busy_event["id"],
                    busy_event["occurrence_date"],
                    datetime.fromisoformat(busy_event["start"]).astimezone(timezone.utc),
                    datetime.fromisoformat(busy_event["end"]).astimezone(timezone.utc),
                )
                availability_occurrences[key] = busy_event
        expected = {
            (
                event["id"],
                event["occurrence_date"],
                datetime.fromisoformat(event["start_datetime"]).astimezone(timezone.utc),
                datetime.fromisoformat(event["end_datetime"]).astimezone(timezone.utc),
            )
            for event in occurrences
        }
        self.assertEqual(set(availability_occurrences), expected)


if __name__ == "__main__":
    unittest.main()
