from __future__ import annotations

import ctypes
import os
import secrets
from pathlib import Path
from typing import Protocol
from ctypes import wintypes


class KeyProtectionError(RuntimeError):
    pass


class KeyProvider(Protocol):
    def load_key(self) -> bytes | None: ...

    def create_key(self) -> bytes: ...


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


class DPAPIKeyProvider:
    def __init__(self, path: str | Path):
        if os.name != "nt":
            raise KeyProtectionError("Windows DPAPI is required for the production database key.")
        self.path = Path(path)

    def load_key(self) -> bytes | None:
        try:
            protected = self.path.read_bytes()
        except FileNotFoundError:
            return None
        try:
            key = self._crypt(protected, protect=False)
        except OSError as exc:
            raise KeyProtectionError("The protected database key could not be unlocked.") from exc
        if len(key) != 32:
            raise KeyProtectionError("The protected database key has an invalid length.")
        return key

    def create_key(self) -> bytes:
        existing = self.load_key()
        if existing is not None:
            return existing
        key = secrets.token_bytes(32)
        protected = self._crypt(key, protect=True)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self.path.open("xb") as key_file:
                key_file.write(protected)
                key_file.flush()
                os.fsync(key_file.fileno())
        except FileExistsError:
            loaded = self.load_key()
            if loaded is None:
                raise KeyProtectionError("The protected database key could not be created.")
            return loaded
        from .windows_permissions import restrict_file_access

        try:
            restrict_file_access(self.path)
        except OSError as exc:
            self.path.unlink(missing_ok=True)
            raise KeyProtectionError("Database key file permissions could not be restricted.") from exc
        return key

    @staticmethod
    def _crypt(data: bytes, protect: bool) -> bytes:
        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        source_buffer = ctypes.create_string_buffer(data)
        source = _DataBlob(
            len(data),
            ctypes.cast(source_buffer, ctypes.POINTER(ctypes.c_byte)),
        )
        destination = _DataBlob()
        if protect:
            operation = crypt32.CryptProtectData
            operation.argtypes = [
                ctypes.POINTER(_DataBlob),
                wintypes.LPCWSTR,
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(_DataBlob),
            ]
            operation.restype = wintypes.BOOL
            succeeded = operation(
                ctypes.byref(source),
                "JARVIS database key",
                None,
                None,
                None,
                0x1,
                ctypes.byref(destination),
            )
        else:
            operation = crypt32.CryptUnprotectData
            operation.argtypes = [
                ctypes.POINTER(_DataBlob),
                ctypes.POINTER(wintypes.LPWSTR),
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(_DataBlob),
            ]
            operation.restype = wintypes.BOOL
            succeeded = operation(
                ctypes.byref(source),
                None,
                None,
                None,
                None,
                0x1,
                ctypes.byref(destination),
            )
        if not succeeded:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return ctypes.string_at(destination.pbData, destination.cbData)
        finally:
            kernel32.LocalFree.argtypes = [ctypes.c_void_p]
            kernel32.LocalFree.restype = ctypes.c_void_p
            kernel32.LocalFree(destination.pbData)
