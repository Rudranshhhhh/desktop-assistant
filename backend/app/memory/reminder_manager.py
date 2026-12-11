from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from .database import Database
from .reminder_recurrence import ReminderRecurrence


class ReminderManager:
    def __init__(
        self,
        database: Database,
        recurrence: ReminderRecurrence | None = None,
    ):
        self.database = database
        self.recurrence = recurrence or ReminderRecurrence()

    def list(self, status: str | None = None) -> list[dict[str, Any]]:
        query = """SELECT reminders.*,
                tasks.title AS task_title,
                events.title AS event_title,
                (SELECT id FROM reminder_deliveries
                    WHERE reminder_id = reminders.id
                    ORDER BY fire_at DESC, id DESC LIMIT 1) AS latest_delivery_id,
                (SELECT status FROM reminder_deliveries
                    WHERE reminder_id = reminders.id
                    ORDER BY fire_at DESC, id DESC LIMIT 1) AS latest_delivery_status
            FROM reminders
            LEFT JOIN tasks ON tasks.id = reminders.task_id
            LEFT JOIN events ON events.id = reminders.event_id"""
        parameters: tuple[Any, ...] = ()
        if status:
            query += " WHERE reminders.status = ?"
            parameters = (status,)
        query += " ORDER BY reminders.next_fire_at IS NULL, reminders.next_fire_at"
        return self.database.fetch_all(query, parameters)

    def create(self, values: dict[str, Any]) -> dict[str, Any]:
        title = values["title"].strip()
        if values.get("task_id") and not self.database.fetch_one(
            "SELECT id FROM tasks WHERE id = ?", (values["task_id"],)
        ):
            raise ValueError("Reminder task does not exist.")
        if values.get("event_id") and not self.database.fetch_one(
            "SELECT id FROM events WHERE id = ? AND is_archived = 0",
            (values["event_id"],),
        ):
            raise ValueError("Reminder event does not exist.")
        due_at = _iso(values["due_at"])
        if values.get("recurrence_rule"):
            self.recurrence.validate(
                values["recurrence_rule"],
                values["timezone"],
                datetime.fromisoformat(due_at),
            )
        reminder_id = self.database.execute(
            """INSERT INTO reminders(
                title, body, due_at, next_fire_at, timezone, recurrence_rule,
                task_id, event_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                title,
                values["body"],
                due_at,
                due_at,
                values["timezone"],
                values["recurrence_rule"],
                values.get("task_id"),
                values.get("event_id"),
            ),
        )
        return self._get(reminder_id)

    def update(self, reminder_id: int, values: dict[str, Any]) -> dict[str, Any] | None:
        reminder = self._get(reminder_id)
        if not reminder:
            return None
        if reminder["status"] in {"completed", "cancelled"}:
            raise ValueError("Completed or cancelled reminders cannot be edited.")
        merged = {
            key: reminder.get(key)
            for key in (
                "title",
                "body",
                "due_at",
                "timezone",
                "recurrence_rule",
                "task_id",
                "event_id",
            )
        }
        merged.update(values)
        if not merged["title"] or not merged["title"].strip():
            raise ValueError("Reminder title cannot be empty.")
        if merged["due_at"] is None:
            raise ValueError("Reminder due_at is required.")
        if not merged["timezone"]:
            raise ValueError("Reminder timezone is required.")
        if merged["task_id"] and merged["event_id"]:
            raise ValueError("A reminder can link to a task or event, not both.")
        if merged["task_id"] and not self.database.fetch_one(
            "SELECT id FROM tasks WHERE id = ?", (merged["task_id"],)
        ):
            raise ValueError("Reminder task does not exist.")
        if merged["event_id"] and not self.database.fetch_one(
            "SELECT id FROM events WHERE id = ? AND is_archived = 0",
            (merged["event_id"],),
        ):
            raise ValueError("Reminder event does not exist.")
        due_at = _iso(merged["due_at"])
        if merged["recurrence_rule"]:
            self.recurrence.validate(
                merged["recurrence_rule"],
                merged["timezone"],
                datetime.fromisoformat(due_at),
            )
        reset_schedule = any(
            field in values for field in ("due_at", "timezone", "recurrence_rule")
        )
        next_fire_at = due_at if reset_schedule else reminder["next_fire_at"]
        self.database.execute(
            """UPDATE reminders SET title = ?, body = ?, due_at = ?,
                next_fire_at = ?, timezone = ?, recurrence_rule = ?,
                task_id = ?, event_id = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?""",
            (
                merged["title"].strip(),
                merged["body"] or "",
                due_at,
                next_fire_at,
                merged["timezone"],
                merged["recurrence_rule"],
                merged["task_id"],
                merged["event_id"],
                reminder_id,
            ),
        )
        if reset_schedule:
            self.database.execute(
                "UPDATE reminder_deliveries SET status = 'dismissed' "
                "WHERE reminder_id = ? AND status IN ('pending', 'claimed')",
                (reminder_id,),
            )
        return self._get(reminder_id)

    def cancel(self, reminder_id: int) -> bool:
        changed = self.database.execute(
            "UPDATE reminders SET status = 'cancelled', next_fire_at = NULL, "
            "updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status NOT IN "
            "('completed', 'cancelled')",
            (reminder_id,),
        )
        self.database.execute(
            "UPDATE reminder_deliveries SET status = 'dismissed' "
            "WHERE reminder_id = ? AND status IN ('pending', 'claimed')",
            (reminder_id,),
        )
        return changed > 0

    def complete(self, reminder_id: int) -> bool:
        changed = self.database.execute(
            "UPDATE reminders SET status = 'completed', next_fire_at = NULL, "
            "updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status NOT IN "
            "('completed', 'cancelled')",
            (reminder_id,),
        )
        self.database.execute(
            "UPDATE reminder_deliveries SET status = 'dismissed' "
            "WHERE reminder_id = ? AND status IN ('pending', 'claimed')",
            (reminder_id,),
        )
        return changed > 0

    def snooze(self, reminder_id: int, minutes: int) -> dict[str, Any]:
        if minutes < 1 or minutes > 10080:
            raise ValueError("Snooze duration must be from 1 to 10080 minutes.")
        now = datetime.now(timezone.utc)
        snoozed_until = now + timedelta(minutes=minutes)
        with self.database.transaction() as connection:
            reminder = connection.execute(
                "SELECT * FROM reminders WHERE id = ?", (reminder_id,)
            ).fetchone()
            if not reminder or reminder["status"] != "active":
                raise ValueError("Only active reminders can be snoozed.")
            delivery = connection.execute(
                """SELECT id FROM reminder_deliveries
                WHERE reminder_id = ? AND status IN ('pending', 'claimed', 'delivered')
                ORDER BY fire_at DESC LIMIT 1""",
                (reminder_id,),
            ).fetchone()
            if not delivery:
                raise ValueError("No current reminder delivery is available to snooze.")
            connection.execute(
                "UPDATE reminder_deliveries SET status = 'snoozed' WHERE id = ?",
                (delivery["id"],),
            )
            connection.execute(
                "INSERT OR IGNORE INTO reminder_deliveries(reminder_id, fire_at) "
                "VALUES (?, ?)",
                (reminder_id, snoozed_until.isoformat()),
            )
        return self._get(reminder_id)

    def dismiss(self, reminder_id: int) -> dict[str, Any]:
        with self.database.transaction() as connection:
            reminder = connection.execute(
                "SELECT * FROM reminders WHERE id = ?", (reminder_id,)
            ).fetchone()
            if not reminder or reminder["status"] != "active":
                raise ValueError("Only active reminders can be dismissed.")
            delivery = connection.execute(
                """SELECT id FROM reminder_deliveries
                WHERE reminder_id = ? AND status IN ('pending', 'claimed', 'delivered')
                ORDER BY fire_at DESC LIMIT 1""",
                (reminder_id,),
            ).fetchone()
            if not delivery:
                raise ValueError("No current reminder delivery is available to dismiss.")
            connection.execute(
                "UPDATE reminder_deliveries SET status = 'dismissed' WHERE id = ?",
                (delivery["id"],),
            )
            if not reminder["recurrence_rule"]:
                connection.execute(
                    "UPDATE reminders SET status = 'completed', next_fire_at = NULL, "
                    "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (reminder_id,),
                )
        return self._get(reminder_id)

    def materialize_due(self, now: datetime | None = None) -> int:
        reference_time = _aware_utc(now or datetime.now(timezone.utc))
        with self.database.transaction() as connection:
            return self._materialize_due_in_transaction(connection, reference_time)

    def claim_due(self, limit: int = 20, now: datetime | None = None) -> list[dict[str, Any]]:
        if limit < 1 or limit > 100:
            raise ValueError("Delivery claim limit must be from 1 to 100.")
        reference_time = _aware_utc(now or datetime.now(timezone.utc))
        if not self.enabled():
            return []
        with self.database.transaction() as connection:
            self._materialize_due_in_transaction(connection, reference_time)
            connection.execute(
                """UPDATE reminder_deliveries SET status = 'dismissed'
                WHERE status = 'pending' AND reminder_id IN (
                    SELECT id FROM reminders WHERE status != 'active'
                )"""
            )
            rows = connection.execute(
                """SELECT deliveries.id AS delivery_id, deliveries.fire_at,
                    reminders.id AS reminder_id, reminders.title, reminders.body,
                    reminders.timezone
                FROM reminder_deliveries deliveries
                JOIN reminders ON reminders.id = deliveries.reminder_id
                WHERE deliveries.status = 'pending'
                AND deliveries.fire_at <= ?
                AND reminders.status = 'active'
                ORDER BY deliveries.fire_at
                LIMIT ?""",
                (reference_time.isoformat(), limit),
            ).fetchall()
            deliveries = []
            for row in rows:
                connection.execute(
                    "UPDATE reminder_deliveries SET status = 'claimed', "
                    "claimed_at = ? WHERE id = ? AND status = 'pending'",
                    (reference_time.isoformat(), row["delivery_id"]),
                )
                scheduled = _aware_utc(datetime.fromisoformat(row["fire_at"]))
                deliveries.append(
                    {
                        "delivery_id": row["delivery_id"],
                        "reminder_id": row["reminder_id"],
                        "title": row["title"],
                        "body": row["body"],
                        "timezone": row["timezone"],
                        "fire_at": row["fire_at"],
                        "missed": (reference_time - scheduled).total_seconds() > 60,
                    }
                )
            return deliveries

    def mark_delivered(self, delivery_id: int) -> dict[str, Any]:
        with self.database.transaction() as connection:
            delivery = connection.execute(
                "SELECT * FROM reminder_deliveries WHERE id = ?", (delivery_id,)
            ).fetchone()
            if not delivery:
                raise ValueError("Reminder delivery not found.")
            if delivery["status"] == "delivered":
                return dict(delivery)
            if delivery["status"] != "claimed":
                raise ValueError("Only claimed reminder deliveries can be acknowledged.")
            delivered_at = datetime.now(timezone.utc).isoformat()
            connection.execute(
                "UPDATE reminder_deliveries SET status = 'delivered', delivered_at = ? "
                "WHERE id = ?",
                (delivered_at, delivery_id),
            )
            connection.execute(
                "UPDATE reminders SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (delivery["reminder_id"],),
            )
            return dict(
                connection.execute(
                    "SELECT * FROM reminder_deliveries WHERE id = ?", (delivery_id,)
                ).fetchone()
            )

    def mark_failed(self, delivery_id: int, error: str) -> dict[str, Any]:
        with self.database.transaction() as connection:
            delivery = connection.execute(
                "SELECT * FROM reminder_deliveries WHERE id = ?", (delivery_id,)
            ).fetchone()
            if not delivery:
                raise ValueError("Reminder delivery not found.")
            if delivery["status"] != "claimed":
                raise ValueError("Only claimed reminder deliveries can be failed.")
            connection.execute(
                "UPDATE reminder_deliveries SET status = 'failed', last_error = ? "
                "WHERE id = ?",
                (error[:1000], delivery_id),
            )
            return dict(
                connection.execute(
                    "SELECT * FROM reminder_deliveries WHERE id = ?", (delivery_id,)
                ).fetchone()
            )

    def enabled(self) -> bool:
        setting = self.database.fetch_one(
            "SELECT value FROM preferences WHERE key = 'life:reminders_enabled'"
        )
        return setting is None or setting["value"] == "1"

    def set_enabled(self, enabled: bool) -> dict[str, bool]:
        self.database.execute(
            """INSERT INTO preferences(key, value, updated_at)
            VALUES ('life:reminders_enabled', ?, CURRENT_TIMESTAMP)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value, updated_at = CURRENT_TIMESTAMP""",
            ("1" if enabled else "0",),
        )
        return {"enabled": enabled}

    def next_wakeup_seconds(self, now: datetime | None = None) -> float | None:
        if not self.enabled():
            return None
        row = self.database.fetch_one(
            """SELECT MIN(next_fire_at) AS next_fire_at FROM reminders
            WHERE status = 'active' AND next_fire_at IS NOT NULL"""
        )
        if not row or not row["next_fire_at"]:
            return None
        due_at = _aware_utc(datetime.fromisoformat(row["next_fire_at"]))
        reference_time = _aware_utc(now or datetime.now(timezone.utc))
        return max(0.0, (due_at - reference_time).total_seconds())

    def delivery_status(self) -> dict[str, Any]:
        pending = self.database.fetch_one(
            "SELECT COUNT(*) AS count FROM reminder_deliveries "
            "WHERE status IN ('pending', 'claimed')"
        )
        return {
            "enabled": self.enabled(),
            "pending_deliveries": pending["count"],
            "next_fire_at": (
                self.database.fetch_one(
                    "SELECT MIN(next_fire_at) AS next_fire_at FROM reminders "
                    "WHERE status = 'active' AND next_fire_at IS NOT NULL"
                )["next_fire_at"]
            ),
        }

    def _materialize_due_in_transaction(self, connection, now: datetime) -> int:
        if not self.enabled():
            return 0
        rows = connection.execute(
            """SELECT * FROM reminders
            WHERE status = 'active' AND next_fire_at IS NOT NULL
            AND next_fire_at <= ?
            ORDER BY next_fire_at""",
            (now.isoformat(),),
        ).fetchall()
        for reminder in rows:
            fire_at = reminder["next_fire_at"]
            connection.execute(
                "INSERT OR IGNORE INTO reminder_deliveries(reminder_id, fire_at) "
                "VALUES (?, ?)",
                (reminder["id"], fire_at),
            )
            if reminder["recurrence_rule"]:
                next_fire = self.recurrence.next_after(
                    reminder["recurrence_rule"],
                    reminder["timezone"],
                    datetime.fromisoformat(reminder["due_at"]),
                    now,
                ).isoformat()
            else:
                next_fire = None
            connection.execute(
                "UPDATE reminders SET next_fire_at = ?, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ?",
                (next_fire, reminder["id"]),
            )
        return len(rows)

    def _get(self, reminder_id: int) -> dict[str, Any] | None:
        return self.database.fetch_one(
            """SELECT reminders.*,
                tasks.title AS task_title,
                events.title AS event_title,
                (SELECT id FROM reminder_deliveries
                    WHERE reminder_id = reminders.id
                    ORDER BY fire_at DESC, id DESC LIMIT 1) AS latest_delivery_id,
                (SELECT status FROM reminder_deliveries
                    WHERE reminder_id = reminders.id
                    ORDER BY fire_at DESC, id DESC LIMIT 1) AS latest_delivery_status
            FROM reminders
            LEFT JOIN tasks ON tasks.id = reminders.task_id
            LEFT JOIN events ON events.id = reminders.event_id
            WHERE reminders.id = ?""",
            (reminder_id,),
        )


def _iso(value: datetime | str) -> str:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )
    return _aware_utc(parsed).isoformat()


def _aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Reminder timestamps must include a timezone.")
    return value.astimezone(timezone.utc)
