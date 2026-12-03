"""
Canonical Phase 1 & Phase 2 REST + SSE API Router.
Implements all endpoints specified in Technical_Spec_v0.1.md, ROADMAP_v0.1.md, and ADR-001 through ADR-056.
"""
import asyncio
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.adapters.git_adapter import inspect_git_diff, inspect_git_repository
from app.adapters.host_adapter import inspect_host_resources, inspect_listening_ports
from app.adapters.process_adapter import detect_toolchains
from app.core.config import settings
from app.core.self_health import get_cockpit_self_health
from app.core.workspace_scope import resolve_workspace_resource_ids
from app.db.models import (
    Alert,
    AuditLog,
    EngineeringSession,
    HistoricalEvent,
    MonitoringSnapshot,
    Resource,
    ResourceConfig,
    ResourceCurrentState,
    ResourceRelationship,
    Workspace,
    WorkspaceResource,
)
from app.db.session import SessionLocal, get_db
from app.domains.actions.orchestrator import execute_controlled_action
from app.domains.discovery.scanner import _ensure_relationship, preview_scan_workspace_roots, scan_workspace_roots
from app.domains.governance.harness_mapper import (
    BaselineBusyError,
    build_workspace_harness_graph,
    create_harness_mapping_snapshot,
    get_workspace_harness_mapping,
    query_harness_blast_radius,
)
from app.domains.governance.extractors.http_extractor import audit_workspace_http_contracts
from app.domains.governance.extractors.db_extractor import audit_workspace_database_contracts
from app.domains.governance.extractors.env_extractor import audit_workspace_env_contracts
from app.domains.governance.classifier.unified_classifier import audit_workspace_unified_drift
from app.domains.governance.baseline_service import (
    create_candidate_baseline,
    validate_candidate_baseline,
    promote_candidate_baseline,
    deactivate_active_baseline,
    get_active_baseline,
    get_baseline_history,
    issue_legacy_to_modern_transition_challenge,
    retire_legacy_and_promote_initial_baseline,
    get_transition_status,
    preview_legacy_decommission,
    issue_legacy_decommission_challenge,
    confirm_legacy_decommission,
    BaselineConflictError,
    BaselineInternalError,
    BaselineBusyError as LifecycleBusyError,
    BaselineGatingError,
)
from app.domains.governance.baseline_schemas import (
    BaselineCandidateCreateRequest,
    BaselineValidationRequest,
    BaselinePromoteRequest,
    BaselineDeactivateRequest,
    TransitionChallengeRequest,
    TransitionChallengeResponse,
    TransitionConfirmRequest,
    TransitionConfirmResponse,
    TransitionStatusResponse,
    LegacyDecommissionConfirmRequest,
)
from app.domains.graph.impact import analyze_resource_impact
from app.domains.logs.collector import discover_log_sources, tail_log_source
from app.domains.monitoring.engine import (
    ReconciliationBusyError,
    get_scheduler_telemetry,
    run_reconciliation_cycle,
)
from app.core.security import sanitize_payload
from app.domains.quality.engine import (
    CANONICAL_TEST_REGISTRY,
    RunnerBusyError,
    cancel_active_runner,
    execute_repository_tests,
    get_adapter_sdk_catalog,
    get_runner_execution_status,
    get_test_runner_registry,
    list_test_run_history,
    preview_preflight_targets,
    register_custom_adapter,
    run_preflight_workflow,
    run_sql_portability_linter,
)
from app.domains.runtime.manager import (
    create_config_revision,
    diff_config_revisions,
    generate_service_crash_triage,
    get_runtime_profiles_status,
    restart_service_resource,
    rollback_config_revision,
    run_sandbox_healthcheck,
    start_selective_profile,
    start_service_resource,
    stop_selective_profile,
    stop_service_resource,
)
from app.domains.sessions.manager import (
    attach_session_evidence,
    create_contextual_session,
    execute_mcp_tool_call,
    generate_agent_task_brief,
    generate_session_handoff,
    get_mcp_server_manifest,
    list_knowledge_base_documents,
    read_knowledge_base_document,
    record_agent_interaction,
    serialize_session,
    sync_session_live_context,
    update_session_lifecycle,
)
from app.domains.system.backup_manager import (
    create_verified_backup,
    list_backups,
    restore_verified_backup,
    verify_backup_file,
)

router = APIRouter(prefix="/api/v1", tags=["v1"])


class WorkspacePreviewScanRequest(BaseModel):
    root_paths: list[str] = Field(default_factory=list)


class WorkspaceInitialMemberItem(BaseModel):
    resource_id: str | None = None
    discovered_fingerprint: str | None = None
    canonical_name: str | None = None
    resource_type: str = "REPOSITORY"
    physical_path: str | None = None
    association_type: str = "PRIMARY"  # PRIMARY | SHARED
    auto_register: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class WorkspaceCreateRequest(BaseModel):
    name: str
    slug: str
    description: str = ""
    root_paths: list[str] = Field(default_factory=list)
    auto_register: bool = False
    link_discovered: bool = False
    isolation_policy: dict[str, Any] | None = None
    initial_members: list[WorkspaceInitialMemberItem] = Field(default_factory=list)


class WorkspaceUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    root_paths: list[str] | None = None
    lifecycle_status: str | None = None  # DRAFT | ACTIVE | ARCHIVED
    confirmed: bool = False


class WorkspaceResourceAssignRequest(BaseModel):
    resource_id: str
    association_type: str = "PRIMARY"  # PRIMARY | SHARED


class HarnessSnapshotRequest(BaseModel):
    actor: str = "local_engineer"
    note: str = ""


class ActionExecuteRequest(BaseModel):
    action_name: str
    workspace_id: str | None = None
    resource_id: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    confirmed: bool = False


class AlertUpdateRequest(BaseModel):
    lifecycle_status: str  # OPEN | ACKNOWLEDGED | SUPPRESSED | RESOLVED
    note: str | None = None


class AlertNoteRequest(BaseModel):
    note: str


class SessionCreateRequest(BaseModel):
    session_code: str
    workspace_id: str | None = None
    title: str
    active_resource_ids: list[str] = Field(default_factory=list)
    handoff_notes: str = ""


class ConfigRevisionCreateRequest(BaseModel):
    config_payload: dict[str, Any] = Field(default_factory=dict)
    change_reason: str = "Updated operational runtime configuration"
    workspace_id: str | None = None


class TestRunRequest(BaseModel):
    test_filter: str | None = None
    test_file: str | None = None


class CustomAdapterRegisterRequest(BaseModel):
    adapter_id: str
    name: str
    supported_resource_types: list[str] = Field(default_factory=lambda: ["REPOSITORY", "TEST_CONFIG"])
    capabilities: list[str] = Field(default_factory=lambda: ["test.execute"])
    binary_resolved: str
    description: str = ""


class SessionLifecycleUpdateRequest(BaseModel):
    status: str = "ACTIVE"
    handoff_notes: str | None = None
    active_resource_ids: list[str] | None = None


class SessionInteractionRequest(BaseModel):
    agent_name: str = "Antigravity"
    task_objective: str
    prompt_text: str = ""
    agent_response: str = ""
    implementation_report: dict[str, Any] = Field(default_factory=dict)


class TaskBriefGenerateRequest(BaseModel):
    resource_ids: list[str] = Field(default_factory=list)
    task_title: str
    task_goal: str
    target_agent: str = "Antigravity"
    session_id: str | None = None
    workspace_id: str | None = None


class PreflightExecuteRequest(BaseModel):
    repo_name: str
    include_impacted: bool = False
    workspace_id: str | None = None


class McpToolCallRequest(BaseModel):
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)





