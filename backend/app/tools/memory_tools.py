from pydantic import BaseModel, Field

from ..memory.memory_manager import MemoryManager
from ..security.permissions import PermissionLevel
from .registry import ToolDefinition


class SaveMemoryArgs(BaseModel):
    category: str = Field(min_length=1, max_length=40)
    key: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=12000)


class SearchMemoryArgs(BaseModel):
    query: str = Field(min_length=1, max_length=200)


def build_definitions(memory: MemoryManager) -> list[ToolDefinition]:
    async def save_memory(args: SaveMemoryArgs) -> dict:
        return {"success": True, "memory": memory.save(args.category, args.key, args.content)}

    async def search_memory(args: SearchMemoryArgs) -> dict:
        return {"success": True, "memories": memory.context(args.query)}

    return [
        ToolDefinition(
            "save_memory",
            "Save information only when the user explicitly asks you to remember it.",
            SaveMemoryArgs,
            save_memory,
            PermissionLevel.SAFE,
        ),
        ToolDefinition(
            "search_memory",
            "Search explicitly saved personal memories.",
            SearchMemoryArgs,
            search_memory,
            PermissionLevel.SAFE,
        ),
    ]
