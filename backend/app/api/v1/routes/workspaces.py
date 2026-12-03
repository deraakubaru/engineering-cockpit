"""Workspace CRUD, membership and scans (ADR-005, ADR-016)."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.workspace_scope import resolve_workspace_resource_ids
from app.db.models import (
    Alert,
    Resource,
    ResourceCurrentState,
    ResourceRelationship,
    Workspace,
    WorkspaceResource,
)
from app.db.session import get_db
from app.domains.actions.orchestrator import execute_controlled_action
from app.domains.discovery.scanner import _ensure_relationship, preview_scan_workspace_roots, scan_workspace_roots


from app.api.v1.schemas import (
    WorkspaceCreateRequest,
    WorkspacePreviewScanRequest,
    WorkspaceResourceAssignRequest,
    WorkspaceUpdateRequest,
)

router = APIRouter()

def workspace_resource_ids(db: Session, workspace_id: str | None) -> set[str]:
    """Return resource IDs linked to a workspace via central workspace_scope authority."""
    return resolve_workspace_resource_ids(db, workspace_id)


def _serialize_workspace_row(db: Session, w: Workspace) -> dict[str, Any]:
    res_count = (
        db.query(func.count(WorkspaceResource.id))
        .filter(WorkspaceResource.workspace_id == w.id)
        .scalar()
        or 0
    )
    cand_count = (
        db.query(func.count(WorkspaceResource.id))
        .join(Resource, Resource.id == WorkspaceResource.resource_id)
        .filter(
            WorkspaceResource.workspace_id == w.id,
            Resource.registry_status.in_(["CANDIDATE", "CHANGED"]),
        )
        .scalar()
        or 0
    )
    return {
        "id": w.id,
        "slug": w.slug,
        "name": w.name,
        "description": w.description,
        "lifecycle_status": w.lifecycle_status,
        "root_paths": w.root_paths,
        "resource_count": res_count,
        "candidate_count": cand_count,
        "created_at": w.created_at.isoformat(),
    }


@router.get("/workspaces")
def list_workspaces(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """ADR-005 & ADR-007: List all engineering workspaces with member & candidate counts."""
    workspaces = db.query(Workspace).order_by(Workspace.created_at.asc()).all()
    return [_serialize_workspace_row(db, w) for w in workspaces]


@router.post("/workspaces/preview-scan")
def preview_workspace_scan(
    req: WorkspacePreviewScanRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-005 & ADR-016: Dry-run read-only scan across root paths for guided setup wizard."""
    return preview_scan_workspace_roots(db, req.root_paths)


def _is_unc_path(raw: str) -> bool:
    return raw.startswith(("\\\\", "//"))


def _validate_new_member_path(raw: str | None, root_paths: list[str]) -> str:
    """Reject member paths the runtime could later execute code from outside the workspace.

    UNC shares are refused outright (they also leak NTLM credentials on access), and when
    the workspace declares root paths, the member must resolve inside one of them.
    """
    if not raw:
        return ""
    candidate = raw.strip()
    if _is_unc_path(candidate):
        raise HTTPException(status_code=400, detail=f"UNC/network paths are not allowed: {candidate}")
    p = Path(candidate)
    if not p.is_absolute():
        raise HTTPException(status_code=400, detail=f"Member physical_path must be absolute: {candidate}")
    if root_paths:
        resolved = p.resolve(strict=False)
        for root in root_paths:
            try:
                resolved.relative_to(Path(root).resolve(strict=False))
                return candidate
            except ValueError:
                continue
        raise HTTPException(
            status_code=400,
            detail=f"Member physical_path is outside the workspace root paths: {candidate}",
        )
    return candidate


