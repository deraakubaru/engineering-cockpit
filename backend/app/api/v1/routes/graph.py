"""Relationship graph and cross-repo impact."""

from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.models import (
    Resource,
    ResourceCurrentState,
    ResourceRelationship,
    WorkspaceResource,
)
from app.db.session import get_db
from app.domains.graph.impact import analyze_resource_impact


router = APIRouter()

@router.get("/graph")
def get_global_relationship_graph(
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-015: Full Relationship Graph nodes & directed edges for impact analysis."""
    q = db.query(Resource)
    if workspace_id:
        q = q.join(WorkspaceResource, WorkspaceResource.resource_id == Resource.id).filter(
            WorkspaceResource.workspace_id == workspace_id
        )
    resources = q.all()
    res_ids = {r.id for r in resources}
    states = {s.resource_id: s for s in db.query(ResourceCurrentState).all()}

    edges = (
        db.query(ResourceRelationship)
        .filter(
            ResourceRelationship.source_resource_id.in_(res_ids)
            | ResourceRelationship.target_resource_id.in_(res_ids)
        )
        .all()
        if res_ids
        else []
    )

    return {
        "nodes": [
            {
                "id": r.id,
                "name": r.canonical_name,
                "type": r.resource_type,
                "registry_status": r.registry_status,
                "health_status": states[r.id].health_status if r.id in states else "UNKNOWN",
            }
            for r in resources
        ],
        "edges": [
            {
                "id": e.id,
                "source": e.source_resource_id,
                "target": e.target_resource_id,
                "relationship_type": e.relationship_type,
            }
            for e in edges
        ],
    }


@router.get("/graph/impact/{resource_id}")
def get_resource_cross_repo_impact(
    resource_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    ADR-015: Cross-Repository Impact Analysis & Transitive Blast Radius.
    Maps how changes or failures in a resource affect upstream/downstream services, repos, and databases.
    """
    result = analyze_resource_impact(db, resource_id)
    if not result.get("found"):
        raise HTTPException(status_code=404, detail="Resource not found")
    return result
