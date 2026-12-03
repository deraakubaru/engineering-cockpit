"""Context summary and engineering overview."""

from typing import Any
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.adapters.host_adapter import inspect_host_resources, inspect_listening_ports
from app.adapters.process_adapter import detect_toolchains
from app.db.models import (
    Alert,
    HistoricalEvent,
    Resource,
    ResourceCurrentState,
    Workspace,
    WorkspaceResource,
)
from app.db.session import get_db


from app.api.v1.routes.workspaces import (
    workspace_resource_ids,
)

router = APIRouter()

def serialize_resource(
    res: Resource,
    cur_state: ResourceCurrentState | None,
    associations: list[WorkspaceResource],
) -> dict[str, Any]:
    return {
        "id": res.id,
        "resource_type": res.resource_type,
        "canonical_name": res.canonical_name,
        "fingerprint": res.fingerprint,
        "physical_path": res.physical_path,
        "registry_status": res.registry_status,
        "metadata": res.metadata_json or {},
        "health_status": cur_state.health_status if cur_state else "UNKNOWN",
        "ownership_mode": cur_state.ownership_mode if cur_state else "UNMANAGED",
        "active_pid": cur_state.active_pid if cur_state else None,
        "active_port": cur_state.active_port if cur_state else None,
        "state_summary": (cur_state.state_summary or {}) if cur_state else {},
        "last_checked_at": cur_state.last_checked_at.isoformat() if cur_state and cur_state.last_checked_at else None,
        "associations": [
            {"workspace_id": a.workspace_id, "association_type": a.association_type}
            for a in associations
        ],
        "updated_at": res.updated_at.isoformat() if res.updated_at else None,
    }


@router.get("/context")
def get_context_summary(
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-002 & ADR-004: Dual Context (Global vs Workspace-filtered) metadata."""
    # Exclude ARCHIVED workspaces from active context switcher (GET /workspaces returns all for restore)
    workspaces = (
        db.query(Workspace)
        .filter(Workspace.lifecycle_status != "ARCHIVED")
        .order_by(Workspace.created_at.asc())
        .all()
    )

    if workspace_id:
        ws_rids = workspace_resource_ids(db, workspace_id)
        total_resources = len(ws_rids)
        candidate_count = (
            db.query(func.count(Resource.id))
            .filter(Resource.id.in_(ws_rids), Resource.registry_status == "CANDIDATE")
            .scalar()
            or 0
            if ws_rids
            else 0
        )
        alert_q = db.query(func.count(Alert.id)).filter(Alert.lifecycle_status == "OPEN")
        if ws_rids:
            alert_q = alert_q.filter((Alert.workspace_id == workspace_id) | Alert.resource_id.in_(ws_rids))
        else:
            alert_q = alert_q.filter(Alert.workspace_id == workspace_id)
        open_alerts = alert_q.scalar() or 0
    else:
        open_alerts = db.query(func.count(Alert.id)).filter(Alert.lifecycle_status == "OPEN").scalar() or 0
        total_resources = db.query(func.count(Resource.id)).scalar() or 0
        candidate_count = (
            db.query(func.count(Resource.id)).filter(Resource.registry_status == "CANDIDATE").scalar() or 0
        )

    return {
        "active_context": "WORKSPACE" if workspace_id else "GLOBAL",
        "active_workspace_id": workspace_id,
        "workspaces": [
            {
                "id": w.id,
                "slug": w.slug,
                "name": w.name,
                "description": w.description,
                "lifecycle_status": w.lifecycle_status,
                "root_paths": w.root_paths,
            }
            for w in workspaces
        ],
        "counts": {
            "total_resources": total_resources,
            "candidate_resources": candidate_count,
            "open_alerts": open_alerts,
        },
    }


@router.get("/overview")
def get_engineering_overview(db: Session = Depends(get_db)) -> dict[str, Any]:
    """
    ADR-001, ADR-002 & ADR-026: Hybrid Home Experience.
    Always global per ADR-002 rule ('Overview selalu global').
    """
    host = inspect_host_resources("C:\\")
    ports = inspect_listening_ports()
    toolchains = detect_toolchains()

    resources = db.query(Resource).all()
    states = {s.resource_id: s for s in db.query(ResourceCurrentState).all()}
    assocs = db.query(WorkspaceResource).all()
    assoc_map: dict[str, list[WorkspaceResource]] = {}
    for a in assocs:
        assoc_map.setdefault(a.resource_id, []).append(a)

    repos = [r for r in resources if r.resource_type == "REPOSITORY"]
    services = [r for r in resources if r.resource_type == "SERVICE"]
    dirty_repos = []
    healthy_repos = 0

    for r in repos:
        st = states.get(r.id)
        summary = st.state_summary if st else {}
        if summary.get("is_dirty"):
            dirty_repos.append(serialize_resource(r, st, assoc_map.get(r.id, [])))
        else:
            healthy_repos += 1

    running_services = [
        serialize_resource(s, states.get(s.id), assoc_map.get(s.id, []))
        for s in services
        if states.get(s.id) and states[s.id].health_status == "HEALTHY"
    ]

    total_open_alerts = (
        db.query(func.count(Alert.id)).filter(Alert.lifecycle_status == "OPEN").scalar() or 0
    )
    open_alerts = (
        db.query(Alert)
        .filter(Alert.lifecycle_status == "OPEN")
        .order_by(Alert.last_triggered_at.desc())
        .limit(10)
        .all()
    )
    recent_events = (
        db.query(HistoricalEvent)
        .order_by(HistoricalEvent.occurred_at.desc())
        .limit(12)
        .all()
    )

    return {
        "workspace_health": "WARNING" if dirty_repos or total_open_alerts else "HEALTHY",
        "counts": {
            "total_resources": len(resources),
            "total_repositories": len(repos),
            "healthy_repositories": healthy_repos,
            "dirty_repositories": len(dirty_repos),
            "total_services": len(services),
            "running_services": len(running_services),
            "open_alerts": total_open_alerts,
            "listening_dev_ports": len(ports),
        },
        "host_resources": host,
        "listening_ports": ports,
        "toolchains": toolchains,
        "attention_repositories": dirty_repos[:10],
        "running_services": running_services,
        "open_alerts": [
            {
                "id": a.id,
                "resource_id": a.resource_id,
                "rule_code": a.rule_code,
                "severity": a.severity,
                "lifecycle_status": a.lifecycle_status,
                "title": a.title,
                "message": a.message,
                "occurrence_count": a.occurrence_count,
                "last_triggered_at": a.last_triggered_at.isoformat(),
            }
            for a in open_alerts
        ],
        "recent_events": [
            {
                "id": e.id,
                "event_type": e.event_type,
                "severity": e.severity,
                "summary": e.summary,
                "occurred_at": e.occurred_at.isoformat(),
            }
            for e in recent_events
        ],
    }
