"""Self-health, monitoring, backups, global search and the telemetry SSE stream."""

import asyncio
from datetime import datetime, timezone
import json
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.adapters.host_adapter import inspect_host_resources
from app.core.config import settings
from app.core.self_health import get_cockpit_self_health
from app.db.models import (
    Alert,
    EngineeringSession,
    HistoricalEvent,
    MonitoringSnapshot,
    Resource,
    WorkspaceResource,
)
from app.db.session import SessionLocal, get_db
from app.domains.actions.orchestrator import execute_controlled_action
from app.domains.monitoring.engine import (
    ReconciliationBusyError,
    get_scheduler_telemetry,
    run_reconciliation_cycle,
)
from app.domains.system.backup_manager import (
    create_verified_backup,
    list_backups,
    restore_verified_backup,
    verify_backup_file,
)


from app.api.v1.routes.workspaces import (
    workspace_resource_ids,
)

router = APIRouter()

@router.get("/self-health")
def get_self_health_endpoint(db: Session = Depends(get_db)) -> dict[str, Any]:
    """ADR-038: Hybrid Self-Observability & Internal Health Dashboard."""
    reg_count = db.query(func.count(Resource.id)).filter(Resource.registry_status == "REGISTERED").scalar() or 0
    snap_count = db.query(func.count(MonitoringSnapshot.id)).scalar() or 0
    sched = get_scheduler_telemetry()
    health = get_cockpit_self_health(
        scheduler_running=bool(sched.get("running", True)),
        last_reconciliation_at=sched.get("last_reconciliation_at"),
        registered_resource_count=reg_count,
        scheduler_failures=int(sched.get("consecutive_failures", 0)),
        last_scheduler_failure_at=sched.get("last_failure_at"),
        last_scheduler_error_type=sched.get("last_error_type"),
    )
    health["components"]["reconciliation_cycles"] = sched.get("cycles_completed", 0)
    health["components"]["last_cycle_duration_ms"] = sched.get("last_cycle_duration_ms", 0)
    health["components"]["reconciliation_in_progress"] = bool(sched.get("reconciliation_in_progress", False))
    health["components"]["telemetry_snapshots_stored"] = snap_count
    return health


