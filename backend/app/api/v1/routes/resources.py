"""Resource quick-inspect, full detail and Git diff."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.adapters.git_adapter import inspect_git_diff, inspect_git_repository
from app.adapters.git_branch import BranchSwitchError, list_branches, switch_branch
from app.adapters.git_readiness import readiness
from app.api.v1.permissions import get_current_actor
from app.db.models import (
    Alert,
    AuditLog,
    HistoricalEvent,
    Resource,
    ResourceConfig,
    ResourceCurrentState,
    ResourceRelationship,
    WorkspaceResource,
)
from app.db.session import get_db
from app.core.security import sanitize_payload
from app.domains.quality.engine import (
    CANONICAL_TEST_REGISTRY,
)


from app.api.v1.routes.overview import (
    serialize_resource,
)

router = APIRouter()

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

    data = serialize_resource(res, st, assocs)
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

    base_info = serialize_resource(res, st, assocs)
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


def _repo_or_404(db: Session, resource_id: str) -> Path:
    res = db.query(Resource).filter(Resource.id == resource_id).first()
    if not res or res.resource_type != "REPOSITORY" or not res.physical_path:
        raise HTTPException(status_code=404, detail="Repository resource not found")
    return Path(res.physical_path)


@router.get("/repositories/git-checkouts")
def list_git_repository_ids(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Ids of registered repositories whose folder is a real Git checkout (has .git). Read-only, no git calls."""
    rows = db.query(Resource).filter(Resource.resource_type == "REPOSITORY", Resource.physical_path.isnot(None)).all()
    ids = [r.id for r in rows if (Path(r.physical_path) / ".git").exists()]
    return {"ids": ids}


@router.get("/resources/{resource_id}/services")
def get_repository_services(resource_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Services this repository produces (explicit PRODUCES relationship), for start/stop from the repo view."""
    repo = db.query(Resource).filter(Resource.id == resource_id).first()
    if not repo or repo.resource_type != "REPOSITORY":
        raise HTTPException(status_code=404, detail="Repository resource not found")
    rels = (
        db.query(ResourceRelationship)
        .filter(ResourceRelationship.source_resource_id == repo.id, ResourceRelationship.relationship_type == "PRODUCES")
        .all()
    )
    ids = [r.target_resource_id for r in rels]
    services = db.query(Resource).filter(Resource.id.in_(ids), Resource.resource_type == "SERVICE").all() if ids else []
    return {"services": [{"id": s.id, "canonical_name": s.canonical_name, "registry_status": s.registry_status} for s in services]}


@router.get("/resources/{resource_id}/git/branches")
def get_repository_branches(resource_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Read-only: local branches, current branch, and whether the working tree is clean."""
    try:
        return list_branches(_repo_or_404(db, resource_id))
    except BranchSwitchError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/resources/{resource_id}/git/checkout")
def post_repository_checkout(
    resource_id: str,
    payload: dict[str, Any],
    actor: str = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    Operator-initiated branch switch. Refused when the working tree has uncommitted changes.
    Every attempt, successful or not, is written to the audit log.
    """
    repo = _repo_or_404(db, resource_id)
    branch = str(payload.get("branch") or "").strip()
    started = datetime.now(UTC)
    try:
        result = switch_branch(repo, branch)
        status, summary, http_error = "SUCCEEDED", f"Switched {repo.name} to {branch}", None
    except BranchSwitchError as exc:
        result, status, summary, http_error = None, "FAILED", str(exc), exc
    db.add(AuditLog(
        resource_id=resource_id,
        actor=actor[:80],
        action_name="repository.checkout",
        risk_level="CONFIRMED",
        execution_status=status,
        sanitized_params={"branch": branch, "repo": repo.name},
        outcome_summary=summary[:2000],
        duration_ms=int((datetime.now(UTC) - started).total_seconds() * 1000),
        executed_at=started,
    ))
    db.commit()
    if http_error is not None:
        raise HTTPException(status_code=422, detail=str(http_error))
    return result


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


class BaseBranchRequest(BaseModel):
    branch: str = Field(min_length=1, max_length=200)


@router.get("/resources/{resource_id}/readiness")
def get_repository_readiness(resource_id: str, fetch: bool = Query(default=True), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Read-only: base branch vs remote, and whether the harness docs look out of date. `fetch` updates remote refs only."""
    res = db.query(Resource).filter(Resource.id == resource_id).first()
    if not res or res.resource_type != "REPOSITORY" or not res.physical_path:
        raise HTTPException(status_code=404, detail="Repository resource not found")
    stored = (res.metadata_json or {}).get("base_branch")
    try:
        return readiness(Path(res.physical_path), stored_base=stored, fetch=fetch)
    except BranchSwitchError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/resources/{resource_id}/base-branch")
def set_repository_base_branch(resource_id: str, req: BaseBranchRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Choose the base branch for a repo (e.g. dev for web-daily). It must exist locally; nothing else changes."""
    res = db.query(Resource).filter(Resource.id == resource_id).first()
    if not res or res.resource_type != "REPOSITORY" or not res.physical_path:
        raise HTTPException(status_code=404, detail="Repository resource not found")
    local = set(list_branches(Path(res.physical_path))["branches"])
    if req.branch not in local:
        raise HTTPException(status_code=422, detail=f"Branch '{req.branch}' does not exist locally")
    res.metadata_json = {**(res.metadata_json or {}), "base_branch": req.branch}
    db.commit()
    return {"base_branch": req.branch}


class LayerRequest(BaseModel):
    layer: str = Field(min_length=1, max_length=20)


@router.get("/resources/{resource_id}/layer")
def get_repository_layer(resource_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """The confirmed layer (if any) and the suggestion from project signatures."""
    from app.domains.discovery.scanner import detect_project_signatures
    from app.domains.repos.layers import LAYERS, suggest_layer

    res = db.query(Resource).filter(Resource.id == resource_id).first()
    if not res or res.resource_type != "REPOSITORY" or not res.physical_path:
        raise HTTPException(status_code=404, detail="Repository resource not found")
    suggestion = suggest_layer(detect_project_signatures(Path(res.physical_path)))
    return {
        "layer": (res.metadata_json or {}).get("layer"),
        "suggested": suggestion["layer"],
        "reason": suggestion["reason"],
        "options": list(LAYERS),
    }


@router.post("/resources/{resource_id}/layer")
def set_repository_layer(resource_id: str, req: LayerRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Confirm the layer of a repo (frontend, backend, shared, infra, other). Agents read this to know where to look."""
    from app.domains.repos.layers import validate_layer

    res = db.query(Resource).filter(Resource.id == resource_id).first()
    if not res or res.resource_type != "REPOSITORY":
        raise HTTPException(status_code=404, detail="Repository resource not found")
    try:
        layer = validate_layer(req.layer)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    res.metadata_json = {**(res.metadata_json or {}), "layer": layer}
    db.commit()
    return {"layer": layer}
