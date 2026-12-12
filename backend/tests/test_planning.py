import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.memory.availability_engine import AvailabilityEngine
from app.memory.database import Database
from app.memory.life_manager import LifeManager
from app.memory.planning_manager import PlanningManager


TEST_KEY = b"x" * 32


class PlanningManagerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.temporary.name) / "plans.db", TEST_KEY)
        self.life = LifeManager(self.database)
        self.availability = AvailabilityEngine()
        self.planning = PlanningManager(
            self.database,
            self.life,
            self.availability,
        )
        self.today = date(2030, 1, 7)
        self.set_work_hours()

    def tearDown(self):
        self.temporary.cleanup()

    def set_work_hours(self, daily_limit=240):
        self.life.update_schedule_preferences(
            {
                "timezone": "UTC",
                "working_days": list(range(7)),
                "work_start": "09:00",
                "work_end": "17:00",
                "default_planning_start": "09:00",
                "default_planning_end": "21:00",
                "buffer_before_minutes": 0,
                "buffer_after_minutes": 0,
                "task_buffer_minutes": 10,
                "planning_daily_limit_minutes": daily_limit,
                "breaks": [],
            }
        )

    def add_task(
        self,
        title,
        duration,
        priority=3,
        due_at=None,
        start_at=None,
        preferred_window=None,
    ):
        return self.life.create_task(
            {
                "title": title,
                "description": "",
                "priority": priority,
                "status": "not_started",
                "due_at": due_at,
                "estimated_duration": duration,
                "start_at": start_at,
                "preferred_window": preferred_window,
                "project_id": None,
                "source_id": None,
            }
        )

    def add_event(self, start, end, title="Meeting"):
        return self.life.create_event(
            {
                "title": title,
                "description": "",
                "event_type": "meeting",
                "start_datetime": start,
                "end_datetime": end,
                "timezone": "UTC",
                "recurrence_rule": None,
                "location": "",
                "source_id": None,
                "timetable_import_id": None,
            }
        )

    def test_daily_plan_respects_events_priority_and_unknown_effort(self):
        self.add_event(
            datetime(2030, 1, 7, 9, tzinfo=timezone.utc),
            datetime(2030, 1, 7, 10, tzinfo=timezone.utc),
        )
        urgent = self.add_task(
            "Urgent", 60, priority=5, due_at=datetime(2030, 1, 7, 16, tzinfo=timezone.utc)
        )
        other = self.add_task("Other", 60, priority=2)
        unspecified = self.add_task("Unspecified effort", None)

        plan = self.planning.propose("day", self.today, "UTC")

        self.assertEqual(plan["status"], "proposed")
        self.assertEqual([block["task_id"] for block in plan["blocks"][:2]], [urgent["id"], other["id"]])
        self.assertEqual(plan["blocks"][0]["start_datetime"], "2030-01-07T10:00:00+00:00")
        self.assertIn(
            "Estimated duration is missing.",
            [item["reason"] for item in plan["details"]["unscheduled"]],
        )
        self.assertNotIn(unspecified["id"], [block["task_id"] for block in plan["blocks"]])
        for block in plan["blocks"]:
            self.assertFalse(
                datetime.fromisoformat(block["start_datetime"])
                < datetime(2030, 1, 7, 10, tzinfo=timezone.utc)
                and datetime.fromisoformat(block["end_datetime"])
                > datetime(2030, 1, 7, 9, tzinfo=timezone.utc)
            )

    def test_unknown_work_hours_use_labeled_configurable_plan_window(self):
        self.database.execute(
            "DELETE FROM preferences WHERE key = 'life:schedule_preferences'"
        )
        self.add_task("Morning work", 60)
        plan = self.planning.propose("day", self.today, "UTC")
        self.assertEqual(plan["blocks"][0]["start_datetime"], "2030-01-07T09:00:00+00:00")
        self.assertIn("default planning window", plan["summary"])
        self.assertEqual(plan["details"]["planning_window_source"], "default_estimate")

    def test_weekly_plan_distributes_work_without_exceeding_daily_limit(self):
        self.set_work_hours(daily_limit=60)
        tasks = [self.add_task(f"Task {index}", 60) for index in range(4)]
        plan = self.planning.propose("week", self.today, "UTC")
        scheduled_dates = {block["date"] for block in plan["blocks"]}
        self.assertEqual(len(plan["blocks"]), 4)
        self.assertEqual(len(scheduled_dates), 4)
        self.assertEqual(
            {block["task_id"] for block in plan["blocks"]},
            {task["id"] for task in tasks},
        )
        self.assertEqual(plan["end_date"], "2030-01-13")

    def test_approval_rechecks_new_conflicts_and_requires_explicit_approval(self):
        task = self.add_task("Plan me", 60)
        plan = self.planning.propose("day", self.today, "UTC")
        self.assertEqual(plan["status"], "proposed")
        self.assertEqual(
            self.database.fetch_one(
                "SELECT COUNT(*) AS count FROM planned_time_blocks "
                "WHERE plan_id = ? AND status = 'scheduled'",
                (plan["id"],),
            )["count"],
            0,
        )
        self.add_event(
            datetime(2030, 1, 7, 9, tzinfo=timezone.utc),
            datetime(2030, 1, 7, 10, tzinfo=timezone.utc),
            "New conflict",
        )
        with self.assertRaisesRegex(ValueError, "conflicts"):
            self.planning.approve(plan["id"])
        self.assertEqual(self.planning.get_plan(plan["id"])["status"], "proposed")
        self.assertEqual(plan["blocks"][0]["task_id"], task["id"])

    def test_approved_plan_blocks_future_overlap_and_rejection_is_persistent(self):
        task = self.add_task("Plan me", 60)
        proposed = self.planning.propose("day", self.today, "UTC")
        approved = self.planning.approve(proposed["id"])
        self.assertEqual(approved["status"], "approved")
        self.assertEqual(approved["blocks"][0]["status"], "scheduled")

        replacement = self.planning.propose("day", self.today, "UTC")
        self.assertEqual(replacement["blocks"], [])
        self.assertIn(
            task["id"],
            [item["task_id"] for item in replacement["details"]["already_scheduled"]],
        )
        rejected = self.planning.reject(replacement["id"])
        self.assertEqual(rejected["status"], "rejected")

    def test_proposed_plan_movement_cannot_overlap_other_tasks(self):
        self.add_task("First", 60)
        self.add_task("Second", 60)
        plan = self.planning.propose("day", self.today, "UTC")
        first, second = plan["blocks"]
        with self.assertRaisesRegex(ValueError, "conflicts"):
            self.planning.move_block(
                plan["id"],
                second["id"],
                datetime.fromisoformat(first["start_datetime"]),
            )
        moved = self.planning.move_block(
            plan["id"],
            second["id"],
            datetime(2030, 1, 7, 15, tzinfo=timezone.utc),
        )
        self.assertEqual(moved["blocks"][1]["start_datetime"], "2030-01-07T15:00:00+00:00")

    def test_daily_plan_clips_today_to_current_time(self):
        task = self.add_task("Current-day task", 60)
        now = datetime(2030, 1, 7, 12, tzinfo=timezone.utc)
        plan = self.planning.propose("day", self.today, "UTC", now=now)
        block = next(block for block in plan["blocks"] if block["task_id"] == task["id"])
        self.assertEqual(block["start_datetime"], "2030-01-07T12:00:00+00:00")

    def test_task_earliest_start_is_respected(self):
        task = self.add_task(
            "Later task",
            60,
            start_at=datetime(2030, 1, 7, 11, 30, tzinfo=timezone.utc),
        )
        plan = self.planning.propose(
            "day",
            self.today,
            "UTC",
            now=datetime(2030, 1, 7, 8, tzinfo=timezone.utc),
        )
        block = next(block for block in plan["blocks"] if block["task_id"] == task["id"])
        self.assertEqual(block["start_datetime"], "2030-01-07T11:30:00+00:00")

    def test_morning_preferred_window_is_respected(self):
        task = self.add_task(
            "Morning task",
            60,
            preferred_window={"start_time": "10:00", "end_time": "12:00"},
        )
        plan = self.planning.propose(
            "day",
            self.today,
            "UTC",
            now=datetime(2030, 1, 7, 8, tzinfo=timezone.utc),
        )
        block = next(block for block in plan["blocks"] if block["task_id"] == task["id"])
        self.assertEqual(block["start_datetime"], "2030-01-07T10:00:00+00:00")

    def test_evening_preferred_window_is_respected(self):
        task = self.add_task(
            "Evening task",
            60,
            preferred_window={"start_time": "16:00", "end_time": "18:00"},
        )
        plan = self.planning.propose(
            "day",
            self.today,
            "UTC",
            now=datetime(2030, 1, 7, 8, tzinfo=timezone.utc),
        )
        block = next(block for block in plan["blocks"] if block["task_id"] == task["id"])
        self.assertEqual(block["start_datetime"], "2030-01-07T16:00:00+00:00")

    def test_deadline_before_available_slot_explains_unscheduled_task(self):
        task = self.add_task(
            "Expired window task",
            60,
            due_at=datetime(2030, 1, 7, 8, 30, tzinfo=timezone.utc),
        )
        plan = self.planning.propose(
            "day",
            self.today,
            "UTC",
            now=datetime(2030, 1, 7, 8, tzinfo=timezone.utc),
        )
        unscheduled = next(
            item for item in plan["details"]["unscheduled"] if item["task_id"] == task["id"]
        )
        self.assertIn("Deadline", unscheduled["reason"])

    def test_task_longer_than_remaining_window_is_not_scheduled(self):
        self.add_event(
            datetime(2030, 1, 7, 9, tzinfo=timezone.utc),
            datetime(2030, 1, 7, 16, tzinfo=timezone.utc),
        )
        task = self.add_task("Too long", 120)
        plan = self.planning.propose(
            "day",
            self.today,
            "UTC",
            now=datetime(2030, 1, 7, 8, tzinfo=timezone.utc),
        )
        self.assertNotIn(task["id"], [block["task_id"] for block in plan["blocks"]])
        unscheduled = next(
            item for item in plan["details"]["unscheduled"] if item["task_id"] == task["id"]
        )
        self.assertIn("No available window", unscheduled["reason"])

    def test_combined_start_preference_and_deadline_constraints_are_explained(self):
        task = self.add_task(
            "Constrained task",
            60,
            due_at=datetime(2030, 1, 7, 11, 45, tzinfo=timezone.utc),
            start_at=datetime(2030, 1, 7, 10, 30, tzinfo=timezone.utc),
            preferred_window={"start_time": "11:00", "end_time": "12:00"},
        )
        plan = self.planning.propose(
            "day",
            self.today,
            "UTC",
            now=datetime(2030, 1, 7, 8, tzinfo=timezone.utc),
        )
        unscheduled = next(
            item for item in plan["details"]["unscheduled"] if item["task_id"] == task["id"]
        )
        self.assertIn("earliest start time", unscheduled["reason"])
        self.assertIn("preferred scheduling window", unscheduled["reason"])
        self.assertIn("deadline", unscheduled["reason"])

    def test_preferred_window_uses_availability_timezone(self):
        self.set_work_hours()
        self.life.update_schedule_preferences(
            {"timezone": "America/Los_Angeles", **self.life.schedule_preferences()}
        )
        task = self.add_task(
            "Local-time task",
            60,
            preferred_window={"start_time": "10:00", "end_time": "12:00"},
        )
        plan = self.planning.propose(
            "day",
            self.today,
            "America/Los_Angeles",
            now=datetime(2030, 1, 7, 8, tzinfo=timezone.utc),
        )
        block = next(block for block in plan["blocks"] if block["task_id"] == task["id"])
        self.assertEqual(block["start_datetime"], "2030-01-07T18:00:00+00:00")


if __name__ == "__main__":
    unittest.main()
