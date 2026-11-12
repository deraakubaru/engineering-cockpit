"""
Hybrid Self-Observability & Internal Health Guard.
Aligned with ADR-038 (Hybrid Self-Observability).
"""
import os
import time
from datetime import datetime, timezone
from typing import Any
import psutil
from app.core.config import settings

_START_TIME = time.time()


def get_cockpit_self_health(
    scheduler_running: bool = True,
    last_reconciliation_at: str | None = None,
    registered_resource_count: int = 0,
    scheduler_failures: int = 0,
    last_scheduler_failure_at: str | None = None,
    last_scheduler_error_type: str | None = None,
) -> dict[str, Any]:
    """
    ADR-038: Inspect Engineering Cockpit's own internal health, resource usage,
    database size, and degraded-mode status independently of monitored targets.
    """
    proc = psutil.Process(os.getpid())
    mem_info = proc.memory_info()
    rss_mb = round(mem_info.rss / (1024 * 1024), 2)
    cpu_pct = proc.cpu_percent(interval=None)

    db_size_kb = 0.0
    if settings.db_path.exists():
        db_size_kb = round(settings.db_path.stat().st_size / 1024, 2)

    host_mem = psutil.virtual_memory()
    degraded_mode = host_mem.percent > 92.0 or rss_mb > 512.0 or scheduler_failures >= 3

    status = "DEGRADED" if degraded_mode else "HEALTHY"
    if not scheduler_running or (scheduler_failures > 0 and status == "HEALTHY"):
        status = "WARNING"

    sched_component_status = (
        "STOPPED"
        if not scheduler_running
        else ("DEGRADED" if scheduler_failures > 0 else "RUNNING")
    )

    return {
        "status": status,
        "degraded_mode": degraded_mode,
        "uptime_seconds": int(time.time() - _START_TIME),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "deployment_profile": settings.deployment_profile.value,
        "cockpit_process": {
            "pid": proc.pid,
            "rss_memory_mb": rss_mb,
            "cpu_percent": cpu_pct,
            "threads": proc.num_threads(),
        },
        "storage": {
            "engine": "SQLite (WAL Mode)",
            "db_path": str(settings.db_path),
            "db_size_kb": db_size_kb,
            "backup_dir": str(settings.backup_dir),
        },
        "components": {
            "api_server": "HEALTHY",
            "database_wal": "HEALTHY" if settings.db_path.exists() else "INITIALIZING",
            "monitoring_scheduler": sched_component_status,
            "last_reconciliation_at": last_reconciliation_at,
            "monitored_resources": registered_resource_count,
            "scheduler_consecutive_failures": scheduler_failures,
            "last_scheduler_failure_at": last_scheduler_failure_at,
            "last_scheduler_error_type": last_scheduler_error_type,
        },
    }

