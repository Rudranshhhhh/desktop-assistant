from threading import Lock
from typing import Any


class AssistantState:
    def __init__(self):
        self._lock = Lock()
        self._generation = 0
        self._value: dict[str, Any] = {
            "state": "IDLE",
            "message": "",
            "updated_at": None,
        }

    def set(self, state: str, message: str = "", generation: int | None = None) -> dict[str, Any]:
        from datetime import datetime, timezone

        with self._lock:
            if generation is not None and generation != self._generation:
                return dict(self._value)
            self._value = {
                "state": state,
                "message": message,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            return dict(self._value)

    def begin(self, state: str = "THINKING", message: str = "") -> int:
        with self._lock:
            self._generation += 1
            generation = self._generation
        self.set(state, message, generation)
        return generation

    def finish(self, state: str, message: str = "", generation: int | None = None) -> dict[str, Any]:
        return self.set(state, message, generation)

    def get(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._value)


assistant_state = AssistantState()
