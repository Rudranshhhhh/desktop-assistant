import asyncio
from pathlib import Path

from pydantic import BaseModel, Field

from ..config import Settings
from ..security.permissions import PermissionLevel
from .registry import ToolDefinition


class DirectoryArgs(BaseModel):
    directory: str = Field(min_length=1, max_length=1024)


class SearchFilesArgs(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    directory: str = Field(min_length=1, max_length=1024)


def _approved_path(raw: str, settings: Settings) -> Path:
    candidate = Path(raw).expanduser().resolve()
    approved = [
        Path(item).expanduser().resolve()
        for item in settings.jarvis_approved_dirs.split(";")
        if item.strip()
    ]
    if not approved:
        raise ValueError("No approved directories configured.")
    if not any(candidate == root or root in candidate.parents for root in approved):
        raise ValueError("Directory is not in the approved directories list.")
    return candidate


def build_definitions(settings: Settings) -> list[ToolDefinition]:
    async def list_files(args: DirectoryArgs) -> dict:
        try:
            directory = _approved_path(args.directory, settings)
            if not directory.is_dir():
                return {"success": False, "error": "Directory does not exist."}
            entries = [
                {"name": item.name, "type": "directory" if item.is_dir() else "file"}
                for item in directory.iterdir()
            ]
            return {"success": True, "directory": str(directory), "entries": entries[:200]}
        except (OSError, ValueError) as exc:
            return {"success": False, "error": str(exc)}

    async def search_files(args: SearchFilesArgs) -> dict:
        try:
            directory = _approved_path(args.directory, settings)
            matches = await asyncio.to_thread(
                lambda: [str(item) for item in directory.rglob(f"*{args.query}*")][:100]
            )
            return {"success": True, "matches": matches}
        except (OSError, ValueError) as exc:
            return {"success": False, "error": str(exc)}

    return [
        ToolDefinition("list_approved_directory", "List files in an approved directory.", DirectoryArgs, list_files, PermissionLevel.MODERATE),
        ToolDefinition("search_approved_files", "Search names in an approved directory.", SearchFilesArgs, search_files, PermissionLevel.MODERATE, timeout=30),
    ]
