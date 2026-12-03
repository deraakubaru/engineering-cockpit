"""ADR-039 backup, verification and restore (app.domains.system.backup_manager)."""
import json
import sqlite3
from datetime import UTC
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from app.core.config import settings
from app.db.session import Base
from app.domains.system import backup_manager as bm


def _workspace_count(db_path: Path) -> int:
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0]
    finally:
        conn.close()


def _insert_workspace(db_path: Path, slug: str) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "INSERT INTO workspaces (id, slug, name, description, lifecycle_status, root_paths, isolation_policy, created_at, updated_at) "
            "VALUES (?, ?, ?, '', 'ACTIVE', '[]', '{}', '2026-01-01', '2026-01-01')",
            (f"id-{slug}", slug, slug),
        )
        conn.commit()
    finally:
        conn.close()


@pytest.fixture()
def live_db(isolated_data_dir: Path) -> Path:
    """A real schema'd SQLite file at settings.db_path with one workspace row."""
    db_path = settings.db_path
    engine = create_engine(f"sqlite:///{db_path.as_posix()}", future=True)
    Base.metadata.create_all(bind=engine)
    engine.dispose()
    _insert_workspace(db_path, "ws-one")
    return db_path


def test_create_verified_backup_writes_manifest_and_verifies(live_db: Path) -> None:
    manifest = bm.create_verified_backup(reason="unit test")

    backup_file = settings.backup_dir / manifest["filename"]
    assert backup_file.is_file()
    assert manifest["verified"] is True
    assert manifest["sqlite_integrity"] == "ok"
    assert manifest["reason"] == "unit test"
    assert manifest["verified_counts"] == {"workspaces": 1, "resources": 0}

    sidecar = json.loads(backup_file.with_suffix(".json").read_text(encoding="utf-8"))
    assert sidecar["sha256"] == manifest["sha256"] == bm._compute_sha256(backup_file)


def test_verify_detects_tampered_backup(live_db: Path) -> None:
    manifest = bm.create_verified_backup()
    backup_file = settings.backup_dir / manifest["filename"]

    with backup_file.open("ab") as f:
        f.write(b"\x00tampered")

    result = bm.verify_backup_file(backup_file)
    assert result["valid"] is False
    assert result["checksum_match"] is False


def test_verify_missing_file(isolated_data_dir: Path) -> None:
    result = bm.verify_backup_file(isolated_data_dir / "nope.sqlite3")
    assert result == {"valid": False, "error": "Backup file does not exist"}


def test_verify_rejects_non_sqlite_file(isolated_data_dir: Path) -> None:
    junk = isolated_data_dir / "junk.sqlite3"
    junk.write_bytes(b"definitely not a database" * 10)

    result = bm.verify_backup_file(junk)
    assert result["valid"] is False
    assert result["sqlite_integrity"].startswith("error:")


def test_verify_rejects_sqlite_missing_canonical_tables(isolated_data_dir: Path) -> None:
    other = isolated_data_dir / "other.sqlite3"
    conn = sqlite3.connect(str(other))
    conn.execute("CREATE TABLE something (x INTEGER)")
    conn.commit()
    conn.close()

    assert bm.verify_backup_file(other)["valid"] is False


def test_list_backups_uses_manifest_and_falls_back_for_legacy(live_db: Path) -> None:
    manifest = bm.create_verified_backup(reason="with manifest")

    # Legacy backup: a valid copy with no sidecar manifest.
    legacy = settings.backup_dir / "cockpit_backup_19990101_000000.sqlite3"
    legacy.write_bytes(live_db.read_bytes())

    items = bm.list_backups()
    by_name = {i["filename"]: i for i in items}
    assert by_name[manifest["filename"]]["reason"] == "with manifest"
    assert by_name[legacy.name]["reason"] == "Local backup"
    assert by_name[legacy.name]["verified"] is True
    # Newest first
    assert items[0]["filename"] == manifest["filename"]


def test_restore_rolls_back_live_db_and_takes_safety_snapshot(live_db: Path) -> None:
    manifest = bm.create_verified_backup()
    _insert_workspace(live_db, "ws-two")
    assert _workspace_count(live_db) == 2

    result = bm.restore_verified_backup(manifest["filename"])

    assert result["status"] == "RESTORED"
    assert _workspace_count(live_db) == 1
    snapshot = settings.backup_dir / result["pre_restore_snapshot"]
    assert snapshot.is_file()
    # The safety snapshot holds the pre-restore state (2 workspaces).
    assert _workspace_count(snapshot) == 2


def test_backups_in_the_same_instant_never_overwrite_each_other(
    live_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import datetime as real_datetime

    frozen = real_datetime(2026, 1, 1, 12, 0, 0, 0, tzinfo=UTC)

    class FrozenDatetime(real_datetime):
        @classmethod
        def now(cls, tz=None):  # type: ignore[override]
            return frozen

    monkeypatch.setattr(bm, "datetime", FrozenDatetime)
    first = bm.create_verified_backup(reason="first")
    second = bm.create_verified_backup(reason="second")

    assert first["filename"] != second["filename"]
    assert {i["reason"] for i in bm.list_backups()} == {"first", "second"}


@pytest.mark.parametrize("name", ["../cockpit.sqlite3", "..\\cockpit.sqlite3", "missing.sqlite3"])
def test_restore_rejects_paths_outside_backup_dir(live_db: Path, name: str) -> None:
    with pytest.raises(ValueError, match="not found"):
        bm.restore_verified_backup(name)


def test_restore_refuses_invalid_backup(live_db: Path) -> None:
    bad = settings.backup_dir / "cockpit_backup_20000101_000000.sqlite3"
    bad.write_bytes(b"garbage" * 100)
    before = live_db.read_bytes()

    with pytest.raises(ValueError, match="integrity verification"):
        bm.restore_verified_backup(bad.name)
    assert live_db.read_bytes() == before
