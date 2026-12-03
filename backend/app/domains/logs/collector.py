"""
Centralized Live Log Collector & Secret Sanitizer.
Aligned with ADR-031 (Centralized Application Log & Event Stream)
and ADR-034 (Zero-Credential Exposure & Automatic Secret Redaction).
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import sanitize_payload
from app.core.workspace_scope import get_resource_workspace_map, resolve_workspace_resource_ids
from app.db.models import Resource

# An optional auth scheme ("Bearer ", "Basic ", "Token ") is part of the key prefix;
# otherwise only the scheme word gets redacted and the credential after it leaks.
SECRET_INLINE_RE = re.compile(
    r"((?:password|passwd|secret|token|api[_-]?key|private[_-]?key|jwt|authorization)\s*[:=]\s*"
    r"(?:(?:bearer|basic|token)\s+)?)(['\"]?)([^'\"\s,;]+)\2",
    re.IGNORECASE,
)

LOG_SEVERITY_RE = re.compile(
    r"\b(CRITICAL|EMERGENCY|ALERT|FATAL|ERROR|EXCEPTION|WARNING|WARN|INFO|DEBUG)\b",
    re.IGNORECASE,
)


def get_logs_dir() -> Path:
    d = settings.data_dir / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def redact_log_line(line: str) -> str:
    """ADR-034: Scrub inline secrets, tokens, and connection passwords from a raw log line."""
    # Generic Bearer / URL-credential scrubbing runs first so quoted forms such as
    # 'Authorization: "Bearer <tok>"' are covered as well.
    scrubbed = str(sanitize_payload(line))
    return SECRET_INLINE_RE.sub(r"\1\2[REDACTED_BY_ADR_034]\2", scrubbed)


def classify_line_severity(line: str) -> str:
    m = LOG_SEVERITY_RE.search(line)
    if not m:
        if "Stack trace:" in line or "Traceback " in line:
            return "ERROR"
        return "INFO"
    token = m.group(1).upper()
    if token in ("CRITICAL", "EMERGENCY", "ALERT", "FATAL", "ERROR", "EXCEPTION"):
        return "ERROR"
    if token in ("WARNING", "WARN"):
        return "WARNING"
    return "INFO"


def _build_managed_log_ownership(db: Session) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """
    Phase C0.E / C1: Build deterministic mapping from log file paths and spawn slugs
    to Resource IDs using managed_processes.json and registered SERVICE/DATABASE resources.
    """
    path_to_rids: dict[str, set[str]] = {}
    slug_to_rids: dict[str, set[str]] = {}

    manifest_path = settings.data_dir / "managed_processes.json"
    if manifest_path.is_file():
        try:
            raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(raw_manifest, dict):
                for entry in raw_manifest.values():
                    if not isinstance(entry, dict):
                        continue
                    rid = entry.get("resource_id")
                    lf = entry.get("log_file")
                    if rid and lf:
                        norm = str(Path(lf).resolve())
                        path_to_rids.setdefault(norm, set()).add(str(rid))
        except Exception:
            pass

    svcs = db.query(Resource).filter(Resource.resource_type.in_(("SERVICE", "DATABASE"))).all()
    for res in svcs:
        meta = res.metadata_json or {}
        slug_to_rids.setdefault(res.canonical_name, set()).add(res.id)
        if meta.get("log_slug"):
            slug_to_rids.setdefault(str(meta["log_slug"]), set()).add(res.id)
        if res.canonical_name.startswith("local-sandbox-gateway"):
            slug_to_rids.setdefault("local-sandbox-gateway", set()).add(res.id)
        if res.canonical_name.startswith("redis-sandbox"):
            slug_to_rids.setdefault("laragon-redis-6379", set()).add(res.id)
        if res.resource_type == "DATABASE" and "mysql" in f"{meta.get('engine', '')} {res.canonical_name}".lower():
            slug_to_rids.setdefault("laragon-mysql-3306", set()).add(res.id)

    return path_to_rids, slug_to_rids


def discover_log_sources(db: Session, workspace_id: str | None = None) -> list[dict[str, Any]]:
    """
    ADR-031 & Phase C0.E: Discover log streams with deterministic resource ownership
    and optional WorkspaceResource boundary filtering.
    Ambiguous/unmapped log files are marked AMBIGUOUS_UNBOUND and excluded from workspace scopes.
    """
    sources: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    ws_rids = resolve_workspace_resource_ids(db, workspace_id) if workspace_id else None
    ws_map = get_resource_workspace_map(db)
    path_to_rids, slug_to_rids = _build_managed_log_ownership(db)

    # 1. Cockpit managed service logs (.cockpit_data/logs/*.log)
    logs_dir = get_logs_dir()
    for lf in sorted(logs_dir.glob("*.log")):
        norm = str(lf.resolve())
        seen_paths.add(norm)
        st = lf.stat()

        cand_ids = set(path_to_rids.get(norm, set())) | set(slug_to_rids.get(lf.stem, set()))
        if len(cand_ids) == 1:
            owner_rid: str | None = next(iter(cand_ids))
            ownership_status = "BOUND"
            source_type = "MANAGED_PROCESS"
            source_ws_ids = ws_map.get(owner_rid, [])
            source_id = f"managed:{lf.stem}"
        else:
            owner_rid = None
            ownership_status = "AMBIGUOUS_UNBOUND"
            source_type = "UNBOUND"
            source_ws_ids = []
            source_id = f"unbound:{lf.stem}"

        if workspace_id is not None:
            if ownership_status != "BOUND" or not owner_rid or owner_rid not in (ws_rids or set()):
                continue

        sources.append(
            {
                "source_id": source_id,
                "resource_id": owner_rid,
                "name": f"{lf.stem} ({'Cockpit Managed stdout/stderr' if ownership_status == 'BOUND' else 'Unbound Log'})",
                "category": "MANAGED_PROCESS" if ownership_status == "BOUND" else "UNBOUND",
                "source_type": source_type,
                "ownership_status": ownership_status,
                "workspace_ids": source_ws_ids,
                "log_path": str(lf),
                "file_path": str(lf),
                "size_kb": round(st.st_size / 1024, 2),
                "updated_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
            }
        )

    # 2. Repository application logs (e.g. storage/logs/laravel.log)
    repo_q = db.query(Resource).filter(Resource.resource_type == "REPOSITORY")
    if workspace_id is not None:
        if not ws_rids:
            return sources
        repo_q = repo_q.filter(Resource.id.in_(ws_rids))

    for r in repo_q.all():
        if not r.physical_path:
            continue
        rp = Path(r.physical_path)
        candidates = [
            rp / "storage" / "logs" / "laravel.log",
            rp / "storage" / "logs" / "sandbox.log",
        ]
        for cand in candidates:
            if cand.is_file():
                norm = str(cand.resolve())
                if norm in seen_paths:
                    continue
                seen_paths.add(norm)
                st = cand.stat()
                sources.append(
                    {
                        "source_id": f"repo:{r.canonical_name}:{cand.name}",
                        "resource_id": r.id,
                        "name": f"{r.canonical_name} → {cand.relative_to(rp).as_posix()}",
                        "category": "APPLICATION_LOG",
                        "source_type": "APPLICATION_LOG",
                        "ownership_status": "BOUND",
                        "workspace_ids": ws_map.get(r.id, []),
                        "log_path": str(cand),
                        "file_path": str(cand),
                        "size_kb": round(st.st_size / 1024, 2),
                        "updated_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                    }
                )

    return sources


def resolve_log_source_path(
    db: Session,
    source_id: str,
    workspace_id: str | None = None,
) -> dict[str, Any] | None:
    for src in discover_log_sources(db, workspace_id=workspace_id):
        if src["source_id"] == source_id:
            return src
    return None


def tail_log_source(
    db: Session,
    source_id: str,
    max_lines: int = 120,
    level_filter: str = "ALL",
    search_query: str | None = None,
    max_tail_bytes: int = 65536,
    workspace_id: str | None = None,
) -> dict[str, Any]:
    """
    ADR-031 & ADR-034: Read a bounded tail from the end of a log file without loading
    large files into RAM, classify severities, filter by level/search, and redact secrets.
    Enforces optional workspace boundary via resolve_log_source_path(workspace_id).
    """
    src = resolve_log_source_path(db, source_id, workspace_id=workspace_id)
    if not src:
        return {"found": False, "error": f"Log source '{source_id}' not found"}

    fpath = Path(src["file_path"])
    if not fpath.is_file():
        return {"found": False, "error": "Log file does not exist on disk"}

    file_size = fpath.stat().st_size
    read_offset = max(0, file_size - max_tail_bytes)
    with fpath.open("rb") as f:
        if read_offset > 0:
            f.seek(read_offset)
        raw_bytes = f.read()

    raw_text = raw_bytes.decode("utf-8", errors="replace")
    raw_lines = raw_text.splitlines()
    if read_offset > 0 and len(raw_lines) > 1:
        # Drop partial first line when seeking mid-file
        raw_lines = raw_lines[1:]

    counts = {"INFO": 0, "WARNING": 0, "ERROR": 0}
    entries: list[dict[str, Any]] = []
    q_lower = search_query.lower().strip() if search_query else None

    for idx, raw_line in enumerate(raw_lines, start=1):
        if not raw_line.strip():
            continue
        sev = classify_line_severity(raw_line)
        counts[sev] = counts.get(sev, 0) + 1

        if level_filter and level_filter != "ALL" and sev != level_filter.upper():
            continue

        safe_line = redact_log_line(raw_line)
        if q_lower and q_lower not in safe_line.lower():
            continue

        entries.append(
            {
                "line_no": idx,
                "severity": sev,
                "text": safe_line[:1000],
            }
        )

    bounded_entries = entries[-max_lines:]
    return {
        "found": True,
        "source": src,
        "level_filter": level_filter,
        "search_query": search_query,
        "counts": counts,
        "total_matched": len(entries),
        "entries": bounded_entries,
        "read_at": datetime.now(timezone.utc).isoformat(),
    }

