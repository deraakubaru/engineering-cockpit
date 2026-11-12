"""
Centralized Live Log Collector & Secret Sanitizer.
Aligned with ADR-031 (Centralized Application Log & Event Stream)
and ADR-034 (Zero-Credential Exposure & Automatic Secret Redaction).
"""
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import sanitize_payload
from app.db.models import Resource

SECRET_INLINE_RE = re.compile(
    r"((?:password|passwd|secret|token|api[_-]?key|private[_-]?key|jwt|authorization)\s*[:=]\s*)(['\"]?)([^'\"\s,;]+)\2",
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
    scrubbed = SECRET_INLINE_RE.sub(r"\1\2[REDACTED_BY_ADR_034]\2", line)
    return str(sanitize_payload(scrubbed))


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


def discover_log_sources(db: Session) -> list[dict[str, Any]]:
    """
    ADR-031: Discover all available log streams:
    1. Cockpit-managed process logs in .cockpit_data/logs/*.log
    2. Laravel application logs (storage/logs/laravel.log) in registered repositories
    """
    sources: list[dict[str, Any]] = []
    seen_paths: set[str] = set()

    # 1. Cockpit managed service logs
    logs_dir = get_logs_dir()
    for lf in sorted(logs_dir.glob("*.log")):
        norm = str(lf.resolve())
        seen_paths.add(norm)
        st = lf.stat()
        sources.append(
            {
                "source_id": f"managed:{lf.stem}",
                "name": f"{lf.stem} (Cockpit Managed stdout/stderr)",
                "category": "MANAGED_PROCESS",
                "file_path": str(lf),
                "size_kb": round(st.st_size / 1024, 2),
                "updated_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
            }
        )

    # 2. Repository application logs (e.g. storage/logs/laravel.log)
    repos = db.query(Resource).filter(Resource.resource_type == "REPOSITORY").all()
    for r in repos:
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
                        "file_path": str(cand),
                        "size_kb": round(st.st_size / 1024, 2),
                        "updated_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                    }
                )

    return sources


def resolve_log_source_path(db: Session, source_id: str) -> dict[str, Any] | None:
    for src in discover_log_sources(db):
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
) -> dict[str, Any]:
    """
    ADR-031 & ADR-034: Read a bounded tail from the end of a log file without loading
    large files into RAM, classify severities, filter by level/search, and redact secrets.
    """
    src = resolve_log_source_path(db, source_id)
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

