"""
Resource Relationship Graph & Cross-Repository Impact Analysis Engine.
Aligned with ADR-015 (Resource Relationship Model & Impact Analysis).
"""
from collections import deque
from typing import Any
from sqlalchemy.orm import Session

from app.db.models import Alert, Resource, ResourceCurrentState, ResourceRelationship


def analyze_resource_impact(db: Session, resource_id: str) -> dict[str, Any]:
    """
    ADR-015: Compute upstream dependents (who is impacted if this resource changes or fails)
    and downstream dependencies (what this resource relies on), including transitive blast radius,
    dirty worktree correlation, and open alert correlation.
    """
    target = db.query(Resource).filter(Resource.id == resource_id).first()
    if not target:
        return {"found": False, "error": "Resource not found"}

    all_resources = {r.id: r for r in db.query(Resource).all()}
    all_states = {s.resource_id: s for s in db.query(ResourceCurrentState).all()}
    open_alerts_by_res: dict[str, int] = {}
    for al in db.query(Alert).filter(Alert.lifecycle_status == "OPEN").all():
        if al.resource_id:
            open_alerts_by_res[al.resource_id] = open_alerts_by_res.get(al.resource_id, 0) + 1

    all_edges = db.query(ResourceRelationship).all()

    # Build adjacency lists:
    # - outgoing_map[u]: resources v where u -> v (e.g. u DEPENDS_ON v, u PRODUCES v)
    # - impacted_by_map[v]: resources u that depend on or are produced by v
    outgoing_map: dict[str, list[dict[str, str]]] = {}
    impacted_by_map: dict[str, list[dict[str, str]]] = {}

    for e in all_edges:
        outgoing_map.setdefault(e.source_resource_id, []).append(
            {"id": e.target_resource_id, "rel": e.relationship_type}
        )
        # If A DEPENDS_ON B, then a change/failure in B impacts A.
        # If Repo A PRODUCES Service B, then a change in Repo A impacts Service B.
        if e.relationship_type in ("DEPENDS_ON", "DEPLOYED_TO"):
            impacted_by_map.setdefault(e.target_resource_id, []).append(
                {"id": e.source_resource_id, "rel": f"IMPACTS ({e.relationship_type})"}
            )
        elif e.relationship_type == "PRODUCES":
            impacted_by_map.setdefault(e.source_resource_id, []).append(
                {"id": e.target_resource_id, "rel": "PRODUCES"}
            )

    def _format_node(rid: str, hop: int, via_rel: str) -> dict[str, Any]:
        r = all_resources.get(rid)
        st = all_states.get(rid)
        summary = (st.state_summary if st else {}) or {}
        return {
            "id": rid,
            "canonical_name": r.canonical_name if r else rid,
            "resource_type": r.resource_type if r else "UNKNOWN",
            "health_status": st.health_status if st else "UNKNOWN",
            "is_dirty": bool(summary.get("is_dirty")),
            "branch": summary.get("branch"),
            "active_port": st.active_port if st else None,
            "open_alerts": open_alerts_by_res.get(rid, 0),
            "hop_distance": hop,
            "relationship": via_rel,
        }

    # BFS for Transitive Blast Radius (who is impacted if `resource_id` changes/breaks)
    visited_impact: set[str] = {resource_id}
    queue_impact: deque[tuple[str, int, str]] = deque()
    for nxt in impacted_by_map.get(resource_id, []):
        if nxt["id"] not in visited_impact:
            visited_impact.add(nxt["id"])
            queue_impact.append((nxt["id"], 1, nxt["rel"]))

    blast_radius_nodes: list[dict[str, Any]] = []
    while queue_impact:
        curr_id, hop, rel = queue_impact.popleft()
        if curr_id in all_resources:
            blast_radius_nodes.append(_format_node(curr_id, hop, rel))
        if hop < 4:
            for nxt in impacted_by_map.get(curr_id, []):
                if nxt["id"] not in visited_impact:
                    visited_impact.add(nxt["id"])
                    queue_impact.append((nxt["id"], hop + 1, nxt["rel"]))

    # Direct upstream & downstream edges for immediate inspection
    direct_outgoing = [
        _format_node(item["id"], 1, item["rel"])
        for item in outgoing_map.get(resource_id, [])
        if item["id"] in all_resources
    ]
    direct_incoming = [
        _format_node(e.source_resource_id, 1, e.relationship_type)
        for e in all_edges
        if e.target_resource_id == resource_id and e.source_resource_id in all_resources
    ]

    dirty_in_radius = [n for n in blast_radius_nodes if n["is_dirty"]]
    impacted_repos = [n for n in blast_radius_nodes if n["resource_type"] == "REPOSITORY"]
    impacted_services = [n for n in blast_radius_nodes if n["resource_type"] == "SERVICE"]

    risk_tier = "LOW"
    if len(blast_radius_nodes) >= 5 or any(n["open_alerts"] > 0 for n in blast_radius_nodes):
        risk_tier = "HIGH"
    elif len(blast_radius_nodes) >= 2 or dirty_in_radius:
        risk_tier = "MEDIUM"

    return {
        "found": True,
        "focal_resource": _format_node(resource_id, 0, "SELF"),
        "impact_summary": {
            "blast_radius_total": len(blast_radius_nodes),
            "impacted_repositories_count": len(impacted_repos),
            "impacted_services_count": len(impacted_services),
            "dirty_repositories_in_radius": len(dirty_in_radius),
            "cross_repo_risk_level": risk_tier,
        },
        "blast_radius": blast_radius_nodes,
        "direct_outgoing": direct_outgoing,
        "direct_incoming": direct_incoming,
    }

