"""Alerts lifecycle, investigation notes and audit logs."""

from datetime import datetime, timezone
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models import (
    Alert,
    AuditLog,
    HistoricalEvent,
    Resource,
    ResourceCurrentState,
    WorkspaceResource,
)
from app.db.session import get_db
from app.domains.actions.orchestrator import execute_controlled_action
from app.domains.graph.impact import analyze_resource_impact
from app.domains.runtime.manager import (
    generate_service_crash_triage,
)


from app.api.v1.schemas import (
    AlertNoteRequest,
    AlertUpdateRequest,
)
from app.api.v1.routes.overview import (
    serialize_resource,
)
from app.api.v1.routes.workspaces import (
    workspace_resource_ids,
)

router = APIRouter()

@router.get("/alerts")
def list_alerts(
    status: str | None = Query(default=None),
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """ADR-020 & ADR-004: Centralized Alert Inbox with optional workspace filter."""
    q = db.query(Alert)
    if status:
        q = q.filter(Alert.lifecycle_status == status)
    if workspace_id:
        ws_rids = workspace_resource_ids(db, workspace_id)
        if ws_rids:
            q = q.filter((Alert.workspace_id == workspace_id) | Alert.resource_id.in_(ws_rids))
        else:
            q = q.filter(Alert.workspace_id == workspace_id)
    alerts = q.order_by(Alert.last_triggered_at.desc()).limit(50).all()
    return [
        {
            "id": a.id,
            "workspace_id": a.workspace_id,
            "resource_id": a.resource_id,
            "rule_code": a.rule_code,
            "severity": a.severity,
            "lifecycle_status": a.lifecycle_status,
            "occurrence_count": a.occurrence_count,
            "title": a.title,
            "message": a.message,
            "first_triggered_at": a.first_triggered_at.isoformat(),
            "last_triggered_at": a.last_triggered_at.isoformat(),
        }
        for a in alerts
    ]


ALLOWED_ALERT_TRANSITIONS: dict[str, set[str]] = {
    "OPEN": {"ACKNOWLEDGED", "SUPPRESSED", "RESOLVED"},
    "ACKNOWLEDGED": {"RESOLVED", "SUPPRESSED", "OPEN"},
    "SUPPRESSED": {"OPEN", "RESOLVED", "ACKNOWLEDGED"},
    "RESOLVED": {"OPEN"},
}


@router.patch("/alerts/{alert_id}")
def update_alert_lifecycle(
    alert_id: str,
    req: AlertUpdateRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-020 & ADR-052 Foundation: Validate & update alert lifecycle with resolution note & audit log."""
    if req.lifecycle_status not in ("OPEN", "ACKNOWLEDGED", "SUPPRESSED", "RESOLVED"):
        raise HTTPException(status_code=400, detail="Invalid alert lifecycle_status")
    alert = db.query(Alert).filter(Alert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    prev_status = alert.lifecycle_status
    clean_note = req.note.strip() if req.note else None

    if req.lifecycle_status == prev_status:
        if not clean_note:
            return {
                "id": alert.id,
                "lifecycle_status": alert.lifecycle_status,
                "resolved_at": alert.resolved_at.isoformat() if alert.resolved_at else None,
                "unchanged": True,
            }
        # Record note without generating a redundant status-change event
        ev = HistoricalEvent(
            resource_id=alert.resource_id,
            workspace_id=alert.workspace_id,
            event_type="ALERT_INVESTIGATION_NOTE",
            severity=alert.severity,
            summary=f"[{alert.rule_code}] Investigation note: {clean_note[:240]}",
            payload={
                "alert_id": alert.id,
                "actor": "local_engineer",
                "rule_code": alert.rule_code,
                "note": clean_note,
            },
            occurred_at=datetime.now(timezone.utc),
        )
        db.add(ev)
        db.commit()
        execute_controlled_action(
            db=db,
            action_name="alert.add_note",
            workspace_id=alert.workspace_id,
            resource_id=alert.resource_id,
            params={"alert_id": alert.id, "note_length": len(clean_note)},
            record_historical_event=False,
        )
        return {
            "id": alert.id,
            "lifecycle_status": alert.lifecycle_status,
            "resolved_at": alert.resolved_at.isoformat() if alert.resolved_at else None,
            "unchanged": True,
        }

    if req.lifecycle_status not in ALLOWED_ALERT_TRANSITIONS.get(prev_status, set()):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid alert transition {prev_status} -> {req.lifecycle_status}; reopen to OPEN first.",
        )

    alert.lifecycle_status = req.lifecycle_status
    if req.lifecycle_status == "RESOLVED":
        alert.resolved_at = datetime.now(timezone.utc)
    elif req.lifecycle_status == "OPEN":
        alert.resolved_at = None

    summary = f"Alert '{alert.title}' transitioned {prev_status} -> {req.lifecycle_status}"
    if clean_note:
        summary += f" · Note: {clean_note[:180]}"

    db.add(
        HistoricalEvent(
            resource_id=alert.resource_id,
            workspace_id=alert.workspace_id,
            event_type="ALERT_STATUS_CHANGED",
            severity=alert.severity,
            summary=summary[:400],
            payload={
                "alert_id": alert.id,
                "actor": "local_engineer",
                "rule_code": alert.rule_code,
                "previous_status": prev_status,
                "new_status": req.lifecycle_status,
                "note": clean_note,
            },
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.commit()

    action_name = "alert.resolve" if req.lifecycle_status == "RESOLVED" else "alert.acknowledge"
    execute_controlled_action(
        db=db,
        action_name=action_name,
        workspace_id=alert.workspace_id,
        resource_id=alert.resource_id,
        params={
            "alert_id": alert.id,
            "previous_status": prev_status,
            "status": req.lifecycle_status,
            "note": clean_note,
        },
        record_historical_event=False,
    )
    return {
        "id": alert.id,
        "lifecycle_status": alert.lifecycle_status,
        "resolved_at": alert.resolved_at.isoformat() if alert.resolved_at else None,
    }


@router.get("/alerts/{alert_id}/investigation")
def get_alert_investigation(
    alert_id: str,
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    ADR-052 Foundation & ADR-019: Consolidated local investigation context for an alert
    using existing Alert, Resource, Impact, Triage, and HistoricalEvent entities (0 new tables).
    Filters timeline strictly to the requested alert_id and enforces optional workspace isolation.
    """
    alert = db.query(Alert).filter(Alert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    if workspace_id:
        ws_rids = workspace_resource_ids(db, workspace_id)
        in_ws = (alert.workspace_id == workspace_id) or (alert.resource_id is not None and alert.resource_id in ws_rids)
        if not in_ws:
            raise HTTPException(status_code=404, detail="Alert not found in active workspace")

    res_info: dict[str, Any] | None = None
    impact_info: dict[str, Any] | None = None
    triage_info: dict[str, Any] | None = None
    if alert.resource_id:
        res = db.query(Resource).filter(Resource.id == alert.resource_id).first()
        if res:
            st = db.query(ResourceCurrentState).filter(ResourceCurrentState.resource_id == res.id).first()
            assocs = db.query(WorkspaceResource).filter(WorkspaceResource.resource_id == res.id).all()
            res_info = serialize_resource(res, st, assocs)
            imp = analyze_resource_impact(db, res.id)
            if imp.get("found"):
                impact_info = imp.get("impact_summary")
            if res.resource_type == "SERVICE":
                try:
                    triage_info = generate_service_crash_triage(db, res.id)
                except Exception:
                    triage_info = None

    ev_rows = (
        db.query(HistoricalEvent)
        .filter(
            HistoricalEvent.event_type.in_(["ALERT_INVESTIGATION_NOTE", "ALERT_STATUS_CHANGED"]),
            func.json_extract(HistoricalEvent.payload, "$.alert_id") == alert.id,
        )
        .order_by(HistoricalEvent.occurred_at.desc())
        .limit(25)
        .all()
    )

    timeline = []
    for ev in ev_rows:
        p = ev.payload or {}
        if p.get("alert_id") != alert.id:
            continue
        timeline.append(
            {
                "id": ev.id,
                "event_type": ev.event_type,
                "severity": ev.severity,
                "summary": ev.summary,
                "note": p.get("note"),
                "alert_id": p.get("alert_id"),
                "resource_id": ev.resource_id,
                "actor": p.get("actor", "local_engineer"),
                "occurred_at": ev.occurred_at.isoformat(),
            }
        )
        if len(timeline) >= 25:
            break

    return {
        "alert": {
            "id": alert.id,
            "workspace_id": alert.workspace_id,
            "resource_id": alert.resource_id,
            "rule_code": alert.rule_code,
            "severity": alert.severity,
            "lifecycle_status": alert.lifecycle_status,
            "occurrence_count": alert.occurrence_count,
            "title": alert.title,
            "message": alert.message,
            "first_triggered_at": alert.first_triggered_at.isoformat(),
            "last_triggered_at": alert.last_triggered_at.isoformat(),
            "resolved_at": alert.resolved_at.isoformat() if alert.resolved_at else None,
        },
        "resource": res_info,
        "impact_summary": impact_info,
        "triage": triage_info,
        "timeline": timeline,
    }


@router.post("/alerts/{alert_id}/notes")
def add_alert_investigation_note(
    alert_id: str,
    req: AlertNoteRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-052 Foundation & ADR-019: Append a local investigation note as a HistoricalEvent."""
    clean_note = req.note.strip()
    if not clean_note:
        raise HTTPException(status_code=400, detail="Investigation note cannot be empty")
    alert = db.query(Alert).filter(Alert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    ev = HistoricalEvent(
        resource_id=alert.resource_id,
        workspace_id=alert.workspace_id,
        event_type="ALERT_INVESTIGATION_NOTE",
        severity=alert.severity,
        summary=f"[{alert.rule_code}] Investigation note: {clean_note[:240]}",
        payload={
            "alert_id": alert.id,
            "actor": "local_engineer",
            "rule_code": alert.rule_code,
            "note": clean_note,
        },
        occurred_at=datetime.now(timezone.utc),
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)

    execute_controlled_action(
        db=db,
        action_name="alert.add_note",
        workspace_id=alert.workspace_id,
        resource_id=alert.resource_id,
        params={"alert_id": alert.id, "note_length": len(clean_note)},
        record_historical_event=False,
    )
    return {
        "id": ev.id,
        "event_type": ev.event_type,
        "alert_id": alert.id,
        "resource_id": alert.resource_id,
        "actor": "local_engineer",
        "note": clean_note,
        "summary": ev.summary,
        "occurred_at": ev.occurred_at.isoformat(),
    }


@router.get("/audit-logs")
def list_audit_logs(
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """ADR-044 & ADR-004: Immutable Action & Security Audit Trail."""
    q = db.query(AuditLog)
    if workspace_id:
        ws_rids = workspace_resource_ids(db, workspace_id)
        if ws_rids:
            q = q.filter((AuditLog.workspace_id == workspace_id) | AuditLog.resource_id.in_(ws_rids))
        else:
            q = q.filter(AuditLog.workspace_id == workspace_id)
    logs = q.order_by(AuditLog.executed_at.desc()).limit(100).all()
    return [
        {
            "id": log.id,
            "workspace_id": log.workspace_id,
            "resource_id": log.resource_id,
            "actor": log.actor,
            "action_name": log.action_name,
            "risk_level": log.risk_level,
            "execution_status": log.execution_status,
            "sanitized_params": log.sanitized_params,
            "outcome_summary": log.outcome_summary,
            "duration_ms": log.duration_ms,
            "executed_at": log.executed_at.isoformat(),
        }
        for log in logs
    ]
