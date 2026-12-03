"""
Centralized Action Execution Orchestrator.
Aligned with ADR-021 (5-Tier Risk Classification), ADR-022 (Action Orchestrator),
ADR-029 (Process Ownership Protection), ADR-034 (Secret Redaction), and ADR-044 (Audit Trail).
"""
import time
from datetime import datetime, timezone
from typing import Any
from sqlalchemy.orm import Session

from app.core.security import ActionRiskLevel, classify_action_risk, sanitize_payload
from app.db.models import AuditLog, HistoricalEvent, Resource, ResourceCurrentState


def execute_controlled_action(
    db: Session,
    action_name: str,
    workspace_id: str | None = None,
    resource_id: str | None = None,
    params: dict[str, Any] | None = None,
    confirmed: bool = False,
    actor: str = "local_engineer",
    record_historical_event: bool = True,
) -> dict[str, Any]:
    """
    Execute an operational action through the 5-step safety gate:
    1. Risk Classification (ADR-021)
    2. Confirmation Gate for CONFIRMED / RESTRICTED actions
    3. Process Ownership Verification for service stop/restart (ADR-029)
    4. Secret Sanitization (ADR-034)
    5. Immutable Audit Trail Recording (ADR-044)
    """
    start_ts = time.perf_counter()
    actor = str(actor).strip() if (actor and str(actor).strip()) else "local_engineer"
    safe_params = sanitize_payload(params or {})
    risk = classify_action_risk(action_name)

    resource = db.query(Resource).filter(Resource.id == resource_id).first() if resource_id else None
    cur_state = (
        db.query(ResourceCurrentState).filter(ResourceCurrentState.resource_id == resource_id).first()
        if resource_id
        else None
    )

    # Gate 1: Block RESTRICTED actions unless explicitly overridden
    if risk == ActionRiskLevel.RESTRICTED and not safe_params.get("explicit_restricted_override"):
        duration_ms = int((time.perf_counter() - start_ts) * 1000)
        audit = AuditLog(
            workspace_id=workspace_id,
            resource_id=resource_id,
            actor=actor,
            action_name=action_name,
            risk_level=risk.value,
            execution_status="BLOCKED",
            sanitized_params=safe_params,
            outcome_summary=f"Blocked RESTRICTED action '{action_name}' by safety policy (ADR-021)",
            duration_ms=duration_ms,
        )
        db.add(audit)
        db.commit()
        return {
            "status": "BLOCKED",
            "risk_level": risk.value,
            "message": f"Action '{action_name}' is classified as RESTRICTED and blocked by default safety policy.",
            "audit_id": audit.id,
        }

    # Gate 2: Require confirmation for CONFIRMED risk level
    if risk == ActionRiskLevel.CONFIRMED and not confirmed:
        return {
            "status": "CONFIRMATION_REQUIRED",
            "risk_level": risk.value,
            "message": f"Action '{action_name}' is classified as CONFIRMED and requires explicit user confirmation.",
        }

    # Gate 3: Process Ownership Protection (ADR-029 & Blueprint Section 9)
    if action_name in ("service.stop", "service.restart") and cur_state:
        if cur_state.ownership_mode == "OBSERVED_EXTERNAL" and not safe_params.get("allow_external_override"):
            duration_ms = int((time.perf_counter() - start_ts) * 1000)
            audit = AuditLog(
                workspace_id=workspace_id,
                resource_id=resource_id,
                actor=actor,
                action_name=action_name,
                risk_level=risk.value,
                execution_status="BLOCKED",
                sanitized_params=safe_params,
                outcome_summary=(
                    f"Blocked '{action_name}' on external process (PID {cur_state.active_pid}) "
                    "not owned by Engineering Cockpit (ADR-029)."
                ),
                duration_ms=duration_ms,
            )
            db.add(audit)
            db.commit()
            return {
                "status": "BLOCKED",
                "risk_level": risk.value,
                "message": (
                    f"Safety Block (ADR-029): Process PID {cur_state.active_pid} is an Observed External Process "
                    "not spawned by Cockpit. Termination is blocked by default."
                ),
                "audit_id": audit.id,
            }

    # Execute safe registry / state transition actions
    outcome = f"Executed '{action_name}' successfully"
    if action_name == "registry.confirm_candidate" and resource:
        resource.registry_status = "REGISTERED"
        outcome = f"Confirmed candidate resource '{resource.canonical_name}' -> REGISTERED"
    elif action_name == "registry.archive_resource" and resource:
        resource.registry_status = "ARCHIVED"
        outcome = f"Archived resource '{resource.canonical_name}'"

    duration_ms = int((time.perf_counter() - start_ts) * 1000)
    audit = AuditLog(
        workspace_id=workspace_id,
        resource_id=resource_id,
        actor=actor,
        action_name=action_name,
        risk_level=risk.value,
        execution_status="SUCCEEDED",
        sanitized_params=safe_params,
        outcome_summary=outcome,
        duration_ms=duration_ms,
    )
    db.add(audit)
    if record_historical_event:
        db.add(
            HistoricalEvent(
                resource_id=resource_id,
                workspace_id=workspace_id,
                event_type="ACTION_EXECUTED",
                severity="INFO",
                summary=outcome,
                payload={"action": action_name, "risk_level": risk.value},
                occurred_at=datetime.now(timezone.utc),
            )
        )
    db.commit()

    return {
        "status": "SUCCEEDED",
        "risk_level": risk.value,
        "message": outcome,
        "audit_id": audit.id,
        "duration_ms": duration_ms,
    }