def _serialize_resource(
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
        ws_rids = _workspace_resource_ids(db, workspace_id)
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
            dirty_repos.append(_serialize_resource(r, st, assoc_map.get(r.id, [])))
        else:
            healthy_repos += 1

    running_services = [
        _serialize_resource(s, states.get(s.id), assoc_map.get(s.id, []))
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


def _workspace_resource_ids(db: Session, workspace_id: str | None) -> set[str]:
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

    return [_serialize_resource(r, states.get(r.id), assoc_map.get(r.id, [])) for r in resources]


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


def _serialize_resource_alert(a: Alert) -> dict[str, Any]:
    """Serialize an alert row safely for read-only resource views (A2-D03)."""
    return {
        "id": a.id,
        "resource_id": a.resource_id,
        "rule_code": a.rule_code,
        "severity": a.severity,
        "lifecycle_status": a.lifecycle_status,
        "occurrence_count": a.occurrence_count,
        "title": a.title,
        "message": a.message,
        "first_triggered_at": a.first_triggered_at.isoformat() if a.first_triggered_at else None,
        "last_triggered_at": a.last_triggered_at.isoformat() if a.last_triggered_at else None,
    }


def _query_resource_active_alerts(db: Session, resource_id: str) -> list[dict[str, Any]]:
    """Return active (OPEN | ACKNOWLEDGED) alerts scoped to one resource."""
    rows = (
        db.query(Alert)
        .filter(
            Alert.resource_id == resource_id,
            Alert.lifecycle_status.in_(["OPEN", "ACKNOWLEDGED"]),
        )
        .order_by(Alert.last_triggered_at.desc())
        .all()
    )
    return [_serialize_resource_alert(a) for a in rows]


def _build_read_only_quick_actions(resource_type: str) -> list[dict[str, str]]:
    """Strictly READ_ONLY Quick Drawer actions opening Full Detail tabs (A2-D02)."""
    actions: list[dict[str, str]] = [
        {
            "action_name": "detail.open_overview",
            "label": "Open Full Detail",
            "target_tab": "Overview",
            "risk_level": "READ_ONLY",
        }
    ]
    if resource_type == "REPOSITORY":
        actions.extend(
            [
                {"action_name": "detail.open_diff", "label": "Diff & Compare", "target_tab": "Diff & Compare", "risk_level": "READ_ONLY"},
                {"action_name": "detail.open_git", "label": "Git Inspect", "target_tab": "Git", "risk_level": "READ_ONLY"},
            ]
        )
    elif resource_type == "SERVICE":
        actions.extend(
            [
                {"action_name": "detail.open_logs", "label": "View Logs", "target_tab": "Logs", "risk_level": "READ_ONLY"},
                {"action_name": "detail.open_triage", "label": "Health & Triage", "target_tab": "Health & Triage", "risk_level": "READ_ONLY"},
            ]
        )
    elif resource_type == "DATABASE":
        actions.append({"action_name": "detail.open_schema", "label": "Schema & Role", "target_tab": "Schema & Role", "risk_level": "READ_ONLY"})
    elif resource_type == "ENVIRONMENT":
        actions.append({"action_name": "detail.open_safeguards", "label": "Safeguards", "target_tab": "Profile & Safeguards", "risk_level": "READ_ONLY"})
    elif resource_type == "TEST_CONFIG":
        actions.append({"action_name": "detail.open_tests", "label": "Test Suite", "target_tab": "Test Suite", "risk_level": "READ_ONLY"})
    elif resource_type == "AI_AGENT":
        actions.append({"action_name": "detail.open_agent", "label": "Agent Profile", "target_tab": "Agent Profile", "risk_level": "READ_ONLY"})
    actions.append({"action_name": "detail.open_relationships", "label": "1-Hop & Impact", "target_tab": "Relationships", "risk_level": "READ_ONLY"})
    return actions


def _build_resource_governance(res: Resource, st: ResourceCurrentState | None) -> dict[str, Any]:
    """
    A2-D04 & A2-D05: Compute backend-driven action governance and ownership boundaries.
    Missing/stale telemetry degrades to UNKNOWN/UNAVAILABLE and is never assumed STOPPED.
    OBSERVED_EXTERNAL processes are strictly protected from stop/restart (ADR-029).
    """
    meta = res.metadata_json or {}
    state = (st.state_summary if st else None) or {}
    raw_health = (st.health_status if st else None) or "UNKNOWN"
    telemetry_available = bool(st is not None and raw_health not in ("UNKNOWN", "UNAVAILABLE", "STALE"))
    ownership_mode = (st.ownership_mode if st else None) or "UNMANAGED"
    active_pid = st.active_pid if st else None
    active_port = st.active_port if (st and st.active_port is not None) else meta.get("default_port")
    is_running = bool(active_pid is not None or raw_health == "HEALTHY" or state.get("running") is True)
    is_external_protected = ownership_mode == "OBSERVED_EXTERNAL"
    is_archived = res.registry_status == "ARCHIVED"

    if is_external_protected:
        ownership_note = (
            f"Protected by ADR-029: External process (PID {active_pid or '?'}) is OBSERVED_EXTERNAL; "
            "Cockpit will not stop or restart external processes."
        )
    elif ownership_mode == "MANAGED":
        ownership_note = "Cockpit-managed runtime process."
    elif res.resource_type == "SERVICE" and not telemetry_available:
        ownership_note = f"Telemetry is {raw_health}; Cockpit never assumes an unverified service is STOPPED."
    elif res.resource_type == "DATABASE":
        ownership_note = "Read-only Cockpit metadata (no live database connections/probes per A2-D05)."
    elif res.resource_type == "ENVIRONMENT":
        ownership_note = "Redacted sandbox metadata (ADR-034 secret isolation enforced)."
    else:
        ownership_note = "Passive / unmanaged registry resource."

    process_ownership = {
        "mode": ownership_mode,
        "is_external_protected": is_external_protected,
        "pid": active_pid,
        "port": active_port,
        "health_status": raw_health,
        "telemetry_available": telemetry_available,
        "last_checked_at": st.last_checked_at.isoformat() if (st and st.last_checked_at) else None,
        "note": ownership_note,
    }

    allowed_actions: list[dict[str, Any]] = []

    if res.registry_status == "CANDIDATE":
        allowed_actions.append(
            {
                "action_name": "registry.confirm_candidate",
                "label": "Approve Candidate",
                "risk_level": "CONTROLLED",
                "requires_confirmation": False,
                "enabled": True,
                "blocked_reason": None,
                "endpoint": "/api/v1/actions/execute",
                "method": "POST",
                "body": {"action_name": "registry.confirm_candidate", "resource_id": res.id, "confirmed": False},
            }
        )

    if res.resource_type == "SERVICE":
        if is_archived:
            start_blocked = "Resource is archived."
            restart_blocked = "Resource is archived."
            stop_blocked = "Resource is archived."
        elif is_external_protected:
            ext_msg = f"Blocked by ADR-029: OBSERVED_EXTERNAL process (PID {active_pid or '?'}) is read-only to Cockpit."
            start_blocked = ext_msg
            restart_blocked = ext_msg
            stop_blocked = ext_msg
        elif not telemetry_available:
            tel_msg = f"Telemetry is {raw_health}; runtime state cannot be assumed STOPPED."
            start_blocked = tel_msg
            restart_blocked = tel_msg
            stop_blocked = tel_msg
        else:
            start_blocked = "Service is already running." if (is_running or raw_health != "STOPPED") else None
            restart_blocked = None
            stop_blocked = None if is_running else "Service is currently STOPPED."

        allowed_actions.extend(
            [
                {
                    "action_name": "service.start",
                    "label": "Start Service",
                    "risk_level": "CONTROLLED",
                    "requires_confirmation": False,
                    "enabled": start_blocked is None,
                    "blocked_reason": start_blocked,
                    "endpoint": f"/api/v1/runtime/services/{res.id}/start",
                    "method": "POST",
                    "body": None,
                },
                {
                    "action_name": "service.restart",
                    "label": "Restart Service",
                    "risk_level": "CONFIRMED",
                    "requires_confirmation": True,
                    "enabled": restart_blocked is None,
                    "blocked_reason": restart_blocked,
                    "endpoint": f"/api/v1/runtime/services/{res.id}/restart?confirmed=true",
                    "method": "POST",
                    "body": None,
                },
                {
                    "action_name": "service.stop",
                    "label": "Stop Service",
                    "risk_level": "CONFIRMED",
                    "requires_confirmation": True,
                    "enabled": stop_blocked is None,
                    "blocked_reason": stop_blocked,
                    "endpoint": f"/api/v1/runtime/services/{res.id}/stop?confirmed=true",
                    "method": "POST",
                    "body": None,
                },
            ]
        )

    if res.resource_type in ("REPOSITORY", "TEST_CONFIG"):
        repo_name = res.canonical_name if res.resource_type == "REPOSITORY" else str(meta.get("source_repo") or "")
        reg_entry = CANONICAL_TEST_REGISTRY.get(repo_name)
        cmd = str((reg_entry or {}).get("testCommand") or (reg_entry or {}).get("command") or "")
        if reg_entry:
            if is_archived:
                test_blocked = "Resource is archived."
            elif not cmd or cmd == "[NO_TEST_RUNNER]":
                test_blocked = "Repository has no automated test runner configured ([NO_TEST_RUNNER])."
            else:
                test_blocked = None
            allowed_actions.append(
                {
                    "action_name": "test.run",
                    "label": f"Run Tests ({repo_name})",
                    "risk_level": "CONTROLLED",
                    "requires_confirmation": True,
                    "enabled": test_blocked is None,
                    "blocked_reason": test_blocked,
                    "endpoint": f"/api/v1/quality/test/{repo_name}/run",
                    "method": "POST",
                    "body": {},
                }
            )

    archive_blocked: str | None = None
    if is_archived:
        archive_blocked = "Resource is already archived."
    elif res.resource_type == "SERVICE" and is_external_protected:
        archive_blocked = "Cannot archive while an OBSERVED_EXTERNAL process is active."

    allowed_actions.append(
        {
            "action_name": "registry.archive_resource",
            "label": "Archive Resource",
            "risk_level": "CONFIRMED",
            "requires_confirmation": True,
            "enabled": archive_blocked is None,
            "blocked_reason": archive_blocked,
            "endpoint": "/api/v1/actions/execute",
            "method": "POST",
            "body": {"action_name": "registry.archive_resource", "resource_id": res.id, "confirmed": True},
        }
    )

    return {
        "telemetry_available": telemetry_available,
        "process_ownership": process_ownership,
        "allowed_actions": allowed_actions,
        "read_only_actions": _build_read_only_quick_actions(res.resource_type),
        "restricted_actions_summary": [a["label"] for a in allowed_actions if a["enabled"]],
    }


@router.get("/resources/{resource_id}/quick-inspect")
def get_resource_quick_inspect(resource_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """ADR-013 & A2-D02: Structured Quick Inspection Drawer payload (strictly READ_ONLY actions)."""
    res = db.query(Resource).filter(Resource.id == resource_id).first()
    if not res:
        raise HTTPException(status_code=404, detail="Resource not found")
    st = db.query(ResourceCurrentState).filter(ResourceCurrentState.resource_id == res.id).first()
    assocs = db.query(WorkspaceResource).filter(WorkspaceResource.resource_id == res.id).all()
    rels_out_rows = (
        db.query(ResourceRelationship)
        .filter(ResourceRelationship.source_resource_id == res.id)
        .limit(8)
        .all()
    )
    rels_in_rows = (
        db.query(ResourceRelationship)
        .filter(ResourceRelationship.target_resource_id == res.id)
        .limit(8)
        .all()
    )
    rels_out = db.query(ResourceRelationship).filter(ResourceRelationship.source_resource_id == res.id).count()
    rels_in = db.query(ResourceRelationship).filter(ResourceRelationship.target_resource_id == res.id).count()

    neighbor_ids = {r.target_resource_id for r in rels_out_rows} | {r.source_resource_id for r in rels_in_rows}
    neighbors = (
        {n.id: n for n in db.query(Resource).filter(Resource.id.in_(neighbor_ids)).all()}
        if neighbor_ids
        else {}
    )

    active_alerts = _query_resource_active_alerts(db, res.id)
    governance = _build_resource_governance(res, st)

    data = _serialize_resource(res, st, assocs)
    data["relationship_counts"] = {"outgoing": rels_out, "incoming": rels_in}
    data["impact_1hop"] = {
        "outgoing": [
            {
                "relationship_type": r.relationship_type,
                "target_id": r.target_resource_id,
                "target_name": neighbors[r.target_resource_id].canonical_name if r.target_resource_id in neighbors else r.target_resource_id,
                "target_type": neighbors[r.target_resource_id].resource_type if r.target_resource_id in neighbors else "UNKNOWN",
            }
            for r in rels_out_rows
        ],
        "incoming": [
            {
                "relationship_type": r.relationship_type,
                "source_id": r.source_resource_id,
                "source_name": neighbors[r.source_resource_id].canonical_name if r.source_resource_id in neighbors else r.source_resource_id,
                "source_type": neighbors[r.source_resource_id].resource_type if r.source_resource_id in neighbors else "UNKNOWN",
            }
            for r in rels_in_rows
        ],
    }
    data["active_alerts"] = active_alerts
    data["telemetry_available"] = governance["telemetry_available"]
    data["process_ownership"] = governance["process_ownership"]
    data["read_only_actions"] = governance["read_only_actions"]
    data["restricted_actions_summary"] = governance["restricted_actions_summary"]
    return data


@router.get("/resources/{resource_id}/detail")
def get_resource_full_detail(resource_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """
    ADR-013 & ADR-014: Full Dedicated Detail Page (Shared Shell + Specialized Content).
    Performs live read-only Git inspection if the resource is a REPOSITORY.
    """
    res = db.query(Resource).filter(Resource.id == resource_id).first()
    if not res:
        raise HTTPException(status_code=404, detail="Resource not found")

    st = db.query(ResourceCurrentState).filter(ResourceCurrentState.resource_id == res.id).first()
    assocs = db.query(WorkspaceResource).filter(WorkspaceResource.resource_id == res.id).all()
    configs = (
        db.query(ResourceConfig)
        .filter(ResourceConfig.resource_id == res.id)
        .order_by(ResourceConfig.revision_number.desc())
        .all()
    )
    events = (
        db.query(HistoricalEvent)
        .filter(HistoricalEvent.resource_id == res.id)
        .order_by(HistoricalEvent.occurred_at.desc())
        .limit(20)
        .all()
    )

    # Outgoing & incoming relationship graph edges (ADR-015)
    out_edges = db.query(ResourceRelationship).filter(ResourceRelationship.source_resource_id == res.id).all()
    in_edges = db.query(ResourceRelationship).filter(ResourceRelationship.target_resource_id == res.id).all()
    related_ids = {e.target_resource_id for e in out_edges} | {e.source_resource_id for e in in_edges}
    related_map = {
        r.id: r
        for r in db.query(Resource).filter(Resource.id.in_(related_ids)).all()
    } if related_ids else {}

    # Specialized content per resource type (ADR-014 & Increment A2)
    meta = res.metadata_json or {}
    state_summary = (st.state_summary if st else None) or {}
    specialized: dict[str, Any] = {}

    if res.resource_type == "REPOSITORY":
        if res.physical_path:
            specialized["git"] = inspect_git_repository(Path(res.physical_path))
        specialized["tabs"] = [
            "Overview",
            "Git",
            "Diff & Compare",
            "Branches",
            "History",
            "Relationships",
            "Configuration",
            "Activity",
        ]
        if res.canonical_name in CANONICAL_TEST_REGISTRY:
            specialized["test_suite"] = sanitize_payload(
                {"repo_name": res.canonical_name, **CANONICAL_TEST_REGISTRY[res.canonical_name]}
            )
    elif res.resource_type == "SERVICE":
        source_repo = str(meta.get("source_repo") or "").strip()
        specialized["log_hint"] = f"{res.canonical_name}|{source_repo}" if source_repo else res.canonical_name
        specialized["tabs"] = [
            "Overview",
            "Runtime",
            "Process",
            "Health & Triage",
            "Logs",
            "Relationships",
            "Configuration",
            "Activity",
        ]
    elif res.resource_type == "DATABASE":
        specialized["tabs"] = ["Overview", "Schema & Role", "Relationships", "Configuration", "Activity"]
        specialized["database_profile"] = sanitize_payload(
            {
                "engine": meta.get("engine", "Database Engine"),
                "port": meta.get("port"),
                "schema_name": meta.get("schema_name"),
                "role": meta.get("role"),
                "sandbox_isolated": bool(meta.get("sandbox_isolated", False)),
                "connection_policy": "READ_ONLY_COCKPIT_METADATA (Live DB connections/probes disabled per A2-D05)",
            }
        )
    elif res.resource_type == "ENVIRONMENT":
        specialized["tabs"] = ["Overview", "Profile & Safeguards", "Relationships", "Configuration", "Activity"]
        p_env = Path(res.physical_path) if res.physical_path else None
        env_example_exists = bool(p_env and (p_env / ".env.example").is_file())
        detected_templates: list[str] = []
        if p_env and p_env.is_dir():
            try:
                detected_templates = sorted(
                    f.name
                    for f in p_env.iterdir()
                    if f.is_file()
                    and (f.name == ".env.example" or f.name.endswith(".env.sandbox") or f.name.endswith(".env.example"))
                )[:25]
            except Exception:
                detected_templates = []
        specialized["environment_safeguards"] = {
            "profile_kind": meta.get("profile_kind", "Environment Profile"),
            "zero_production_access": bool(meta.get("zero_production_access", False)),
            "secret_redaction": meta.get("secret_redaction", "ENFORCED (ADR-034)"),
            "isolation": state_summary.get("isolation"),
            "credentials_exposed": state_summary.get("credentials_exposed", 0),
            "template_files": meta.get("template_files") or detected_templates,
            "detected_safe_filenames": detected_templates,
            "env_example_exists": env_example_exists,
            "redaction_note": "Raw .env secret values are never read or transmitted (ADR-034 & A2-D05).",
        }
    elif res.resource_type == "TEST_CONFIG":
        specialized["tabs"] = ["Overview", "Test Suite", "Relationships", "Configuration", "Activity"]
        source_repo = str(meta.get("source_repo") or "")
        canonical_runner = CANONICAL_TEST_REGISTRY.get(source_repo, {})
        specialized["test_suite"] = sanitize_payload(
            {
                "runner": meta.get("runner") or canonical_runner.get("framework"),
                "source_repo": source_repo,
                "php_binary": meta.get("php_binary"),
                "test_command": canonical_runner.get("testCommand") or canonical_runner.get("command"),
                "last_run": state_summary.get("last_run"),
                "registry_mapped": bool(canonical_runner),
            }
        )
    elif res.resource_type == "AI_AGENT":
        specialized["tabs"] = ["Overview", "Agent Profile", "Relationships", "Configuration", "Activity"]
        specialized["agent_profile"] = {
            "governance_files": meta.get("governance_files") or state_summary.get("governance_files") or [],
            "has_codebase_index": bool(meta.get("has_codebase_index", False)),
            "source_repo": meta.get("source_repo"),
            "ready_for_brief": bool(state_summary.get("ready_for_brief", False)),
        }
    else:
        specialized["tabs"] = ["Overview", "Relationships", "Configuration", "Activity"]

    # Check if AGENTS.md or INDEX.md preview is available
    if res.physical_path:
        p = Path(res.physical_path)
        for doc_file in ("AGENTS.md", "CLAUDE.md", "README.md"):
            fp_doc = p / doc_file
            if fp_doc.is_file():
                try:
                    specialized["governance_excerpt"] = {
                        "file": doc_file,
                        "preview": fp_doc.read_text(encoding="utf-8", errors="ignore")[:1800],
                    }
                    break
                except Exception:
                    pass

    base_info = _serialize_resource(res, st, assocs)
    active_alerts = _query_resource_active_alerts(db, res.id)
    governance = _build_resource_governance(res, st)
    return {
        "shared_shell": base_info,
        "specialized": specialized,
        "alerts": active_alerts,
        "telemetry_available": governance["telemetry_available"],
        "process_ownership": governance["process_ownership"],
        "allowed_actions": governance["allowed_actions"],
        "read_only_actions": governance["read_only_actions"],
        "relationships": {
            "outgoing": [
                {
                    "id": e.id,
                    "relationship_type": e.relationship_type,
                    "target_id": e.target_resource_id,
                    "target_name": related_map[e.target_resource_id].canonical_name
                    if e.target_resource_id in related_map
                    else e.target_resource_id,
                    "target_type": related_map[e.target_resource_id].resource_type
                    if e.target_resource_id in related_map
                    else "UNKNOWN",
                }
                for e in out_edges
            ],
            "incoming": [
                {
                    "id": e.id,
                    "relationship_type": e.relationship_type,
                    "source_id": e.source_resource_id,
                    "source_name": related_map[e.source_resource_id].canonical_name
                    if e.source_resource_id in related_map
                    else e.source_resource_id,
                    "source_type": related_map[e.source_resource_id].resource_type
                    if e.source_resource_id in related_map
                    else "UNKNOWN",
                }
                for e in in_edges
            ],
        },
        "configurations": [
            {
                "id": c.id,
                "revision_number": c.revision_number,
                "config_payload": c.config_payload,
                "change_reason": c.change_reason,
                "is_active": c.is_active,
                "created_at": c.created_at.isoformat(),
            }
            for c in configs
        ],
        "activity_history": [
            {
                "id": ev.id,
                "event_type": ev.event_type,
                "severity": ev.severity,
                "summary": ev.summary,
                "occurred_at": ev.occurred_at.isoformat(),
            }
            for ev in events
        ],
    }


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


@router.post("/actions/execute")
def execute_action_endpoint(req: ActionExecuteRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """ADR-021 & ADR-022: Centralized Action Execution Orchestrator."""
    if req.action_name == "service.start" and req.resource_id:
        try:
            return start_service_resource(db, req.resource_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    if req.action_name == "service.stop" and req.resource_id:
        try:
            return stop_service_resource(
                db,
                req.resource_id,
                confirmed=req.confirmed,
                allow_external_override=bool(req.params.get("allow_external_override", False)),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    if req.action_name == "service.restart" and req.resource_id:
        try:
            return restart_service_resource(
                db,
                req.resource_id,
                confirmed=req.confirmed,
                allow_external_override=bool(req.params.get("allow_external_override", False)),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    return execute_controlled_action(
        db=db,
        action_name=req.action_name,
        workspace_id=req.workspace_id,
        resource_id=req.resource_id,
        params=req.params,
        confirmed=req.confirmed,
    )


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
        ws_rids = _workspace_resource_ids(db, workspace_id)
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
        ws_rids = _workspace_resource_ids(db, workspace_id)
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
            res_info = _serialize_resource(res, st, assocs)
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
        ws_rids = _workspace_resource_ids(db, workspace_id)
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


@router.get("/sessions")
def list_engineering_sessions(
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Phase 5 / ADR-004: Contextual Engineering Sessions list with optional workspace filter."""
    q = db.query(EngineeringSession)
    if workspace_id:
        q = q.filter(EngineeringSession.workspace_id == workspace_id)
    sessions = q.order_by(EngineeringSession.started_at.desc()).all()
    return [serialize_session(db, s) for s in sessions]


@router.post("/sessions")
def create_engineering_session(req: SessionCreateRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Phase 5: Create or resume a contextual Engineering Session with automatic Git & Runtime snapshot."""
    return create_contextual_session(
        db=db,
        session_code=req.session_code,
        title=req.title,
        workspace_id=req.workspace_id,
        active_resource_ids=req.active_resource_ids,
        handoff_notes=req.handoff_notes,
    )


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


@router.get("/resources/{resource_id}/git-diff")
def get_repository_git_diff(
    resource_id: str,
    mode: str = Query(default="working_tree"),
    base_ref: str | None = Query(default=None),
    target_ref: str | None = Query(default=None),
    file_path: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    ADR-028 & ADR-034: Read-only Visual Diff & Branch Comparison Viewer.
    Uses git --no-optional-locks and suppresses raw diff content on sensitive .env* files.
    """
    res = db.query(Resource).filter(Resource.id == resource_id).first()
    if not res or res.resource_type != "REPOSITORY" or not res.physical_path:
        raise HTTPException(status_code=404, detail="Repository resource not found")
    return inspect_git_diff(
        repo_path=Path(res.physical_path),
        mode=mode,
        base_ref=base_ref,
        target_ref=target_ref,
        file_path=file_path,
    )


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
    ws_rids = _workspace_resource_ids(db, workspace_id) if workspace_id else set()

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


# ==============================================================================
# PHASE 3: Runtime & Environment Management + Live Log Observability
# ==============================================================================


@router.get("/runtime/profiles")
def list_runtime_profiles(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """ADR-029: List all Selective Runtime Profiles with live port/process status and RAM budgets."""
    return get_runtime_profiles_status(db)


@router.post("/runtime/profiles/{profile_id}/start")
def start_runtime_profile_endpoint(
    profile_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-029: Start all services in a Selective Runtime Profile."""
    try:
        return start_selective_profile(db, profile_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/runtime/profiles/{profile_id}/stop")
def stop_runtime_profile_endpoint(
    profile_id: str,
    confirmed: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-029: Stop managed services in a Selective Runtime Profile."""
    try:
        return stop_selective_profile(db, profile_id, confirmed=confirmed)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/runtime/healthcheck")
def get_sandbox_healthcheck() -> dict[str, Any]:
    """
    ADR-029: Native Python equivalent of local-sandbox/scripts/healthcheck-sandbox.ps1.
    Probes MySQL (:3306), Redis (:6379), Mock Gateway (:8090/health), and Backend APIs (:8000..8005/up).
    """
    return run_sandbox_healthcheck()


@router.post("/runtime/services/{resource_id}/start")
def start_service_endpoint(
    resource_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-021, ADR-029 & ADR-049: Start a service resource as a Cockpit-Managed Process."""
    try:
        return start_service_resource(db, resource_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/runtime/services/{resource_id}/stop")
def stop_service_endpoint(
    resource_id: str,
    confirmed: bool = Query(default=False),
    allow_external_override: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-021 & ADR-029: Stop a running service resource (enforces CONFIRMED + Ownership Gate)."""
    try:
        return stop_service_resource(
            db,
            resource_id,
            confirmed=confirmed,
            allow_external_override=allow_external_override,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/runtime/services/{resource_id}/restart")
def restart_service_endpoint(
    resource_id: str,
    confirmed: bool = Query(default=False),
    allow_external_override: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-021 & ADR-029: Controlled restart of a service resource."""
    try:
        return restart_service_resource(
            db,
            resource_id,
            confirmed=confirmed,
            allow_external_override=allow_external_override,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/runtime/triage/{resource_id}")
def get_service_crash_triage_endpoint(
    resource_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-052 Foundation: Local Crash Triage & 5-Step Quick Recovery Checklist."""
    try:
        return generate_service_crash_triage(db, resource_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


def _config_mutate_actor(request: Request) -> str:
    # Resolved at call time: the permission machinery is defined further down this module.
    return get_config_mutate_operator(get_current_user(request))


def _config_rollback_actor(request: Request) -> str:
    return get_config_rollback_operator(get_current_user(request))


def _baseline_conflict_to_http(exc: BaselineConflictError) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={"message": str(exc), "error_code": exc.error_code, "detail": exc.detail},
    )


@router.post("/resources/{resource_id}/configs")
def create_resource_config_revision_endpoint(
    resource_id: str,
    req: ConfigRevisionCreateRequest,
    db: Session = Depends(get_db),
    actor: str = Depends(_config_mutate_actor),
) -> dict[str, Any]:
    """ADR-035 & ADR-034: Create a new sanitized configuration revision for a resource.

    Requires 'config:mutate' (H2.5-D.2.3.15); the verified actor is recorded in the audit log.
    """
    try:
        execute_controlled_action(
            db=db,
            action_name="config.create_revision",
            resource_id=resource_id,
            workspace_id=req.workspace_id,
            params={"change_reason": req.change_reason},
            actor=actor,
        )
        return create_config_revision(
            db=db,
            resource_id=resource_id,
            config_payload=req.config_payload,
            change_reason=req.change_reason,
            workspace_id=req.workspace_id,
            actor=actor,
        )
    except BaselineConflictError as exc:
        raise _baseline_conflict_to_http(exc)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/resources/{resource_id}/configs/diff")
def diff_resource_config_revisions_endpoint(
    resource_id: str,
    rev_a: int = Query(..., ge=1),
    rev_b: int = Query(..., ge=1),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-035: Compute key-by-key diff between two configuration revisions."""
    try:
        return diff_config_revisions(db, resource_id, rev_a=rev_a, rev_b=rev_b)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/resources/{resource_id}/configs/{revision}/rollback")
def rollback_resource_config_revision_endpoint(
    resource_id: str,
    revision: int,
    confirmed: bool = Query(default=False),
    db: Session = Depends(get_db),
    actor: str = Depends(_config_rollback_actor),
) -> dict[str, Any]:
    """ADR-035: Controlled rollback to a previous configuration revision (CONFIRMED gate).

    Requires 'config:rollback' (H2.5-D.2.3.15).
    """
    try:
        return rollback_config_revision(
            db, resource_id, target_revision=revision, confirmed=confirmed, actor=actor
        )
    except BaselineConflictError as exc:
        raise _baseline_conflict_to_http(exc)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/logs/sources")
def list_log_sources_endpoint(
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """ADR-031 & Phase C0.E: Discover bounded log streams filtered cleanly by workspace_id when supplied."""
    return discover_log_sources(db, workspace_id=workspace_id)


def require_token_operator(request: Request) -> dict[str, Any]:
    """Require a principal authenticated with the local Bearer token.

    Log content is the most sensitive read surface (redaction only catches known secret
    shapes), so the tokenless loopback viewer may list log sources but not read them.
    """
    user = getattr(request.state, "user", None)
    if not isinstance(user, dict) or user.get("is_operator") is not True:
        raise HTTPException(
            status_code=401,
            detail="Authentication required: reading log content requires the local operator Bearer token.",
        )
    return user


@router.get("/logs/tail", dependencies=[Depends(require_token_operator)])
def get_log_tail_endpoint(
    source_id: str = Query(...),
    max_lines: int = Query(default=150, ge=10, le=1000),
    level_filter: str | None = Query(default=None),
    search_query: str | None = Query(default=None),
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-031 & ADR-034: Bounded log tailing with severity classification and secret redaction."""
    return tail_log_source(
        db=db,
        source_id=source_id,
        max_lines=max_lines,
        level_filter=level_filter,
        search_query=search_query,
        workspace_id=workspace_id,
    )


@router.get("/stream/logs", dependencies=[Depends(require_token_operator)])
async def stream_realtime_logs(
    source_id: str = Query(...),
    max_lines: int = Query(default=80, ge=10, le=300),
    level_filter: str | None = Query(default=None),
    workspace_id: str | None = Query(default=None),
) -> StreamingResponse:
    """
    ADR-031 & ADR-047: Server-Sent Events (SSE) real-time log stream for a selected log source.
    Emits sanitized log tail updates every 3 seconds without heavy memory buffering.
    """
    async def _log_generator():
        sent_once = False
        last_mtime: str | None = None
        last_size: float | None = None
        while True:
            try:
                with SessionLocal() as db:
                    tail = tail_log_source(
                        db=db,
                        source_id=source_id,
                        max_lines=max_lines,
                        level_filter=level_filter,
                        workspace_id=workspace_id,
                    )
                source_meta = tail.get("source") or {}
                cur_mtime = source_meta.get("updated_at")
                cur_size = source_meta.get("size_kb")
                if not sent_once or cur_mtime != last_mtime or cur_size != last_size:
                    sent_once = True
                    last_mtime = cur_mtime
                    last_size = cur_size
                    yield f"data: {json.dumps(tail)}\n\n"
            except asyncio.CancelledError:
                break
            except Exception:
                pass
            await asyncio.sleep(3.0)

    return StreamingResponse(
        _log_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ==============================================================================
# PHASE 4: Quality, Testing & Validation Center (ADR-030, ADR-036, ADR-037)
# ==============================================================================


@router.get("/quality/registry")
def get_quality_test_registry_endpoint(
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """
    ADR-030 & Phase C1: Return test & build runner registry resolved from registered
    resource paths and scoped by workspace_id when provided.
    """
    return get_test_runner_registry(db, workspace_id=workspace_id)


@router.post("/quality/test/{repo_name}/run")
def run_repository_tests_endpoint(
    repo_name: str,
    req: TestRunRequest = TestRunRequest(),
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    ADR-030, ADR-034 & ADR-049: Execute official test runner for a repository using
    Laragon PHP 8.3.30 (with pdo_sqlite) / Go 1.25 / Node 22 and record regression history.
    """
    try:
        return execute_repository_tests(
            db=db,
            repo_name=repo_name,
            test_filter=req.test_filter,
            test_file=req.test_file,
            workspace_id=workspace_id,
        )
    except RunnerBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/quality/runner/status")
def get_quality_runner_status_endpoint() -> dict[str, Any]:
    """Phase C0.B: Return read-only execution state of the sequential Quality/Pre-Flight runner."""
    return get_runner_execution_status()


@router.get("/quality/preflight/preview")
def preview_preflight_endpoint(
    repo_name: str = Query(...),
    include_impacted: bool = Query(default=False),
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Phase C0.D1: Preview eligible and skipped targets before executing Pre-Flight."""
    try:
        return preview_preflight_targets(
            db=db,
            repo_name=repo_name,
            include_impacted=include_impacted,
            workspace_id=workspace_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/quality/preflight")
def run_preflight_endpoint(
    req: PreflightExecuteRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Phase C0.B & C0.D1: Execute bounded sequential Pre-Flight check (max 3 repos, stop-on-fail)."""
    try:
        return run_preflight_workflow(
            db=db,
            repo_name=req.repo_name,
            include_impacted=req.include_impacted,
            workspace_id=req.workspace_id,
        )
    except RunnerBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/quality/preflight/cancel")
def cancel_preflight_endpoint(
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Phase C0.B: Cancel active Quality/Pre-Flight runner and terminate its process tree."""
    return cancel_active_runner(db=db, workspace_id=workspace_id)


@router.get("/quality/test-history")
def get_test_history_endpoint(
    repo_name: str | None = Query(default=None),
    limit: int = Query(default=40, ge=1, le=100),
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """ADR-030 & Phase C1: List historical test runs filtered optionally by workspace_id."""
    return list_test_run_history(
        repo_name=repo_name,
        limit=limit,
        workspace_id=workspace_id,
        db=db,
    )


@router.post("/quality/sql-portability")
def execute_sql_portability_linter_endpoint(
    repo_name: str | None = Query(default=None),
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    ADR-030 & Phase C1: Run check-sql-portability.cjs across Laravel backends or a targeted
    workspace-verified backend, returning structured SQL-01..SQL-05 violations.
    """
    try:
        out = run_sql_portability_linter(db, repo_name=repo_name, workspace_id=workspace_id)
    except RunnerBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    execute_controlled_action(
        db=db,
        action_name="sql_portability.lint",
        workspace_id=workspace_id,
        params={"repo_name": repo_name or "ALL"},
    )
    return out


@router.get("/quality/adapters")
def list_adapters_catalog_endpoint() -> list[dict[str, Any]]:
    """ADR-036 & ADR-037: List all Official, Verified, and Local Custom Adapters and their capability manifests."""
    return get_adapter_sdk_catalog()


@router.post("/quality/adapters")
def register_custom_adapter_endpoint(
    req: CustomAdapterRegisterRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-036 & ADR-037: Register a new Local Custom Adapter manifest under the LOCAL_CUSTOM trust tier."""
    try:
        return register_custom_adapter(
            db=db,
            adapter_id=req.adapter_id,
            name=req.name,
            supported_resource_types=req.supported_resource_types,
            capabilities=req.capabilities,
            binary_resolved=req.binary_resolved,
            description=req.description,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ==============================================================================
# PHASE 5: AI Agent Integration, Engineering Sessions, Knowledge Base & MCP Bridge
# ==============================================================================


@router.post("/sessions/{session_id}/sync")
def sync_session_context_endpoint(
    session_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Phase 5: Refresh live Git branch & runtime snapshot for an Engineering Session."""
    try:
        return sync_session_live_context(db, session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/sessions/{session_id}/evidence")
def attach_session_evidence_endpoint(
    session_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Phase C0.D: Explicitly capture workspace-scoped Git, Quality & Runtime evidence snapshot."""
    try:
        return attach_session_evidence(db, session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.patch("/sessions/{session_id}")
def update_session_endpoint(
    session_id: str,
    req: SessionLifecycleUpdateRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Phase 5: Update session lifecycle status, handoff notes, or linked resources."""
    try:
        return update_session_lifecycle(
            db=db,
            session_id=session_id,
            status=req.status,
            handoff_notes=req.handoff_notes,
            active_resource_ids=req.active_resource_ids,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/sessions/{session_id}/interactions")
def record_session_agent_interaction_endpoint(
    session_id: str,
    req: SessionInteractionRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-032 & ADR-034: Record an AI coding agent prompt, analysis response, and Implementation Report."""
    try:
        return record_agent_interaction(
            db=db,
            session_id=session_id,
            agent_name=req.agent_name,
            task_objective=req.task_objective,
            prompt_text=req.prompt_text,
            agent_response=req.agent_response,
            implementation_report=req.implementation_report,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/sessions/{session_id}/handoff")
def generate_session_handoff_endpoint(
    session_id: str,
    export_to_disk: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Phase 5 Killer Feature: Generate a 1-Click Session Handoff & Continuity Walkthrough Markdown document."""
    try:
        return generate_session_handoff(db, session_id, export_to_disk=export_to_disk)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/agents/task-brief")
def generate_task_brief_endpoint(
    req: TaskBriefGenerateRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-032, ADR-034 & C0.D: Structured Agent Task Brief & Context Bundler with session/workspace isolation."""
    try:
        return generate_agent_task_brief(
            db=db,
            resource_ids=req.resource_ids,
            task_title=req.task_title,
            task_goal=req.task_goal,
            target_agent=req.target_agent,
            session_id=req.session_id,
            workspace_id=req.workspace_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/knowledge/documents")
def list_knowledge_docs_endpoint() -> list[dict[str, Any]]:
    """Phase 5 Knowledge Base: List all indexed System Handbook, Local Sandbox, Cockpit ADR, and Repository AGENTS.md/INDEX.md docs."""
    return list_knowledge_base_documents()


@router.get("/knowledge/document")
def read_knowledge_doc_endpoint(doc_id: str = Query(...)) -> dict[str, Any]:
    """Phase 5 Knowledge Base: Read an indexed architectural or governance document."""
    try:
        return read_knowledge_base_document(doc_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/mcp/manifest")
def get_mcp_manifest_endpoint(db: Session = Depends(get_db)) -> dict[str, Any]:
    """ADR-033: Read-only Model Context Protocol (MCP) Server Bridge manifest & client connection snippet."""
    return get_mcp_server_manifest(db)


@router.post("/mcp/call")
def call_mcp_tool_endpoint(
    req: McpToolCallRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-033: Execute a read-only MCP tool call directly via REST/JSON-RPC bridge."""
    execute_controlled_action(
        db=db,
        action_name="mcp.tool_call",
        params={"tool_name": req.tool_name, "arguments": req.arguments},
    )
    try:
        return execute_mcp_tool_call(db, req.tool_name, req.arguments)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# --- Domain G: Autonomous Engineering Harness Governance (ADR-059 & ADR-060) ---

# ===========================================================================
# Phase H2.5-C & H2.5-D.1-A: Controlled Baseline Lifecycle Endpoints (ADR-059 & ADR-060)
# ===========================================================================

# Canonical operation-specific baseline permissions (H2.5-D.1-A & H2.5-D.1-A.3)
PERMISSION_BASELINE_CANDIDATE_CREATE = "baseline:candidate:create"
PERMISSION_BASELINE_PROMOTE = "baseline:promote"
PERMISSION_BASELINE_DEACTIVATE = "baseline:deactivate"
PERMISSION_BASELINE_LEGACY_DECOMMISSION = "baseline:legacy:decommission"

# Generic configuration revision permissions (H2.5-D.2.3.15 §4.2)
PERMISSION_CONFIG_MUTATE = "config:mutate"
PERMISSION_CONFIG_ROLLBACK = "config:rollback"

# Canonical vocabulary of valid permissions (Phase H2.5-D.1-A.3 + D.2.3.15)
VALID_BASELINE_PERMISSIONS: set[str] = {
    PERMISSION_BASELINE_CANDIDATE_CREATE,
    PERMISSION_BASELINE_PROMOTE,
    PERMISSION_BASELINE_DEACTIVATE,
    PERMISSION_BASELINE_LEGACY_DECOMMISSION,
    PERMISSION_CONFIG_MUTATE,
    PERMISSION_CONFIG_ROLLBACK,
}

# Restricted roles that are strictly prohibited from exercising baseline mutation permissions
RESTRICTED_ROLES: set[str] = {"viewer", "guest"}

# Canonical role-to-permission mapping enforcing explicit positive authorization (H2.5-D.1-A.3)
# 'operator' is the role of the single local token holder, so it must be able to run the
# full legacy decommission ceremony as well.
ROLE_PERMISSIONS_CATALOG: dict[str, set[str]] = {
    "operator": {
        PERMISSION_BASELINE_CANDIDATE_CREATE,
        PERMISSION_BASELINE_PROMOTE,
        PERMISSION_BASELINE_DEACTIVATE,
        PERMISSION_BASELINE_LEGACY_DECOMMISSION,
        PERMISSION_CONFIG_MUTATE,
        PERMISSION_CONFIG_ROLLBACK,
    },
    "governance_officer": {
        PERMISSION_BASELINE_CANDIDATE_CREATE,
        PERMISSION_BASELINE_PROMOTE,
        PERMISSION_BASELINE_DEACTIVATE,
        PERMISSION_BASELINE_LEGACY_DECOMMISSION,
        PERMISSION_CONFIG_MUTATE,
        PERMISSION_CONFIG_ROLLBACK,
    },
    "lead_engineer": {
        PERMISSION_BASELINE_CANDIDATE_CREATE,
        PERMISSION_BASELINE_PROMOTE,
        PERMISSION_CONFIG_MUTATE,
        PERMISSION_CONFIG_ROLLBACK,
    },
    "promoter": {
        PERMISSION_BASELINE_PROMOTE,
    },
    "deactivator": {
        PERMISSION_BASELINE_DEACTIVATE,
    },
    "decommissioner": {
        PERMISSION_BASELINE_LEGACY_DECOMMISSION,
    },
    "author": {
        PERMISSION_BASELINE_CANDIDATE_CREATE,
        PERMISSION_CONFIG_MUTATE,
    },
    "viewer": set(),
    "guest": set(),
}


def get_current_user(request: Request) -> dict[str, Any]:
    """
    ADR-060: Authoritative authenticated principal context resolution.
    Identity and authorization claims are extracted exclusively from request context
    (request.state.user) as set and verified by upstream authentication middleware.
    Client-controlled HTTP headers (e.g. X-Actor, X-Operator-Principal) and request body
    parameters are strictly rejected and never used as fallback identity or authorization.
    Requests without a verified authenticated principal fail closed with HTTP 401 Unauthorized.
    """
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Authentication required: baseline governance operations require a verified authenticated operator principal."
        )
    if isinstance(user, dict):
        return user
    if isinstance(user, str) and user.strip():
        # String user provides identity, but lacks role/permission claims (fails closed on authorization)
        return {"username": user.strip()}

    raise HTTPException(
        status_code=403,
        detail="Forbidden: malformed authorization claims structure in request context."
    )


def get_current_actor(request: Request) -> str:
    """
    ADR-060: Strict authenticated operator principal resolution.
    Extracts authenticated principal identifier from request context (request.state.user).
    """
    user = getattr(request.state, "user", None)
    if user:
        if isinstance(user, dict):
            principal = user.get("username") or user.get("id") or user.get("sub")
            if principal and str(principal).strip():
                return str(principal).strip()
        elif isinstance(user, str) and user.strip():
            return user.strip()

    raise HTTPException(
        status_code=401,
        detail="Authentication required: baseline governance operations require a verified authenticated operator principal."
    )


def require_permissions(*required_permissions: str):
    """
    Phase H2.5-D.3 Stage C: Multi-permission positive authorization dependency factory.
    Enforces fail-closed authorization contract requiring ALL specified permissions:
    - Missing authenticated principal -> HTTP 401
    - Explicit revocation (is_operator is False) -> HTTP 403
    - Conflicting, ambiguous, or malformed role/roles claims -> HTTP 403
    - Unknown role -> HTTP 403
    - Restricted roles (viewer, guest) attempting mutation -> HTTP 403 (Hard deny)
    - Bare permissions without governance role -> HTTP 403
    - Unrecognized permission strings outside canonical vocabulary -> HTTP 403
    - Explicit permissions exceeding role envelope -> HTTP 403
    - Lacks any required permission -> HTTP 403
    - Client headers -> Strictly ignored
    """
    def dependency(
        user: dict[str, Any] = Depends(get_current_user),
    ) -> str:
        actor = user.get("username") or user.get("id") or user.get("sub")
        if not actor or not str(actor).strip():
            actor = "authenticated_operator"
        else:
            actor = str(actor).strip()

        # 1. Explicit revocation check (takes precedence over all claims)
        if user.get("is_operator") is False:
            raise HTTPException(
                status_code=403,
                detail=f"Forbidden: actor '{actor}' is explicitly not authorized as an operator."
            )

        # 2. Extract and normalize role claims from 'role' and 'roles'
        raw_role = user.get("role")
        raw_roles = user.get("roles")

        role_set: set[str] | None = None
        roles_set: set[str] | None = None

        if raw_role is not None:
            if isinstance(raw_role, str):
                cleaned = raw_role.strip().lower()
                if not cleaned:
                    raise HTTPException(
                        status_code=403,
                        detail="Forbidden: malformed role structure."
                    )
                role_set = {cleaned}
            elif isinstance(raw_role, (list, set, tuple)):
                if not all(isinstance(r, str) and r.strip() for r in raw_role):
                    raise HTTPException(
                        status_code=403,
                        detail="Forbidden: malformed role structure."
                    )
                role_set = {r.strip().lower() for r in raw_role}
            else:
                raise HTTPException(
                    status_code=403,
                    detail="Forbidden: malformed role structure."
                )

        if raw_roles is not None:
            if isinstance(raw_roles, str):
                cleaned = raw_roles.strip().lower()
                if not cleaned:
                    raise HTTPException(
                        status_code=403,
                        detail="Forbidden: malformed role structure."
                    )
                roles_set = {cleaned}
            elif isinstance(raw_roles, (list, set, tuple)):
                if not all(isinstance(r, str) and r.strip() for r in raw_roles):
                    raise HTTPException(
                        status_code=403,
                        detail="Forbidden: malformed role structure."
                    )
                roles_set = {r.strip().lower() for r in raw_roles}
            else:
                raise HTTPException(
                    status_code=403,
                    detail="Forbidden: malformed role structure."
                )

        # Collision detection: if both 'role' and 'roles' are present, they must represent the identical set
        if role_set is not None and roles_set is not None:
            if role_set != roles_set:
                raise HTTPException(
                    status_code=403,
                    detail="Forbidden: conflicting 'role' and 'roles' claims in request context."
                )
            effective_roles = role_set
        elif role_set is not None:
            effective_roles = role_set
        elif roles_set is not None:
            effective_roles = roles_set
        else:
            effective_roles = None

        # 3. Evaluate explicit permissions claim
        raw_perms = user.get("permissions")
        explicit_perms: set[str] | None = None

        if raw_perms is not None:
            if not isinstance(raw_perms, (list, set, tuple)):
                raise HTTPException(
                    status_code=403,
                    detail="Forbidden: malformed authorization claims in request context."
                )
            explicit_perms = set()
            for p in raw_perms:
                if not isinstance(p, str) or not p.strip():
                    raise HTTPException(
                        status_code=403,
                        detail="Forbidden: malformed authorization permission claim."
                    )
                perm_clean = p.strip()
                if perm_clean not in VALID_BASELINE_PERMISSIONS:
                    raise HTTPException(
                        status_code=403,
                        detail=f"Forbidden: unrecognized baseline permission '{perm_clean}'."
                    )
                explicit_perms.add(perm_clean)

        # 4. Fail-closed check: No role and no permissions
        if effective_roles is None and explicit_perms is None:
            raise HTTPException(
                status_code=403,
                detail=f"Forbidden: actor '{actor}' has no assigned roles or permissions."
            )

        # 5. Bare permission check: Explicit permissions without a valid governance role fail closed
        if effective_roles is None and explicit_perms is not None:
            raise HTTPException(
                status_code=403,
                detail="Forbidden: explicit permission claims require a valid governance role."
            )

        # At this point, effective_roles is guaranteed to be a non-empty set of strings.
        # 6. Validate all roles against canonical catalog
        for r in effective_roles:
            if r not in ROLE_PERMISSIONS_CATALOG:
                raise HTTPException(
                    status_code=403,
                    detail=f"Forbidden: unknown role '{r}'."
                )

        # 7. Restricted-role hard deny check: viewer and guest can NEVER execute baseline mutations
        restricted_present = effective_roles.intersection(RESTRICTED_ROLES)
        if restricted_present:
            restricted_str = ", ".join(sorted(restricted_present))
            raise HTTPException(
                status_code=403,
                detail=f"Forbidden: restricted role(s) '{restricted_str}' cannot exercise baseline mutation permissions."
            )

        # 8. Compute allowable role envelope
        role_envelope: set[str] = set()
        for r in effective_roles:
            role_envelope.update(ROLE_PERMISSIONS_CATALOG[r])

        # 9. Explicit permission envelope containment: explicit permissions CANNOT expand role envelope
        if explicit_perms is not None:
            unauthorized_expansions = explicit_perms - role_envelope
            if unauthorized_expansions:
                unauth_str = ", ".join(sorted(unauthorized_expansions))
                roles_str = ", ".join(sorted(effective_roles))
                raise HTTPException(
                    status_code=403,
                    detail=f"Forbidden: explicit permission(s) '{unauth_str}' exceed allowable envelope for role(s) '{roles_str}'."
                )

        # Effective user permissions are the role envelope
        user_permissions = role_envelope

        # 10. Positive permission gate: Check all required permissions
        for req_perm in required_permissions:
            if req_perm not in user_permissions:
                raise HTTPException(
                    status_code=403,
                    detail=f"Forbidden: actor '{actor}' lacks required permission '{req_perm}'."
                )

        return actor

    return dependency


def require_permission(required_permission: str):
    """Backwards compatibility alias forwarding single permission to require_permissions."""
    return require_permissions(required_permission)


get_candidate_operator = require_permission(PERMISSION_BASELINE_CANDIDATE_CREATE)
get_promote_operator = require_permission(PERMISSION_BASELINE_PROMOTE)
get_deactivate_operator = require_permission(PERMISSION_BASELINE_DEACTIVATE)
get_authorized_operator = get_promote_operator  # Backwards compatibility alias
get_decommission_operator = require_permission(PERMISSION_BASELINE_LEGACY_DECOMMISSION)
get_config_mutate_operator = require_permission(PERMISSION_CONFIG_MUTATE)
get_config_rollback_operator = require_permission(PERMISSION_CONFIG_ROLLBACK)
get_transition_operator = require_permissions(
    PERMISSION_BASELINE_LEGACY_DECOMMISSION,
    PERMISSION_BASELINE_PROMOTE,
)


@router.get("/workspaces/{workspace_id}/harness/mapping")
def get_harness_mapping_endpoint(
    workspace_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-059: Read-only live relational graph mapping between child repositories and harness components."""
    try:
        return get_workspace_harness_mapping(db, workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/workspaces/{workspace_id}/harness/snapshot")
def create_harness_snapshot_endpoint(
    workspace_id: str,
    req: HarnessSnapshotRequest | None = None,
    actor: str = Depends(get_candidate_operator),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-060: Create a deterministic candidate baseline snapshot of the harness relational graph."""
    note = req.note if req else ""
    try:
        return create_harness_mapping_snapshot(db, workspace_id, actor=actor, note=note)
    except BaselineBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/workspaces/{workspace_id}/harness/blast-radius/{harness_resource_id}")
def get_harness_blast_radius_endpoint(
    workspace_id: str,
    harness_resource_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-059: Upstream blast radius query for a specific harness component."""
    try:
        return query_harness_blast_radius(db, workspace_id, harness_resource_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/workspaces/{workspace_id}/harness/http-contracts")
def get_harness_http_contracts_endpoint(
    workspace_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """H2.1-B: Read-only HTTP contract extraction and gateway drift comparison."""
    try:
        summary = audit_workspace_http_contracts(db, workspace_id)
        return asdict(summary)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/workspaces/{workspace_id}/harness/db-contracts")
def get_harness_db_contracts_endpoint(
    workspace_id: str,
    auto_probe_live: bool = True,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """H2.2-B: Read-only database contract extraction and multi-source drift comparison."""
    try:
        report = audit_workspace_database_contracts(db, workspace_id, auto_probe_live=auto_probe_live)
        if "error" in report and report.get("status") == "WORKSPACE_NOT_FOUND":
            raise HTTPException(status_code=404, detail=report["error"])
        return report
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/workspaces/{workspace_id}/harness/env-contracts")
def get_harness_env_contracts_endpoint(
    workspace_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """H2.3-B: Read-only environment contract extraction and multi-source drift comparison."""
    try:
        report = audit_workspace_env_contracts(db, workspace_id)
        if "error" in report and report.get("status") == "WORKSPACE_NOT_FOUND":
            raise HTTPException(status_code=404, detail=report["error"])
        return report
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/workspaces/{workspace_id}/harness/unified-drift")
def get_harness_unified_drift_endpoint(
    workspace_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """H2.4-B: Stateless unified drift classification and cross-domain reconciliation."""
    try:
        report = audit_workspace_unified_drift(db, workspace_id)
        return report
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


# ===========================================================================
# Phase H2.5-C & H2.5-D.1-A: Controlled Baseline Lifecycle Endpoints (ADR-059 & ADR-060)
# ===========================================================================

@router.post("/workspaces/{workspace_id}/harness/baseline/candidate")
def create_candidate_baseline_endpoint(
    workspace_id: str,
    req: BaselineCandidateCreateRequest,
    actor: str = Depends(get_candidate_operator),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    H2.5-C: Generate an immutable candidate baseline snapshot with CCBH-1 hashing.
    Status is strictly CANDIDATE and is_active is strictly False.
    """
    try:
        candidate = create_candidate_baseline(
            db=db,
            workspace_id=workspace_id,
            actor=actor,
            anchor_resource_id=req.anchor_resource_id,
            note=req.note,
            drift_acceptance_records=[r.model_dump() for r in req.drift_acceptance_records],
            evidence_acknowledgments=[a.model_dump() for a in req.evidence_acknowledgments],
        )
        return candidate
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/workspaces/{workspace_id}/harness/baseline/validate")
def validate_candidate_baseline_endpoint(
    workspace_id: str,
    req: BaselineValidationRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    H2.5-C: Read-only candidate audit & gating evaluation against live evidence.
    """
    try:
        report = validate_candidate_baseline(
            db=db,
            workspace_id=workspace_id,
            candidate_id=req.candidate_id,
            expected_evidence_digest=req.expected_evidence_digest,
        )
        return report
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/workspaces/{workspace_id}/harness/baseline/promote")
def promote_candidate_baseline_endpoint(
    workspace_id: str,
    req: BaselinePromoteRequest,
    actor: str = Depends(get_promote_operator),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    H2.5-C: Atomically promote candidate baseline to active status under SQLite BEGIN IMMEDIATE write lock.
    """
    try:
        promoted = promote_candidate_baseline(
            db=db,
            workspace_id=workspace_id,
            candidate_id=req.candidate_id,
            expected_evidence_digest=req.expected_evidence_digest,
            expected_active_id=req.expected_active_id,
            expected_active_revision=req.expected_active_revision,
            actor=actor,
            change_reason=req.change_reason,
        )
        return promoted
    except BaselineBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except BaselineGatingError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "message": str(exc),
                "error_code": exc.error_code,
                "gating_reasons": exc.gating_reasons,
            }
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/workspaces/{workspace_id}/harness/baseline/active")
def get_active_baseline_endpoint(
    workspace_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    H2.5-C: Retrieve current active baseline for workspace.
    """
    try:
        return get_active_baseline(db, workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/workspaces/{workspace_id}/harness/baseline/deactivate")
def deactivate_active_baseline_endpoint(
    workspace_id: str,
    req: BaselineDeactivateRequest,
    actor: str = Depends(get_deactivate_operator),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    H2.5-C: Deactivate current active baseline.
    """
    try:
        return deactivate_active_baseline(
            db=db,
            workspace_id=workspace_id,
            actor=actor,
            reason=req.reason,
        )
    except BaselineBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/workspaces/{workspace_id}/harness/baseline/history")
def get_baseline_history_endpoint(
    workspace_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    H2.5-C: Retrieve complete baseline revision history and lifecycle events.
    """
    try:
        return get_baseline_history(db, workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/workspaces/{workspace_id}/harness/baseline/transition-challenge")
@router.post("/governance/baselines/transition-challenge")
def issue_transition_challenge_endpoint(
    req: TransitionChallengeRequest,
    workspace_id: str | None = None,
    actor: str = Depends(get_promote_operator),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    Phase H2.5-D.3 Stage C: Issue single-use challenge for atomic legacy-to-modern baseline transition.
    Requires baseline promote permission.
    """
    eff_workspace_id = workspace_id or req.workspace_id
    if not eff_workspace_id:
        raise HTTPException(status_code=400, detail="workspace_id is required either in path or request body.")
    try:
        return issue_legacy_to_modern_transition_challenge(
            db=db,
            workspace_id=eff_workspace_id,
            candidate_id=req.candidate_id,
            expected_evidence_digest=req.expected_evidence_digest,
            actor=actor,
            anchor_resource_id=req.anchor_resource_id,
        )
    except BaselineBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except BaselineConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={"message": str(exc), "error_code": exc.error_code, "detail": exc.detail},
        )
    except BaselineGatingError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "message": str(exc),
                "error_code": exc.error_code,
                "gating_reasons": exc.gating_reasons,
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/workspaces/{workspace_id}/harness/baseline/legacy/decommission/preview")
def preview_legacy_decommission_endpoint(
    workspace_id: str,
    anchor_resource_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """H2.5-D.2.3.13: Side-effect-free preview of legacy H1 baseline decommission eligibility."""
    try:
        return preview_legacy_decommission(db, workspace_id, anchor_resource_id=anchor_resource_id)
    except BaselineConflictError as exc:
        raise _baseline_conflict_to_http(exc)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/workspaces/{workspace_id}/harness/baseline/legacy/decommission/challenge")
def issue_legacy_decommission_challenge_endpoint(
    workspace_id: str,
    anchor_resource_id: str | None = Query(default=None),
    actor: str = Depends(get_decommission_operator),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """H2.5-D.2.3.13: Issue a single-use challenge for legacy decommission (baseline:legacy:decommission)."""
    try:
        return issue_legacy_decommission_challenge(
            db, workspace_id, actor=actor, anchor_resource_id=anchor_resource_id
        )
    except BaselineConflictError as exc:
        raise _baseline_conflict_to_http(exc)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/workspaces/{workspace_id}/harness/baseline/legacy/decommission/confirm")
def confirm_legacy_decommission_endpoint(
    workspace_id: str,
    req: LegacyDecommissionConfirmRequest,
    anchor_resource_id: str | None = Query(default=None),
    actor: str = Depends(get_decommission_operator),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """H2.5-D.2.3.13: Consume the challenge and permanently decommission the legacy H1 baseline."""
    try:
        return confirm_legacy_decommission(
            db,
            workspace_id,
            nonce=req.challenge_nonce,
            target_digest=req.target_digest,
            affirmation=req.affirmation_statement,
            actor=actor,
            anchor_resource_id=anchor_resource_id,
        )
    except LifecycleBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except BaselineConflictError as exc:
        raise _baseline_conflict_to_http(exc)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/workspaces/{workspace_id}/harness/baseline/retire-legacy-and-promote-initial")
@router.post("/workspaces/{workspace_id}/harness/baseline/transition/confirm")
@router.post("/governance/baselines/retire-legacy-and-promote-initial")
def retire_legacy_and_promote_initial_endpoint(
    req: TransitionConfirmRequest,
    workspace_id: str | None = None,
    actor: str = Depends(get_transition_operator),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    Phase H2.5-D.3 Stage C: Atomically retire legacy H1 baseline and promote initial modern CCBH-1 baseline.
    Requires dual permissions: baseline:legacy:decommission AND baseline:promote.
    Guarantees 1-to-1 active baseline cardinality transition under SQLite BEGIN IMMEDIATE.
    """
    eff_workspace_id = workspace_id or req.workspace_id
    if not eff_workspace_id:
        raise HTTPException(status_code=400, detail="workspace_id is required either in path or request body.")
    try:
        return retire_legacy_and_promote_initial_baseline(
            db=db,
            workspace_id=eff_workspace_id,
            candidate_id=req.candidate_id,
            challenge_nonce=req.challenge_nonce,
            target_digest=req.target_digest,
            affirmation_statement=req.affirmation_statement,
            expected_evidence_digest=req.expected_evidence_digest,
            actor=actor,
            anchor_resource_id=req.anchor_resource_id,
            change_reason=req.change_reason,
        )
    except BaselineBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except BaselineConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={"message": str(exc), "error_code": exc.error_code, "detail": exc.detail},
        )
    except BaselineGatingError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "message": str(exc),
                "error_code": exc.error_code,
                "gating_reasons": exc.gating_reasons,
            },
        )
    except BaselineInternalError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/workspaces/{workspace_id}/harness/baseline/transition-status")
@router.get("/workspaces/{workspace_id}/harness/baseline/transition/status")
@router.get("/governance/baselines/transition-status")
def get_transition_status_endpoint(
    candidate_id: str = Query(..., description="ID of candidate baseline"),
    expected_target_digest: str = Query(..., description="Target digest of the transition"),
    workspace_id: str | None = None,
    legacy_id: str | None = Query(None, description="Optional legacy baseline config ID"),
    anchor_resource_id: str | None = Query(None, description="Optional anchor resource ID"),
    actor: str = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    Phase H2.5-D.3 Stage C (R2 Status Inquiry): Read-only, side-effect-free status inquiry.
    Returns one of: COMMITTED, NOT_COMMITTED, INDETERMINATE, INTEGRITY_ERROR.
    Zero mutations; zero challenge creations or consumptions.
    """
    eff_workspace_id = workspace_id
    if not eff_workspace_id:
        raise HTTPException(status_code=400, detail="workspace_id is required either in path or query.")
    try:
        return get_transition_status(
            db=db,
            workspace_id=eff_workspace_id,
            candidate_id=candidate_id,
            expected_target_digest=expected_target_digest,
            legacy_id=legacy_id,
            anchor_resource_id=anchor_resource_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))











