from threading import Lock
from typing import Any


class AssistantState:
    def __init__(self):
        self._lock = Lock()
        self._value: dict[str, Any] = {
            "state": "IDLE",
            "message": "",
            "updated_at": None,
        }

    def set(self, state: str, message: str = "") -> dict[str, Any]:
        from datetime import datetime, timezone

        with self._lock:
            self._value = {
                "state": state,
                "message": message,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            return dict(self._value)

    def get(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._value)


assistant_state = AssistantState()
