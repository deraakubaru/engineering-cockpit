"""
Hybrid Monitoring, Reconciliation & Telemetry Snapshot Engine.
Aligned with ADR-017 (Polling + Event-Driven + Reconciliation),
ADR-018 (Centralized Scheduler & Local Worker),
ADR-019 (Current State + Historical Events + Rolling Snapshots),
and ADR-020 (Alert Evaluation & Auto-Resolution).
"""
import asyncio
import hashlib
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from sqlalchemy.orm import Session

from app.adapters.git_adapter import inspect_git_repository
from app.adapters.host_adapter import inspect_host_resources
from app.adapters.process_adapter import check_port_process, snapshot_listening_ports_by_port
from app.core.config import settings
from app.db.models import (
    Alert,
    HistoricalEvent,
    MonitoringSnapshot,
    Resource,
    ResourceCurrentState,
)
from app.db.session import SessionLocal

logger = logging.getLogger(__name__)
_RECONCILE_LOCK = threading.Lock()


class ReconciliationBusyError(RuntimeError):
    """Raised when a non-blocking reconciliation request overlaps an active cycle."""


# Runtime telemetry state for ADR-038 Self-Observability
_SCHEDULER_STATE: dict[str, Any] = {
    "running": False,
    "reconciliation_in_progress": False,
    "last_reconciliation_at": None,
    "cycles_completed": 0,
    "last_cycle_duration_ms": 0,
    "last_git_reconcile_ts": 0.0,
    "consecutive_failures": 0,
    "last_failure_at": None,
    "last_error_type": None,
}


def get_scheduler_telemetry() -> dict[str, Any]:
    """Return live monitoring scheduler diagnostics for ADR-038 Self-Health."""
    return dict(_SCHEDULER_STATE)


def _sync_alert_rule(
    db: Session,
    workspace_id: str | None,
    resource_id: str | None,
    rule_code: str,
    triggered: bool,
    severity: str,
    title: str,
    message: str,
) -> None:
    """ADR-020: Evaluate an alert rule with deduplication and automatic resolution on recovery."""
    fp = hashlib.sha256(f"{workspace_id or 'global'}:{resource_id or 'host'}:{rule_code}".encode("utf-8")).hexdigest()[:32]
    alert = db.query(Alert).filter(Alert.fingerprint == fp).first()
    now = datetime.now(timezone.utc)

    if triggered:
        if alert is None:
            db.add(
                Alert(
                    workspace_id=workspace_id,
                    resource_id=resource_id,
                    rule_code=rule_code,
                    fingerprint=fp,
                    severity=severity,
                    lifecycle_status="OPEN",
                    occurrence_count=1,
                    title=title,
                    message=message,
                    first_triggered_at=now,
                    last_triggered_at=now,
                )
            )
        else:
            alert.occurrence_count += 1
            alert.last_triggered_at = now
            alert.message = message
            if alert.lifecycle_status == "RESOLVED":
                alert.lifecycle_status = "OPEN"
                alert.resolved_at = None
    else:
        if alert and alert.lifecycle_status == "OPEN":
            alert.lifecycle_status = "RESOLVED"
            alert.resolved_at = now


