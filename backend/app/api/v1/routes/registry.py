"""Global resource registry layers and candidate confirmation."""

from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.models import (
    Resource,
    ResourceCurrentState,
    WorkspaceResource,
)
from app.db.session import get_db
from app.domains.actions.orchestrator import execute_controlled_action


from app.api.v1.routes.overview import (
    serialize_resource,
)

router = APIRouter()

@router.get("/registry/summary")
def get_registry_layer1_summary(
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-011 & ADR-012 Layer 1 — Unified Overview for Resource Registry."""
    query = db.query(Resource)
    if workspace_id:
        query = query.join(WorkspaceResource, WorkspaceResource.resource_id == Resource.id).filter(
            WorkspaceResource.workspace_id == workspace_id
        )
    resources = query.all()

    by_type: dict[str, int] = {}
    by_status: dict[str, int] = {
        "REGISTERED": 0,
        "CANDIDATE": 0,
        "CHANGED": 0,
        "UNAVAILABLE": 0,
        "ARCHIVED": 0,
    }
    for r in resources:
        by_type[r.resource_type] = by_type.get(r.resource_type, 0) + 1
        by_status[r.registry_status] = by_status.get(r.registry_status, 0) + 1

    return {
        "total_resources": len(resources),
        "by_type": by_type,
        "by_status": by_status,
    }


@router.get("/registry/resources")
def list_registry_layer2_resources(
    workspace_id: str | None = Query(default=None),
    category: str | None = Query(default=None),
    registry_status: str | None = Query(default=None),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """ADR-011 & ADR-012 Layer 2 — Category-Based Resource Registry Table."""
    query = db.query(Resource)
    if workspace_id:
        query = query.join(WorkspaceResource, WorkspaceResource.resource_id == Resource.id).filter(
            WorkspaceResource.workspace_id == workspace_id
        )
    if category and category != "ALL":
        query = query.filter(Resource.resource_type == category)
    if registry_status:
        query = query.filter(Resource.registry_status == registry_status)
    if search:
        like_q = f"%{search}%"
        query = query.filter(Resource.canonical_name.ilike(like_q))

    resources = query.order_by(Resource.resource_type.asc(), Resource.canonical_name.asc()).all()
    states = {s.resource_id: s for s in db.query(ResourceCurrentState).all()}
    assocs = db.query(WorkspaceResource).all()
    assoc_map: dict[str, list[WorkspaceResource]] = {}
    for a in assocs:
        assoc_map.setdefault(a.resource_id, []).append(a)

    return [serialize_resource(r, states.get(r.id), assoc_map.get(r.id, [])) for r in resources]


@router.post("/registry/candidates/{resource_id}/confirm")
def confirm_candidate_resource(resource_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """ADR-010 & ADR-016: Review & Confirm Candidate Resource into REGISTERED status."""
    res = db.query(Resource).filter(Resource.id == resource_id).first()
    if not res:
        raise HTTPException(status_code=404, detail="Resource not found")
    return execute_controlled_action(
        db=db,
        action_name="registry.confirm_candidate",
        resource_id=res.id,
        params={"canonical_name": res.canonical_name},
    )


@router.post("/registry/candidates/confirm-all")
def confirm_all_candidates(
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Batch-approve all pending CANDIDATE resources after user review."""
    query = db.query(Resource).filter(Resource.registry_status.in_(["CANDIDATE", "CHANGED"]))
    if workspace_id:
        query = query.join(WorkspaceResource, WorkspaceResource.resource_id == Resource.id).filter(
            WorkspaceResource.workspace_id == workspace_id
        )
    candidates = query.all()
    for c in candidates:
        c.registry_status = "REGISTERED"
    db.commit()
    return {"confirmed_count": len(candidates)}
