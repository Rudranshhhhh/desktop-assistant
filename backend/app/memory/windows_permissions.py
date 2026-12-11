from __future__ import annotations

import os
import subprocess
from pathlib import Path


def restrict_file_access(path: str | Path) -> None:
    if os.name != "nt":
        raise OSError("Restricting personal database files requires Windows ACL support.")
    system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    icacls = system_root / "System32" / "icacls.exe"
    if not icacls.is_file():
        raise OSError("Windows icacls.exe was not found.")
    username = os.environ.get("USERNAME")
    domain = os.environ.get("USERDOMAIN")
    if not username:
        raise OSError("Could not identify the current Windows user.")
    account = f"{domain}\\{username}" if domain else username
    target = str(Path(path).resolve())
    commands = [
        [str(icacls), target, "/reset"],
        [str(icacls), target, "/inheritance:r"],
        [
            str(icacls),
            target,
            "/grant:r",
            f"{account}:(F)",
            "*S-1-5-18:(F)",
            "*S-1-5-32-544:(F)",
        ],
        [str(icacls), target, "/verify"],
    ]
    for command in commands:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            raise OSError("Windows file permissions could not be restricted.")
