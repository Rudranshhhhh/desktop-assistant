import asyncio
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, ValidationError

from ..security.permissions import PermissionLevel

ToolFunction = Callable[[BaseModel], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    args_model: type[BaseModel]
    function: ToolFunction
    permission: PermissionLevel
    timeout: float = 15.0

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.args_model.model_json_schema(),
            },
        }


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, ToolDefinition] = {}
        self._disabled: set[str] = set()

    def register(self, tool: ToolDefinition) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> ToolDefinition | None:
        return self._tools.get(name)

    def schemas(self) -> list[dict[str, Any]]:
        return [tool.schema() for name, tool in self._tools.items() if name not in self._disabled]

    def enabled(self, name: str) -> bool:
        return name in self._tools and name not in self._disabled

    def disabled_names(self) -> set[str]:
        return set(self._disabled)

    def validate_arguments(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        tool = self._tools.get(name)
        if tool is None or not self.enabled(name):
            raise ValueError(f"Unknown or disabled tool: {name}")
        return tool.args_model.model_validate(arguments).model_dump()

    def set_enabled(self, name: str, enabled: bool) -> bool:
        if name not in self._tools:
            return False
        if enabled:
            self._disabled.discard(name)
        else:
            self._disabled.add(name)
        return True

    async def execute(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        tool = self.get(name)
        if tool is None or not self.enabled(name):
            return {"success": False, "error": f"Unknown tool: {name}"}
        try:
            validated = tool.args_model.model_validate(arguments)
        except ValidationError as exc:
            return {"success": False, "error": f"Invalid arguments: {exc.errors()}"}
        try:
            return await asyncio.wait_for(tool.function(validated), timeout=tool.timeout)
        except asyncio.TimeoutError:
            return {"success": False, "error": f"Tool timed out after {tool.timeout:g} seconds."}
        except Exception as exc:
            return {"success": False, "error": f"Tool failed: {exc}"}
