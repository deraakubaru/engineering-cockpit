"""Harness mapping, contract audits and the baseline lifecycle (Domain G, H1–H2.5)."""

from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.domains.governance.harness_mapper import (
    BaselineBusyError,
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
    TransitionConfirmRequest,
    LegacyDecommissionConfirmRequest,
    ReviewedCandidateCreateRequest,
)
from app.domains.governance.review_plan import (
    ReviewDecisionError,
    build_review_plan,
    build_review_records,
)


from app.api.v1.schemas import (
    HarnessSnapshotRequest,
)
from app.api.v1.permissions import (
    baseline_conflict_to_http,
    get_candidate_operator,
    get_current_actor,
    get_deactivate_operator,
    get_decommission_operator,
    get_promote_operator,
    get_transition_operator,
)
from pydantic import BaseModel, Field

from app.db.models import AuditLog, DriftTaskClaim, DriftTaskDispatch, Resource, Workspace, WorkspaceResource
from app.domains.governance.agent_dispatch import (
    AgentDispatchError,
    AgentRunBusyError,
    serialize_dispatch,
    start_dispatch,
)
from app.domains.governance.drift_tasks import build_task_list
from app.domains.governance.doc_check import build_doc_scopes, check_folder_docs

router = APIRouter()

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
    except LifecycleBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except BaselineConflictError as exc:
        raise baseline_conflict_to_http(exc)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/workspaces/{workspace_id}/harness/baseline/review-plan")