@router.post("/monitoring/reconcile")
def trigger_manual_reconciliation(
    include_git: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-017 & ADR-018: Trigger an immediate non-overlapping monitoring & state reconciliation cycle."""
    try:
        result = run_reconciliation_cycle(db, include_git=include_git, wait_for_lock=False)
    except ReconciliationBusyError as exc:
        raise HTTPException(
            status_code=409,
            detail=f"{exc}. Please retry after the active cycle finishes.",
        )
    execute_controlled_action(
        db=db,
        action_name="monitoring.reconcile",
        params={"include_git": include_git},
    )
    return result


@router.get("/monitoring/snapshots")
def list_monitoring_snapshots(
    limit: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """ADR-019: Retrieve rolling host & resource telemetry snapshots."""
    snaps = (
        db.query(MonitoringSnapshot)
        .order_by(MonitoringSnapshot.captured_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": s.id,
            "resource_id": s.resource_id,
            "cpu_percent": s.cpu_percent,
            "memory_mb": s.memory_mb,
            "custom_metrics": s.custom_metrics or {},
            "captured_at": s.captured_at.isoformat(),
        }
        for s in reversed(snaps)
    ]


@router.get("/backups")
def get_backups_list() -> list[dict[str, Any]]:
    """ADR-039: List all local SQLite WAL backups and their integrity verification metadata."""
    return list_backups()


@router.post("/backup")
def create_local_backup(db: Session = Depends(get_db)) -> dict[str, Any]:
    """ADR-039: Create a WAL-safe SQLite backup with SHA-256 checksum & PRAGMA integrity_check."""
    manifest = create_verified_backup(reason="User-initiated SQLite WAL backup")
    execute_controlled_action(
        db=db,
        action_name="system.backup",
        params={
            "backup_file": manifest["filename"],
            "sha256": manifest["sha256"],
            "verified": manifest["verified"],
        },
    )
    return {
        "status": "SUCCEEDED",
        "backup_file": manifest["filename"],
        "size_kb": manifest["size_kb"],
        "sha256": manifest["sha256"],
        "verified": manifest["verified"],
        "sqlite_integrity": manifest["sqlite_integrity"],
        "verified_counts": manifest["verified_counts"],
    }


@router.post("/backups/{filename}/verify")
def verify_existing_backup(filename: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """ADR-039: Execute recovery verification test (SHA-256 + PRAGMA integrity_check) on a backup."""
    target = (settings.backup_dir / filename).resolve()
    if target.parent != settings.backup_dir.resolve() or not target.exists():
        raise HTTPException(status_code=404, detail="Backup file not found")
    result = verify_backup_file(target)
    execute_controlled_action(
        db=db,
        action_name="system.backup_verify",
        params={"filename": filename, "valid": result.get("valid")},
    )
    return result


@router.post("/backups/{filename}/restore")
def restore_backup_endpoint(
    filename: str,
    confirmed: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-039: Controlled restore from a verified backup (gated by CONFIRMED risk tier)."""
    gate = execute_controlled_action(
        db=db,
        action_name="system.restore",
        params={"filename": filename},
        confirmed=confirmed,
    )
    if gate.get("status") != "SUCCEEDED":
        return gate
    try:
        res = restore_verified_backup(filename)
        return {**gate, **res}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/search")
def global_unified_search(
    q: str = Query(..., min_length=1),
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-046 & ADR-004: Hybrid Unified Search across Resources, Alerts, Events, and Sessions."""
    like_q = f"%{q}%"
    ws_rids = workspace_resource_ids(db, workspace_id) if workspace_id else set()

    res_q = db.query(Resource).filter(
        Resource.canonical_name.ilike(like_q) | Resource.physical_path.ilike(like_q)
    )
    if workspace_id:
        res_q = res_q.join(WorkspaceResource, WorkspaceResource.resource_id == Resource.id).filter(
            WorkspaceResource.workspace_id == workspace_id
        )
    matched_resources = res_q.limit(15).all()

    alert_q = db.query(Alert).filter(Alert.title.ilike(like_q) | Alert.message.ilike(like_q))
    if workspace_id:
        if ws_rids:
            alert_q = alert_q.filter((Alert.workspace_id == workspace_id) | Alert.resource_id.in_(ws_rids))
        else:
            alert_q = alert_q.filter(Alert.workspace_id == workspace_id)
    matched_alerts = alert_q.order_by(Alert.last_triggered_at.desc()).limit(10).all()

    ev_q = db.query(HistoricalEvent).filter(HistoricalEvent.summary.ilike(like_q))
    if workspace_id:
        if ws_rids:
            ev_q = ev_q.filter((HistoricalEvent.workspace_id == workspace_id) | HistoricalEvent.resource_id.in_(ws_rids))
        else:
            ev_q = ev_q.filter(HistoricalEvent.workspace_id == workspace_id)
    matched_events = ev_q.order_by(HistoricalEvent.occurred_at.desc()).limit(10).all()

    sess_q = db.query(EngineeringSession).filter(
        EngineeringSession.title.ilike(like_q) | EngineeringSession.session_code.ilike(like_q)
    )
    if workspace_id:
        sess_q = sess_q.filter(EngineeringSession.workspace_id == workspace_id)
    matched_sessions = sess_q.limit(5).all()

    return {
        "query": q,
        "resources": [
            {
                "id": r.id,
                "canonical_name": r.canonical_name,
                "resource_type": r.resource_type,
                "registry_status": r.registry_status,
                "physical_path": r.physical_path,
            }
            for r in matched_resources
        ],
        "alerts": [
            {
                "id": a.id,
                "resource_id": a.resource_id,
                "severity": a.severity,
                "lifecycle_status": a.lifecycle_status,
                "title": a.title,
            }
            for a in matched_alerts
        ],
        "events": [
            {
                "id": e.id,
                "event_type": e.event_type,
                "summary": e.summary,
                "occurred_at": e.occurred_at.isoformat(),
            }
            for e in matched_events
        ],
        "sessions": [
            {
                "id": s.id,
                "session_code": s.session_code,
                "title": s.title,
                "status": s.status,
            }
            for s in matched_sessions
        ],
    }


@router.get("/stream/events")
async def stream_realtime_events() -> StreamingResponse:
    """
    ADR-047: Server-Sent Events (SSE) real-time telemetry and event stream.
    Emits lightweight heartbeat + host resource & alert counts every 10s.
    """
    async def _event_generator():
        while True:
            try:
                host = inspect_host_resources("C:\\")
                sched = get_scheduler_telemetry()
                with SessionLocal() as db:
                    open_alerts = (
                        db.query(func.count(Alert.id)).filter(Alert.lifecycle_status == "OPEN").scalar() or 0
                    )
                    latest_event = (
                        db.query(HistoricalEvent)
                        .order_by(HistoricalEvent.occurred_at.desc())
                        .first()
                    )
                    payload = {
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "cpu_percent": host["cpu"]["percent"],
                        "memory_percent": host["memory"]["percent"],
                        "available_gb": host["memory"]["available_gb"],
                        "open_alerts": open_alerts,
                        "scheduler_cycles": sched.get("cycles_completed", 0),
                        "latest_event": (
                            {
                                "id": latest_event.id,
                                "summary": latest_event.summary,
                                "occurred_at": latest_event.occurred_at.isoformat(),
                            }
                            if latest_event
                            else None
                        ),
                    }
                yield f"data: {json.dumps(payload)}\n\n"
            except asyncio.CancelledError:
                break
            except Exception:
                pass
            await asyncio.sleep(10.0)

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
