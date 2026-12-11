from pydantic import BaseModel, Field

from ..config import Settings
from ..memory.document_reader import ensure_approved_path, extract_text, chunks
from ..security.permissions import PermissionLevel
from .registry import ToolDefinition


class ReadDocumentArgs(BaseModel):
    path: str = Field(min_length=1, max_length=1024)


def build_definitions(settings: Settings) -> list[ToolDefinition]:
    async def read_document(args: ReadDocumentArgs) -> dict:
        try:
            path = ensure_approved_path(args.path, settings.jarvis_approved_dirs)
            text = extract_text(
                str(path),
                max_characters=settings.max_document_characters,
                max_bytes=settings.max_document_bytes,
            )
            return {
                "success": True,
                "path": str(path),
                "characters": len(text),
                "chunks": chunks(text)[:8],
            }
        except (OSError, ValueError, RuntimeError) as exc:
            return {"success": False, "error": str(exc)}

    return [
        ToolDefinition(
            "read_document",
            "Read an approved TXT, PDF, Markdown, JSON, Python, or JavaScript document.",
            ReadDocumentArgs,
            read_document,
            PermissionLevel.MODERATE,
            timeout=30,
        )
    ]