def run_reconciliation_cycle(
    db: Session,
    include_git: bool = False,
    wait_for_lock: bool = True,
) -> dict[str, Any]:
    """
    ADR-017..020: Execute one bounded reconciliation cycle protected by _RECONCILE_LOCK:
    1. Capture host CPU/RAM/Disk into a bounded MonitoringSnapshot ring buffer.
    2. Reconcile active ports & PIDs for all REGISTERED Services and Databases.
    3. Optionally reconcile Git working tree state (every N seconds or on manual demand).
    4. Emit HistoricalEvents strictly on state transitions (ADR-019).
    """
    acquired = _RECONCILE_LOCK.acquire(blocking=wait_for_lock)
    if not acquired:
        raise ReconciliationBusyError("Monitoring reconciliation cycle is already in progress")

    _SCHEDULER_STATE["reconciliation_in_progress"] = True
    try:
        t0 = time.perf_counter()
        now = datetime.now(timezone.utc)
        host = inspect_host_resources("C:\\")

        # 1. Record Host MonitoringSnapshot & enforce retention cap (ADR-019)
        db.add(
            MonitoringSnapshot(
                resource_id=None,
                cpu_percent=host["cpu"]["percent"],
                memory_mb=round(host["memory"]["used_gb"] * 1024, 1),
                response_time_ms=0,
                custom_metrics={
                    "memory_percent": host["memory"]["percent"],
                    "available_gb": host["memory"]["available_gb"],
                    "disk_free_gb": host["disk"]["free_gb"],
                },
                captured_at=now,
            )
        )

        # Prune old snapshots beyond max_snapshots_per_resource (ADR-019 bounded storage).
        # Flush first: sessions use autoflush=False, so the new row would not be counted.
        db.flush()
        total_snaps = db.query(MonitoringSnapshot).count()
        if total_snaps > settings.max_snapshots_per_resource:
            excess = total_snaps - settings.max_snapshots_per_resource
            oldest_ids = [
                row.id
                for row in db.query(MonitoringSnapshot.id)
                .order_by(MonitoringSnapshot.captured_at.asc())
                .limit(excess)
                .all()
            ]
            if oldest_ids:
                db.query(MonitoringSnapshot).filter(MonitoringSnapshot.id.in_(oldest_ids)).delete(
                    synchronize_session=False
                )

        # Evaluate Host Memory Alert Rule (ADR-020)
        _sync_alert_rule(
            db=db,
            workspace_id=None,
            resource_id=None,
            rule_code="HOST_MEMORY_HIGH",
            triggered=host["memory"]["percent"] > 90.0,
            severity="WARNING",
            title=f"High Host Memory Utilization ({host['memory']['percent']}%)",
            message=f"Available RAM is {host['memory']['available_gb']} GB of {host['memory']['total_gb']} GB.",
        )

        # 2. Reconcile Registered Resources (single batched port snapshot per cycle — Phase B2)
        resources = db.query(Resource).filter(Resource.registry_status == "REGISTERED").all()
        states = {s.resource_id: s for s in db.query(ResourceCurrentState).all()}
        reconcile_ports: set[int] = set()
        for res in resources:
            if res.resource_type in ("SERVICE", "DATABASE"):
                cur_state = states.get(res.id)
                p_val = (
                    (cur_state.active_port if cur_state else None)
                    or (res.metadata_json or {}).get("default_port")
                    or (res.metadata_json or {}).get("port")
                )
                if p_val:
                    reconcile_ports.add(int(p_val))
        ports_snap = snapshot_listening_ports_by_port(target_ports=reconcile_ports)
        transitions = 0
        checked_count = 0

        for res in resources:
            cur_state = states.get(res.id)
            if cur_state is None:
                continue

            if res.resource_type in ("SERVICE", "DATABASE"):
                port = cur_state.active_port or (res.metadata_json or {}).get("default_port") or (res.metadata_json or {}).get("port")
                if port:
                    p_info = check_port_process(int(port), ports_snapshot=ports_snap)
                    new_health = "HEALTHY" if p_info["running"] else "STOPPED"
                    prev_health = cur_state.health_status
                    cur_state.health_status = new_health
                    cur_state.active_pid = p_info["pid"]
                    cur_state.active_port = int(port)
                    cur_state.ownership_mode = p_info["ownership_mode"]
                    summary = dict(cur_state.state_summary or {})
                    summary["running"] = p_info["running"]
                    summary["pid"] = p_info["pid"]
                    summary["process_name"] = p_info["process_name"]
                    summary["memory_mb"] = p_info["memory_mb"]
                    cur_state.state_summary = summary
                    cur_state.last_checked_at = now
                    cur_state.last_reconciled_at = now
                    checked_count += 1

                    if prev_health != new_health:
                        transitions += 1
                        db.add(
                            HistoricalEvent(
                                resource_id=res.id,
                                workspace_id=None,
                                event_type="STATE_CHANGED",
                                severity="INFO" if new_health == "HEALTHY" else "WARNING",
                                summary=f"{res.canonical_name} port :{port} transitioned {prev_health} -> {new_health}",
                                payload={"port": port, "previous": prev_health, "current": new_health, "pid": p_info["pid"]},
                                occurred_at=now,
                            )
                        )

            elif res.resource_type == "REPOSITORY" and res.physical_path:
                p = Path(res.physical_path)
                path_missing = not p.exists()
                _sync_alert_rule(
                    db=db,
                    workspace_id=None,
                    resource_id=res.id,
                    rule_code="RESOURCE_PATH_UNAVAILABLE",
                    triggered=path_missing,
                    severity="CRITICAL",
                    title=f"Repository path unavailable: {res.canonical_name}",
                    message=f"Expected directory '{res.physical_path}' was not found on disk.",
                )
                if path_missing:
                    cur_state.health_status = "UNAVAILABLE"
                    cur_state.last_reconciled_at = now
                    continue

                if include_git:
                    git_info = inspect_git_repository(p)
                    prev_health = cur_state.health_status
                    new_health = git_info.get("health_status", "HEALTHY")
                    cur_state.health_status = new_health
                    cur_state.state_summary = {
                        "branch": git_info.get("branch"),
                        "is_dirty": git_info.get("is_dirty", False),
                        "stash_count": git_info.get("stash_count", 0),
                        "counts": git_info.get("counts", {}),
                        "last_commit": git_info.get("last_commit"),
                        "sensitive_warnings": git_info.get("sensitive_warnings", []),
                    }
                    cur_state.last_checked_at = now
                    cur_state.last_reconciled_at = now
                    checked_count += 1

                    if prev_health != new_health:
                        transitions += 1
                        db.add(
                            HistoricalEvent(
                                resource_id=res.id,
                                workspace_id=None,
                                event_type="STATE_CHANGED",
                                severity="WARNING" if new_health == "WARNING" else "INFO",
                                summary=f"Repository {res.canonical_name} transitioned {prev_health} -> {new_health}",
                                payload={"previous": prev_health, "current": new_health},
                                occurred_at=now,
                            )
                        )

        db.commit()
        duration_ms = int((time.perf_counter() - t0) * 1000)
        _SCHEDULER_STATE["last_reconciliation_at"] = now.isoformat()
        _SCHEDULER_STATE["cycles_completed"] = _SCHEDULER_STATE.get("cycles_completed", 0) + 1
        _SCHEDULER_STATE["last_cycle_duration_ms"] = duration_ms
        _SCHEDULER_STATE["consecutive_failures"] = 0
        _SCHEDULER_STATE["last_error_type"] = None
        if include_git:
            _SCHEDULER_STATE["last_git_reconcile_ts"] = time.time()

        return {
            "reconciled_at": now.isoformat(),
            "checked_resources": checked_count,
            "state_transitions": transitions,
            "include_git": include_git,
            "duration_ms": duration_ms,
            "host_cpu_percent": host["cpu"]["percent"],
            "host_memory_percent": host["memory"]["percent"],
        }
    except Exception as exc:
        try:
            db.rollback()
        except Exception:
            pass
        _SCHEDULER_STATE["consecutive_failures"] = _SCHEDULER_STATE.get("consecutive_failures", 0) + 1
        _SCHEDULER_STATE["last_failure_at"] = datetime.now(timezone.utc).isoformat()
        _SCHEDULER_STATE["last_error_type"] = type(exc).__name__
        logger.exception("Monitoring reconciliation cycle failed (include_git=%s)", include_git)
        raise
    finally:
        _SCHEDULER_STATE["reconciliation_in_progress"] = False
        _RECONCILE_LOCK.release()


