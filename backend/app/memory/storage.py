from __future__ import annotations

import os
import shutil
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .database import Database, DatabaseError, DatabaseUnlockError, MIGRATIONS
from .key_protection import DPAPIKeyProvider, KeyProvider, KeyProtectionError
from .windows_permissions import restrict_file_access

try:
    from sqlcipher3 import dbapi2 as _sqlcipher

    _sqlcipher_errors = (_sqlcipher.Error,)
except ImportError:
    _sqlcipher_errors = ()


class MigrationError(RuntimeError):
    pass


@dataclass(frozen=True)
class StorageStatus:
    encrypted: bool
    database_path: str
    key_protection: str
    recovery_backup_path: str | None
    legacy_plaintext_paths: tuple[str, ...]
    recovered_from_backup: bool = False
    warning: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "encrypted": self.encrypted,
            "database_path": self.database_path,
            "key_protection": self.key_protection,
            "recovery_backup_path": self.recovery_backup_path,
            "legacy_plaintext_paths": list(self.legacy_plaintext_paths),
            "recovered_from_backup": self.recovered_from_backup,
            "warning": self.warning,
        }


def _readonly_uri(path: Path) -> str:
    return f"{path.resolve().as_uri()}?mode=ro"


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _application_data_root(configured_path: str = "") -> Path:
    if configured_path.strip():
        return Path(configured_path).expanduser().resolve()
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "JARVIS" / "data"
    return Path.home() / ".local" / "share" / "JARVIS" / "data"


def _legacy_database_path() -> Path:
    return Path(__file__).resolve().parents[2] / "data" / "jarvis.sqlite3"


def _connect_legacy(path: Path):
    return sqlite3.connect(_readonly_uri(path), uri=True, timeout=30)


