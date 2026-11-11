import datetime as dt
import platform

from pydantic import BaseModel

from ..security.permissions import PermissionLevel
from .registry import ToolDefinition


class EmptyArgs(BaseModel):
    pass


async def get_system_info(_args: EmptyArgs) -> dict:
    return {
        "success": True,
        "os": platform.platform(),
        "computer": platform.node(),
        "python": platform.python_version(),
    }


async def get_resource_usage(_args: EmptyArgs) -> dict:
    try:
        import psutil
    except ImportError:
        return {"success": False, "error": "Install psutil to enable CPU and RAM usage."}
    return {
        "success": True,
        "cpu_percent": psutil.cpu_percent(interval=0.2),
        "ram_percent": psutil.virtual_memory().percent,
    }


async def get_battery(_args: EmptyArgs) -> dict:
    try:
        import psutil
    except ImportError:
        return {"success": False, "error": "Install psutil to enable battery information."}
    battery = psutil.sensors_battery()
    if battery is None:
        return {"success": True, "available": False}
    return {
        "success": True,
        "available": True,
        "percent": battery.percent,
        "plugged_in": battery.power_plugged,
    }


async def get_datetime(_args: EmptyArgs) -> dict:
    return {"success": True, "local_time": dt.datetime.now().astimezone().isoformat()}


def definitions() -> list[ToolDefinition]:
    return [
        ToolDefinition("get_system_info", "Get Windows and Python system information.", EmptyArgs, get_system_info, PermissionLevel.SAFE),
        ToolDefinition("get_resource_usage", "Get current CPU and RAM usage.", EmptyArgs, get_resource_usage, PermissionLevel.SAFE),
        ToolDefinition("get_battery", "Get current battery information.", EmptyArgs, get_battery, PermissionLevel.SAFE),
        ToolDefinition("get_current_datetime", "Get the current local date and time.", EmptyArgs, get_datetime, PermissionLevel.SAFE),
    ]
