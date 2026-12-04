"""
Canonical ORM Models (11 Tables).
Aligned with Technical_Spec_v0.1.md and ADR-008 through ADR-056.
"""
import uuid
from datetime import datetime, timezone
from typing import Any
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.db.session import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Workspace(Base):
    """ADR-002..007: Logical Engineering Environment Boundary."""
    __tablename__ = "workspaces"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    slug: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    lifecycle_status: Mapped[str] = mapped_column(String(32), default="ACTIVE")  # DRAFT | ACTIVE | ARCHIVED
    root_paths: Mapped[list[str]] = mapped_column(JSON, default=list)
    isolation_policy: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class Resource(Base):
    """ADR-008..012: Single Global Registry Identity for any Engineering Resource."""
    __tablename__ = "resources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    resource_type: Mapped[str] = mapped_column(String(48), index=True)
    # REPOSITORY | APPLICATION | SERVICE | DATABASE | ENVIRONMENT | TEST_CONFIG | BUILD_CONFIG | AI_AGENT
    canonical_name: Mapped[str] = mapped_column(String(200), index=True)
    fingerprint: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    physical_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    registry_status: Mapped[str] = mapped_column(String(32), index=True, default="CANDIDATE")
    # DISCOVERED | CANDIDATE | REGISTERED | CHANGED | UNAVAILABLE | ARCHIVED (ADR-010)
    metadata_json: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)
    last_discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class WorkspaceResource(Base):
    """ADR-008 & ADR-009: Primary + Shared Workspace Association."""
    __tablename__ = "workspace_resources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    resource_id: Mapped[str] = mapped_column(String(36), ForeignKey("resources.id", ondelete="CASCADE"), index=True)
    association_type: Mapped[str] = mapped_column(String(24), default="PRIMARY")  # PRIMARY | SHARED
    associated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ResourceRelationship(Base):
    """ADR-015: Explicit Directed Resource Relationship Graph."""
    __tablename__ = "resource_relationships"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    source_resource_id: Mapped[str] = mapped_column(String(36), ForeignKey("resources.id", ondelete="CASCADE"), index=True)
    target_resource_id: Mapped[str] = mapped_column(String(36), ForeignKey("resources.id", ondelete="CASCADE"), index=True)
    relationship_type: Mapped[str] = mapped_column(String(48), index=True)
    # PRODUCES | RUNS_AS | DEPENDS_ON | DEPLOYED_TO | TESTS | DOCUMENTS
    discovery_source: Mapped[str] = mapped_column(String(32), default="AUTO_DETECTED")  # AUTO_DETECTED | USER_DEFINED
    is_validated: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ResourceConfig(Base):
    """ADR-009, ADR-035 & ADR-049: Versioned Resource Configuration & Toolchain Overrides."""
    __tablename__ = "resource_configs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    resource_id: Mapped[str] = mapped_column(String(36), ForeignKey("resources.id", ondelete="CASCADE"), index=True)
    workspace_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True)
    revision_number: Mapped[int] = mapped_column(Integer, default=1)
    config_payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    change_reason: Mapped[str] = mapped_column(String(300), default="Initial configuration")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ResourceCurrentState(Base):
    """ADR-019 & ADR-029: Fast 1-to-1 Current State & Process Ownership Lookup."""
    __tablename__ = "resource_current_states"

    resource_id: Mapped[str] = mapped_column(String(36), ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True)
    health_status: Mapped[str] = mapped_column(String(32), default="UNKNOWN")
    # HEALTHY | WARNING | CRITICAL | STOPPED | STALE | UNAVAILABLE | UNKNOWN
    ownership_mode: Mapped[str] = mapped_column(String(32), default="UNMANAGED")
    # MANAGED | OBSERVED_EXTERNAL | UNMANAGED (ADR-029)
    active_pid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    state_summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    last_checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_reconciled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class HistoricalEvent(Base):
    """ADR-019: Append-Only Important State Transitions & Engineering Events."""
    __tablename__ = "historical_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    resource_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("resources.id", ondelete="SET NULL"), nullable=True, index=True)
    workspace_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True, index=True)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    severity: Mapped[str] = mapped_column(String(24), default="INFO")  # INFO | WARNING | CRITICAL
    summary: Mapped[str] = mapped_column(String(400))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class MonitoringSnapshot(Base):
    """ADR-019: Bounded Rolling Telemetry Snapshots."""
    __tablename__ = "monitoring_snapshots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    resource_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("resources.id", ondelete="CASCADE"), nullable=True, index=True)
    cpu_percent: Mapped[float] = mapped_column(Float, default=0.0)
    memory_mb: Mapped[float] = mapped_column(Float, default=0.0)
    response_time_ms: Mapped[int] = mapped_column(Integer, default=0)
    custom_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class Alert(Base):
    """ADR-020: Centralized Alert Management with Lifecycle & Deduplication."""
    __tablename__ = "alerts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    resource_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("resources.id", ondelete="SET NULL"), nullable=True, index=True)
    workspace_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True, index=True)
    rule_code: Mapped[str] = mapped_column(String(80), index=True)
    fingerprint: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    severity: Mapped[str] = mapped_column(String(24), default="WARNING")  # INFO | WARNING | CRITICAL
    lifecycle_status: Mapped[str] = mapped_column(String(32), default="OPEN", index=True)
    # OPEN | ACKNOWLEDGED | SUPPRESSED | RESOLVED
    occurrence_count: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(String(250))
    message: Mapped[str] = mapped_column(Text)
    first_triggered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_triggered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DriftTaskClaim(Base):
    """A workspace operator's claim on one drift scope ("I am fixing this").

    Status is not stored: it is derived from the live drift plan on every read, so a
    claim whose scope has disappeared from the audit shows as resolved.
    """
    __tablename__ = "drift_task_claims"
    __table_args__ = (UniqueConstraint("workspace_id", "scope_key", name="uq_drift_task_claim_scope"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(String(36), index=True)
    scope_key: Mapped[str] = mapped_column(String(160))
    claimed_by: Mapped[str] = mapped_column(String(80))
    claimed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DriftTaskDispatch(Base):
    """One run of a local agent on a claimed drift task, inside its own git worktree."""
    __tablename__ = "drift_task_dispatches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(String(36), index=True)
    scope_key: Mapped[str] = mapped_column(String(160), index=True)
    repo_name: Mapped[str] = mapped_column(String(200))
    actor: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(16))  # RUNNING | SUCCEEDED | FAILED
    branch: Mapped[str] = mapped_column(String(200))
    worktree_path: Mapped[str] = mapped_column(String(500))
    log_path: Mapped[str] = mapped_column(String(500))
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditLog(Base):
    """ADR-021, ADR-022 & ADR-044: Immutable Action & Security Audit Trail."""
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    resource_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(80), default="local_engineer")
    action_name: Mapped[str] = mapped_column(String(120), index=True)
    risk_level: Mapped[str] = mapped_column(String(32))  # READ_ONLY | SAFE | CONTROLLED | CONFIRMED | RESTRICTED
    execution_status: Mapped[str] = mapped_column(String(32))  # SUCCEEDED | FAILED | BLOCKED
    sanitized_params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    outcome_summary: Mapped[str] = mapped_column(Text, default="")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class EngineeringSession(Base):
    """Phase 5 / firstofall.html Killer Feature: Contextual Engineering Session & Handoff."""
    __tablename__ = "engineering_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)  # e.g. SESSION #WMS-2026-001
    workspace_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True)
    title: Mapped[str] = mapped_column(String(250))
    status: Mapped[str] = mapped_column(String(32), default="ACTIVE")  # ACTIVE | PAUSED | HANDOFF_READY | COMPLETED
    active_resource_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    git_branch_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    agent_prompt_history: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    handoff_notes: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkTask(Base):
    """One unit of work, from receipt to submission. Stages are defined in domains/tasks/work_tasks.py."""
    __tablename__ = "work_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    stage: Mapped[str] = mapped_column(String(32), default="RECEIVED", index=True)
    stage_history: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    stage_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    workspace_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True, index=True)
    # Registered repos picked for this task (canonical names). Optional; can be filled in later.
    repo_names: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")
    # Repos that do not exist yet: [{"name": ..., "purpose": ...}]. Not checked against git.
    planned_repos: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, server_default="[]")
