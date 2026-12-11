import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.memory.database import Database
from app.memory.life_manager import LifeManager
from app.memory.memory_manager import MemoryManager
from app.memory.priority_engine import PriorityConfig, PriorityEngine
from app.memory.schemas import ExtractedTaskCandidate, TimetableEvent
from app.memory.timetable_manager import TimetableManager


TEST_KEY = b"x" * 32


class LifeManagementTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.temporary.name) / "life.db", TEST_KEY)
        self.life = LifeManager(self.database)
        self.timetables = TimetableManager(self.database)

    def tearDown(self):
        self.temporary.cleanup()

    def test_projects_tasks_and_events_are_persisted_and_retrievable(self):
        project = self.life.create_project(
            {
                "name": "JARVIS",
                "description": "Personal assistant",
                "status": "active",
                "start_date": None,
                "target_date": None,
                "metadata": {"stage": 5},
            }
        )
        task = self.life.create_task(
            {
                "title": "Finish memory tests",
                "description": "",
                "priority": 2,
                "status": "not_started",
                "due_at": datetime(2030, 1, 1, tzinfo=timezone.utc),
                "estimated_duration": 60,
                "project_id": project["id"],
                "source_id": None,
                "importance": 0.8,
                "actual_duration": None,
                "category": "academic",
                "start_at": None,
                "preferred_window": None,
                "recurrence_rule": None,
            }
        )
        event_start = datetime.now(timezone.utc) + timedelta(days=1)
        event = self.life.create_event(
            {
                "title": "Review",
                "description": "",
                "event_type": "meeting",
                "start_datetime": event_start,
                "end_datetime": event_start + timedelta(hours=1),
                "timezone": "UTC",
                "recurrence_rule": None,
                "location": "",
                "source_id": None,
                "timetable_import_id": None,
            }
        )

        self.assertEqual(self.life.projects()[0]["metadata"], {"stage": 5})
        self.assertEqual(self.life.tasks()[0]["id"], task["id"])
        self.assertEqual(self.life.tasks()[0]["preferred_window"], {})
        self.assertEqual(self.life.events()[0]["id"], event["id"])

    def test_completion_and_priority_ranking_are_deterministic(self):
        urgent = self.life.create_task(
            {
                "title": "Urgent assignment",
                "description": "",
                "priority": 4,
                "status": "not_started",
                "due_at": datetime.now(timezone.utc) + timedelta(hours=12),
                "estimated_duration": 90,
                "project_id": None,
                "source_id": None,
                "importance": 0.8,
                "category": "academic",
                "preferred_window": None,
            }
        )
        future = self.life.create_task(
            {
                "title": "Optional improvement",
                "description": "",
                "priority": 1,
                "status": "not_started",
                "due_at": datetime.now(timezone.utc) + timedelta(days=30),
                "estimated_duration": 30,
                "project_id": None,
                "source_id": None,
            }
        )
        ranked = self.life.prioritized_tasks()
        self.assertEqual(ranked[0]["id"], urgent["id"])
        self.assertTrue(ranked[0]["priority_explanation"])
        self.assertIn(future["id"], [task["id"] for task in ranked])
        completed = self.life.complete_task(urgent["id"])
        self.assertEqual(completed["status"], "completed")
        self.assertIsNotNone(completed["completed_at"])
        self.assertNotIn(urgent["id"], [task["id"] for task in self.life.prioritized_tasks()])

    def test_task_dependencies_reject_cycles(self):
        values = {
            "description": "",
            "priority": 3,
            "status": "not_started",
            "due_at": None,
            "estimated_duration": None,
            "project_id": None,
            "source_id": None,
        }
        first = self.life.create_task({**values, "title": "First"})
        second = self.life.create_task({**values, "title": "Second"})
        self.life.add_task_dependency(first["id"], second["id"])
        with self.assertRaisesRegex(ValueError, "cycle"):
            self.life.add_task_dependency(second["id"], first["id"])

    def test_priority_scoring_weights_can_be_configured(self):
        task = {
            "priority": 3,
            "importance": 1.0,
            "project_importance": 0.5,
            "status": "not_started",
        }
        default_score = PriorityEngine().rank([task])[0]["priority_score"]
        custom_score = PriorityEngine(
            PriorityConfig(task_importance_weight=40)
        ).rank([task])[0]["priority_score"]
        self.assertEqual(custom_score - default_score, 20)
        with self.assertRaisesRegex(ValueError, "cannot be negative"):
            PriorityConfig(blocked_penalty=-1)

    def test_extracted_weekday_task_uses_local_timezone_and_deduplicates(self):
        candidate = ExtractedTaskCandidate(
            title="DBMS assignment",
            due_weekday=4,
            confidence=0.95,
        )
        created, task = self.life.create_extracted_task(
            candidate,
            "conversation-test",
            "America/New_York",
        )
        local_due = datetime.fromisoformat(task["due_at"]).astimezone(
            ZoneInfo("America/New_York")
        )
        duplicate, duplicate_task = self.life.create_extracted_task(
            candidate,
            "conversation-test",
            "America/New_York",
        )
        self.assertTrue(created)
        self.assertEqual(local_due.weekday(), 4)
        self.assertFalse(duplicate)
        self.assertEqual(duplicate_task["id"], task["id"])
        self.assertEqual(self.database.fetch_one("SELECT COUNT(*) AS n FROM tasks")["n"], 1)

    def test_csv_time_normalization_and_timetable_confirmation(self):
        events = self.timetables.parse_csv(
            "day,subject,start_time,end_time,room\n"
            "Monday,Databases,9:00 AM,10:30 AM,B201\n"
        )
        self.assertEqual(events[0].start_time, "09:00")
        self.assertEqual(events[0].end_time, "10:30")
        preview = self.timetables.create_preview(
            title="University",
            timezone_name="UTC",
            events=events,
            content_hash="test-source-hash",
        )
        result = self.timetables.confirm(preview["id"])
        event = self.database.fetch_one(
            "SELECT * FROM events WHERE timetable_import_id = ?",
            (preview["id"],),
        )
        self.assertEqual(result["event_count"], 1)
        self.assertEqual(event["recurrence_rule"], "FREQ=WEEKLY;BYDAY=MO")

    def test_overlapping_classes_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "overlap"):
            self.timetables.create_preview(
                title="Overlap",
                timezone_name="UTC",
                events=[
                    TimetableEvent(
                        title="A",
                        day_of_week=0,
                        start_time="09:00",
                        end_time="10:00",
                    ),
                    TimetableEvent(
                        title="B",
                        day_of_week=0,
                        start_time="09:30",
                        end_time="10:30",
                    ),
                ],
            )

    def test_existing_timetable_must_be_replaced_before_overlapping(self):
        first = self.timetables.create_preview(
            title="Old",
            timezone_name="UTC",
            events=[
                TimetableEvent(
                    title="Math",
                    day_of_week=0,
                    start_time="09:00",
                    end_time="10:00",
                )
            ],
        )
        self.timetables.confirm(first["id"])
        second = self.timetables.create_preview(
            title="Updated",
            timezone_name="UTC",
            events=[
                TimetableEvent(
                    title="Math",
                    day_of_week=0,
                    start_time="09:00",
                    end_time="10:00",
                )
            ],
        )
        with self.assertRaisesRegex(ValueError, "overlaps"):
            self.timetables.confirm(second["id"])
        self.timetables.confirm(second["id"], first["id"])
        old_event = self.database.fetch_one(
            "SELECT is_archived FROM events WHERE timetable_import_id = ?",
            (first["id"],),
        )
        self.assertEqual(old_event["is_archived"], 1)
        self.assertEqual(self.timetables.preview(first["id"])["status"], "archived")


class MemoryPrivacyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.temporary.name) / "memory.db", TEST_KEY)
        self.memories = MemoryManager(self.database)

    def tearDown(self):
        self.temporary.cleanup()

    def test_credential_like_values_are_rejected_by_manual_memory_writes(self):
        with self.assertRaisesRegex(ValueError, "Credentials"):
            self.memories.save(
                "personal",
                "Credential",
                "API key is gsk_abcdefghijklmnopqrstuvwxyz012345",
            )
        self.assertEqual(
            self.database.fetch_one("SELECT COUNT(*) AS count FROM memories")["count"],
            0,
        )


if __name__ == "__main__":
    unittest.main()
