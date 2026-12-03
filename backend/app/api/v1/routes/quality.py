"""Quality center: test runner, Pre-Flight, SQL portability (Phase 4)."""

from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.domains.actions.orchestrator import execute_controlled_action
from app.domains.quality.engine import (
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


from app.api.v1.schemas import (
    CustomAdapterRegisterRequest,
    PreflightExecuteRequest,
    TestRunRequest,
)

router = APIRouter()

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
