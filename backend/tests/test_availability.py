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
        result = self.engine.calculate_day(date(2026, 4, 6), [event], "UTC")
        self.assertEqual(result["free_windows"][0]["start"], "2026-04-06T02:00:00+00:00")
        self.assertEqual(result["available_minutes"], 22 * 60)

    def test_daylight_saving_transition_uses_actual_day_length(self):
        result = self.engine.calculate_day(
            date(2024, 3, 10),
            [],
            "America/New_York",
        )
        self.assertEqual(result["available_minutes"], 23 * 60)
        self.assertEqual(result["window_start"], "2024-03-10T00:00:00-05:00")
        self.assertEqual(result["window_end"], "2024-03-11T00:00:00-04:00")

    def test_find_slot_uses_real_elapsed_time(self):
        engine = AvailabilityEngine()
        slot = engine.find_slot(
            date(2024, 3, 10),
            date(2024, 3, 10),
            90,
            {date(2024, 3, 10): []},
            "America/New_York",
        )
        self.assertEqual(slot["duration_minutes"], 90)
        start = datetime.fromisoformat(slot["start"]).astimezone(timezone.utc)
        end = datetime.fromisoformat(slot["end"]).astimezone(timezone.utc)
        self.assertEqual(end - start, timedelta(minutes=90))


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


if __name__ == "__main__":
    unittest.main()
