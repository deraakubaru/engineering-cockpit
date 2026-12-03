"""
Hybrid Backup, Integrity Validation & Recovery Manager.
Aligned with ADR-039 (Hybrid Backup & Recovery) and ADR-053 (Business Continuity Foundation).
Uses SQLite's online backup API for WAL-safe snapshots, SHA-256 sidecar manifests,
and PRAGMA integrity_check recovery validation.
"""
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.config import settings


def _compute_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_backup_file(backup_path: Path) -> dict[str, Any]:
    """
    ADR-039 Principle: 'Backup belum dianggap valid hanya karena proses backup berhasil;
    sistem harus membuktikan bahwa backup tersebut dapat di-restore.'
    Validates:
    1. File existence and non-zero size
    2. SHA-256 checksum match against sidecar manifest (if present)
    3. SQLite PRAGMA integrity_check and canonical table readability
    """
    if not backup_path.exists():
        return {"valid": False, "error": "Backup file does not exist"}

    actual_sha256 = _compute_sha256(backup_path)
    meta_path = backup_path.with_suffix(".json")
    expected_sha256 = None
    checksum_match = True

    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            expected_sha256 = meta.get("sha256")
            if expected_sha256:
                checksum_match = actual_sha256 == expected_sha256
        except Exception:
            pass

    # Open backup in read-only mode and run PRAGMA integrity_check + table count check
    integrity_status = "failed"
    resource_count = 0
    workspace_count = 0
    try:
        conn = sqlite3.connect(f"file:{backup_path.as_posix()}?mode=ro", uri=True)
        try:
            cur = conn.cursor()
            cur.execute("PRAGMA integrity_check;")
            row = cur.fetchone()
            integrity_status = row[0] if row else "unknown"
            cur.execute("SELECT COUNT(*) FROM resources;")
            resource_count = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM workspaces;")
            workspace_count = cur.fetchone()[0]
        finally:
            conn.close()
    except Exception as exc:
        return {
            "valid": False,
            "filename": backup_path.name,
            "sha256": actual_sha256,
            "checksum_match": checksum_match,
            "sqlite_integrity": f"error: {exc}",
        }

    is_valid = checksum_match and integrity_status == "ok"
    return {
        "valid": is_valid,
        "filename": backup_path.name,
        "size_kb": round(backup_path.stat().st_size / 1024, 2),
        "sha256": actual_sha256,
        "checksum_match": checksum_match,
        "sqlite_integrity": integrity_status,
        "verified_counts": {
            "workspaces": workspace_count,
            "resources": resource_count,
        },
        "verified_at": datetime.now(timezone.utc).isoformat(),
    }


def create_verified_backup(reason: str = "Manual user backup") -> dict[str, Any]:
    """
    Create a consistent SQLite online backup from the active WAL database,
    write a SHA-256 metadata manifest, and immediately run recovery verification (ADR-039).
    """
    # Microsecond timestamp plus a collision counter: a second-resolution name let the
    # pre-restore safety snapshot overwrite the very backup being restored.
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    dest = settings.backup_dir / f"cockpit_backup_{ts}.sqlite3"
    n = 1
    while dest.exists() or dest.with_suffix(".json").exists():
        dest = settings.backup_dir / f"cockpit_backup_{ts}_{n}.sqlite3"
        n += 1

    src_conn = sqlite3.connect(str(settings.db_path))
    dst_conn = sqlite3.connect(str(dest))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    sha256_hex = _compute_sha256(dest)
    verification = verify_backup_file(dest)

    manifest = {
        "filename": dest.name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "reason": reason,
        "size_kb": verification.get("size_kb", 0),
        "sha256": sha256_hex,
        "verified": verification.get("valid", False),
        "sqlite_integrity": verification.get("sqlite_integrity"),
        "verified_counts": verification.get("verified_counts", {}),
    }
    dest.with_suffix(".json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def list_backups() -> list[dict[str, Any]]:
    """List all local SQLite backups with their SHA-256 & verification metadata."""
    items: list[dict[str, Any]] = []
    for f in sorted(settings.backup_dir.glob("cockpit_backup_*.sqlite3"), reverse=True):
        meta_file = f.with_suffix(".json")
        if meta_file.exists():
            try:
                items.append(json.loads(meta_file.read_text(encoding="utf-8")))
                continue
            except Exception:
                pass
        # Fallback for legacy backups created before sidecar manifests
        ver = verify_backup_file(f)
        items.append(
            {
                "filename": f.name,
                "created_at": datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc).isoformat(),
                "reason": "Local backup",
                "size_kb": ver.get("size_kb", 0),
                "sha256": ver.get("sha256", ""),
                "verified": ver.get("valid", False),
                "sqlite_integrity": ver.get("sqlite_integrity", "unknown"),
                "verified_counts": ver.get("verified_counts", {}),
            }
        )
    return items


def restore_verified_backup(filename: str) -> dict[str, Any]:
    """
    ADR-039: Restore the active SQLite database from a verified backup after
    taking a pre-restore safety snapshot.
    """
    target = (settings.backup_dir / filename).resolve()
    if target.parent != settings.backup_dir.resolve() or not target.exists():
        raise ValueError("Backup file not found in backup directory")

    verification = verify_backup_file(target)
    if not verification.get("valid"):
        raise ValueError(f"Backup failed integrity verification: {verification}")

    # Create pre-restore safety backup first
    pre_restore = create_verified_backup(reason=f"Pre-restore safety snapshot before restoring {filename}")

    src_conn = sqlite3.connect(str(target))
    dst_conn = sqlite3.connect(str(settings.db_path))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    return {
        "status": "RESTORED",
        "restored_from": filename,
        "pre_restore_snapshot": pre_restore["filename"],
        "verification": verification,
    }

