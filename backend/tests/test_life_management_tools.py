import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.memory.availability_engine import AvailabilityEngine
from app.memory.database import Database
from app.memory.life_manager import LifeManager
from app.memory.planning_manager import PlanningManager
from app.memory.reminder_manager import ReminderManager
from app.security.permissions import PermissionLevel
from app.tools.life_management import build_definitions
from app.tools.registry import ToolRegistry


TEST_KEY = b"x" * 32


class LifeManagementToolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.temporary.name) / "life-tools.db", TEST_KEY)
        self.life = LifeManager(self.database)
        self.availability = AvailabilityEngine()
        self.planning = PlanningManager(self.database, self.life, self.availability)
        self.reminders = ReminderManager(self.database)
        self.woken = []
        self.registry = ToolRegistry()
        for definition in build_definitions(
            self.life,
            self.availability,
            self.planning,
            self.reminders,
            lambda: self.woken.append(True),
        ):
            self.registry.register(definition)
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
                "planning_daily_limit_minutes": 240,
                "breaks": [],
            }
        )

    def tearDown(self):
        self.temporary.cleanup()

    async def test_task_tools_create_update_complete_and_explain_priorities(self):
        created = await self.registry.execute(
            "create_task",
            {
                "title": "Submit DBMS assignment",
                "priority": 5,
                "due_at": "2030-01-08T17:00:00+00:00",
                "estimated_duration": 90,
            },
        )
        task = created["task"]
        self.assertTrue(created["success"])
        self.assertEqual(task["status"], "not_started")
        repeated = await self.registry.execute(
            "create_task",
            {
                "title": "Submit DBMS assignment",
                "priority": 5,
                "due_at": "2030-01-08T17:00:00+00:00",
                "estimated_duration": 90,
            },
        )
        self.assertTrue(repeated["duplicate"])
        self.assertEqual(repeated["task"]["id"], task["id"])

        updated = await self.registry.execute(
            "update_task",
            {"task_id": task["id"], "priority": 4, "actual_duration": 82},
        )
        self.assertEqual(updated["task"]["priority"], 4)
        self.assertEqual(updated["task"]["actual_duration"], 82)

        listed = await self.registry.execute("list_tasks", {})
        self.assertEqual(listed["tasks"][0]["id"], task["id"])
        self.assertTrue(listed["tasks"][0]["priority_explanation"])

        completed = await self.registry.execute(
            "complete_task", {"task_id": task["id"]}
        )
        self.assertEqual(completed["task"]["status"], "completed")

        tools = {tool.name: tool for tool in build_definitions(
            self.life, self.availability, self.planning, self.reminders
        )}
        self.assertEqual(tools["delete_task"].permission, PermissionLevel.SENSITIVE)
        self.assertEqual(tools["update_task"].permission, PermissionLevel.MODERATE)
        self.assertEqual(tools["move_plan_block"].permission, PermissionLevel.MODERATE)

    async def test_availability_includes_events_and_approved_task_blocks(self):
        self.life.create_event(
            {
                "title": "Class",
                "description": "",
                "event_type": "class",
                "start_datetime": datetime(2030, 1, 7, 10, tzinfo=timezone.utc),
                "end_datetime": datetime(2030, 1, 7, 11, tzinfo=timezone.utc),
                "timezone": "UTC",
                "recurrence_rule": None,
                "location": "",
                "source_id": None,
                "timetable_import_id": None,
            }
        )
        self.life.create_task(
            {
                "title": "Project work",
                "description": "",
                "priority": 4,
                "status": "not_started",
                "due_at": None,
                "estimated_duration": 60,
                "project_id": None,
                "source_id": None,
            }
        )
        plan = self.planning.propose("day", date(2030, 1, 7), "UTC")
        self.assertEqual(self.planning.approve(plan["id"])["status"], "approved")

        result = await self.registry.execute(
            "get_availability",
            {"day": "2030-01-07"},
        )
        windows = result["availability"]["free_windows"]
        busy_titles = [item["title"] for item in result["availability"]["busy_events"]]
        self.assertIn("Class", busy_titles)
        self.assertIn("Project work", busy_titles)
        self.assertTrue(windows)

        slot = await self.registry.execute(
            "find_time_slot",
            {
                "start_date": "2030-01-07",
                "end_date": "2030-01-07",
                "duration_minutes": 120,
            },
        )
        self.assertTrue(slot["success"])
        self.assertEqual(slot["slot"]["start"], "2030-01-07T11:00:00+00:00")

        week = await self.registry.execute(
            "get_week_availability",
            {"week_start": "2030-01-07"},
        )
        self.assertEqual(len(week["days"]), 7)
        self.assertEqual(
            week["available_minutes"],
            sum(day["available_minutes"] for day in week["days"]),
        )

    async def test_project_summary_uses_real_task_progress_and_reminder_wakes_scheduler(self):
        project = self.life.create_project(
            {
                "name": "Intervix",
                "description": "",
                "status": "active",
                "importance": 0.8,
                "start_date": None,
                "target_date": None,
                "metadata": {},
            }
        )
        task = self.life.create_task(
            {
                "title": "Build dashboard",
                "description": "",
                "priority": 4,
                "status": "not_started",
                "due_at": None,
                "estimated_duration": 60,
                "project_id": project["id"],
                "source_id": None,
            }
        )
        self.life.complete_task(task["id"])

        summary = await self.registry.execute(
            "get_project_summary", {"project_id": project["id"]}
        )
        self.assertEqual(summary["task_count"], 1)
        self.assertEqual(summary["progress_percent"], 100)

        created = await self.registry.execute(
            "create_reminder",
            {
                "title": "Review plan",
                "due_at": "2030-01-08T18:00:00+00:00",
            },
        )
        self.assertTrue(created["success"])
        self.assertEqual(self.woken, [True])

    async def test_plan_tool_creates_proposal_not_approved_plan(self):
        self.life.create_task(
            {
                "title": "Write report",
                "description": "",
                "priority": 3,
                "status": "not_started",
                "due_at": None,
                "estimated_duration": 60,
                "project_id": None,
                "source_id": None,
            }
        )
        result = await self.registry.execute(
            "plan_day",
            {"start_date": "2030-01-07"},
        )
        self.assertTrue(result["success"])
        self.assertEqual(result["plan"]["status"], "proposed")

    async def test_proposed_plan_block_can_be_moved_to_requested_time(self):
        self.life.create_task(
            {
                "title": "Project work",
                "description": "",
                "priority": 3,
                "status": "not_started",
                "due_at": None,
                "estimated_duration": 60,
                "project_id": None,
                "source_id": None,
            }
        )
        proposed = await self.registry.execute(
            "plan_day",
            {"start_date": "2030-01-07"},
        )
        block = proposed["plan"]["blocks"][0]
        moved = await self.registry.execute(
            "move_plan_block",
            {
                "plan_id": proposed["plan"]["id"],
                "block_id": block["id"],
                "start_datetime": "2030-01-07T11:00:00+00:00",
            },
        )
        self.assertTrue(moved["success"])
        self.assertEqual(
            moved["plan"]["blocks"][0]["start_datetime"],
            "2030-01-07T11:00:00+00:00",
        )


if __name__ == "__main__":
    unittest.main()