@router.post("/workspaces")
def create_workspace(req: WorkspaceCreateRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """ADR-005 & ADR-016: Explicitly register a new workspace with atomic membership commit."""
    clean_slug = req.slug.strip().lower()
    if not clean_slug or not req.name.strip():
        raise HTTPException(status_code=400, detail="Workspace name and slug are required")
    existing = db.query(Workspace).filter(Workspace.slug == clean_slug).first()
    if existing:
        raise HTTPException(status_code=400, detail=f"Workspace with slug '{clean_slug}' already exists")

    iso_policy = {"enforce_workspace_boundary": True, "read_only_default": True}
    if req.isolation_policy:
        iso_policy.update(req.isolation_policy)

    clean_root_paths = [p.strip() for p in req.root_paths if p.strip()]
    for rp in clean_root_paths:
        if _is_unc_path(rp):
            raise HTTPException(status_code=400, detail=f"UNC/network paths are not allowed: {rp}")

    ws = Workspace(
        name=req.name.strip(),
        slug=clean_slug,
        description=req.description.strip(),
        root_paths=clean_root_paths,
        lifecycle_status="ACTIVE",
        isolation_policy=iso_policy,
    )
    db.add(ws)
    db.flush()

    members_assigned_count = 0
    now = datetime.now(timezone.utc)
    repo_res_map: dict[str, str] = {}
    service_res_map: dict[str, str] = {}

    # Process explicit initial_members from Guided Setup Wizard
    if req.initial_members:
        for m in req.initial_members:
            assoc_type = "PRIMARY" if m.association_type == "PRIMARY" else "SHARED"
            res_id = m.resource_id

            if not res_id and (m.discovered_fingerprint or m.canonical_name):
                # Check if resource already exists by fingerprint or name
                existing_res = db.query(Resource).filter(
                    (Resource.fingerprint == m.discovered_fingerprint) |
                    (Resource.canonical_name == m.canonical_name)
                ).first()
                if existing_res:
                    res_id = existing_res.id
                else:
                    new_res = Resource(
                        canonical_name=m.canonical_name or "unnamed-resource",
                        resource_type=m.resource_type,
                        fingerprint=m.discovered_fingerprint or f"fp_{m.canonical_name}_{now.timestamp()}",
                        physical_path=_validate_new_member_path(m.physical_path, clean_root_paths),
                        registry_status="REGISTERED" if m.auto_register else "CANDIDATE",
                        metadata_json=m.metadata or {},
                        created_at=now,
                        updated_at=now,
                    )
                    db.add(new_res)
                    db.flush()
                    res_id = new_res.id

                    db.add(
                        ResourceCurrentState(
                            resource_id=res_id,
                            health_status="HEALTHY",
                            ownership_mode="UNMANAGED",
                            state_summary={"note": "Registered via Workspace Guided Setup Wizard"},
                            last_checked_at=now,
                            last_reconciled_at=now,
                        )
                    )

            if res_id:
                res_obj = db.query(Resource).filter(Resource.id == res_id).first()
                if res_obj:
                    if res_obj.resource_type == "REPOSITORY":
                        repo_res_map[res_obj.canonical_name] = res_id
                    elif res_obj.resource_type == "SERVICE":
                        service_res_map[res_obj.canonical_name] = res_id

                if assoc_type == "PRIMARY":
                    db.query(WorkspaceResource).filter(
                        WorkspaceResource.resource_id == res_id,
                        WorkspaceResource.association_type == "PRIMARY",
                    ).update({"association_type": "SHARED"})

                existing_assoc = db.query(WorkspaceResource).filter(
                    WorkspaceResource.workspace_id == ws.id,
                    WorkspaceResource.resource_id == res_id,
                ).first()
                if existing_assoc:
                    existing_assoc.association_type = assoc_type
                else:
                    db.add(
                        WorkspaceResource(
                            workspace_id=ws.id,
                            resource_id=res_id,
                            association_type=assoc_type,
                        )
                    )
                members_assigned_count += 1

        # Wire monorepo and cross-service relationships among initial members (ADR-015)
        for s_name, s_id in service_res_map.items():
            for r_name, r_id in repo_res_map.items():
                if s_name.startswith(r_name) or s_name.startswith(f"{r_name}-"):
                    _ensure_relationship(db, r_id, s_id, "PRODUCES")

        fe_svc_id = next((s_id for s_name, s_id in service_res_map.items() if "frontend" in s_name.lower()), None)
        be_svc_id = next((s_id for s_name, s_id in service_res_map.items() if "backend" in s_name.lower()), None)
        if fe_svc_id and be_svc_id:
            _ensure_relationship(db, fe_svc_id, be_svc_id, "DEPENDS_ON")

    execute_controlled_action(
        db=db,
        action_name="workspace.create",
        workspace_id=ws.id,
        params={
            "slug": ws.slug,
            "root_paths": ws.root_paths,
            "auto_register": req.auto_register,
            "link_discovered": req.link_discovered,
            "initial_members_count": members_assigned_count,
        },
    )

    scan_result = None
    if ws.root_paths:
        # If initial_members were provided, background scan stages remaining items as CANDIDATE without mutating explicit memberships
        link_new = False if req.initial_members else req.link_discovered
        auto_reg = False if req.initial_members else req.auto_register
        scan_result = scan_workspace_roots(
            db,
            ws,
            auto_register=auto_reg,
            link_new_resources=link_new,
        )

    db.commit()
    db.refresh(ws)
    return {
        "workspace": _serialize_workspace_row(db, ws),
        "scan_result": scan_result,
        "initial_members_assigned": members_assigned_count,
    }


@router.patch("/workspaces/{workspace_id}")
def update_workspace(
    workspace_id: str,
    req: WorkspaceUpdateRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-005 & ADR-007: Update workspace metadata/roots or non-destructively archive (CONFIRMED)."""
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")

    if req.lifecycle_status is not None and req.lifecycle_status not in ("DRAFT", "ACTIVE", "ARCHIVED"):
        raise HTTPException(status_code=400, detail="Invalid lifecycle_status (expected DRAFT, ACTIVE, ARCHIVED)")

    if ws.lifecycle_status == "ARCHIVED" and (req.lifecycle_status is None or req.lifecycle_status == "ARCHIVED"):
        if any(v is not None for v in (req.name, req.description, req.root_paths)):
            raise HTTPException(
                status_code=400,
                detail="Cannot edit metadata or root_paths of an ARCHIVED workspace; restore to ACTIVE first",
            )

    is_archiving = req.lifecycle_status == "ARCHIVED" and ws.lifecycle_status != "ARCHIVED"
    action_name = "workspace.archive" if is_archiving else "workspace.update"
    gate = execute_controlled_action(
        db=db,
        action_name=action_name,
        workspace_id=ws.id,
        params={"slug": ws.slug, "lifecycle_status": req.lifecycle_status},
        confirmed=req.confirmed,
    )
    if gate.get("status") != "SUCCEEDED":
        return gate

    if req.name is not None and req.name.strip():
        ws.name = req.name.strip()
    if req.description is not None:
        ws.description = req.description.strip()
    if req.root_paths is not None:
        ws.root_paths = [p.strip() for p in req.root_paths if p.strip()]
    if req.lifecycle_status is not None:
        ws.lifecycle_status = req.lifecycle_status
    db.commit()
    db.refresh(ws)
    return {"status": "SUCCEEDED", "workspace": _serialize_workspace_row(db, ws), "gate": gate}


@router.delete("/workspaces/{workspace_id}")
def delete_workspace(
    workspace_id: str,
    confirmed: bool = Query(default=False),
    cleanup_orphaned_resources: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-005, ADR-007 & ADR-050: Explicitly delete a workspace and its associations (CONFIRMED)."""
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")

    deleted_name = ws.name
    deleted_slug = ws.slug

    gate = execute_controlled_action(
        db=db,
        action_name="workspace.delete",
        workspace_id=ws.id,
        params={"slug": ws.slug, "name": ws.name, "cleanup_orphaned": cleanup_orphaned_resources},
        confirmed=confirmed,
    )
    if gate.get("status") != "SUCCEEDED":
        return gate

    # Find associated resource IDs before deleting associations
    assocs = db.query(WorkspaceResource).filter(WorkspaceResource.workspace_id == ws.id).all()
    resource_ids = [a.resource_id for a in assocs]

    # Explicitly remove workspace resources and alerts associated with this workspace
    db.query(WorkspaceResource).filter(WorkspaceResource.workspace_id == ws.id).delete(synchronize_session=False)
    db.query(Alert).filter(Alert.workspace_id == ws.id).delete(synchronize_session=False)

    # Delete workspace itself
    db.delete(ws)
    db.flush()

    cleaned_resources_count = 0
    if cleanup_orphaned_resources and resource_ids:
        for rid in resource_ids:
            other_assocs = db.query(WorkspaceResource).filter(WorkspaceResource.resource_id == rid).count()
            if other_assocs == 0:
                db.query(ResourceCurrentState).filter(ResourceCurrentState.resource_id == rid).delete(synchronize_session=False)
                db.query(ResourceRelationship).filter(
                    (ResourceRelationship.source_resource_id == rid) | (ResourceRelationship.target_resource_id == rid)
                ).delete(synchronize_session=False)
                res_obj = db.query(Resource).filter(Resource.id == rid).first()
                if res_obj:
                    db.delete(res_obj)
                    cleaned_resources_count += 1

    db.commit()
    return {
        "status": "SUCCEEDED",
        "message": f"Workspace '{deleted_name}' ({deleted_slug}) deleted successfully.",
        "cleaned_orphaned_resources": cleaned_resources_count,
        "gate": gate,
    }


@router.get("/workspaces/{workspace_id}/resources")
def list_workspace_members(workspace_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """ADR-008 & ADR-009: List PRIMARY/SHARED resource memberships and unassigned registry candidates."""
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")

    assocs = db.query(WorkspaceResource).filter(WorkspaceResource.workspace_id == ws.id).all()
    assoc_by_rid = {a.resource_id: a for a in assocs}
    all_res = db.query(Resource).order_by(Resource.resource_type.asc(), Resource.canonical_name.asc()).all()
    states = {s.resource_id: s for s in db.query(ResourceCurrentState).all()}

    members: list[dict[str, Any]] = []
    available: list[dict[str, Any]] = []
    for r in all_res:
        st = states.get(r.id)
        summary_item = {
            "id": r.id,
            "canonical_name": r.canonical_name,
            "resource_type": r.resource_type,
            "registry_status": r.registry_status,
            "health_status": st.health_status if st else "UNKNOWN",
        }
        if r.id in assoc_by_rid:
            a = assoc_by_rid[r.id]
            members.append({**summary_item, "association_type": a.association_type, "associated_at": a.associated_at.isoformat()})
        else:
            available.append(summary_item)

    return {"workspace_id": ws.id, "members": members, "available_resources": available}


@router.post("/workspaces/{workspace_id}/resources")
def assign_workspace_resource(
    workspace_id: str,
    req: WorkspaceResourceAssignRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    ADR-008 & ADR-009: Assign or update PRIMARY/SHARED resource association in a workspace.
    Enforces strictly one PRIMARY workspace per resource by atomically demoting any prior PRIMARY to SHARED.
    """
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    if ws.lifecycle_status == "ARCHIVED":
        raise HTTPException(status_code=400, detail="Cannot assign resources to an ARCHIVED workspace")
    res = db.query(Resource).filter(Resource.id == req.resource_id).first()
    if not res:
        raise HTTPException(status_code=404, detail="Resource not found")
    if req.association_type not in ("PRIMARY", "SHARED"):
        raise HTTPException(status_code=400, detail="association_type must be PRIMARY or SHARED")

    demoted_count = 0
    if req.association_type == "PRIMARY":
        demoted_count = (
            db.query(WorkspaceResource)
            .filter(
                WorkspaceResource.resource_id == res.id,
                WorkspaceResource.workspace_id != ws.id,
                WorkspaceResource.association_type == "PRIMARY",
            )
            .update({"association_type": "SHARED"}, synchronize_session=False)
        )

    existing = (
        db.query(WorkspaceResource)
        .filter(WorkspaceResource.workspace_id == ws.id, WorkspaceResource.resource_id == res.id)
        .first()
    )
    if existing:
        existing.association_type = req.association_type
    else:
        db.add(WorkspaceResource(workspace_id=ws.id, resource_id=res.id, association_type=req.association_type))
    db.commit()

    execute_controlled_action(
        db=db,
        action_name="workspace.assign_resource",
        workspace_id=ws.id,
        resource_id=res.id,
        params={
            "association_type": req.association_type,
            "resource": res.canonical_name,
            "demoted_previous_primary": demoted_count,
        },
    )
    return {
        "status": "SUCCEEDED",
        "workspace_id": ws.id,
        "resource_id": res.id,
        "association_type": req.association_type,
        "demoted_previous_primary": demoted_count,
    }


@router.delete("/workspaces/{workspace_id}/resources/{resource_id}")
def remove_workspace_resource(
    workspace_id: str,
    resource_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-008 & ADR-009: Unlink a resource from a workspace without deleting its global identity."""
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    if ws.lifecycle_status == "ARCHIVED":
        raise HTTPException(status_code=400, detail="Cannot modify membership of an ARCHIVED workspace")
    link = (
        db.query(WorkspaceResource)
        .filter(WorkspaceResource.workspace_id == workspace_id, WorkspaceResource.resource_id == resource_id)
        .first()
    )
    if not link:
        raise HTTPException(status_code=404, detail="Workspace resource association not found")
    db.delete(link)
    db.commit()

    execute_controlled_action(
        db=db,
        action_name="workspace.remove_resource",
        workspace_id=workspace_id,
        resource_id=resource_id,
        params={},
    )
    return {"status": "SUCCEEDED", "workspace_id": workspace_id, "resource_id": resource_id}


@router.post("/workspaces/{workspace_id}/scan")
def trigger_workspace_scan(
    workspace_id: str,
    auto_register: bool = Query(default=False),
    link_discovered: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-006, ADR-010 & C0.A: Trigger manual rescan without silently changing workspace memberships."""
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    if ws.lifecycle_status == "ARCHIVED":
        raise HTTPException(status_code=400, detail="Cannot scan an ARCHIVED workspace")
    execute_controlled_action(
        db=db,
        action_name="workspace.scan",
        workspace_id=ws.id,
        params={
            "root_paths": ws.root_paths,
            "auto_register": auto_register,
            "link_discovered": link_discovered,
        },
    )
    return scan_workspace_roots(
        db,
        ws,
        auto_register=auto_register,
        link_new_resources=link_discovered,
    )