def get_baseline_review_plan_endpoint(
    workspace_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Read-only: which drift scopes need an acceptance or acknowledgment before promotion."""
    try:
        return build_review_plan(audit_workspace_unified_drift(db, workspace_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


def _claims_for(db: Session, workspace_id: str) -> list[dict[str, Any]]:
    rows = db.query(DriftTaskClaim).filter(DriftTaskClaim.workspace_id == workspace_id).all()
    return [
        {"scope_key": r.scope_key, "claimed_by": r.claimed_by, "claimed_at": r.claimed_at.isoformat()}
        for r in rows
    ]


@router.get("/workspaces/{workspace_id}/harness/drift-tasks")
def get_drift_tasks_endpoint(workspace_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Read-only: drift and doc problems as work items, with who claimed what and a ready-to-paste agent prompt."""
    return _current_tasks(db, workspace_id)


@router.post("/workspaces/{workspace_id}/harness/drift-tasks/{scope_key}/claim")
def claim_drift_task_endpoint(
    workspace_id: str,
    scope_key: str,
    actor: str = Depends(get_candidate_operator),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Mark a drift scope as being worked on by the operator. Re-claiming your own scope is a no-op."""
    domain, sep, code = scope_key.partition(":")
    if not sep or not domain or not code or len(scope_key) > 160:
        raise HTTPException(status_code=422, detail="scope_key must look like DOMAIN:CLASSIFICATION_CODE")
    if db.get(Workspace, workspace_id) is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    existing = (
        db.query(DriftTaskClaim)
        .filter(DriftTaskClaim.workspace_id == workspace_id, DriftTaskClaim.scope_key == scope_key)
        .one_or_none()
    )
    if existing is not None:
        if existing.claimed_by != actor:
            raise HTTPException(status_code=409, detail=f"Already claimed by {existing.claimed_by}")
        return {"scope_key": scope_key, "claimed_by": actor, "claimed_at": existing.claimed_at.isoformat()}
    claim = DriftTaskClaim(workspace_id=workspace_id, scope_key=scope_key, claimed_by=actor)
    db.add(claim)
    db.commit()
    db.refresh(claim)
    return {"scope_key": scope_key, "claimed_by": actor, "claimed_at": claim.claimed_at.isoformat()}


@router.delete("/workspaces/{workspace_id}/harness/drift-tasks/{scope_key}/claim")
def release_drift_task_endpoint(
    workspace_id: str,
    scope_key: str,
    _actor: str = Depends(get_candidate_operator),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Release a claim (give the task back to the open list, or clear a resolved one)."""
    deleted = (
        db.query(DriftTaskClaim)
        .filter(DriftTaskClaim.workspace_id == workspace_id, DriftTaskClaim.scope_key == scope_key)
        .delete()
    )
    db.commit()
    return {"released": bool(deleted)}


class DriftDispatchRequest(BaseModel):
    repo: str = Field(min_length=1, max_length=200)


@router.post("/workspaces/{workspace_id}/harness/drift-tasks/{scope_key}/dispatch")
def dispatch_drift_task_endpoint(
    workspace_id: str,
    scope_key: str,
    req: DriftDispatchRequest,
    actor: str = Depends(get_candidate_operator),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Send a task you have claimed to a local agent, in a new git worktree on a new branch. Nothing is pushed."""
    started = datetime.now(UTC)

    def _audit(status: str, summary: str) -> None:
        db.add(AuditLog(
            workspace_id=workspace_id,
            actor=actor[:80],
            action_name="drift_task.dispatch",
            risk_level="CONFIRMED",
            execution_status=status,
            sanitized_params={"scope_key": scope_key, "repo": req.repo},
            outcome_summary=summary[:2000],
            duration_ms=int((datetime.now(UTC) - started).total_seconds() * 1000),
            executed_at=started,
        ))
        db.commit()

    claim = (
        db.query(DriftTaskClaim)
        .filter(DriftTaskClaim.workspace_id == workspace_id, DriftTaskClaim.scope_key == scope_key)
        .one_or_none()
    )
    if claim is None or claim.claimed_by != actor:
        _audit("FAILED", "Not claimed by this operator")
        raise HTTPException(status_code=409, detail="Claim this task before sending it to an agent")
    tasks = _current_tasks(db, workspace_id)["tasks"]
    task = next((t for t in tasks if t["scope_key"] == scope_key and t["status"] == "CLAIMED"), None)
    if task is None:
        _audit("FAILED", "Task no longer in the latest audit")
        raise HTTPException(status_code=409, detail="This task is no longer in the latest audit. Release it instead.")
    if req.repo not in task["resources"]:
        _audit("FAILED", f"Repo {req.repo} is not affected by this task")
        raise HTTPException(status_code=422, detail=f"Repo '{req.repo}' is not affected by this task")
    try:
        row = start_dispatch(
            db,
            workspace_id=workspace_id,
            scope_key=scope_key,
            repo_name=req.repo,
            actor=actor,
            prompt=task["prompt"],
        )
    except AgentDispatchError as exc:
        _audit("FAILED", str(exc))
        if isinstance(exc, AgentRunBusyError):
            raise HTTPException(status_code=409, detail=str(exc))
        raise HTTPException(status_code=422, detail=str(exc))
    _audit("SUCCEEDED", f"Started agent run {row.id} on branch {row.branch} in {req.repo}")
    return serialize_dispatch(row)


@router.get("/workspaces/{workspace_id}/harness/drift-tasks/dispatches")
def list_drift_dispatches_endpoint(workspace_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = (
        db.query(DriftTaskDispatch)
        .filter(DriftTaskDispatch.workspace_id == workspace_id)
        .order_by(DriftTaskDispatch.started_at.desc())
        .limit(50)
        .all()
    )
    return {"dispatches": [serialize_dispatch(r) for r in rows]}


@router.get("/workspaces/{workspace_id}/harness/drift-tasks/dispatches/{dispatch_id}")
def get_drift_dispatch_endpoint(workspace_id: str, dispatch_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(DriftTaskDispatch, dispatch_id)
    if row is None or row.workspace_id != workspace_id:
        raise HTTPException(status_code=404, detail="Dispatch not found")
    return serialize_dispatch(row, include_log=True)


def _collect_doc_checks(db: Session, workspace_id: str) -> list[dict[str, Any]]:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    targets: list[tuple[str, Path]] = [(f"workspace root {root}", Path(root)) for root in (ws.root_paths or [])]
    repos = (
        db.query(Resource)
        .join(WorkspaceResource, WorkspaceResource.resource_id == Resource.id)
        .filter(WorkspaceResource.workspace_id == workspace_id)
        .all()
    )
    targets += [(r.canonical_name, Path(r.physical_path)) for r in repos if r.physical_path and (Path(r.physical_path) / ".git").exists()]

    seen: set[str] = set()
    checks: list[dict[str, Any]] = []
    for label, folder in targets:
        if not folder.is_dir():
            continue
        result = check_folder_docs(folder)
        if result["folder"] in seen:
            continue
        seen.add(result["folder"])
        result["label"] = label
        checks.append(result)
    return checks


@router.get("/workspaces/{workspace_id}/harness/doc-check")
def get_doc_check_endpoint(workspace_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Read-only: do the agent docs (AGENTS.md, README.md, ...) still match the folders they describe?"""
    checks = _collect_doc_checks(db, workspace_id)
    return {
        "workspace_id": workspace_id,
        "checks": checks,
        "finding_count": sum(len(c["findings"]) for c in checks),
    }


def _current_tasks(db: Session, workspace_id: str) -> dict[str, Any]:
    """Drift scopes plus doc-problem scopes, joined with claims. Used by the list and by dispatch."""
    try:
        plan = build_review_plan(audit_workspace_unified_drift(db, workspace_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    plan["doc_scopes"] = build_doc_scopes(_collect_doc_checks(db, workspace_id))
    ws = db.get(Workspace, workspace_id)
    return build_task_list(plan, _claims_for(db, workspace_id), ws.name if ws else workspace_id)


@router.post("/workspaces/{workspace_id}/harness/baseline/candidate-with-review")
def create_reviewed_candidate_endpoint(
    workspace_id: str,
    req: ReviewedCandidateCreateRequest,
    actor: str = Depends(get_candidate_operator),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    Build drift acceptance records and evidence acknowledgments from the operator's
    per-scope decisions against one live drift report, then freeze that report into a
    new candidate. A scope whose findings changed since review is rejected with 409.
    """
    try:
        report = audit_workspace_unified_drift(db, workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    try:
        records, acks = build_review_records(
            report,
            [d.model_dump() for d in req.acceptances],
            [d.model_dump() for d in req.acknowledgments],
            actor=actor,
        )
    except ReviewDecisionError as exc:
        raise HTTPException(
            status_code=409,
            detail={"message": str(exc), "error_code": "E_REVIEW_STALE_OR_INVALID", "detail": None},
        )
    try:
        return create_candidate_baseline(
            db=db,
            workspace_id=workspace_id,
            actor=actor,
            anchor_resource_id=req.anchor_resource_id,
            note=req.note,
            drift_acceptance_records=records,
            evidence_acknowledgments=acks,
            live_report=report,
        )
    except LifecycleBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except BaselineConflictError as exc:
        raise baseline_conflict_to_http(exc)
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
    except BaselineConflictError as exc:
        raise baseline_conflict_to_http(exc)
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
    except LifecycleBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except BaselineConflictError as exc:
        raise baseline_conflict_to_http(exc)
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
    except LifecycleBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except BaselineConflictError as exc:
        raise baseline_conflict_to_http(exc)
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
        raise baseline_conflict_to_http(exc)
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
        raise baseline_conflict_to_http(exc)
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
        raise baseline_conflict_to_http(exc)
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