def _run_scheduled_reconcile(include_git: bool) -> None:
    """Execute one scheduled reconciliation cycle inside a worker thread (non-overlapping)."""
    with SessionLocal() as db:
        record_vanished_services(db)
        run_reconciliation_cycle(db, include_git=include_git, wait_for_lock=False)


def record_vanished_services(db) -> int:
    """Write a SERVICE_EXITED event for every Cockpit-managed service that is no longer running."""
    from app.adapters.process_adapter import pop_vanished_services
    from app.db.models import HistoricalEvent

    gone = pop_vanished_services()
    for entry in gone:
        port = entry.get("port")
        db.add(HistoricalEvent(
            resource_id=entry.get("resource_id"),
            event_type="SERVICE_EXITED",
            severity="WARNING",
            summary=f"{entry.get('command_summary', 'Managed process')} stopped (PID {entry.get('pid')}"
                    + (f", port {port}" if port else "") + ")",
            payload={"pid": entry.get("pid"), "port": port, "log_file": entry.get("log_file"),
                     "started_at": entry.get("started_at")},
        ))
    if gone:
        db.commit()
    return len(gone)


async def monitoring_scheduler_loop(stop_event: asyncio.Event) -> None:
    """
    ADR-018 & Phase B2: Non-blocking background asyncio reconciliation loop.
    Runs synchronous DB/Git/psutil work via asyncio.to_thread so HTTP endpoints stay responsive.
    """
    _SCHEDULER_STATE["running"] = True
    try:
        while not stop_event.is_set():
            do_git = (time.time() - _SCHEDULER_STATE.get("last_git_reconcile_ts", 0.0)) >= 120.0
            try:
                await asyncio.to_thread(_run_scheduled_reconcile, do_git)
            except ReconciliationBusyError:
                logger.debug("Skipping scheduled reconciliation because another cycle is active.")
            except Exception as exc:
                logger.warning(
                    "Background monitoring cycle error (%s); scheduler remains active.",
                    type(exc).__name__,
                )

            try:
                await asyncio.wait_for(stop_event.wait(), timeout=30.0)
            except asyncio.TimeoutError:
                pass
    finally:
        _SCHEDULER_STATE["running"] = False
