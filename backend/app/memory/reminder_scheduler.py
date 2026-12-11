from __future__ import annotations

import asyncio
import logging

from .reminder_manager import ReminderManager


logger = logging.getLogger(__name__)


class ReminderScheduler:
    def __init__(self, reminders: ReminderManager):
        self.reminders = reminders
        self._task: asyncio.Task | None = None
        self._signal: asyncio.Event | None = None
        self._stopping = False
        self.last_error: str | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        if self.running:
            return
        self.last_error = None
        self._stopping = False
        self._signal = asyncio.Event()
        self._task = asyncio.create_task(self._run())
        self._task.add_done_callback(self._record_exit)

    async def stop(self) -> None:
        if not self._task or self._task.done():
            return
        self._stopping = True
        self._signal.set()
        await self._task

    def wake(self) -> None:
        if self._signal is not None:
            self._signal.set()

    async def _run(self) -> None:
        while not self._stopping:
            self.reminders.materialize_due()
            next_due = self.reminders.next_wakeup_seconds()
            timeout = 3600 if next_due is None else min(3600, max(1, next_due))
            try:
                await asyncio.wait_for(self._signal.wait(), timeout=timeout)
            except asyncio.TimeoutError:
                pass
            self._signal.clear()

    def _record_exit(self, task: asyncio.Task) -> None:
        if task.cancelled():
            return
        exception = task.exception()
        if exception:
            self.last_error = f"{type(exception).__name__}: {exception}"
            logger.error("Reminder scheduler stopped: %s", self.last_error)
