import asyncio
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.memory.database import Database
from app.memory.reminder_manager import ReminderManager
from app.memory.reminder_recurrence import ReminderRecurrence
from app.memory.reminder_scheduler import ReminderScheduler


TEST_KEY = b"x" * 32


class ReminderManagerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.temporary.name) / "reminders.db", TEST_KEY)
        self.reminders = ReminderManager(self.database)

    def tearDown(self):
        self.temporary.cleanup()

    def create(self, due_at, recurrence_rule=None, timezone_name="UTC"):
        return self.reminders.create(
            {
                "title": "Submit assignment",
                "body": "Final upload",
                "due_at": due_at,
                "timezone": timezone_name,
                "recurrence_rule": recurrence_rule,
                "task_id": None,
                "event_id": None,
            }
        )

    def test_one_time_reminder_materializes_once_and_survives_manager_restart(self):
        now = datetime(2030, 1, 1, 12, tzinfo=timezone.utc)
        reminder = self.create(now - timedelta(hours=2))
        self.assertEqual(self.reminders.materialize_due(now), 1)
        restarted_manager = ReminderManager(self.database)
        self.assertEqual(restarted_manager.materialize_due(now), 0)
        deliveries = restarted_manager.claim_due(now=now)
        self.assertEqual(len(deliveries), 1)
        self.assertTrue(deliveries[0]["missed"])
        self.assertEqual(restarted_manager.claim_due(now=now), [])
        delivered = restarted_manager.mark_delivered(deliveries[0]["delivery_id"])
        self.assertEqual(delivered["status"], "delivered")
        self.assertEqual(
            restarted_manager.mark_delivered(deliveries[0]["delivery_id"])["status"],
            "delivered",
        )
        self.assertIsNone(restarted_manager._get(reminder["id"])["next_fire_at"])

    def test_recurring_reminder_skips_missed_occurrences_after_sleep(self):
        zone = "America/New_York"
        due_at = datetime.fromisoformat("2024-03-03T19:00:00-05:00")
        now = datetime.fromisoformat("2024-03-10T20:00:00-04:00")
        reminder = self.create(due_at, "FREQ=WEEKLY;BYDAY=SU", zone)
        self.assertEqual(self.reminders.materialize_due(now), 1)
        updated = self.reminders._get(reminder["id"])
        next_due = datetime.fromisoformat(updated["next_fire_at"]).astimezone(
            ZoneInfo(zone)
        )
        self.assertEqual(next_due.isoformat(), "2024-03-17T19:00:00-04:00")
        delivery = self.reminders.claim_due(now=now)[0]
        self.assertTrue(delivery["missed"])

    def test_snooze_creates_a_single_persistent_future_delivery(self):
        now = datetime.now(timezone.utc)
        reminder = self.create(now - timedelta(minutes=1))
        delivery = self.reminders.claim_due(now=now)[0]
        self.reminders.mark_delivered(delivery["delivery_id"])
        self.reminders.snooze(reminder["id"], 10)
        self.assertEqual(self.reminders.claim_due(now=now), [])
        snoozed = self.reminders.claim_due(now=now + timedelta(minutes=11))
        self.assertEqual(len(snoozed), 1)
        self.assertEqual(snoozed[0]["reminder_id"], reminder["id"])

    def test_disabled_notifications_hold_due_reminders_until_reenabled(self):
        now = datetime.now(timezone.utc)
        reminder = self.create(now - timedelta(minutes=1))
        self.reminders.set_enabled(False)
        self.assertEqual(self.reminders.claim_due(now=now), [])
        self.reminders.set_enabled(True)
        delivery = self.reminders.claim_due(now=now)
        self.assertEqual(delivery[0]["reminder_id"], reminder["id"])

    def test_recurrence_rejects_unsupported_rules_and_handles_daily_dst(self):
        recurrence = ReminderRecurrence()
        with self.assertRaisesRegex(ValueError, "DAILY or FREQ=WEEKLY"):
            recurrence.validate(
                "FREQ=MONTHLY",
                "UTC",
                datetime(2030, 1, 1, tzinfo=timezone.utc),
            )
        base = datetime.fromisoformat("2024-03-09T09:00:00-05:00")
        after = datetime.fromisoformat("2024-03-09T10:00:00-05:00")
        next_fire = recurrence.next_after(
            "FREQ=DAILY",
            "America/New_York",
            base,
            after,
        )
        self.assertEqual(
            next_fire.astimezone(ZoneInfo("America/New_York")).isoformat(),
            "2024-03-10T09:00:00-04:00",
        )


class ReminderSchedulerTests(unittest.IsolatedAsyncioTestCase):
    async def test_scheduler_persists_due_reminders(self):
        with tempfile.TemporaryDirectory() as root:
            database = Database(Path(root) / "scheduler.db", TEST_KEY)
            manager = ReminderManager(database)
            manager.create(
                {
                    "title": "Wake-up",
                    "body": "",
                    "due_at": datetime.now(timezone.utc) - timedelta(seconds=1),
                    "timezone": "UTC",
                    "recurrence_rule": None,
                    "task_id": None,
                    "event_id": None,
                }
            )
            scheduler = ReminderScheduler(manager)
            scheduler.start()
            await asyncio.sleep(0.05)
            await scheduler.stop()
            self.assertEqual(
                database.fetch_one(
                    "SELECT COUNT(*) AS count FROM reminder_deliveries "
                    "WHERE status = 'pending'"
                )["count"],
                1,
            )


if __name__ == "__main__":
    unittest.main()
