import os
import subprocess
from typing import Literal

from pydantic import BaseModel, Field

from ..security.permissions import PermissionLevel
from .registry import ToolDefinition


class OpenApplicationArgs(BaseModel):
    application: Literal["chrome", "vs_code", "file_explorer", "calculator", "notepad"]


async def open_application(args: OpenApplicationArgs) -> dict:
    commands = {
        "chrome": ["cmd", "/c", "start", "", "chrome"],
        "vs_code": ["cmd", "/c", "start", "", "code"],
        "file_explorer": ["explorer.exe"],
        "calculator": ["calc.exe"],
        "notepad": ["notepad.exe"],
    }
    try:
        subprocess.Popen(commands[args.application], shell=False)
    except OSError as exc:
        return {"success": False, "error": f"Could not open {args.application}: {exc}"}
    return {"success": True, "application": args.application}


class OpenWebsiteArgs(BaseModel):
    url: str = Field(pattern=r"^https?://", max_length=2048)


async def open_website(args: OpenWebsiteArgs) -> dict:
    try:
        os.startfile(args.url)
    except OSError as exc:
        return {"success": False, "error": f"Could not open website: {exc}"}
    return {"success": True, "url": args.url}


def definitions() -> list[ToolDefinition]:
    return [
        ToolDefinition("open_application", "Open one approved Windows application.", OpenApplicationArgs, open_application, PermissionLevel.SAFE),
        ToolDefinition("open_website", "Open an HTTP or HTTPS website.", OpenWebsiteArgs, open_website, PermissionLevel.SAFE),
    ]