def _create_working_copy(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with closing(_connect_legacy(source)) as source_connection:
        with closing(sqlite3.connect(destination, timeout=30)) as destination_connection:
            source_connection.backup(destination_connection)
            destination_connection.commit()
    restrict_file_access(destination)
    _verify_integrity(sqlite3, destination)


def _table_names(connection) -> list[str]:
    return [
        row[0]
        for row in connection.execute(
            """SELECT name FROM sqlite_master
               WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
               ORDER BY name"""
        ).fetchall()
    ]


def _table_columns(connection, table: str) -> list[tuple[str, str, int, int]]:
    return [
        (row[1], row[2].upper(), row[3], row[5])
        for row in connection.execute(f"PRAGMA table_info({_quote(table)})").fetchall()
    ]


def _is_virtual_table(connection, table: str) -> bool:
    row = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone()
    return bool(row and row[0] and "CREATE VIRTUAL TABLE" in row[0].upper())


def _copy_rows(source_connection, destination_connection, table: str) -> None:
    source_columns = [column[0] for column in _table_columns(source_connection, table)]
    destination_columns = {
        column[0] for column in _table_columns(destination_connection, table)
    }
    if not set(source_columns).issubset(destination_columns):
        raise MigrationError(f"Encrypted database is missing columns from table '{table}'.")
    columns = ", ".join(_quote(name) for name in source_columns)
    placeholders = ", ".join("?" for _ in source_columns)
    query = f"SELECT {columns} FROM {_quote(table)}"
    insert = f"INSERT INTO {_quote(table)} ({columns}) VALUES ({placeholders})"
    cursor = source_connection.execute(query)
    while True:
        batch = cursor.fetchmany(500)
        if not batch:
            break
        destination_connection.executemany(insert, batch)


def _copy_legacy_database(source_path: Path, destination: Database) -> None:
    with closing(_connect_legacy(source_path)) as source_connection:
        with closing(destination.connect()) as destination_connection:
            destination_connection.execute("BEGIN IMMEDIATE")
            for table in _table_names(source_connection):
                if _is_virtual_table(source_connection, table):
                    continue
                if table not in _table_names(destination_connection):
                    raise MigrationError(
                        f"Encrypted schema does not contain legacy table '{table}'."
                    )
                _copy_rows(source_connection, destination_connection, table)
            if "sqlite_sequence" in _table_names(source_connection):
                for name, sequence in source_connection.execute(
                    "SELECT name, seq FROM sqlite_sequence"
                ):
                    destination_connection.execute(
                        "INSERT INTO sqlite_sequence(name, seq) VALUES (?, ?) "
                        "ON CONFLICT(name) DO UPDATE SET seq = MAX(seq, excluded.seq)",
                        (name, sequence),
                    )
            destination_connection.commit()


def _verify_schema_and_rows(source_connection, destination_connection) -> None:
    source_tables = [
        table for table in _table_names(source_connection)
        if not _is_virtual_table(source_connection, table)
    ]
    target_tables = set(_table_names(destination_connection))
    for table in source_tables:
        if table not in target_tables:
            raise MigrationError(f"Verification failed: legacy table '{table}' is missing.")
        source_columns = _table_columns(source_connection, table)
        target_columns = {column[0]: column for column in _table_columns(destination_connection, table)}
        for source_column in source_columns:
            target_column = target_columns.get(source_column[0])
            if target_column is None or target_column[1:] != source_column[1:]:
                raise MigrationError(
                    f"Verification failed: schema for '{table}.{source_column[0]}' changed."
                )
        source_count = source_connection.execute(
            f"SELECT COUNT(*) FROM {_quote(table)}"
        ).fetchone()[0]
        target_count = destination_connection.execute(
            f"SELECT COUNT(*) FROM {_quote(table)}"
        ).fetchone()[0]
        if source_count != target_count:
            raise MigrationError(f"Verification failed: row count for '{table}' changed.")
        columns = [column[0] for column in source_columns]
        selected = ", ".join(_quote(name) for name in columns)
        primary_key = [column[0] for column in source_columns if column[3]]
        ordering = primary_key or ["rowid"]
        order_clause = ", ".join(_quote(name) for name in ordering)
        source_rows = source_connection.execute(
            f"SELECT {selected} FROM {_quote(table)} ORDER BY {order_clause}"
        )
        target_rows = destination_connection.execute(
            f"SELECT {selected} FROM {_quote(table)} ORDER BY {order_clause}"
        )
        for source_row, target_row in zip(source_rows, target_rows):
            if tuple(source_row) != tuple(target_row):
                raise MigrationError(f"Verification failed: data in '{table}' changed.")
        if source_count and source_rows.fetchone() is not None:
            raise MigrationError(f"Verification failed: row count for '{table}' changed.")


def _verify_integrity(sqlite_module, path: Path, key: bytes | None = None) -> None:
    if key is None:
        connection = sqlite_module.connect(_readonly_uri(path), uri=True, timeout=30)
    else:
        connection = sqlite_module.connect(str(path), timeout=30)
        connection.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
        connection.execute("PRAGMA cipher_memory_security = ON")
    with closing(connection):
        result = connection.execute("PRAGMA integrity_check").fetchone()
        if not result or result[0] != "ok":
            raise MigrationError(f"Integrity check failed for '{path.name}'.")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise MigrationError(f"Foreign key check failed for '{path.name}'.")


def _verify_migration(source_path: Path, destination: Database) -> None:
    with closing(_connect_legacy(source_path)) as source_connection:
        with closing(destination.connect()) as destination_connection:
            _verify_schema_and_rows(source_connection, destination_connection)
    _verify_integrity(destination._sqlite, destination.path, destination.key)


def _create_encrypted_backup(source: Database, backup_path: Path) -> None:
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    if backup_path.exists():
        raise MigrationError("Refusing to overwrite an existing encrypted recovery file.")
    temporary_path = backup_path.with_name(f"{backup_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        destination = Database(temporary_path, source.key, initialize=False)
        with closing(source.connect()) as source_connection:
            with closing(destination.connect()) as destination_connection:
                source_connection.backup(destination_connection)
                destination_connection.commit()
        _verify_integrity(destination._sqlite, temporary_path, source.key)
        with closing(source.connect()) as source_connection:
            with closing(destination.connect()) as destination_connection:
                _verify_schema_and_rows(source_connection, destination_connection)
        restrict_file_access(temporary_path)
        os.replace(temporary_path, backup_path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def _new_backup_path(backup_directory: Path) -> Path:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return backup_directory / f"jarvis-recovery-{timestamp}-{uuid.uuid4().hex[:8]}.db"


def create_recovery_backup(database: Database, backup_directory: Path) -> Path:
    backup_path = _new_backup_path(backup_directory)
    try:
        _create_encrypted_backup(database, backup_path)
    except (DatabaseError, MigrationError, OSError, sqlite3.Error) + _sqlcipher_errors as exc:
        raise MigrationError("Encrypted recovery backup could not be created.") from exc
    return backup_path


def prune_recovery_backups(
    backup_directory: Path,
    keep: int = 3,
    preserve: tuple[Path, ...] = (),
) -> None:
    protected = {path.resolve() for path in preserve}
    backups = sorted(
        backup_directory.glob("jarvis-recovery-*.db"),
        key=lambda item: item.name,
        reverse=True,
    )
    retained = set(path.resolve() for path in backups[:keep]) | protected
    for path in backups:
        if path.resolve() not in retained and path.parent.resolve() == backup_directory.resolve():
            path.unlink()


def _make_fallback(source: Path, fallback_path: Path) -> Database:
    if not fallback_path.exists():
        working_path = fallback_path.with_name(f"{fallback_path.stem}.copying.db")
        try:
            _create_working_copy(source, working_path)
            os.replace(working_path, fallback_path)
        finally:
            if working_path.exists():
                working_path.unlink()
    restrict_file_access(fallback_path)
    return Database(fallback_path, encrypted=False)


def open_application_database(
    configured_data_directory: str = "",
    *,
    key_provider: KeyProvider | None = None,
    legacy_path: Path | None = None,
) -> tuple[Database, StorageStatus]:
    data_directory = _application_data_root(configured_data_directory)
    data_directory.mkdir(parents=True, exist_ok=True)
    database_path = data_directory / "jarvis.db"
    backup_directory = data_directory / "backups"
    legacy_database = legacy_path or _legacy_database_path()
    fallback_path = data_directory / "jarvis-unencrypted-fallback.db"
    key_file = data_directory.parent / "keys" / "database.key.dpapi"

    if database_path.exists():
        provider = key_provider or DPAPIKeyProvider(key_file)
        key = provider.load_key()
        if key is None:
            raise DatabaseUnlockError(
                "The encrypted JARVIS database exists, but its protected key is missing."
            )
        database = Database(database_path, key, initialize=False)
        with closing(database.connect()) as connection:
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        migration_backup = None
        if version < max(MIGRATIONS):
            migration_backup = create_recovery_backup(database, backup_directory)
        database.initialize()
        _verify_integrity(database._sqlite, database.path, database.key)
        backup_path = create_recovery_backup(database, backup_directory)
        prune_recovery_backups(
            backup_directory,
            preserve=(migration_backup,) if migration_backup else (),
        )
        restrict_file_access(database_path)
        legacy_paths = tuple(
            str(path) for path in (legacy_database, fallback_path) if path.exists()
        )
        warning = (
            "An unencrypted legacy database copy remains. Remove it manually only "
            "after confirming encrypted recovery works."
            if legacy_paths
            else ""
        )
        return database, StorageStatus(
            True,
            str(database_path),
            "Windows DPAPI",
            str(backup_path),
            legacy_paths,
            warning=warning,
        )

    source_path = fallback_path if fallback_path.exists() else legacy_database
    provider = key_provider or DPAPIKeyProvider(key_file)
    try:
        key = provider.load_key()
    except KeyProtectionError as exc:
        if list(backup_directory.glob("jarvis-recovery-*.db")):
            raise DatabaseUnlockError(
                "The protected database key could not be unlocked while encrypted "
                "recovery backups are present. JARVIS will not switch to plaintext data."
            ) from exc
        if not source_path.exists():
            raise
        fallback_database = _make_fallback(source_path, fallback_path)
        legacy_paths = tuple(
            str(path) for path in (legacy_database, fallback_path) if path.exists()
        )
        return fallback_database, StorageStatus(
            False,
            str(fallback_path),
            "Unavailable",
            None,
            legacy_paths,
            warning=(
                "The protected database key could not be unlocked. JARVIS is using an "
                f"ACL-restricted plaintext fallback. Details: {exc}"
            ),
        )
    recovery_backups = sorted(backup_directory.glob("jarvis-recovery-*.db"))
    if key is None and recovery_backups:
        raise DatabaseUnlockError(
            "Encrypted JARVIS recovery backups exist, but the protected key is missing."
        )
    if key is not None and recovery_backups:
        recovered_database = None
        recovered_backup = None
        for backup_path in reversed(recovery_backups):
            recovery_copy = data_directory / f"jarvis-recovered-{uuid.uuid4().hex}.db"
            try:
                recovery_database = Database(backup_path, key, initialize=False)
                _verify_integrity(recovery_database._sqlite, backup_path, key)
                shutil.copy2(backup_path, recovery_copy)
                _verify_integrity(recovery_database._sqlite, recovery_copy, key)
                os.replace(recovery_copy, database_path)
                recovered_database = Database(database_path, key, initialize=False)
                recovered_backup = backup_path
                break
            except ((DatabaseError, MigrationError, OSError) + _sqlcipher_errors):
                continue
            finally:
                if recovery_copy.exists():
                    recovery_copy.unlink()
        if recovered_database is None:
            raise DatabaseUnlockError(
                "No encrypted JARVIS recovery backup could be verified. "
                "The database was not replaced with an empty file."
            )
        recovered_database.initialize()
        legacy_paths = tuple(
            str(path) for path in (legacy_database, fallback_path) if path.exists()
        )
        warning = (
            "JARVIS restored its encrypted database from a verified recovery backup. "
            "The original plaintext database remains for manual rollback."
            if legacy_paths
            else "JARVIS restored its encrypted database from a verified recovery backup."
        )
        return recovered_database, StorageStatus(
            True,
            str(database_path),
            "Windows DPAPI",
            str(recovered_backup),
            legacy_paths,
            recovered_from_backup=True,
            warning=warning,
        )
    if key is None:
        try:
            key = provider.create_key()
        except KeyProtectionError as exc:
            if not source_path.exists():
                raise
            fallback_database = _make_fallback(source_path, fallback_path)
            legacy_paths = tuple(
                str(path) for path in (legacy_database, fallback_path) if path.exists()
            )
            return fallback_database, StorageStatus(
                False,
                str(fallback_path),
                "Unavailable",
                None,
                legacy_paths,
                warning=(
                    "The database key could not be protected. JARVIS is using an "
                    f"ACL-restricted plaintext fallback. Details: {exc}"
                ),
            )

    if not source_path.exists():
        database = Database(database_path, key)
        restrict_file_access(database_path)
        backup_path = _new_backup_path(backup_directory)
        _create_encrypted_backup(database, backup_path)
        return database, StorageStatus(
            True, str(database_path), "Windows DPAPI", str(backup_path), ()
        )

    working_copy = data_directory / "migration" / f"legacy-working-{uuid.uuid4().hex}.db"
    encrypted_temporary = data_directory / f"jarvis-migrating-{uuid.uuid4().hex}.db"
    backup_temporary = data_directory / f"jarvis-recovery-{uuid.uuid4().hex}.db"
    final_backup = _new_backup_path(backup_directory)
    try:
        _create_working_copy(source_path, working_copy)
        encrypted_database = Database(encrypted_temporary, key)
        _copy_legacy_database(working_copy, encrypted_database)
        _verify_migration(working_copy, encrypted_database)
        _create_encrypted_backup(encrypted_database, backup_temporary)
        with closing(encrypted_database.connect()) as encrypted_connection:
            with closing(Database(backup_temporary, key, initialize=False).connect()) as backup_connection:
                _verify_schema_and_rows(encrypted_connection, backup_connection)
        restrict_file_access(source_path)
        restrict_file_access(encrypted_temporary)
        backup_directory.mkdir(parents=True, exist_ok=True)
        os.replace(backup_temporary, final_backup)
        os.replace(encrypted_temporary, database_path)
        active_database = Database(database_path, key, initialize=False)
        _verify_integrity(active_database._sqlite, active_database.path, active_database.key)
        legacy_paths = tuple(
            str(path) for path in (legacy_database, fallback_path) if path.exists()
        )
        warning = (
            "The original plaintext database is retained for manual rollback. "
            "It is not the active database."
            if legacy_paths
            else ""
        )
        return active_database, StorageStatus(
            True,
            str(database_path),
            "Windows DPAPI",
            str(final_backup),
            legacy_paths,
            warning=warning,
        )
    except (
        (DatabaseError, KeyProtectionError, MigrationError, OSError, sqlite3.Error)
        + _sqlcipher_errors
    ) as exc:
        for temporary_path in (encrypted_temporary, backup_temporary, working_copy):
            if temporary_path.exists():
                temporary_path.unlink()
        try:
            fallback_database = _make_fallback(source_path, fallback_path)
        except (DatabaseError, OSError, sqlite3.Error) as fallback_error:
            raise MigrationError(
                "Encrypted database migration failed and the protected plaintext fallback "
                "could not be opened."
            ) from fallback_error
        legacy_paths = tuple(
            str(path) for path in (legacy_database, fallback_path) if path.exists()
        )
        return fallback_database, StorageStatus(
            False,
            str(fallback_path),
            "Unavailable",
            None,
            legacy_paths,
            warning=(
                "Encrypted database migration failed. JARVIS is using an "
                "ACL-restricted plaintext fallback. Resolve the storage error before "
                f"continuing normal use. Details: {exc}"
            ),
        )
    finally:
        if working_copy.exists():
            working_copy.unlink()
