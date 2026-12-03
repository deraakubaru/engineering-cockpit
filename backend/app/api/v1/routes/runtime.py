"""Runtime profiles, service control and configuration revisions (Phase 3)."""

from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.domains.actions.orchestrator import execute_controlled_action
from app.domains.governance.baseline_service import (
    BaselineConflictError,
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


from app.api.v1.schemas import (
    ConfigRevisionCreateRequest,
)
from app.api.v1.permissions import (
    baseline_conflict_to_http,
    get_config_mutate_operator,
    get_config_rollback_operator,
)

router = APIRouter()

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


@router.post("/resources/{resource_id}/configs")
def create_resource_config_revision_endpoint(
    resource_id: str,
    req: ConfigRevisionCreateRequest,
    db: Session = Depends(get_db),
    actor: str = Depends(get_config_mutate_operator),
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
        raise baseline_conflict_to_http(exc)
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
    actor: str = Depends(get_config_rollback_operator),
) -> dict[str, Any]:
    """ADR-035: Controlled rollback to a previous configuration revision (CONFIRMED gate).

    Requires 'config:rollback' (H2.5-D.2.3.15).
    """
    try:
        return rollback_config_revision(
            db, resource_id, target_revision=revision, confirmed=confirmed, actor=actor
        )
    except BaselineConflictError as exc:
        raise baseline_conflict_to_http(exc)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
