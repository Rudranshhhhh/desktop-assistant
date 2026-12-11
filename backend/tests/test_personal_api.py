import atexit
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parents[1]))

_test_storage = tempfile.TemporaryDirectory()
os.environ["JARVIS_DATA_DIR"] = str(Path(_test_storage.name) / "data")
atexit.register(_test_storage.cleanup)

from fastapi.testclient import TestClient

if os.name == "nt":
    from app.memory import storage

    storage._legacy_database_path = lambda: Path(_test_storage.name) / "missing-legacy.db"
    import app.main as app_main
    from app.main import app, database, memories, storage_status
    from app.ai.orchestrator import OrchestrationResult
    from app.memory.database import Database
    from app.memory.schemas import ExtractedTaskCandidate, MemoryCandidate, MemoryExtraction
else:
    app = None
    app_main = None
    memories = None
    database = None
    MemoryCandidate = None
    Database = None
    OrchestrationResult = None
    ExtractedTaskCandidate = None
    MemoryExtraction = None


@unittest.skipUnless(os.name == "nt", "Windows DPAPI is required by app startup.")
class PersonalApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_memory_review_export_schedule_and_privacy_delete(self):
        self.assertTrue(
            Path(storage_status.database_path).is_relative_to(_test_storage.name)
        )
        self.assertEqual(
            database.fetch_one("SELECT COUNT(*) AS count FROM memories")["count"],
            0,
        )
        candidate = MemoryCandidate(
            category="preference",
            memory_type="preference",
            title="Tea",
            content="Prefers green tea.",
            importance=0.9,
            confidence=0.95,
            requires_confirmation=True,
        )
        pending = memories.process_candidate(
            candidate,
            source_conversation_id=None,
            force_confirmation=True,
        )
        updated_candidate = candidate.model_copy(
            update={"content": "Prefers herbal tea."}
        ).model_dump(mode="json")
        response = self.client.put(
            f"/api/memories/pending/{pending['pending_id']}",
            json=updated_candidate,
        )
        self.assertEqual(response.status_code, 200)
        confirmed = self.client.post(
            f"/api/memories/pending/{pending['pending_id']}/confirm"
        )
        self.assertEqual(confirmed.status_code, 200)
        self.assertEqual(confirmed.json()["content"], "Prefers herbal tea.")
        self.assertEqual(
            database.fetch_one("SELECT COUNT(*) AS count FROM memories")["count"],
            1,
        )

        task = self.client.post(
            "/api/tasks",
            json={"title": "Submit report", "due_at": "2030-01-01T10:00:00Z"},
        )
        self.assertEqual(task.status_code, 200)
        self.assertTrue(task.json()["id"])

        timetable = self.client.post(
            "/api/timetable/import",
            data={"title": "University", "timezone_name": "UTC"},
            files={
                "file": (
                    "classes.csv",
                    b"day,subject,start_time,end_time,room\nMonday,DBMS,9:00 AM,10:00 AM,A101\n",
                    "text/csv",
                )
            },
        )
        self.assertEqual(timetable.status_code, 200, timetable.text)
        import_id = timetable.json()["id"]
        confirmed_timetable = self.client.post(
            f"/api/timetable/confirm/{import_id}",
            json={"replace_import_id": None},
        )
        self.assertEqual(confirmed_timetable.status_code, 200)
        self.assertEqual(confirmed_timetable.json()["event_count"], 1)

        exported = self.client.get("/api/privacy/export")
        self.assertEqual(exported.status_code, 200)
        self.assertEqual(len(exported.json()["memories"]), 1)
        self.assertEqual(len(exported.json()["tasks"]), 1)
        self.assertEqual(len(exported.json()["events"]), 1)
        imported_path = Path(exported.json()["memory_sources"][0]["source_path"])
        self.assertTrue(imported_path.is_file())

        deleted = self.client.post("/api/privacy/delete-all", json={"confirm": True})
        self.assertEqual(deleted.status_code, 200)
        self.assertTrue(deleted.json()["conversation_history_preserved"])
        self.assertFalse(imported_path.exists())
        self.assertEqual(self.client.get("/api/memories").json(), [])
        self.assertEqual(self.client.get("/api/tasks").json(), [])
        self.assertEqual(self.client.get("/api/events").json(), [])
        backup_directory = Path(storage_status.database_path).parent / "backups"
        backups = list(backup_directory.glob("jarvis-recovery-*.db"))
        self.assertEqual(len(backups), 1)
        backup_database = Database(backups[0], database.key, initialize=False)
        self.assertEqual(
            backup_database.fetch_one("SELECT COUNT(*) AS count FROM memories")["count"],
            0,
        )

        with (
            patch.object(
                app_main.memory_extractor,
                "extract",
                new=AsyncMock(
                    return_value=MemoryExtraction(
                        tasks=[
                            ExtractedTaskCandidate(
                                title="DBMS assignment",
                                due_weekday=4,
                                confidence=0.98,
                            )
                        ]
                    )
                ),
            ),
            patch.object(
                app_main.orchestrator,
                "run",
                new=AsyncMock(return_value=OrchestrationResult("Understood.", [])),
            ),
        ):
            chat = self.client.post(
                "/api/chat",
                json={
                    "messages": [
                        {
                            "role": "user",
                            "content": "Remember that I have a DBMS assignment due Friday.",
                        }
                    ],
                    "timezone": "America/New_York",
                },
            )
        self.assertEqual(chat.status_code, 200, chat.text)
        self.assertEqual(chat.json()["task_updates"][0]["title"], "DBMS assignment")
        self.assertIn("Added task", chat.json()["message"])
        due_at = datetime.fromisoformat(chat.json()["task_updates"][0]["due_at"])
        local_due_at = due_at.astimezone(ZoneInfo("America/New_York"))
        self.assertEqual(local_due_at.weekday(), 4)
        self.assertEqual((local_due_at.hour, local_due_at.minute), (23, 59))

    def test_reminder_delivery_api_and_scheduler_lifespan(self):
        with TestClient(app) as client:
            health = client.get("/health")
            self.assertEqual(health.status_code, 200)
            self.assertTrue(health.json()["reminders"]["scheduler_running"])

            created = client.post(
                "/api/reminders",
                json={
                    "title": "Synthetic reminder",
                    "due_at": (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat(),
                    "timezone": "UTC",
                },
            )
            self.assertEqual(created.status_code, 200, created.text)

            claimed = client.post("/api/reminders/deliveries/claim")
            self.assertEqual(claimed.status_code, 200, claimed.text)
            deliveries = claimed.json()
            self.assertEqual(len(deliveries), 1)

            acknowledged = client.post(
                f"/api/reminders/deliveries/{deliveries[0]['delivery_id']}/delivered"
            )
            self.assertEqual(acknowledged.status_code, 200, acknowledged.text)
            self.assertEqual(acknowledged.json()["status"], "delivered")
            self.assertEqual(client.post("/api/reminders/deliveries/claim").json(), [])

            preferences = client.put(
                "/api/schedule/preferences",
                json={
                    "timezone": "UTC",
                    "work_start": "09:00",
                    "work_end": "17:00",
                },
            )
            self.assertEqual(preferences.status_code, 200, preferences.text)
            event = client.post(
                "/api/events",
                json={
                    "title": "Synthetic meeting",
                    "start_datetime": "2030-01-07T09:00:00+00:00",
                    "end_datetime": "2030-01-07T10:00:00+00:00",
                    "timezone": "UTC",
                },
            )
            self.assertEqual(event.status_code, 200, event.text)
            updated_event = client.patch(
                f"/api/events/{event.json()['id']}",
                json={
                    "title": "Synthetic meeting updated",
                    "event_type": "meeting",
                    "start_datetime": "2030-01-07T09:30:00+00:00",
                    "end_datetime": "2030-01-07T10:30:00+00:00",
                    "timezone": "UTC",
                    "location": "Office",
                },
            )
            self.assertEqual(updated_event.status_code, 200, updated_event.text)
            slot = client.post(
                "/api/availability/find-slot",
                json={
                    "start_date": "2030-01-07",
                    "end_date": "2030-01-07",
                    "duration_minutes": 60,
                    "timezone": "UTC",
                },
            )
            self.assertEqual(slot.status_code, 200, slot.text)
            self.assertEqual(slot.json()["start"], "2030-01-07T10:30:00+00:00")

            project = client.post(
                "/api/projects",
                json={"name": "Synthetic project", "importance": 0.8},
            )
            self.assertEqual(project.status_code, 200, project.text)
            task = client.post(
                "/api/tasks",
                json={
                    "title": "Synthetic project task",
                    "project_id": project.json()["id"],
                },
            )
            self.assertEqual(task.status_code, 200, task.text)
            self.assertEqual(
                client.post(f"/api/tasks/{task.json()['id']}/complete").status_code,
                200,
            )
            summary = client.get(
                f"/api/projects/{project.json()['id']}/summary"
            )
            self.assertEqual(summary.status_code, 200, summary.text)
            self.assertEqual(summary.json()["progress_percent"], 100)


if __name__ == "__main__":
    unittest.main()
