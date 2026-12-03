"""
Controlled Baseline Lifecycle Service (Phase H2.5-C).
Aligned with ADR-059, ADR-060, and Phase H2.5-B.3.3.

Implements:
- Candidate baseline creation with CCBH-1 hashing and strict metadata isolation.
- Evidence gating and drift acceptance validation with URN set digest matching.
- Atomic promotion transaction with SQLite BEGIN IMMEDIATE write reservation lock.
- Connection invalidation on rollback failure to prevent returning poisoned DBAPI handles.
- Module-level promotion mutex (_BASELINE_PROMOTION_LOCK).
- Supersession and atomic active-baseline swap.
- Baseline deactivation and historical event / audit logging.
- Literal legacy H1 baseline fingerprint predicate.
- Monotonic revision sequencing isolating runtime configurations.
- Sanitized out-of-band failure logging.
"""
from __future__ import annotations

from collections import defaultdict
import copy
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import hashlib
import logging
import re
import secrets
import threading
from typing import Any, Generator
from contextlib import contextmanager

from sqlalchemy import func, select, or_, and_, desc
from sqlalchemy.engine import Connection
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db.models import ResourceConfig, HistoricalEvent, AuditLog, Resource, Workspace, ResourceRelationship, WorkspaceResource
from app.db.session import SessionLocal
from app.domains.governance.canonical_hasher import (
    compute_ccbh1_snapshot_hash,
    compute_urn_set_digest,
    compute_decommission_target_digest,
    CanonicalHashCollisionError,
    DuplicateURNAcceptanceError,
    StructuralValidationError,
)
from app.domains.governance.classifier.unified_classifier import audit_workspace_unified_drift
from app.domains.governance.baseline_schemas import VALID_LIMITATION_CATEGORIES_BY_DOMAIN

logger = logging.getLogger(__name__)

# In-memory single-use challenge store for legacy baseline decommission ceremony (H2.5-D.2.3.13)
_CHALLENGE_STORE_LOCK = threading.Lock()
_ACTIVE_CHALLENGES: dict[str, dict[str, Any]] = {}


# Canonical shared mutex for baseline creation and promotion serialization (ADR-060)
_PROMOTION_CONCURRENCY_LOCK = threading.Lock()
_BASELINE_PROMOTION_LOCK = _PROMOTION_CONCURRENCY_LOCK


class BaselineBusyError(Exception):
    """Raised when SQLite write reservation lock or promotion mutex is busy."""
    pass


class BaselineConflictError(Exception):
    """Raised on state or identity conflicts (HTTP 409)."""
    def __init__(self, message: str, error_code: str = "E_CONFLICT", detail: str | None = None):
        super().__init__(message)
        self.error_code = error_code
        self.detail = detail or message


class BaselineGatingError(Exception):
    """Raised when candidate baseline promotion is blocked by gating rules."""
    def __init__(self, message: str, gating_reasons: list[str] | None = None, error_code: str = "E_GATING_BLOCKED"):
        super().__init__(message)
        self.gating_reasons = gating_reasons or []
        self.error_code = error_code


class BaselineInternalError(Exception):
    """Raised on internal transaction failures (HTTP 500)."""
    pass


# Canonical Failure Catalog for Sanitized Out-of-Band Audit Logging
FAILURE_ERROR_CATALOG: dict[str, str] = {
    "E_GATING_CRITICAL_DRIFT": "Confirmed CRITICAL contract drift detected; promotion blocked.",
    "E_GATING_UNACCEPTED_HIGH": "Unaccepted HIGH contract drift detected; acceptance record required.",
    "E_DIGEST_DESYNCHRONIZED": "Live evidence digest does not match expected digest; re-audit required.",
    "E_ACCEPTANCE_EXPIRED": "Drift acceptance record has expired; renewed approval required.",
    "E_URN_DIGEST_MISMATCH": "Covered URN set shifted since approval; acceptance invalid.",
    "E_SEVERITY_CONFIDENCE_SHIFT": "Finding risk severity or confidence shifted since approval.",
    "E_SQLITE_BUSY_TIMEOUT": "Database write reservation lock busy/timed out after 15000ms.",
    "E_CANDIDATE_CORRUPT": "Candidate snapshot hash failed CCBH-1 verification.",
    "E_CANDIDATE_NOT_FOUND": "Specified candidate baseline was not found or has invalid status.",
    "E_INTERNAL_TRANSACTION_FAILURE": "Internal database transaction error during state swap.",
    "E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED": "Active baseline failed immutable audit log provenance verification.",
    "E_LEGACY_MIGRATION_ACK_STALE": "Decommission challenge nonce is expired, consumed, or invalid.",
    "E_LEGACY_MIGRATION_ACK_INVALID": "Decommission challenge parameter invalid or clock skew detected.",
    "E_LEGACY_MIGRATION_ACTOR_MISMATCH": "Confirming principal does not match challenge issuing principal.",
    "E_LEGACY_MIGRATION_STATEMENT_INVALID": "Operator affirmation statement does not match exact required text.",
    "E_LEGACY_MIGRATION_DIGEST_MISMATCH": "Decommission target identity digest does not match issued challenge.",
    "E_LEGACY_MIGRATION_TARGET_STALE": "Target legacy baseline was mutated or already deactivated.",
    "E_LEGACY_MIGRATION_AUDIT_FAILED": "Primary audit log persistence failed during decommission.",
}


def _now() -> datetime:
    """Return current UTC timestamp."""
    return datetime.now(timezone.utc)


CONSTRAINED_RFC3339_REGEX = re.compile(
    r"^(?!0000)([0-9]{4})-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])"
    r"T([01][0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9])"
    r"(\.[0-9]{1,6})?"
    r"(Z|(\+(0[0-9]|1[0-9]|2[0-3]):[0-5][0-9]|-(?!00:00)(0[0-9]|1[0-9]|2[0-3]):[0-5][0-9]))\Z",
    re.ASCII,
)


def parse_constrained_rfc3339_utc(raw_value: Any) -> datetime:
    """
    Parse a string into a timezone-aware UTC datetime under the Constrained RFC 3339 Profile.
    Strictly enforces:
    - Non-empty string input.
    - Full-string match terminating at absolute end-of-string (\\Z).
    - Non-zero 4-digit year, ASCII digits only.
    - Mandatory uppercase 'T' separator (rejects space).
    - Mandatory uppercase 'Z' or explicit numeric offset (rejects naive strings, lowercase 'z').
    - Strict rejection of RFC 3339 Section 4.3 undisclosed offset '-00:00'.
    - Rejection of leap seconds (:60) and fractional seconds exceeding 6 digits.
    - Calendar validation via datetime.fromisoformat (rejects invalid dates like Feb 30).
    - Deterministic normalization to UTC via .astimezone(timezone.utc).
    """
    if not isinstance(raw_value, str):
        raise ValueError(f"Timestamp must be a string, got {type(raw_value).__name__}")

    if not CONSTRAINED_RFC3339_REGEX.fullmatch(raw_value):
        raise ValueError(f"Timestamp does not conform to constrained RFC 3339 profile: '{raw_value}'")

    try:
        dt = datetime.fromisoformat(raw_value)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"Invalid calendar date or timestamp value: '{raw_value}'") from exc

    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        raise ValueError(f"Timezone-naive timestamp rejected: '{raw_value}'")

    return dt.astimezone(timezone.utc)


def is_legacy_h1_baseline_predicate(
    revision_number: int,
    status: str | None,
    snapshot_hash: str | None,
    summary: Any,
    config_type: Any,
    schema_version: Any,
) -> bool:
    """
    Literal predicate verifying legacy Phase H1 baseline configurations:
    1. revision_number in (1, 2)
    2. status in ('CANDIDATE', 'VALIDATED')
    3. snapshot_hash is a valid 64-character lowercase hexadecimal SHA-256 string
    4. summary is not None and isinstance(summary, dict)
    5. config_type is None
    6. schema_version is None
    Runtime toolchain configs (e.g. PHP/Composer) are strictly excluded.
    """
    is_valid_hex_sha256 = (
        isinstance(snapshot_hash, str)
        and len(snapshot_hash) == 64
        and all(c in "0123456789abcdef" for c in snapshot_hash)
    )
    return (
        revision_number in (1, 2)
        and status in ("CANDIDATE", "VALIDATED")
        and is_valid_hex_sha256
        and summary is not None
        and isinstance(summary, dict)
        and config_type is None
        and schema_version is None
    )


def is_legacy_h1_baseline(config: ResourceConfig) -> bool:
    """Check if a ResourceConfig row matches the verified legacy H1 baseline fingerprint."""
    payload = config.config_payload or {}
    return is_legacy_h1_baseline_predicate(
        revision_number=config.revision_number,
        status=payload.get("status"),
        snapshot_hash=payload.get("snapshot_hash"),
        summary=payload.get("summary"),
        config_type=payload.get("config_type"),
        schema_version=payload.get("schema_version"),
    )


KNOWN_NON_BASELINE_TYPES = frozenset({
    "RUNTIME_TOOLCHAIN",
    "PHP_RUNTIME_CONFIG",
    "ENV_CONFIG",
    "DATABASE_CONFIG",
    "INFRASTRUCTURE_CONFIG",
    "HARNESS_ENVIRONMENT",
})


def classify_and_verify_active_anchors(active_rows: list[ResourceConfig]) -> ResourceConfig | None:
    """
    Execute strict five-tier identity precedence and active-baseline integrity verification.
    Returns the single active modern baseline if valid, or None if the anchor is empty.
    Raises BaselineConflictError on any violation or corrupt state.
    """
    if not active_rows:
        return None

    # Tier 1: MALFORMED
    for r in active_rows:
        payload = r.config_payload
        if not isinstance(payload, dict):
            raise BaselineConflictError(
                f"Anchor configuration #{r.revision_number} payload is malformed (not a dict)",
                error_code="E_CONFLICT",
                detail="Malformed configuration payload on anchor",
            )

    # Tier 2: UNKNOWN
    for r in active_rows:
        ctype = r.config_payload.get("config_type")
        if (
            isinstance(ctype, str)
            and ctype != ""
            and ctype != "HARNESS_BASELINE"
            and ctype not in KNOWN_NON_BASELINE_TYPES
            and not any(ctype.startswith(p) for p in ("RUNTIME_", "ENV_"))
        ):
            raise BaselineConflictError(
                f"Anchor configuration #{r.revision_number} has unrecognized config_type '{ctype}'",
                error_code="E_CONFLICT",
                detail=f"Unrecognized config_type '{ctype}' on anchor",
            )

    # Tier 3: UNCLASSIFIED (3-A: Ambiguous Legacy, 3-B: Pure Unclassified)
    for r in active_rows:
        ctype = r.config_payload.get("config_type")
        if ctype is None or ctype == "":
            if is_legacy_h1_baseline(r):
                raise BaselineConflictError(
                    f"Target anchor contains active ambiguous legacy configuration #{r.revision_number}",
                    error_code="E_ACTIVE_AMBIGUOUS_LEGACY_CONFIG",
                    detail="Active configuration matches historical H1 baseline fingerprint; manual migration required",
                )
            else:
                raise BaselineConflictError(
                    f"Anchor configuration #{r.revision_number} identity is unclassified",
                    error_code="E_CONFLICT",
                    detail="Configuration lacks config_type and does not match historical baseline heuristic",
                )

    # Tier 4: EXPLICIT NON-BASELINE
    for r in active_rows:
        ctype = r.config_payload.get("config_type")
        if ctype in KNOWN_NON_BASELINE_TYPES or (isinstance(ctype, str) and any(ctype.startswith(p) for p in ("RUNTIME_", "ENV_"))):
            raise BaselineConflictError(
                f"Anchor is occupied by an explicit non-baseline configuration #{r.revision_number} ('{ctype}')",
                error_code="E_CONFLICT",
                detail=f"Active non-baseline config of type '{ctype}' occupies anchor",
            )

    # Tier 5: MULTIPLE ACTIVE BASELINES / STRUCTURAL CARDINALITY
    if len(active_rows) > 1:
        raise BaselineConflictError(
            f"Anchor cardinality violation: {len(active_rows)} active configurations found",
            error_code="E_CONFLICT",
            detail=f"Anchor has {len(active_rows)} active rows; single active invariant violated",
        )

    # Exactly one modern active baseline
    active_baseline = active_rows[0]
    payload = active_baseline.config_payload

    # Verify Active Baseline Integrity:
    # 1. Stored snapshot hash format
    stored_hash = payload.get("snapshot_hash")
    if not (isinstance(stored_hash, str) and len(stored_hash) == 64 and all(c in "0123456789abcdef" for c in stored_hash)):
        raise BaselineConflictError(
            "Active baseline snapshot hash format invalid",
            error_code="E_CONFLICT",
            detail="Active baseline snapshot hash is not 64-hex SHA-256",
        )

    # 2. CCBH-1 Structural & Recomputed Hash Equality
    try:
        computed_hash = compute_ccbh1_snapshot_hash(payload)
    except (StructuralValidationError, TypeError, ValueError) as err:
        raise BaselineConflictError(
            f"Active baseline payload failed CCBH-1 structural validation: {err}",
            error_code="E_CONFLICT",
            detail=str(err),
        )

    if computed_hash != stored_hash:
        raise BaselineConflictError(
            "Active baseline CCBH-1 snapshot hash mismatch",
            error_code="E_CONFLICT",
            detail=f"Stored hash '{stored_hash[:8]}' != recomputed hash '{computed_hash[:8]}'",
        )

    # 3. Stored unified_evidence_digest format
    ev_digest = payload.get("unified_evidence_digest")
    if not (isinstance(ev_digest, str) and len(ev_digest) == 64 and all(c in "0123456789abcdef" for c in ev_digest)):
        raise BaselineConflictError(
            "Active baseline unified evidence digest format invalid",
            error_code="E_CONFLICT",
            detail="Active baseline unified_evidence_digest is not 64-hex SHA-256",
        )

    return active_baseline


def _normalize_utc_dt(dt: datetime | None) -> datetime | None:
    """Normalize datetime to timezone-aware UTC datetime for bit-exact instant comparison."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _find_anchor_resource(db: Session, workspace_id: str, anchor_resource_id: str | None = None) -> Resource:
    """Resolve target anchor gateway/service resource in workspace."""
    if anchor_resource_id:
        wr = (
            db.query(WorkspaceResource)
            .filter(
                WorkspaceResource.workspace_id == workspace_id,
                WorkspaceResource.resource_id == anchor_resource_id,
            )
            .first()
        )
        if not wr:
            raise ValueError(f"Anchor resource '{anchor_resource_id}' not found in workspace")
        anchor = db.query(Resource).filter(Resource.id == anchor_resource_id).first()
    else:
        anchor = (
            db.query(Resource)
            .join(WorkspaceResource, WorkspaceResource.resource_id == Resource.id)
            .filter(
                WorkspaceResource.workspace_id == workspace_id,
                Resource.resource_type.in_(["SERVICE", "GATEWAY"])
            )
            .first()
        )
        if not anchor:
            anchor = (
                db.query(Resource)
                .join(WorkspaceResource, WorkspaceResource.resource_id == Resource.id)
                .filter(WorkspaceResource.workspace_id == workspace_id)
                .first()
            )
    if not anchor:
        raise ValueError(f"Cannot anchor baseline: No resources exist in workspace '{workspace_id}'")
    return anchor


def verify_active_baseline_audit_provenance(db: Session, active_baseline: ResourceConfig) -> None:
    """
    Verify trusted baseline provenance (Phase H2.5-D.2.3.13 / WP-B.2.6 Section 4).
    Validates P5: Active baseline must have an immutable, authoritative AuditLog record
    matching its exact identity, snapshot hash, evidence digest, actor, and historical lineage.
    Fails closed with E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED if any invariant is violated.
    """
    if active_baseline is None:
        return

    if is_legacy_h1_baseline(active_baseline):
        raise BaselineConflictError(
            "Cannot verify audit provenance for ambiguous legacy baseline",
            error_code="E_ACTIVE_AMBIGUOUS_LEGACY_CONFIG",
        )

    # 1. Active Cardinality (I_6 / C_10): Exactly one active configuration on anchor
    active_count = (
        db.query(func.count(ResourceConfig.id))
        .filter(
            ResourceConfig.workspace_id == active_baseline.workspace_id,
            ResourceConfig.resource_id == active_baseline.resource_id,
            ResourceConfig.is_active == True,
        )
        .scalar()
    )
    if active_count != 1:
        raise BaselineConflictError(
            f"P5 active cardinality violation: expected exactly 1 active baseline on anchor, found {active_count}",
            error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
            detail=f"Active row count on anchor '{active_baseline.resource_id}' is {active_count}",
        )

    # 2. Query AuditLogs (C_1 / I_2): Exactly one matching HARNESS_BASELINE_PROMOTED record
    audits = (
        db.query(AuditLog)
        .filter(
            AuditLog.workspace_id == active_baseline.workspace_id,
            AuditLog.resource_id == active_baseline.resource_id,
            AuditLog.action_name == "HARNESS_BASELINE_PROMOTED",
            AuditLog.execution_status == "SUCCEEDED",
        )
        .all()
    )
    matching_audits = [
        a for a in audits
        if a.sanitized_params
        and a.sanitized_params.get("candidate_id") == active_baseline.id
        and a.sanitized_params.get("revision_number") == active_baseline.revision_number
    ]
    if len(matching_audits) != 1:
        raise BaselineConflictError(
            f"P5 AuditLog cardinality violation: expected exactly 1 promotion audit record, found {len(matching_audits)}",
            error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
            detail=f"Found {len(matching_audits)} promotion audit records for candidate '{active_baseline.id}'",
        )

    audit = matching_audits[0]
    params = audit.sanitized_params or {}
    payload = active_baseline.config_payload or {}

    # 3. Candidate Identity & Revision (C_2 / I_2)
    if params.get("candidate_id") != active_baseline.id or params.get("revision_number") != active_baseline.revision_number:
        raise BaselineConflictError(
            "P5 Candidate identity or revision mismatch in AuditLog params",
            error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
        )

    # 4. Snapshot Hash & Evidence Digest Parity (C_3 / I_3)
    if params.get("snapshot_hash") != payload.get("snapshot_hash") or params.get("evidence_digest") != payload.get("unified_evidence_digest"):
        raise BaselineConflictError(
            "P5 Cryptographic snapshot hash or evidence digest mismatch between AuditLog and active baseline",
            error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
        )

    # 5. Workspace and Anchor Identity (C_4 / I_4)
    if audit.workspace_id != active_baseline.workspace_id or audit.resource_id != active_baseline.resource_id:
        raise BaselineConflictError(
            "P5 Workspace or anchor resource mismatch in AuditLog record",
            error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
        )

    # 6. Actor Binding (C_5)
    if audit.actor != payload.get("promoted_by"):
        raise BaselineConflictError(
            "P5 Actor binding mismatch between AuditLog and active baseline payload",
            error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
        )

    # 7. Check Supersession Lineage: Replacement vs Initial
    superseded_id = params.get("superseded_id")
    superseded_rev = params.get("superseded_revision")

    if superseded_id is not None or superseded_rev is not None:
        # Replacement Baseline Predicate (C_1 - C_10)
        if superseded_id is None or superseded_rev is None:
            raise BaselineConflictError(
                "P5 Supersession field divergence: superseded_id and superseded_revision must both be non-null",
                error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
            )

        # Monotonicity check (C_6)
        if not (isinstance(superseded_rev, int) and superseded_rev < active_baseline.revision_number):
            raise BaselineConflictError(
                f"P5 Monotonicity violation: superseded_rev {superseded_rev} >= active revision {active_baseline.revision_number}",
                error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
            )

        # Historical ResourceConfig Identity and State (C_7)
        hist_cfg = (
            db.query(ResourceConfig)
            .filter(
                ResourceConfig.id == superseded_id,
                ResourceConfig.resource_id == active_baseline.resource_id,
                ResourceConfig.workspace_id == active_baseline.workspace_id,
                ResourceConfig.revision_number == superseded_rev,
            )
            .first()
        )
        if not hist_cfg:
            raise BaselineConflictError(
                f"P5 Historical superseded ResourceConfig '{superseded_id}' rev #{superseded_rev} not found",
                error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
            )
        if hist_cfg.is_active:
            raise BaselineConflictError(
                f"P5 Historical superseded ResourceConfig '{superseded_id}' rev #{superseded_rev} is still marked active",
                error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
            )

        # HistoricalEvent Transition Identity (C_8)
        events = (
            db.query(HistoricalEvent)
            .filter(
                HistoricalEvent.workspace_id == active_baseline.workspace_id,
                HistoricalEvent.resource_id == active_baseline.resource_id,
                HistoricalEvent.event_type == "BASELINE_SUPERSEDED",
            )
            .all()
        )
        matching_events = [
            e for e in events
            if e.payload
            and e.payload.get("superseded_baseline_id") == superseded_id
            and e.payload.get("superseded_revision") == superseded_rev
            and e.payload.get("new_baseline_id") == active_baseline.id
            and e.payload.get("new_revision") == active_baseline.revision_number
        ]
        if not matching_events:
            raise BaselineConflictError(
                "P5 HistoricalEvent BASELINE_SUPERSEDED transition record not found or divergent",
                error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
            )
        trans_event = matching_events[0]

        # Equivalent-Instant Consistency (C_9)
        promoted_at_raw = params.get("promoted_at")
        if not promoted_at_raw:
            raise BaselineConflictError(
                "P5 Missing promoted_at in AuditLog params",
                error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
            )
        try:
            promoted_at_dt = parse_constrained_rfc3339_utc(promoted_at_raw)
        except Exception as exc:
            raise BaselineConflictError(
                f"P5 Malformed promoted_at timestamp: {exc}",
                error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
            )

        if _normalize_utc_dt(promoted_at_dt) != _normalize_utc_dt(audit.executed_at) or _normalize_utc_dt(audit.executed_at) != _normalize_utc_dt(trans_event.occurred_at):
            raise BaselineConflictError(
                "P5 Equivalent-instant timestamp mismatch between promoted_at, executed_at, and transition occurred_at",
                error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
            )

    else:
        # Initial Baseline Predicate (I_1 - I_6)
        if params.get("superseded_id") is not None or params.get("superseded_revision") is not None:
            raise BaselineConflictError(
                "P5 Initial baseline must have null supersession fields in AuditLog",
                error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
            )

        # HistoricalEvent Promotion Expectation (I_4)
        events = (
            db.query(HistoricalEvent)
            .filter(
                HistoricalEvent.workspace_id == active_baseline.workspace_id,
                HistoricalEvent.resource_id == active_baseline.resource_id,
                HistoricalEvent.event_type == "BASELINE_PROMOTED",
            )
            .all()
        )
        matching_events = [
            e for e in events
            if e.payload
            and e.payload.get("baseline_id") == active_baseline.id
            and e.payload.get("revision_number") == active_baseline.revision_number
            and e.payload.get("superseded_revision") is None
        ]
        if not matching_events:
            raise BaselineConflictError(
                "P5 HistoricalEvent BASELINE_PROMOTED record not found for initial baseline",
                error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
            )
        promo_event = matching_events[0]

        # Equivalent-Instant Consistency (I_5)
        promoted_at_raw = params.get("promoted_at")
        if not promoted_at_raw:
            raise BaselineConflictError(
                "P5 Missing promoted_at in AuditLog params",
                error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
            )
        try:
            promoted_at_dt = parse_constrained_rfc3339_utc(promoted_at_raw)
        except Exception as exc:
            raise BaselineConflictError(
                f"P5 Malformed promoted_at timestamp: {exc}",
                error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
            )

        if _normalize_utc_dt(promoted_at_dt) != _normalize_utc_dt(audit.executed_at) or _normalize_utc_dt(audit.executed_at) != _normalize_utc_dt(promo_event.occurred_at):
            raise BaselineConflictError(
                "P5 Equivalent-instant timestamp mismatch between promoted_at, executed_at, and promotion occurred_at",
                error_code="E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED",
            )


def get_next_baseline_revision(db: Session, workspace_id: str, anchor_id: str) -> int:
    """
    Compute next monotonic revision number restricted strictly to:
    1. Verified legacy H1 baseline snapshots (Revisions 1 & 2 with legacy payload fingerprint).
    2. Modern HARNESS_BASELINE configurations.
    All runtime configurations (PHP toolchains) are excluded.
    """
    configs = (
        db.query(ResourceConfig)
        .filter(
            ResourceConfig.workspace_id == workspace_id,
            ResourceConfig.resource_id == anchor_id,
        )
        .all()
    )

    baseline_revisions: list[int] = []
    for cfg in configs:
        payload = cfg.config_payload or {}
        if payload.get("config_type") == "HARNESS_BASELINE":
            baseline_revisions.append(cfg.revision_number)
        elif is_legacy_h1_baseline(cfg):
            baseline_revisions.append(cfg.revision_number)

    return (max(baseline_revisions) + 1) if baseline_revisions else 1


@contextmanager
def atomic_promotion_transaction(db: Session) -> Generator[Connection, None, None]:
    """
    Context manager managing exclusive SQLite BEGIN IMMEDIATE write transaction.
    
    Guarantees:
    - Session isolation: verifies cleanliness; resets any uncommitted deferred read transaction before acquiring lock.
    - Write reservation: acquires SQLite BEGIN IMMEDIATE write lock immediately.
    - Robust failure cleanup: across all exit paths (Exception, BaseException, lock timeout),
      db.rollback() is executed.
    - Connection invalidation: if rollback fails (e.g. broken connection), the DBAPI connection
      is explicitly invalidated so it is discarded from the pool.
    - Original exception preservation: rollback errors never mask the root failure.
    - Session ownership: caller's session is never closed by service code (db.close() omitted).
    """
    conn = None
    committed = False

    # 0. Verify session cleanliness before transaction entry
    if db.dirty or db.new or db.deleted:
        raise BaselineConflictError(
            "Session has pending uncommitted changes; cannot begin baseline transaction",
            error_code="E_CONFLICT",
            detail="Session has uncommitted dirty, new, or deleted objects"
        )

    try:
        # 1. Reset any implicit deferred read transaction open on the session
        if db.in_transaction():
            db.rollback()

        # 2. Obtain connection directly from session
        conn = db.connection()

        # 3. Acquire SQLite write reservation lock on the exact connection
        try:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        except OperationalError as exc:
            err_msg = str(exc).lower()
            if "locked" in err_msg or "busy" in err_msg:
                raise BaselineBusyError(
                    "SQLite write reservation lock busy/timeout after 15000ms"
                ) from exc
            raise

        yield conn

        # 4. Commit closes both ORM session dirty state and underlying DBAPI transaction
        db.commit()
        committed = True
    finally:
        # 5. Guaranteed cleanup on ANY failure path
        if not committed:
            if conn is not None:
                try:
                    db.rollback()
                except Exception as rb_exc:
                    logger.warning(f"Rollback failed during promotion cleanup: {rb_exc}. Invalidating connection.")
                    try:
                        conn.invalidate()
                    except Exception:
                        pass


def log_promotion_failure_out_of_band(
    workspace_id: str,
    anchor_id: str,
    actor: str,
    candidate_id: str,
    expected_digest: str,
    error_code: str,
    detail_msg: str = "",
) -> None:
    """
    Log promotion failures out-of-band in a separate short-lived session.
    Guarantees that audit trails record failures even if the main transaction rolled back.
    Sanitizes outcome to prevent credential or internal leak.
    """
    template = FAILURE_ERROR_CATALOG.get(
        error_code,
        "Baseline promotion failed due to an unclassified error."
    )
    outcome = f"[{error_code}] {template}"
    if detail_msg:
        outcome = f"{outcome} Details: {detail_msg}"

    try:
        with SessionLocal() as audit_db:
            audit_entry = AuditLog(
                workspace_id=workspace_id,
                resource_id=anchor_id,
                actor=actor,
                action_name="HARNESS_BASELINE_PROMOTION_FAILED",
                risk_level="CONTROLLED",
                execution_status="FAILED",
                sanitized_params={
                    "candidate_id": candidate_id,
                    "expected_evidence_digest": expected_digest,
                    "error_code": error_code,
                },
                outcome_summary=outcome[:400],
                duration_ms=0,
                executed_at=_now(),
            )
            audit_db.add(audit_entry)
            audit_db.commit()
    except Exception as log_err:
        logger.error(f"Out-of-band audit logging failed: {type(log_err).__name__}: {log_err}")


def create_candidate_baseline(
    db: Session,
    workspace_id: str,
    actor: str,
    anchor_resource_id: str | None = None,
    note: str = "",
    drift_acceptance_records: list[dict[str, Any]] | None = None,
    evidence_acknowledgments: list[dict[str, Any]] | None = None,
    live_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Generate an immutable candidate baseline snapshot (CCBH-1).
    `live_report` lets a caller that already built review records from a unified drift
    report freeze that same report (and evidence digest) instead of re-auditing.
    Status is strictly CANDIDATE and is_active is strictly False.
    Serialized under _PROMOTION_CONCURRENCY_LOCK.
    """
    if not _PROMOTION_CONCURRENCY_LOCK.acquire(blocking=True, timeout=15.0):
        raise BaselineBusyError("Another baseline promotion or candidate creation is in progress")

    try:
        workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
        if not workspace:
            raise ValueError(f"Workspace '{workspace_id}' not found")

        # 1. Determine anchor resource (default to gateway or primary service)
        anchor: Resource | None = None
        if anchor_resource_id:
            wr = (
                db.query(WorkspaceResource)
                .filter(
                    WorkspaceResource.workspace_id == workspace_id,
                    WorkspaceResource.resource_id == anchor_resource_id,
                )
                .first()
            )
            if not wr:
                raise ValueError(f"Anchor resource '{anchor_resource_id}' not found in workspace")
            anchor = db.query(Resource).filter(Resource.id == anchor_resource_id).first()
        else:
            # Find gateway or service in workspace
            anchor = (
                db.query(Resource)
                .join(WorkspaceResource, WorkspaceResource.resource_id == Resource.id)
                .filter(
                    WorkspaceResource.workspace_id == workspace_id,
                    Resource.resource_type.in_(["SERVICE", "GATEWAY"])
                )
                .first()
            )
            if not anchor:
                anchor = (
                    db.query(Resource)
                    .join(WorkspaceResource, WorkspaceResource.resource_id == Resource.id)
                    .filter(WorkspaceResource.workspace_id == workspace_id)
                    .first()
                )

        if not anchor:
            raise ValueError(f"Cannot anchor baseline: No resources exist in workspace '{workspace_id}'")

        anchor_id = anchor.id

        # 2. Extract Direct 1-Hop DEPENDS_ON Edges (ADR-060)
        direct_edges = (
            db.query(ResourceRelationship)
            .filter(
                ResourceRelationship.relationship_type == "DEPENDS_ON",
                ResourceRelationship.target_resource_id == anchor_id,
            )
            .all()
        )

        # Scoped resources: the anchor + consumers with direct DEPENDS_ON
        scoped_res_ids = {anchor_id}
        scoped_edges_payload = []
        for edge in direct_edges:
            scoped_res_ids.add(edge.source_resource_id)
            src_res = db.query(Resource).filter(Resource.id == edge.source_resource_id).first()
            tgt_res = db.query(Resource).filter(Resource.id == edge.target_resource_id).first()
            scoped_edges_payload.append({
                "relationship_id": edge.id,
                "consumer_canonical_name": src_res.canonical_name if src_res else edge.source_resource_id,
                "consumer_resource_id": edge.source_resource_id,
                "consumer_association_type": "PRIMARY",
                "relationship_type": "DEPENDS_ON",
                "target_canonical_name": tgt_res.canonical_name if tgt_res else edge.target_resource_id,
                "target_resource_id": edge.target_resource_id,
                "target_association_type": "SHARED",
            })

        scoped_resources = db.query(Resource).filter(Resource.id.in_(scoped_res_ids)).all()
        scoped_resources_payload = [
            {
                "resource_id": r.id,
                "canonical_name": r.canonical_name,
                "resource_type": r.resource_type,
                "association_type": "SHARED" if r.id == anchor_id else "PRIMARY",
            }
            for r in scoped_resources
        ]

        # 3. Audit live multi-domain contracts and evidence
        drift_report = live_report if live_report is not None else audit_workspace_unified_drift(db, workspace_id)
        unified_evidence_digest = drift_report["unified_evidence_digest"]
        domain_evidence_hashes = {
            domain: details.get("evidence_hash", "")
            for domain, details in drift_report.get("extractor_execution", {}).items()
        }
        summary = dict(drift_report.get("governance_status", {}))
        summary["total_findings_count"] = drift_report.get("total_findings_count", 0)

        # Compute integrity score
        live_findings = drift_report.get("findings", [])
        total_findings = len(live_findings)
        confirmed_critical_findings = [
            f for f in live_findings
            if f.get("severity") == "CRITICAL" and f.get("confidence") == "CONFIRMED"
        ]
        # Simple score: 1.0 - (confirmed_critical / 100), bounded [0.0, 1.0]
        integrity_score = Decimal("1.0000") if not total_findings else Decimal(str(round(max(0.0, 1.0 - (len(confirmed_critical_findings) * 0.1)), 4)))

        # 4. Monotonic Revision Sequencing
        next_rev = get_next_baseline_revision(db, workspace_id, anchor_id)
        now = _now()
        captured_at = now.isoformat()

        # 5. Build Candidate Payload
        raw_payload: dict[str, Any] = {
            "algorithm": "CCBH-1",
            "anchor_resource_id": anchor_id,
            "captured_at": captured_at,
            "config_type": "HARNESS_BASELINE",
            "domain_evidence_hashes": domain_evidence_hashes,
            "drift_acceptance_records": drift_acceptance_records or [],
            "evidence_acknowledgments": evidence_acknowledgments or [],
            "governance_summary": summary,
            "integrity_score": f"{integrity_score:.4f}",
            "revision_number": next_rev,
            "schema_version": "1.0.0",
            "scoped_edges": scoped_edges_payload,
            "scoped_resources": scoped_resources_payload,
            "unified_evidence_digest": unified_evidence_digest,
            "workspace_id": workspace_id,
            # Metadata fields excluded from preimage hash
            "status": "CANDIDATE",
            "is_active": False,
            "created_by": actor,
            "note": note,
        }

        # 6. Compute CCBH-1 Hash
        snapshot_hash = compute_ccbh1_snapshot_hash(raw_payload)
        raw_payload["snapshot_hash"] = snapshot_hash

        # 7. Persist Candidate in ResourceConfig
        candidate_config = ResourceConfig(
            resource_id=anchor_id,
            workspace_id=workspace_id,
            revision_number=next_rev,
            config_payload=raw_payload,
            change_reason=f"Candidate baseline #{next_rev} captured (CCBH-1: {snapshot_hash[:8]})",
            is_active=False,
            created_at=now,
        )
        db.add(candidate_config)
        db.flush()

        # 8. Record HistoricalEvent & AuditLog
        hist_event = HistoricalEvent(
            resource_id=anchor_id,
            workspace_id=workspace_id,
            event_type="BASELINE_CANDIDATE_CREATED",
            severity="INFO",
            summary=f"Candidate baseline #{next_rev} created with hash {snapshot_hash[:16]}",
            payload={
                "candidate_id": candidate_config.id,
                "revision_number": next_rev,
                "snapshot_hash": snapshot_hash,
                "unified_evidence_digest": unified_evidence_digest,
                "actor": actor,
            },
            occurred_at=now,
        )
        db.add(hist_event)

        audit_entry = AuditLog(
            workspace_id=workspace_id,
            resource_id=anchor_id,
            actor=actor,
            action_name="HARNESS_BASELINE_CANDIDATE_CREATED",
            risk_level="CONTROLLED",
            execution_status="SUCCEEDED",
            sanitized_params={
                "candidate_id": candidate_config.id,
                "revision_number": next_rev,
                "snapshot_hash": snapshot_hash,
            },
            outcome_summary=f"Candidate baseline #{next_rev} successfully registered in CANDIDATE state.",
            duration_ms=0,
            executed_at=now,
        )
        db.add(audit_entry)
        db.commit()
        db.refresh(candidate_config)

        return {
            "candidate_id": candidate_config.id,
            "workspace_id": workspace_id,
            "anchor_resource_id": anchor_id,
            "revision_number": next_rev,
            "status": "CANDIDATE",
            "is_active": False,
            "created_by": actor,
            "snapshot_hash": snapshot_hash,
            "integrity_score": float(integrity_score),
            "captured_at": captured_at,
            "summary": summary,
            "config_payload": candidate_config.config_payload,
        }
    finally:
        _PROMOTION_CONCURRENCY_LOCK.release()



def _evaluate_candidate_gating_rules(
    db: Session,
    workspace_id: str,
    candidate: ResourceConfig,
    expected_evidence_digest: str | None = None,
) -> dict[str, Any]:
    """
    Phase H2.5-D.3 (R4 Decoupled Gating): Evaluate all candidate validation and gating rules.
    Evaluates CCBH-1 hash, live drift report, extractor degradation, audit completeness,
    critical drift, HIGH drift acceptances, dynamic acknowledgments, and temporal freshness.
    Does NOT query or assert active anchor baseline state, avoiding legacy-active deadlocks.
    """
    payload = candidate.config_payload or {}
    stored_hash = payload.get("snapshot_hash")
    candidate_evidence_digest = payload.get("unified_evidence_digest", "")

    # 1. Verify CCBH-1 Snapshot Hash Integrity
    computed_hash = compute_ccbh1_snapshot_hash(payload)
    hash_verified = (computed_hash == stored_hash)

    # 2. Extract Live Evidence & Findings
    live_report = audit_workspace_unified_drift(db, workspace_id)
    live_evidence_digest = live_report.get("unified_evidence_digest", "")
    live_findings = live_report.get("findings", [])
    live_findings_by_urn = {
        (f.get("finding_urn") or f.get("urn")): f
        for f in live_findings
        if (f.get("finding_urn") or f.get("urn"))
    }

    gating_reasons: list[str] = []

    if not hash_verified:
        gating_reasons.append("Candidate CCBH-1 snapshot hash failed integrity verification.")

    # Check evidence digest match (D1 == D2 and D2 == D3 if provided)
    digest_matches = (live_evidence_digest == candidate_evidence_digest)
    if not digest_matches:
        gating_reasons.append(
            f"Live evidence digest desynchronized: live '{live_evidence_digest}' != candidate '{candidate_evidence_digest}'"
        )

    if expected_evidence_digest:
        if live_evidence_digest != expected_evidence_digest:
            digest_matches = False
            gating_reasons.append(
                f"Live evidence digest desynchronized: live '{live_evidence_digest}' != expected '{expected_evidence_digest}'"
            )

    # Extractor degradation check (DEGRADED or FAILED blocks)
    extractor_exec = live_report.get("extractor_execution", {})
    for dom, dom_exec in extractor_exec.items():
        st = dom_exec.get("execution_status")
        if st in ("DEGRADED", "FAILED"):
            gating_reasons.append(f"Extractor '{dom}' execution status is {st}; promotion blocked.")

    # Audit completeness & unverified findings check
    gov_status = live_report.get("governance_status", {})
    audit_comp = gov_status.get("audit_completeness")
    has_unverified = gov_status.get("has_unverified_findings", False)
    acknowledgments = payload.get("evidence_acknowledgments", [])

    if audit_comp == "PARTIAL":
        for dom, dom_exec in extractor_exec.items():
            st = dom_exec.get("execution_status")
            if st not in ("SUCCESS", "PARTIAL_SUCCESS"):
                gating_reasons.append(f"Extractor '{dom}' status '{st}' is incompatible with PARTIAL coverage.")
            elif st == "PARTIAL_SUCCESS":
                comp_status = dom_exec.get("completeness")
                if comp_status not in ("PARTIAL", "PARTIAL_DYNAMIC"):
                    gating_reasons.append(
                        f"Extractor '{dom}' partiality '{comp_status}' is not solely attributable to AST grammar limitation."
                    )
        if (has_unverified or any(f.get("confidence") in ("UNVERIFIED", "NEEDS_REVIEW") for f in live_findings)) and not acknowledgments:
            gating_reasons.append("Audit completeness is PARTIAL with unverified findings, but no evidence acknowledgments are present.")

    # 3. Gating Rule 1: No Confirmed CRITICAL Drift
    confirmed_critical = [
        f for f in live_findings
        if f.get("severity") == "CRITICAL" and f.get("confidence") == "CONFIRMED"
    ]
    if confirmed_critical:
        gating_reasons.append(
            f"Blocked by {len(confirmed_critical)} confirmed CRITICAL drift finding(s)."
        )

    # 4. Gating Rule 2: Unaccepted HIGH Drift Check & Acceptance Record Verification
    acceptance_records = payload.get("drift_acceptance_records", [])
    now = _now()

    accepted_urns_map: dict[str, dict[str, Any]] = {}
    for acc in acceptance_records:
        rec_id = acc.get("record_id", "unknown")
        exp_str = acc.get("expires_at", "")
        try:
            expires_at = datetime.fromisoformat(exp_str)
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at <= now:
                gating_reasons.append(f"Drift acceptance record '{rec_id}' has expired at {exp_str}.")
        except Exception:
            gating_reasons.append(f"Drift acceptance record '{rec_id}' has invalid expires_at timestamp: {exp_str}")

        covered = acc.get("covered_findings", [])
        computed_urn_digest = compute_urn_set_digest(covered)
        stored_urn_digest = acc.get("urn_set_digest")
        if stored_urn_digest and stored_urn_digest != computed_urn_digest:
            gating_reasons.append(f"Drift acceptance record '{rec_id}' URN set digest mismatch.")

        for f_entry in covered:
            f_urn = f_entry.get("finding_urn")
            if not f_urn:
                continue
            live_f = live_findings_by_urn.get(f_urn)
            if not live_f:
                gating_reasons.append(f"Accepted finding '{f_urn}' is resolved or missing from live telemetry.")
            else:
                if live_f.get("severity") != f_entry.get("severity"):
                    gating_reasons.append(
                        f"Severity shift on accepted finding '{f_urn}': accepted as '{f_entry.get('severity')}', live is '{live_f.get('severity')}'."
                    )
                if live_f.get("confidence") != f_entry.get("confidence"):
                    gating_reasons.append(
                        f"Confidence shift on accepted finding '{f_urn}': accepted as '{f_entry.get('confidence')}', live is '{live_f.get('confidence')}'."
                    )
            accepted_urns_map[f_urn] = acc

        if acc.get("scope_type") == "CLASSIFICATION_SCOPE":
            res_name = acc.get("resource_canonical_name")
            domain = acc.get("domain")
            class_code = acc.get("classification_code")
            matching_live_urns = {
                (f.get("finding_urn") or f.get("urn"))
                for f in live_findings
                if (f.get("finding_urn") or f.get("urn"))
                and (not res_name or f.get("resource_canonical_name") == res_name)
                and (not domain or f.get("domain") == domain)
                and (not class_code or f.get("classification_code") == class_code)
            }
            covered_urns = {f.get("finding_urn") for f in covered if f.get("finding_urn")}
            unaccepted_in_scope = matching_live_urns - covered_urns
            if unaccepted_in_scope:
                gating_reasons.append(
                    f"Acceptance record '{rec_id}' has {len(unaccepted_in_scope)} unaccepted new findings in classification scope."
                )

    confirmed_high = [
        f for f in live_findings
        if f.get("severity") == "HIGH" and f.get("confidence") == "CONFIRMED"
    ]
    unaccepted_high = [
        f for f in confirmed_high
        if (f.get("finding_urn") or f.get("urn")) not in accepted_urns_map
    ]
    if unaccepted_high:
        gating_reasons.append(
            f"Blocked by {len(unaccepted_high)} unaccepted confirmed HIGH drift finding(s)."
        )

    # 5. Gating Rule 3: Evidence Acknowledgments Verification (Phase H2.5-D.3.6)
    # Deduplicate live unverified findings by URN to ensure duplicate raw findings do not inflate unique counts
    live_unverified_by_urn: dict[str, dict[str, Any]] = {}
    for f in live_findings:
        urn = f.get("finding_urn") or f.get("urn")
        if not urn:
            continue
        conf = f.get("confidence")
        if conf in ("UNVERIFIED", "NEEDS_REVIEW"):
            if urn not in live_unverified_by_urn:
                live_unverified_by_urn[urn] = f

    # Group unique unverified findings by scope key: (domain, classification_code)
    unverified_by_scope: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for urn, f in live_unverified_by_urn.items():
        dom = f.get("domain", "")
        cls_code = f.get("classification_code", "")
        unverified_by_scope[(dom, cls_code)].append(f)

    # Validate individual acknowledgment records
    seen_ack_ids: set[str] = set()
    matched_ack_ids: set[str] = set()

    for ack in acknowledgments:
        ack_id = ack.get("record_id", "unknown")
        if ack_id in seen_ack_ids:
            gating_reasons.append(f"Duplicate evidence acknowledgment record_id '{ack_id}'.")
        seen_ack_ids.add(ack_id)

        # Authorizing actor check
        actor = ack.get("acknowledged_by")
        if not actor or not isinstance(actor, str) or not actor.strip():
            gating_reasons.append(f"Evidence acknowledgment '{ack_id}' is missing authorizing actor (acknowledged_by).")

        # Rationale check
        rationale = ack.get("rationale")
        if not rationale or not isinstance(rationale, str) or not rationale.strip():
            gating_reasons.append(f"Evidence acknowledgment '{ack_id}' is missing justification rationale.")

        # Evidence digest bound check
        ack_bound_digest = ack.get("evidence_digest_bound")
        if not ack_bound_digest or ack_bound_digest != live_evidence_digest:
            gating_reasons.append(
                f"Evidence acknowledgment '{ack_id}' bound digest does not match live evidence digest."
            )

        # Expiry check
        exp_str = ack.get("expires_at")
        if exp_str:
            try:
                exp_dt = datetime.fromisoformat(exp_str)
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                if exp_dt <= now:
                    gating_reasons.append(f"Evidence acknowledgment '{ack_id}' has expired at {exp_str}.")
            except Exception:
                gating_reasons.append(f"Evidence acknowledgment '{ack_id}' has invalid expires_at timestamp: {exp_str}")

        # Limitation category domain appropriateness check
        ack_dom = ack.get("domain")
        ack_cat = ack.get("limitation_category")
        allowed_cats = VALID_LIMITATION_CATEGORIES_BY_DOMAIN.get(ack_dom, frozenset())
        if ack_cat not in allowed_cats:
            gating_reasons.append(
                f"Evidence acknowledgment '{ack_id}' has unsupported limitation category '{ack_cat}' for domain '{ack_dom}'."
            )
        else:
            # Semantic domain AST cross-coverage checks
            if ack_dom == "COMPOSITE" and ack_cat != "DYNAMIC_OR_AMBIGUOUS_SQL_AST":
                gating_reasons.append(
                    f"Evidence acknowledgment '{ack_id}' for COMPOSITE must specify limitation category 'DYNAMIC_OR_AMBIGUOUS_SQL_AST', got '{ack_cat}'."
                )
            elif ack_dom == "HTTP" and ack_cat not in ("AST_GRAMMAR_COVERAGE", "PARTIAL_DYNAMIC_AST"):
                gating_reasons.append(
                    f"Evidence acknowledgment '{ack_id}' for HTTP must specify an AST limitation category, got '{ack_cat}'."
                )

    # Verify coverage for each unverified findings scope
    for (scope_dom, scope_cls), findings_list in unverified_by_scope.items():
        unique_count = len(findings_list)
        covered_tuples = [
            {
                "finding_urn": f.get("finding_urn") or f.get("urn"),
                "severity": f.get("severity", ""),
                "confidence": f.get("confidence", "")
            }
            for f in findings_list
        ]
        try:
            computed_urn_digest = compute_urn_set_digest(covered_tuples)
        except Exception as exc:
            gating_reasons.append(
                f"Failed to compute canonical URN set digest for unverified scope ({scope_dom}, {scope_cls}): {exc}"
            )
            continue

        # Look up matching acknowledgment by domain
        domain_acks = [a for a in acknowledgments if a.get("domain") == scope_dom]
        if not domain_acks:
            gating_reasons.append(
                f"Missing required evidence acknowledgment for domain '{scope_dom}' ({scope_cls}) with {unique_count} unverified findings."
            )
            continue

        # Classification code matching
        matching_acks = [
            a for a in domain_acks
            if a.get("classification_code") == scope_cls
        ]
        if not matching_acks:
            # Differentiate wrong classification vs missing classification
            wrong_cls_acks = [a for a in domain_acks if a.get("classification_code") != scope_cls]
            if wrong_cls_acks:
                ack_ids = [a.get("record_id", "unknown") for a in wrong_cls_acks]
                wrong_codes = [a.get("classification_code") for a in wrong_cls_acks]
                gating_reasons.append(
                    f"Evidence acknowledgment {ack_ids} has invalid or mismatched classification code {wrong_codes} for unverified scope ({scope_dom}, {scope_cls})."
                )
            else:
                gating_reasons.append(
                    f"Missing required evidence acknowledgment for unverified scope ({scope_dom}, {scope_cls})."
                )
            for a in domain_acks:
                matched_ack_ids.add(a.get("record_id"))
            continue

        if len(matching_acks) > 1:
            dup_ids = [a.get("record_id", "unknown") for a in matching_acks]
            gating_reasons.append(
                f"Multiple duplicate or conflicting evidence acknowledgments for scope ({scope_dom}, {scope_cls}): {dup_ids}."
            )
            for a in matching_acks:
                matched_ack_ids.add(a.get("record_id"))
            continue

        target_ack = matching_acks[0]
        ack_id = target_ack.get("record_id", "unknown")
        matched_ack_ids.add(ack_id)

        # Validate count if provided
        ack_count = target_ack.get("matched_findings_count")
        if ack_count is not None and ack_count != unique_count:
            gating_reasons.append(
                f"Evidence acknowledgment '{ack_id}' matched_findings_count mismatch: acknowledged {ack_count} != live {unique_count} for scope ({scope_dom}, {scope_cls})."
            )

        # Validate deterministic URN set digest if provided
        ack_urn_digest = target_ack.get("urn_set_digest")
        if ack_urn_digest is not None and ack_urn_digest != computed_urn_digest:
            gating_reasons.append(
                f"Evidence acknowledgment '{ack_id}' URN set digest mismatch for scope ({scope_dom}, {scope_cls}): acknowledged '{ack_urn_digest}' != computed '{computed_urn_digest}'."
            )

    # Check for acknowledgments covering unrelated/unneeded scopes
    for ack in acknowledgments:
        aid = ack.get("record_id", "unknown")
        if aid not in matched_ack_ids:
            ack_dom = ack.get("domain")
            ack_cls = ack.get("classification_code")
            gating_reasons.append(
                f"Evidence acknowledgment '{aid}' covers unrelated or unneeded scope ({ack_dom}, {ack_cls}) with no corresponding live unverified findings."
            )

    # 6. Temporal Freshness Check
    captured_at_str = payload.get("captured_at") or payload.get("created_at")
    if captured_at_str:
        try:
            t_capture = datetime.fromisoformat(captured_at_str)
            if t_capture.tzinfo is None:
                t_capture = t_capture.replace(tzinfo=timezone.utc)
            elapsed_seconds = (now - t_capture).total_seconds()
            if elapsed_seconds > 3600:
                gating_reasons.append(f"Candidate baseline expired: capture-to-decision envelope > 3600s ({int(elapsed_seconds)}s elapsed).")
            elif elapsed_seconds < 0:
                gating_reasons.append(f"Temporal violation: capture timestamp is in the future ({captured_at_str} > {now.isoformat()}).")
        except Exception as exc:
            gating_reasons.append(f"Candidate captured_at timestamp invalid: '{captured_at_str}'")

    can_promote = (len(gating_reasons) == 0)

    return {
        "candidate_id": candidate.id,
        "workspace_id": workspace_id,
        "anchor_resource_id": candidate.resource_id,
        "revision_number": candidate.revision_number,
        "status": payload.get("status", "CANDIDATE"),
        "snapshot_hash": stored_hash,
        "hash_verified": hash_verified,
        "live_evidence_digest": live_evidence_digest,
        "candidate_evidence_digest": candidate_evidence_digest,
        "digest_matches": digest_matches,
        "can_promote": can_promote,
        "gating_status": "PASSED" if can_promote else "BLOCKED",
        "gating_reasons": gating_reasons,
        "evaluated_at": now.isoformat(),
        "live_report": live_report,
    }


def validate_candidate_baseline(
    db: Session,
    workspace_id: str,
    candidate_id: str,
    expected_evidence_digest: str | None = None,
) -> dict[str, Any]:
    """
    Perform read-only audit and gating evaluation of candidate baseline.
    Verifies CCBH-1 hash integrity, compares live evidence digest, evaluates gating rules,
    and asserts active anchor compatibility.
    """
    candidate = (
        db.query(ResourceConfig)
        .filter(ResourceConfig.id == candidate_id, ResourceConfig.workspace_id == workspace_id)
        .first()
    )
    if not candidate:
        raise ValueError(f"Candidate baseline '{candidate_id}' not found in workspace")

    payload = candidate.config_payload or {}
    if payload.get("status") != "CANDIDATE":
        raise ValueError(f"ResourceConfig '{candidate_id}' is not in CANDIDATE state (status: {payload.get('status')})")

    # Run decoupled candidate gating evaluation
    gating = _evaluate_candidate_gating_rules(
        db=db,
        workspace_id=workspace_id,
        candidate=candidate,
        expected_evidence_digest=expected_evidence_digest,
    )

    # Check active anchor baseline compatibility
    active_rows = (
        db.query(ResourceConfig)
        .filter(
            ResourceConfig.workspace_id == workspace_id,
            ResourceConfig.resource_id == candidate.resource_id,
            ResourceConfig.is_active == True,
        )
        .all()
    )
    active_baseline = classify_and_verify_active_anchors(active_rows)
    active_baseline_id = active_baseline.id if active_baseline else None
    active_baseline_revision = active_baseline.revision_number if active_baseline else None
    if active_baseline is not None:
        verify_active_baseline_audit_provenance(db, active_baseline)

    return {
        "candidate_id": candidate_id,
        "workspace_id": workspace_id,
        "anchor_resource_id": candidate.resource_id,
        "revision_number": candidate.revision_number,
        "status": "CANDIDATE",
        "snapshot_hash": gating["snapshot_hash"],
        "hash_verified": gating["hash_verified"],
        "live_evidence_digest": gating["live_evidence_digest"],
        "candidate_evidence_digest": gating["candidate_evidence_digest"],
        "digest_matches": gating["digest_matches"],
        "can_promote": gating["can_promote"],
        "gating_status": gating["gating_status"],
        "gating_reasons": gating["gating_reasons"],
        "active_baseline_revision": active_baseline_revision,
        "active_baseline_id": active_baseline_id,
        "evaluated_at": gating["evaluated_at"],
    }


def promote_candidate_baseline(
    db: Session,
    workspace_id: str,
    candidate_id: str,
    expected_evidence_digest: str,
    expected_active_id: str | None = None,
    expected_active_revision: int | None = None,
    actor: str = "local_engineer",
    change_reason: str = "",
) -> dict[str, Any]:
    """
    Atomically promote a candidate baseline to active status under OCC/CAS contract.
    
    Phases:
    1. Read-only audit & gating evaluation (validate_candidate_baseline, no locks held).
    2. Acquire module-level threading mutex (_PROMOTION_CONCURRENCY_LOCK).
    3. Enter atomic SQLite BEGIN IMMEDIATE write transaction:
       - Re-query candidate inside write transaction under lock.
       - Re-verify candidate integrity and status.
       - Re-query all active configurations on anchor (.all()).
       - Re-run five-tier identity classification & active modern baseline integrity.
       - Enforce OCC CAS matching (expected_active_id, expected_active_revision).
       - Re-validate live evidence freshness (D1 == D2 == D3).
       - Validate temporal ordering and 3600s bounding envelopes.
       - Authoritative candidate acceptance records expiration check (expires_at <= T_decision).
       - Atomic swap: supersede previous active baseline, set candidate is_active=True.
       - Insert HistoricalEvents (BASELINE_SUPERSEDED, BASELINE_PROMOTED).
       - Insert AuditLog (8-key sanitized_params contract).
       - Commit transaction.
    """
    # Phase 1: Read-Only Audit & Gating Evaluation
    validation = validate_candidate_baseline(
        db,
        workspace_id=workspace_id,
        candidate_id=candidate_id,
        expected_evidence_digest=expected_evidence_digest,
    )

    anchor_id = validation["anchor_resource_id"]

    if not validation["can_promote"]:
        error_code = "E_GATING_UNACCEPTED_HIGH"
        if any("CRITICAL" in r for r in validation["gating_reasons"]):
            error_code = "E_GATING_CRITICAL_DRIFT"
        elif not validation["digest_matches"]:
            error_code = "E_DIGEST_DESYNCHRONIZED"
        elif not validation["hash_verified"]:
            error_code = "E_CANDIDATE_CORRUPT"

        log_promotion_failure_out_of_band(
            workspace_id=workspace_id,
            anchor_id=anchor_id,
            actor=actor,
            candidate_id=candidate_id,
            expected_digest=expected_evidence_digest,
            error_code=error_code,
            detail_msg="; ".join(validation["gating_reasons"]),
        )
        raise BaselineGatingError(
            message=f"Candidate baseline promotion blocked: {'; '.join(validation['gating_reasons'])}",
            gating_reasons=validation["gating_reasons"],
            error_code=error_code,
        )

    # Phase 2: Acquire Mutex
    if not _PROMOTION_CONCURRENCY_LOCK.acquire(blocking=False):
        log_promotion_failure_out_of_band(
            workspace_id=workspace_id,
            anchor_id=anchor_id,
            actor=actor,
            candidate_id=candidate_id,
            expected_digest=expected_evidence_digest,
            error_code="E_SQLITE_BUSY_TIMEOUT",
            detail_msg="Concurrent baseline promotion in progress.",
        )
        raise BaselineBusyError("Another baseline promotion is currently in progress.")

    try:
        # Phase 3: Atomic Promotion Transaction under SQLite BEGIN IMMEDIATE
        with atomic_promotion_transaction(db) as conn:
            # 1. Re-query candidate inside write transaction
            candidate = (
                db.query(ResourceConfig)
                .filter(ResourceConfig.id == candidate_id, ResourceConfig.workspace_id == workspace_id)
                .first()
            )
            if not candidate:
                raise ValueError(f"Candidate baseline '{candidate_id}' not found")

            if candidate.is_active:
                raise BaselineConflictError(
                    f"Candidate baseline '{candidate_id}' is already active",
                    error_code="E_CANDIDATE_ALREADY_ACTIVE",
                    detail="Candidate configuration must not be active prior to promotion",
                )

            if candidate.resource_id != anchor_id:
                raise BaselineConflictError(
                    f"Candidate resource '{candidate.resource_id}' does not match anchor '{anchor_id}'",
                    error_code="E_CANDIDATE_CORRUPT",
                    detail="Candidate anchor resource mismatch",
                )

            payload = copy.deepcopy(candidate.config_payload or {})
            if payload.get("status") != "CANDIDATE":
                raise BaselineConflictError(
                    f"Candidate baseline '{candidate_id}' is no longer in CANDIDATE status",
                    error_code="E_CANDIDATE_INVALID_STATE",
                    detail=f"Candidate status is '{payload.get('status')}'",
                )

            if candidate.revision_number != payload.get("revision_number"):
                raise BaselineConflictError(
                    f"Candidate revision mismatch: row revision {candidate.revision_number} != payload {payload.get('revision_number')}",
                    error_code="E_CANDIDATE_CORRUPT",
                    detail="Candidate row revision number does not match payload revision number",
                )

            # Top-level drift_acceptance_records container validation (WP-A.2.12 fail-closed gate)
            if "drift_acceptance_records" in payload and not isinstance(payload["drift_acceptance_records"], list):
                raise BaselineConflictError(
                    "Malformed drift_acceptance_records: container must be a list",
                    error_code="E_ACCEPTANCE_EXPIRED_PRE_COMMIT",
                    detail=f"Expected 'drift_acceptance_records' to be a list, got {type(payload['drift_acceptance_records']).__name__}",
                )

            # Re-verify candidate CCBH-1 snapshot hash
            cand_stored_hash = payload.get("snapshot_hash")
            cand_computed_hash = compute_ccbh1_snapshot_hash(payload)
            if cand_computed_hash != cand_stored_hash:
                raise BaselineConflictError(
                    "Candidate CCBH-1 snapshot hash verification failed in Phase 3",
                    error_code="E_CANDIDATE_CORRUPT",
                    detail=f"Stored hash '{cand_stored_hash[:8]}' != recomputed hash '{cand_computed_hash[:8]}'",
                )

            # 2. Re-read all active anchor rows and re-run identity classification & active integrity
            active_rows = (
                db.query(ResourceConfig)
                .filter(
                    ResourceConfig.workspace_id == workspace_id,
                    ResourceConfig.resource_id == anchor_id,
                    ResourceConfig.is_active == True,
                )
                .all()
            )
            active_baseline = classify_and_verify_active_anchors(active_rows)
            actual_active_id = active_baseline.id if active_baseline else None
            actual_active_rev = active_baseline.revision_number if active_baseline else None
            if active_baseline is not None:
                verify_active_baseline_audit_provenance(db, active_baseline)

            # 3. Enforce OCC CAS matching
            if active_baseline is None:
                if expected_active_id is not None or expected_active_revision is not None:
                    raise BaselineConflictError(
                        f"OCC mismatch: anchor has no active baseline, but expected_active_id='{expected_active_id}', expected_active_revision={expected_active_revision}",
                        error_code="E_OCC_MISMATCH",
                        detail="Initial promotion requires null expected_active_id and expected_active_revision",
                    )
            else:
                if expected_active_id is None or expected_active_revision is None:
                    raise BaselineConflictError(
                        f"OCC mismatch: anchor has active baseline '{actual_active_id}' rev #{actual_active_rev}, but expected OCC fields are null",
                        error_code="E_OCC_MISMATCH",
                        detail="Superseding promotion requires non-null expected_active_id and expected_active_revision",
                    )
                if actual_active_id != expected_active_id or actual_active_rev != expected_active_revision:
                    raise BaselineConflictError(
                        f"OCC mismatch: active baseline is '{actual_active_id}' rev #{actual_active_rev}, but expected '{expected_active_id}' rev #{expected_active_revision}",
                        error_code="E_OCC_MISMATCH",
                        detail="OCC active baseline ID or revision conflict",
                    )

            # 4. Fresh Live Evidence Revalidation in Phase 3 (D1 == D2 == D3)
            d1_candidate = payload.get("unified_evidence_digest", "")
            fresh_live_report = audit_workspace_unified_drift(db, workspace_id)
            d2_live = fresh_live_report.get("unified_evidence_digest", "")
            d3_expected = expected_evidence_digest

            if d1_candidate != d2_live or d2_live != d3_expected:
                raise BaselineConflictError(
                    f"Evidence desynchronized in Phase 3: candidate D1='{d1_candidate}', live D2='{d2_live}', expected D3='{d3_expected}'",
                    error_code="E_DIGEST_DESYNCHRONIZED",
                    detail="Live evidence changed or does not match expected/candidate digest",
                )

            # 5. Temporal Ordering and Expiration Assertions
            now = _now()
            promoted_at = now.isoformat()

            captured_at_str = payload.get("captured_at") or payload.get("created_at")
            if captured_at_str:
                t_capture = datetime.fromisoformat(captured_at_str)
                if t_capture.tzinfo is None:
                    t_capture = t_capture.replace(tzinfo=timezone.utc)
                t_eval = datetime.fromisoformat(validation["evaluated_at"])
                if t_eval.tzinfo is None:
                    t_eval = t_eval.replace(tzinfo=timezone.utc)

                if not (t_capture <= t_eval <= now):
                    raise BaselineConflictError(
                        f"Temporal sequence violation: T_capture ({t_capture.isoformat()}) <= T_eval ({t_eval.isoformat()}) <= T_decision ({now.isoformat()}) not satisfied",
                        error_code="E_TEMPORAL_SEQUENCE_VIOLATION",
                        detail="Temporal ordering constraint violated",
                    )

                if (t_eval - t_capture).total_seconds() > 3600 or (now - t_capture).total_seconds() > 3600:
                    raise BaselineConflictError(
                        f"Temporal envelope exceeded: elapsed time from capture to decision exceeds 3600 seconds",
                        error_code="E_TEMPORAL_ENVELOPE_EXCEEDED",
                        detail="Candidate baseline expired: capture-to-decision envelope > 3600s",
                    )

                if (t_eval - t_capture).total_seconds() < 0 or (now - t_capture).total_seconds() < 0:
                    raise BaselineConflictError(
                        "Temporal violation: negative time interval",
                        error_code="E_TEMPORAL_SEQUENCE_VIOLATION",
                        detail="Time travelled backwards",
                    )

            # 6. Authoritative Drift Acceptance Records Expiration Check under lock
            for acc in payload.get("drift_acceptance_records", []):
                if not isinstance(acc, dict):
                    raise BaselineConflictError(
                        "Malformed drift acceptance record: element is not a dictionary",
                        error_code="E_ACCEPTANCE_EXPIRED_PRE_COMMIT",
                        detail="Drift acceptance record element must be a dictionary",
                    )
                rec_id = acc.get("record_id", "unknown")
                if "expires_at" not in acc:
                    raise BaselineConflictError(
                        f"Drift acceptance record '{rec_id}' missing mandatory 'expires_at' field",
                        error_code="E_ACCEPTANCE_EXPIRED_PRE_COMMIT",
                        detail=f"Acceptance record '{rec_id}' missing mandatory 'expires_at' field",
                    )
                exp_raw = acc["expires_at"]
                if not isinstance(exp_raw, str) or not exp_raw.strip():
                    raise BaselineConflictError(
                        f"Drift acceptance record '{rec_id}' has invalid non-string or empty 'expires_at'",
                        error_code="E_ACCEPTANCE_EXPIRED_PRE_COMMIT",
                        detail=f"Acceptance record '{rec_id}' expires_at must be a non-empty string",
                    )
                try:
                    exp_dt = parse_constrained_rfc3339_utc(exp_raw)
                except ValueError as exc:
                    raise BaselineConflictError(
                        f"Drift acceptance record '{rec_id}' has invalid expires_at timestamp: '{exp_raw}'",
                        error_code="E_ACCEPTANCE_EXPIRED_PRE_COMMIT",
                        detail=f"Malformed expires_at on record '{rec_id}': {exc}",
                    )
                if exp_dt <= now:
                    raise BaselineConflictError(
                        f"Drift acceptance record '{rec_id}' expired at {exp_raw} (decision: {promoted_at})",
                        error_code="E_ACCEPTANCE_EXPIRED_PRE_COMMIT",
                        detail=f"Acceptance record '{rec_id}' expired before promotion commit",
                    )

            # 7. Atomic State Mutation
            superseded_id = None
            superseded_rev = None

            if active_baseline:
                superseded_id = active_baseline.id
                superseded_rev = active_baseline.revision_number
                active_baseline.is_active = False

                db.add(
                    HistoricalEvent(
                        resource_id=anchor_id,
                        workspace_id=workspace_id,
                        event_type="BASELINE_SUPERSEDED",
                        severity="INFO",
                        summary=f"Baseline revision #{superseded_rev} superseded by revision #{candidate.revision_number}",
                        payload={
                            "superseded_baseline_id": superseded_id,
                            "superseded_revision": superseded_rev,
                            "new_baseline_id": candidate.id,
                            "new_revision": candidate.revision_number,
                            "actor": actor,
                        },
                        occurred_at=now,
                    )
                )

            # Promote candidate
            candidate.is_active = True
            payload["status"] = "VALIDATED"
            payload["promoted_at"] = promoted_at
            payload["promoted_by"] = actor
            payload["change_reason"] = change_reason or f"Promoted candidate baseline #{candidate.revision_number}"
            candidate.config_payload = payload
            candidate.change_reason = payload["change_reason"]

            db.add(
                HistoricalEvent(
                    resource_id=anchor_id,
                    workspace_id=workspace_id,
                    event_type="BASELINE_PROMOTED",
                    severity="INFO",
                    summary=f"Candidate baseline #{candidate.revision_number} promoted to VALIDATED active status",
                    payload={
                        "baseline_id": candidate.id,
                        "revision_number": candidate.revision_number,
                        "snapshot_hash": payload.get("snapshot_hash"),
                        "actor": actor,
                        "superseded_revision": superseded_rev,
                    },
                    occurred_at=now,
                )
            )

            # Record AuditLog with exactly the ratified 8 keys
            db.add(
                AuditLog(
                    workspace_id=workspace_id,
                    resource_id=anchor_id,
                    actor=actor,
                    action_name="HARNESS_BASELINE_PROMOTED",
                    risk_level="CONFIRMED",
                    execution_status="SUCCEEDED",
                    sanitized_params={
                        "candidate_id": candidate.id,
                        "revision_number": candidate.revision_number,
                        "snapshot_hash": payload.get("snapshot_hash"),
                        "evidence_digest": expected_evidence_digest,
                        "superseded_id": superseded_id,
                        "superseded_revision": superseded_rev,
                        "validated_at": validation["evaluated_at"],
                        "promoted_at": promoted_at,
                    },
                    outcome_summary=f"Baseline #{candidate.revision_number} successfully promoted to active state.",
                    duration_ms=0,
                    executed_at=now,
                )
            )

        return {
            "baseline_id": candidate_id,
            "workspace_id": workspace_id,
            "anchor_resource_id": anchor_id,
            "revision_number": candidate.revision_number,
            "status": "VALIDATED",
            "is_active": True,
            "snapshot_hash": payload.get("snapshot_hash", ""),
            "promoted_at": promoted_at,
            "promoted_by": actor,
            "change_reason": candidate.change_reason,
            "superseded_baseline_id": superseded_id,
            "superseded_revision_number": superseded_rev,
        }
    except (BaselineBusyError, BaselineGatingError, BaselineConflictError):
        raise
    except Exception as exc:
        log_promotion_failure_out_of_band(
            workspace_id=workspace_id,
            anchor_id=anchor_id,
            actor=actor,
            candidate_id=candidate_id,
            expected_digest=expected_evidence_digest,
            error_code="E_INTERNAL_TRANSACTION_FAILURE",
            detail_msg=str(exc),
        )
        raise
    finally:
        _PROMOTION_CONCURRENCY_LOCK.release()


def deactivate_active_baseline(
    db: Session,
    workspace_id: str,
    actor: str,
    reason: str = "Manual deactivation by operator",
) -> dict[str, Any]:
    """
    Deactivate current active baseline for workspace.
    """
    # Acquire promotion mutex to serialize with promotions
    if not _BASELINE_PROMOTION_LOCK.acquire(blocking=False):
        raise BaselineBusyError("Another baseline operation is currently in progress.")

    try:
        with atomic_promotion_transaction(db) as conn:
            rows = _active_baseline_rows(db, workspace_id)
            active_baseline = rows[0] if rows else None
            if not active_baseline:
                raise ValueError("No active baseline found for this workspace")
            if is_legacy_h1_baseline(active_baseline):
                raise BaselineConflictError(
                    f"Active baseline #{active_baseline.revision_number} is a legacy Phase H1 baseline",
                    error_code="E_LEGACY_REQUIRES_DECOMMISSION",
                    detail="Retire legacy baselines through the legacy decommission or transition flow.",
                )

            now = _now()
            deactivated_at = now.isoformat()
            anchor_id = active_baseline.resource_id
            rev = active_baseline.revision_number

            active_baseline.is_active = False

            # HistoricalEvent
            db.add(
                HistoricalEvent(
                    resource_id=anchor_id,
                    workspace_id=workspace_id,
                    event_type="BASELINE_DEACTIVATED",
                    severity="WARNING",
                    summary=f"Active baseline #{rev} deactivated",
                    payload={"baseline_id": active_baseline.id, "revision": rev, "actor": actor, "reason": reason},
                    occurred_at=now,
                )
            )

            # AuditLog
            db.add(
                AuditLog(
                    workspace_id=workspace_id,
                    resource_id=anchor_id,
                    actor=actor,
                    action_name="HARNESS_BASELINE_DEACTIVATED",
                    risk_level="CONFIRMED",
                    execution_status="SUCCEEDED",
                    sanitized_params={"baseline_id": active_baseline.id, "revision": rev, "reason": reason},
                    outcome_summary=f"Active baseline #{rev} successfully deactivated.",
                    duration_ms=0,
                    executed_at=now,
                )
            )

        return {
            "baseline_id": active_baseline.id,
            "workspace_id": workspace_id,
            "anchor_resource_id": anchor_id,
            "revision_number": rev,
            "status": active_baseline.config_payload.get("status", "VALIDATED"),
            "is_active": False,
            "deactivated_at": deactivated_at,
            "reason": reason,
        }
    finally:
        _BASELINE_PROMOTION_LOCK.release()


def _active_baseline_rows(db: Session, workspace_id: str) -> list[ResourceConfig]:
    """Active harness-baseline rows (modern or legacy H1) on the workspace anchor, newest first.

    resource_configs also holds non-baseline configs (e.g. toolchain overrides), so a
    workspace-wide "any active row" lookup could return, or deactivate, the wrong thing.
    """
    try:
        anchor = _find_anchor_resource(db, workspace_id)
    except ValueError:
        return []
    rows = (
        db.query(ResourceConfig)
        .filter(
            ResourceConfig.workspace_id == workspace_id,
            ResourceConfig.resource_id == anchor.id,
            ResourceConfig.is_active == True,  # noqa: E712
        )
        .order_by(ResourceConfig.revision_number.desc())
        .all()
    )
    return [
        r
        for r in rows
        if isinstance(r.config_payload, dict)
        and (r.config_payload.get("config_type") == "HARNESS_BASELINE" or is_legacy_h1_baseline(r))
    ]


def get_active_baseline(db: Session, workspace_id: str) -> dict[str, Any]:
    """Retrieve current active harness baseline (modern or legacy H1) on the workspace anchor."""
    rows = _active_baseline_rows(db, workspace_id)
    active_baseline = rows[0] if rows else None
    if not active_baseline:
        return {"has_active_baseline": False, "active_baseline": None}

    payload = active_baseline.config_payload or {}
    return {
        "has_active_baseline": True,
        "active_baseline": {
            "id": active_baseline.id,
            "workspace_id": workspace_id,
            "anchor_resource_id": active_baseline.resource_id,
            "revision_number": active_baseline.revision_number,
            "status": payload.get("status", "CANDIDATE"),
            "is_active": active_baseline.is_active,
            "snapshot_hash": payload.get("snapshot_hash"),
            "config_type": payload.get("config_type", "HARNESS_BASELINE" if not is_legacy_h1_baseline(active_baseline) else "LEGACY_H1"),
            "created_at": active_baseline.created_at.isoformat() if active_baseline.created_at else None,
            "change_reason": active_baseline.change_reason,
            "config_payload": payload,
        }
    }


def get_baseline_history(db: Session, workspace_id: str) -> dict[str, Any]:
    """Retrieve complete baseline revision history and lifecycle events."""
    # Find anchor resource
    anchor = (
        db.query(Resource)
        .join(WorkspaceResource, WorkspaceResource.resource_id == Resource.id)
        .filter(
            WorkspaceResource.workspace_id == workspace_id,
            Resource.resource_type.in_(["SERVICE", "GATEWAY"])
        )
        .first()
    )
    anchor_id = anchor.id if anchor else ""

    configs = (
        db.query(ResourceConfig)
        .filter(ResourceConfig.workspace_id == workspace_id)
        .order_by(ResourceConfig.revision_number.desc())
        .all()
    )

    baseline_items = []
    active_rev = None

    for cfg in configs:
        payload = cfg.config_payload or {}
        is_legacy = is_legacy_h1_baseline(cfg)
        is_modern = (payload.get("config_type") == "HARNESS_BASELINE")

        if not (is_legacy or is_modern):
            continue

        if cfg.is_active:
            active_rev = cfg.revision_number

        baseline_items.append({
            "id": cfg.id,
            "revision_number": cfg.revision_number,
            "status": payload.get("status", "CANDIDATE"),
            "is_active": cfg.is_active,
            "snapshot_hash": payload.get("snapshot_hash"),
            "created_at": cfg.created_at.isoformat() if cfg.created_at else "",
            "change_reason": cfg.change_reason or "",
            "is_legacy": is_legacy,
            "payload_summary": payload.get("summary") or payload.get("governance_summary"),
        })

    # Historical Events
    events = (
        db.query(HistoricalEvent)
        .filter(
            HistoricalEvent.workspace_id == workspace_id,
            HistoricalEvent.event_type.in_([
                "BASELINE_CANDIDATE_CREATED",
                "BASELINE_PROMOTED",
                "BASELINE_SUPERSEDED",
                "BASELINE_DEACTIVATED",
            ])
        )
        .order_by(HistoricalEvent.occurred_at.desc())
        .limit(20)
        .all()
    )
    events_payload = [
        {
            "id": e.id,
            "event_type": e.event_type,
            "severity": e.severity,
            "summary": e.summary,
            "payload": e.payload,
            "occurred_at": e.occurred_at.isoformat() if e.occurred_at else "",
        }
        for e in events
    ]

    return {
        "workspace_id": workspace_id,
        "anchor_resource_id": anchor_id,
        "active_revision": active_rev,
        "total_revisions": len(baseline_items),
        "revisions": baseline_items,
        "recent_events": events_payload,
    }


# ===========================================================================
# Phase H2.5-D.2.3.13: Legacy Baseline Decommission Challenge Ceremony
# ===========================================================================

def preview_legacy_decommission(
    db: Session,
    workspace_id: str,
    anchor_resource_id: str | None = None,
) -> dict[str, Any]:
    """
    H2.5-D.2.3.13: Side-effect-free preview of legacy H1 baseline decommission eligibility.
    Query-only: zero mutations, zero challenges created, zero nonces emitted.
    """
    anchor = _find_anchor_resource(db, workspace_id, anchor_resource_id)
    anchor_id = anchor.id

    active_rows = (
        db.query(ResourceConfig)
        .filter(
            ResourceConfig.workspace_id == workspace_id,
            ResourceConfig.resource_id == anchor_id,
            ResourceConfig.is_active == True,
        )
        .all()
    )
    if not active_rows:
        raise BaselineConflictError(
            "No active baseline found on anchor resource",
            error_code="E_LEGACY_MIGRATION_TARGET_STALE",
            detail=f"Anchor '{anchor_id}' has 0 active configurations",
        )

    legacy_row = None
    for r in active_rows:
        if is_legacy_h1_baseline(r):
            legacy_row = r
            break

    if not legacy_row:
        raise BaselineConflictError(
            "Active configuration on anchor is not an ambiguous legacy H1 baseline",
            error_code="E_LEGACY_MIGRATION_TARGET_STALE",
            detail="Anchor does not host an active legacy H1 baseline",
        )

    payload = legacy_row.config_payload or {}
    snapshot_hash = payload.get("snapshot_hash", "")

    return {
        "workspace_id": workspace_id,
        "anchor_resource_id": anchor_id,
        "legacy_config_id": legacy_row.id,
        "revision_number": legacy_row.revision_number,
        "snapshot_hash": snapshot_hash,
        "status": payload.get("status", "CANDIDATE"),
        "is_legacy": True,
        "eligible_for_decommission": True,
        "impact_summary": {
            "decommission_type": "LEGACY_H1_RETIREMENT",
            "target_revision": legacy_row.revision_number,
            "active_status_after": False,
        },
    }


def issue_legacy_decommission_challenge(
    db: Session,
    workspace_id: str,
    actor: str,
    anchor_resource_id: str | None = None,
) -> dict[str, Any]:
    """
    H2.5-D.2.3.13: Issue single-use cryptographic challenge for legacy H1 baseline decommission.
    Stores challenge in memory with 300s TTL and returns nonce + target digest.
    """
    anchor = _find_anchor_resource(db, workspace_id, anchor_resource_id)
    anchor_id = anchor.id

    active_rows = (
        db.query(ResourceConfig)
        .filter(
            ResourceConfig.workspace_id == workspace_id,
            ResourceConfig.resource_id == anchor_id,
            ResourceConfig.is_active == True,
        )
        .all()
    )
    if not active_rows:
        raise BaselineConflictError(
            "No active baseline found on anchor resource",
            error_code="E_LEGACY_MIGRATION_TARGET_STALE",
            detail=f"Anchor '{anchor_id}' has 0 active configurations",
        )

    legacy_row = None
    for r in active_rows:
        if is_legacy_h1_baseline(r):
            legacy_row = r
            break

    if not legacy_row:
        raise BaselineConflictError(
            "Active configuration on anchor is not an ambiguous legacy H1 baseline",
            error_code="E_LEGACY_MIGRATION_TARGET_STALE",
            detail="Anchor does not host an active legacy H1 baseline",
        )

    payload = legacy_row.config_payload or {}
    snapshot_hash = payload.get("snapshot_hash", "")

    nonce = secrets.token_hex(16)  # 32 lowercase hex chars
    issued_at = _now()
    # Format per E.2 rule 7: ISO 8601 UTC with explicit "Z" suffix (YYYY-MM-DDTHH:MM:SSZ), zero microsecond padding
    issued_at_iso = issued_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    expires_at = issued_at + timedelta(seconds=300)
    expires_at_iso = expires_at.strftime("%Y-%m-%dT%H:%M:%SZ")

    target_digest = compute_decommission_target_digest(
        workspace_id=workspace_id,
        anchor_resource_id=anchor_id,
        legacy_config_id=legacy_row.id,
        revision_number=legacy_row.revision_number,
        snapshot_hash=snapshot_hash,
        challenge_nonce=nonce,
        issued_at_iso=issued_at_iso,
    )

    required_statement = f"I CONFIRM PERMANENT DECOMMISSION OF PHASE H1 LEGACY BASELINE REVISION {legacy_row.revision_number}"

    with _CHALLENGE_STORE_LOCK:
        _ACTIVE_CHALLENGES[nonce] = {
            "workspace_id": workspace_id.lower(),
            "anchor_resource_id": anchor_id.lower(),
            "legacy_config_id": legacy_row.id.lower(),
            "revision_number": legacy_row.revision_number,
            "snapshot_hash": snapshot_hash.lower(),
            "issued_at": issued_at,
            "issued_at_iso": issued_at_iso,
            "expires_at": expires_at,
            "actor": actor,
            "target_digest": target_digest,
        }

    return {
        "challenge_nonce": nonce,
        "issued_at": issued_at_iso,
        "expires_at": expires_at_iso,
        "ttl_seconds": 300,
        "target_digest": target_digest,
        "actor": actor,
        "required_statement": required_statement,
    }


def confirm_legacy_decommission(
    db: Session,
    workspace_id: str,
    nonce: str,
    target_digest: str,
    affirmation: str,
    actor: str,
    anchor_resource_id: str | None = None,
) -> dict[str, Any]:
    """
    H2.5-D.2.3.13: Confirm and execute permanent decommission of legacy H1 baseline.
    Enforces atomic challenge consumption, target re-verification, actor binding,
    affirmation validation, and atomic state mutation with AuditLog.
    """
    # 1. Atomically consume challenge nonce (burn nonce immediately)
    with _CHALLENGE_STORE_LOCK:
        challenge = _ACTIVE_CHALLENGES.pop(nonce, None)

    if challenge is None:
        raise BaselineConflictError(
            "Challenge nonce is invalid, expired, or already consumed",
            error_code="E_LEGACY_MIGRATION_ACK_STALE",
            detail="Nonce was not found in active challenge store",
        )

    now = _now()

    # 2. Check Expiry
    if now > challenge["expires_at"]:
        raise BaselineConflictError(
            "Decommission challenge has expired",
            error_code="E_LEGACY_MIGRATION_ACK_STALE",
            detail=f"Challenge expired at {challenge['expires_at'].isoformat()}, current time {now.isoformat()}",
        )

    # 3. Check Clock Skew
    if (challenge["issued_at"] - now).total_seconds() > 1.0:
        raise BaselineConflictError(
            "Clock skew detected: current time earlier than challenge issuance time",
            error_code="E_LEGACY_MIGRATION_ACK_INVALID",
            detail="Clock skew > 1 second",
        )

    # 4. Check Actor Binding (OCC-CHALLENGE-11)
    if challenge["actor"] != actor:
        raise BaselineConflictError(
            f"Challenge was issued to actor '{challenge['actor']}', confirming actor is '{actor}'",
            error_code="E_LEGACY_MIGRATION_ACTOR_MISMATCH",
            detail="Confirming actor does not match challenge issuing actor",
        )

    # 5. Check Target Digest Match (OCC-CHALLENGE-12)
    if challenge["target_digest"] != target_digest:
        raise BaselineConflictError(
            "Target identity digest mismatch",
            error_code="E_LEGACY_MIGRATION_DIGEST_MISMATCH",
            detail=f"Submitted target digest '{target_digest}' != expected '{challenge['target_digest']}'",
        )

    # 6. Check Affirmation Statement
    expected_statement = f"I CONFIRM PERMANENT DECOMMISSION OF PHASE H1 LEGACY BASELINE REVISION {challenge['revision_number']}"
    if affirmation.strip() != expected_statement:
        raise BaselineConflictError(
            f"Operator affirmation statement invalid. Expected: '{expected_statement}'",
            error_code="E_LEGACY_MIGRATION_STATEMENT_INVALID",
            detail=f"Submitted affirmation '{affirmation.strip()}' does not match required text",
        )

    # 7. Execute Atomic Decommission Transaction with BEGIN IMMEDIATE
    with atomic_promotion_transaction(db):
        # In-transaction re-verification of target row (OCC-CHALLENGE-08)
        active_rows = (
            db.query(ResourceConfig)
            .filter(
                ResourceConfig.workspace_id == workspace_id,
                ResourceConfig.resource_id == challenge["anchor_resource_id"],
                ResourceConfig.is_active == True,
            )
            .all()
        )
        if len(active_rows) != 1:
            raise BaselineConflictError(
                "Active baseline state on anchor has changed",
                error_code="E_LEGACY_MIGRATION_TARGET_STALE",
                detail=f"Expected 1 active row, found {len(active_rows)}",
            )

        legacy_row = active_rows[0]
        if legacy_row.id.lower() != challenge["legacy_config_id"] or legacy_row.revision_number != challenge["revision_number"]:
            raise BaselineConflictError(
                "Target legacy baseline row has been modified or replaced",
                error_code="E_LEGACY_MIGRATION_TARGET_STALE",
                detail="In-transaction CAS detected target mismatch",
            )

        payload = legacy_row.config_payload or {}
        current_hash = payload.get("snapshot_hash", "").lower()
        if current_hash != challenge["snapshot_hash"]:
            raise BaselineConflictError(
                "Target legacy baseline snapshot hash has mutated",
                error_code="E_LEGACY_MIGRATION_TARGET_STALE",
                detail="In-transaction CAS detected snapshot hash mutation",
            )

        # Deactivate target row
        legacy_row.is_active = False
        updated_payload = copy.deepcopy(payload)
        updated_payload["status"] = "DECOMMISSIONED"
        updated_payload["decommissioned_at"] = now.isoformat()
        updated_payload["decommissioned_by"] = actor
        legacy_row.config_payload = updated_payload

        # Insert primary AuditLog (OCC-CHALLENGE-10)
        try:
            audit = AuditLog(
                workspace_id=workspace_id,
                resource_id=challenge["anchor_resource_id"],
                actor=actor,
                action_name="HARNESS_BASELINE_DECOMMISSIONED",
                risk_level="CONFIRMED",
                execution_status="SUCCEEDED",
                sanitized_params={
                    "decommissioned_config_id": legacy_row.id,
                    "revision_number": legacy_row.revision_number,
                    "target_digest": target_digest,
                    "challenge_nonce": nonce,
                    "decommissioned_at": now.isoformat(),
                },
                outcome_summary=f"Legacy baseline #{legacy_row.revision_number} successfully decommissioned.",
                duration_ms=0,
                executed_at=now,
            )
            db.add(audit)
            db.flush()
        except Exception as exc:
            logger.error(f"AuditLog insertion failed during legacy decommission: {exc}")
            raise BaselineConflictError(
                "Decommission primary audit log insertion failed",
                error_code="E_LEGACY_MIGRATION_AUDIT_FAILED",
                detail=str(exc),
            )

        # Insert HistoricalEvent
        db.add(
            HistoricalEvent(
                resource_id=challenge["anchor_resource_id"],
                workspace_id=workspace_id,
                event_type="BASELINE_DECOMMISSIONED",
                severity="WARNING",
                summary=f"Legacy H1 baseline revision #{legacy_row.revision_number} permanently decommissioned",
                payload={
                    "decommissioned_config_id": legacy_row.id,
                    "revision_number": legacy_row.revision_number,
                    "actor": actor,
                    "target_digest": target_digest,
                },
                occurred_at=now,
            )
        )

    return {
        "workspace_id": workspace_id,
        "anchor_resource_id": challenge["anchor_resource_id"],
        "decommissioned_config_id": legacy_row.id,
        "revision_number": legacy_row.revision_number,
        "status": "DECOMMISSIONED",
        "decommissioned_at": now.isoformat(),
        "actor": actor,
        "audit_id": audit.id,
    }


# ===========================================================================
# Phase H2.5-D.3 Stage C: Atomic Legacy-to-Modern Transition Implementation
# ===========================================================================

def compute_transition_target_digest(
    workspace_id: str,
    anchor_resource_id: str,
    actor: str,
    legacy_config_id: str,
    legacy_revision_number: int,
    legacy_snapshot_hash: str,
    candidate_id: str,
    candidate_revision_number: int,
    candidate_snapshot_hash: str,
    expected_evidence_digest: str,
    challenge_nonce: str,
    issued_at_iso: str,
) -> str:
    """
    Phase H2.5-D.3 (R1 Canonical Framing): Compute Target Identity Digest for atomic transition.
    Framed Preimage:
    COCKPIT_TRANSITION_V1:<len_ws>:<ws>:<len_anchor>:<anchor>:<len_actor>:<actor>:<len_leg_id>:<leg_id>:<leg_rev>:<leg_hash>:<len_cand_id>:<cand_id>:<cand_rev>:<cand_hash>:<len_digest>:<digest>:<nonce>:<issued_at_iso>
    All length prefixes are measured in UTF-8 bytes per R1 ratification.
    """
    ws = str(workspace_id).strip().lower()
    anchor = str(anchor_resource_id).strip().lower()
    act = str(actor).strip()
    leg_id = str(legacy_config_id).strip().lower()
    leg_rev = str(int(legacy_revision_number))
    leg_hash = str(legacy_snapshot_hash).strip().lower()
    cand_id = str(candidate_id).strip().lower()
    cand_rev = str(int(candidate_revision_number))
    cand_hash = str(candidate_snapshot_hash).strip().lower()
    digest = str(expected_evidence_digest).strip().lower()
    nonce = str(challenge_nonce).strip().lower()
    issued = str(issued_at_iso).strip()

    ws_len = len(ws.encode("utf-8"))
    anchor_len = len(anchor.encode("utf-8"))
    act_len = len(act.encode("utf-8"))
    leg_id_len = len(leg_id.encode("utf-8"))
    cand_id_len = len(cand_id.encode("utf-8"))
    digest_len = len(digest.encode("utf-8"))

    preimage = (
        f"COCKPIT_TRANSITION_V1:{ws_len}:{ws}:{anchor_len}:{anchor}:{act_len}:{act}:"
        f"{leg_id_len}:{leg_id}:{leg_rev}:{leg_hash}:{cand_id_len}:{cand_id}:"
        f"{cand_rev}:{cand_hash}:{digest_len}:{digest}:{nonce}:{issued}"
    )
    return hashlib.sha256(preimage.encode("utf-8")).hexdigest()


def issue_legacy_to_modern_transition_challenge(
    db: Session,
    workspace_id: str,
    candidate_id: str,
    expected_evidence_digest: str,
    actor: str,
    anchor_resource_id: str | None = None,
) -> dict[str, Any]:
    """
    Phase H2.5-D.3 Stage C: Issue single-use challenge for atomic legacy-to-modern baseline transition.
    Evaluates candidate gating, validates active legacy H1 anchor presence,
    generates CSPRNG nonce, computes COCKPIT_TRANSITION_V1 target digest,
    and stores challenge with 300s TTL. Zero database mutations.
    """
    candidate = (
        db.query(ResourceConfig)
        .filter(ResourceConfig.id == candidate_id, ResourceConfig.workspace_id == workspace_id)
        .first()
    )
    if not candidate:
        raise ValueError(f"Candidate baseline '{candidate_id}' not found in workspace")

    cand_payload = candidate.config_payload or {}
    if cand_payload.get("status") != "CANDIDATE":
        raise BaselineConflictError(
            f"ResourceConfig '{candidate_id}' is not in CANDIDATE state",
            error_code="E_CANDIDATE_INVALID_STATE",
        )

    anchor = _find_anchor_resource(db, workspace_id, anchor_resource_id)
    anchor_id = anchor.id
    if candidate.resource_id != anchor_id:
        raise BaselineConflictError(
            f"Candidate resource '{candidate.resource_id}' does not match anchor '{anchor_id}'",
            error_code="E_CANDIDATE_CORRUPT",
        )

    # Candidate Gating Evaluation (Gating must pass before challenge issuance)
    gating = _evaluate_candidate_gating_rules(
        db=db,
        workspace_id=workspace_id,
        candidate=candidate,
        expected_evidence_digest=expected_evidence_digest,
    )
    if not gating["can_promote"]:
        raise BaselineGatingError(
            f"Candidate baseline failed gating rules: {'; '.join(gating['gating_reasons'])}",
            gating_reasons=gating["gating_reasons"],
            error_code="E_GATING_BLOCKED",
        )

    # Anchor active baseline validation (must be active legacy H1)
    active_rows = (
        db.query(ResourceConfig)
        .filter(
            ResourceConfig.workspace_id == workspace_id,
            ResourceConfig.resource_id == anchor_id,
            ResourceConfig.is_active == True,
        )
        .all()
    )
    if not active_rows:
        raise BaselineConflictError(
            "No active baseline found on anchor resource",
            error_code="E_LEGACY_MIGRATION_TARGET_STALE",
            detail=f"Anchor '{anchor_id}' has 0 active configurations",
        )

    legacy_row = None
    for r in active_rows:
        if is_legacy_h1_baseline(r):
            legacy_row = r
            break

    if not legacy_row:
        raise BaselineConflictError(
            "Active configuration on anchor is not an ambiguous legacy H1 baseline",
            error_code="E_LEGACY_MIGRATION_TARGET_STALE",
            detail="Anchor does not host an active legacy H1 baseline",
        )

    legacy_payload = legacy_row.config_payload or {}
    legacy_snapshot_hash = legacy_payload.get("snapshot_hash", "")
    cand_snapshot_hash = cand_payload.get("snapshot_hash", "")

    # Generate Challenge Nonce & Timestamps
    nonce = secrets.token_hex(16)  # 32 lowercase hex chars
    issued_at = _now()
    issued_at_iso = issued_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    expires_at = issued_at + timedelta(seconds=300)
    expires_at_iso = expires_at.strftime("%Y-%m-%dT%H:%M:%SZ")

    target_digest = compute_transition_target_digest(
        workspace_id=workspace_id,
        anchor_resource_id=anchor_id,
        actor=actor,
        legacy_config_id=legacy_row.id,
        legacy_revision_number=legacy_row.revision_number,
        legacy_snapshot_hash=legacy_snapshot_hash,
        candidate_id=candidate.id,
        candidate_revision_number=candidate.revision_number,
        candidate_snapshot_hash=cand_snapshot_hash,
        expected_evidence_digest=expected_evidence_digest,
        challenge_nonce=nonce,
        issued_at_iso=issued_at_iso,
    )

    required_statement = (
        f"I CONFIRM PERMANENT DECOMMISSION OF LEGACY BASELINE REVISION {legacy_row.revision_number} "
        f"AND INITIAL PROMOTION OF MODERN BASELINE REVISION {candidate.revision_number}"
    )

    with _CHALLENGE_STORE_LOCK:
        _ACTIVE_CHALLENGES[nonce] = {
            "workspace_id": workspace_id.lower(),
            "anchor_resource_id": anchor_id.lower(),
            "actor": actor,
            "legacy_config_id": legacy_row.id.lower(),
            "legacy_revision_number": legacy_row.revision_number,
            "legacy_snapshot_hash": legacy_snapshot_hash.lower(),
            "candidate_id": candidate.id.lower(),
            "candidate_revision_number": candidate.revision_number,
            "candidate_snapshot_hash": cand_snapshot_hash.lower(),
            "expected_evidence_digest": expected_evidence_digest.lower(),
            "issued_at": issued_at,
            "issued_at_iso": issued_at_iso,
            "expires_at": expires_at,
            "target_digest": target_digest,
        }

    return {
        "challenge_nonce": nonce,
        "issued_at": issued_at_iso,
        "expires_at": expires_at_iso,
        "ttl_seconds": 300,
        "target_digest": target_digest,
        "actor": actor,
        "required_statement": required_statement,
        "workspace_id": workspace_id,
        "anchor_resource_id": anchor_id,
        "legacy_config_id": legacy_row.id,
        "legacy_revision_number": legacy_row.revision_number,
        "legacy_snapshot_hash": legacy_snapshot_hash,
        "candidate_id": candidate.id,
        "candidate_revision_number": candidate.revision_number,
        "candidate_snapshot_hash": cand_snapshot_hash,
        "expected_evidence_digest": expected_evidence_digest,
    }


def retire_legacy_and_promote_initial_baseline(
    db: Session,
    workspace_id: str,
    candidate_id: str,
    challenge_nonce: str,
    target_digest: str,
    affirmation_statement: str,
    expected_evidence_digest: str,
    actor: str,
    anchor_resource_id: str | None = None,
    change_reason: str = "",
) -> dict[str, Any]:
    """
    Phase H2.5-D.3 Stage C: Atomically retire legacy H1 baseline and promote initial modern baseline.
    Guarantees:
    - 1-to-1 atomic transition under BEGIN IMMEDIATE and _PROMOTION_CONCURRENCY_LOCK.
    - Zero committed 0-active or multi-active windows.
    - Pre-gating check before challenge burn.
    - In-Tx CAS recheck of legacy and candidate state.
    - Emits 2 AuditLogs and 2 HistoricalEvents atomically.
    - Initial Modern Baseline tuple with superseded_id=None, superseded_revision=None.
    """
    candidate = (
        db.query(ResourceConfig)
        .filter(ResourceConfig.id == candidate_id, ResourceConfig.workspace_id == workspace_id)
        .first()
    )
    if not candidate:
        raise ValueError(f"Candidate baseline '{candidate_id}' not found in workspace")

    anchor = _find_anchor_resource(db, workspace_id, anchor_resource_id)
    anchor_id = anchor.id

    # Phase 1: Pre-Gating Rule Evaluation BEFORE popping challenge nonce
    gating = _evaluate_candidate_gating_rules(
        db=db,
        workspace_id=workspace_id,
        candidate=candidate,
        expected_evidence_digest=expected_evidence_digest,
    )
    if not gating["can_promote"]:
        raise BaselineGatingError(
            f"Candidate baseline failed gating rules: {'; '.join(gating['gating_reasons'])}",
            gating_reasons=gating["gating_reasons"],
            error_code="E_GATING_BLOCKED",
        )

    # Phase 2: Atomically consume challenge nonce (burn nonce immediately)
    with _CHALLENGE_STORE_LOCK:
        challenge = _ACTIVE_CHALLENGES.pop(challenge_nonce, None)

    if challenge is None:
        raise BaselineConflictError(
            "Challenge nonce is invalid, expired, or already consumed",
            error_code="E_LEGACY_MIGRATION_ACK_STALE",
            detail="Nonce was not found in active challenge store",
        )

    now = _now()

    # Check Expiry
    if now > challenge["expires_at"]:
        raise BaselineConflictError(
            "Transition challenge has expired",
            error_code="E_LEGACY_MIGRATION_ACK_STALE",
            detail=f"Challenge expired at {challenge['expires_at'].isoformat()}, current time {now.isoformat()}",
        )

    # Check Clock Skew
    if (challenge["issued_at"] - now).total_seconds() > 1.0:
        raise BaselineConflictError(
            "Clock skew detected: current time earlier than challenge issuance time",
            error_code="E_LEGACY_MIGRATION_ACK_INVALID",
            detail="Clock skew > 1 second",
        )

    # Check Actor Binding
    if challenge["actor"] != actor:
        raise BaselineConflictError(
            f"Challenge was issued to actor '{challenge['actor']}', confirming actor is '{actor}'",
            error_code="E_LEGACY_MIGRATION_ACTOR_MISMATCH",
            detail="Confirming actor does not match challenge issuing actor",
        )

    # Check Candidate and Digest Bindings
    if challenge["candidate_id"] != candidate_id.lower():
        raise BaselineConflictError(
            "Candidate ID mismatch between challenge and request",
            error_code="E_CANDIDATE_CORRUPT",
            detail=f"Challenge candidate '{challenge['candidate_id']}' != request '{candidate_id}'",
        )

    if challenge["expected_evidence_digest"] != expected_evidence_digest.lower():
        raise BaselineConflictError(
            "Expected evidence digest mismatch between challenge and request",
            error_code="E_DIGEST_DESYNCHRONIZED",
            detail=f"Challenge digest '{challenge['expected_evidence_digest']}' != request '{expected_evidence_digest}'",
        )

    # Check Target Digest Match
    if challenge["target_digest"] != target_digest:
        raise BaselineConflictError(
            "Target identity digest mismatch",
            error_code="E_LEGACY_MIGRATION_DIGEST_MISMATCH",
            detail=f"Submitted target digest '{target_digest}' != expected '{challenge['target_digest']}'",
        )

    # Check Affirmation Statement
    expected_statement = (
        f"I CONFIRM PERMANENT DECOMMISSION OF LEGACY BASELINE REVISION {challenge['legacy_revision_number']} "
        f"AND INITIAL PROMOTION OF MODERN BASELINE REVISION {challenge['candidate_revision_number']}"
    )
    if affirmation_statement.strip() != expected_statement:
        raise BaselineConflictError(
            f"Operator affirmation statement invalid. Expected: '{expected_statement}'",
            error_code="E_LEGACY_MIGRATION_STATEMENT_INVALID",
            detail=f"Submitted affirmation '{affirmation_statement.strip()}' does not match required text",
        )

    # Phase 3: Acquire Mutex
    if not _PROMOTION_CONCURRENCY_LOCK.acquire(blocking=False):
        raise BaselineBusyError("Another baseline operation is currently in progress.")

    try:
        with atomic_promotion_transaction(db):
            # In-Tx CAS 1: Re-query Anchor Active Rows (must be exactly 1 row == expected legacy)
            active_rows = (
                db.query(ResourceConfig)
                .filter(
                    ResourceConfig.workspace_id == workspace_id,
                    ResourceConfig.resource_id == challenge["anchor_resource_id"],
                    ResourceConfig.is_active == True,
                )
                .all()
            )
            if len(active_rows) != 1:
                raise BaselineConflictError(
                    "Active baseline state on anchor has changed",
                    error_code="E_LEGACY_MIGRATION_TARGET_STALE",
                    detail=f"Expected 1 active row, found {len(active_rows)}",
                )

            legacy_row = active_rows[0]
            if legacy_row.id.lower() != challenge["legacy_config_id"] or legacy_row.revision_number != challenge["legacy_revision_number"]:
                raise BaselineConflictError(
                    "Target legacy baseline row has been modified or replaced",
                    error_code="E_LEGACY_MIGRATION_TARGET_STALE",
                    detail="In-transaction CAS detected target mismatch",
                )

            leg_payload = legacy_row.config_payload or {}
            current_hash = leg_payload.get("snapshot_hash", "").lower()
            if current_hash != challenge["legacy_snapshot_hash"]:
                raise BaselineConflictError(
                    "Target legacy baseline snapshot hash has mutated",
                    error_code="E_LEGACY_MIGRATION_TARGET_STALE",
                    detail="In-transaction CAS detected snapshot hash mutation",
                )

            # In-Tx CAS 2: Re-query Candidate Row
            cand_row = (
                db.query(ResourceConfig)
                .filter(ResourceConfig.id == candidate_id, ResourceConfig.workspace_id == workspace_id)
                .first()
            )
            if not cand_row or cand_row.is_active:
                raise BaselineConflictError(
                    "Candidate baseline is inactive or already active",
                    error_code="E_CANDIDATE_ALREADY_ACTIVE",
                    detail="Candidate must be inactive before promotion",
                )

            cand_payload = copy.deepcopy(cand_row.config_payload or {})
            if cand_payload.get("status") != "CANDIDATE":
                raise BaselineConflictError(
                    f"Candidate baseline '{candidate_id}' is no longer in CANDIDATE status",
                    error_code="E_CANDIDATE_INVALID_STATE",
                )

            if cand_payload.get("snapshot_hash", "").lower() != challenge["candidate_snapshot_hash"]:
                raise BaselineConflictError(
                    "Candidate snapshot hash mutated in Phase 3",
                    error_code="E_CANDIDATE_CORRUPT",
                )

            # In-Tx CAS 3: Acceptance expiration re-check under write lock
            for acc in cand_payload.get("drift_acceptance_records", []):
                exp_raw = acc.get("expires_at", "")
                try:
                    exp_dt = parse_constrained_rfc3339_utc(exp_raw)
                    if exp_dt <= now:
                        raise BaselineConflictError(
                            f"Drift acceptance record '{acc.get('record_id')}' expired before commit ({exp_raw})",
                            error_code="E_ACCEPTANCE_EXPIRED_PRE_COMMIT",
                        )
                except Exception as exc:
                    raise BaselineConflictError(
                        f"Acceptance record expires_at invalid: {exc}",
                        error_code="E_ACCEPTANCE_EXPIRED_PRE_COMMIT",
                    )

            # In-Tx CAS 4: Live evidence freshness check under write lock
            fresh_scan = audit_workspace_unified_drift(db, workspace_id)
            d2_fresh = fresh_scan.get("unified_evidence_digest", "")
            if d2_fresh != challenge["expected_evidence_digest"]:
                raise BaselineConflictError(
                    f"Evidence desynchronized during commit: live '{d2_fresh}' != expected '{challenge['expected_evidence_digest']}'",
                    error_code="E_DIGEST_DESYNCHRONIZED",
                )

            # Atomic State Mutation
            promoted_at_iso = now.isoformat()

            # 1. Decommission Legacy
            legacy_row.is_active = False
            updated_leg_payload = copy.deepcopy(leg_payload)
            updated_leg_payload["status"] = "DECOMMISSIONED"
            updated_leg_payload["decommissioned_at"] = promoted_at_iso
            updated_leg_payload["decommissioned_by"] = actor
            legacy_row.config_payload = updated_leg_payload

            # 2. Promote Candidate
            cand_row.is_active = True
            cand_payload["status"] = "VALIDATED"
            cand_payload["promoted_at"] = promoted_at_iso
            cand_payload["promoted_by"] = actor
            cand_payload["change_reason"] = change_reason or f"Atomic legacy-to-modern transition to baseline #{cand_row.revision_number}"
            cand_row.config_payload = cand_payload
            cand_row.change_reason = cand_payload["change_reason"]

            # 3. Insert Decommission AuditLog & HistoricalEvent
            decom_audit = AuditLog(
                workspace_id=workspace_id,
                resource_id=challenge["anchor_resource_id"],
                actor=actor,
                action_name="HARNESS_BASELINE_DECOMMISSIONED",
                risk_level="CONFIRMED",
                execution_status="SUCCEEDED",
                sanitized_params={
                    "decommissioned_config_id": legacy_row.id,
                    "revision_number": legacy_row.revision_number,
                    "target_digest": target_digest,
                    "promoted_candidate_id": cand_row.id,
                    "promoted_revision_number": cand_row.revision_number,
                    "transition_type": "LEGACY_TO_MODERN_ATOMIC",
                    "decommissioned_at": promoted_at_iso,
                },
                outcome_summary=f"Legacy baseline #{legacy_row.revision_number} successfully decommissioned in atomic transition to modern baseline #{cand_row.revision_number}.",
                duration_ms=0,
                executed_at=now,
            )
            db.add(decom_audit)

            db.add(
                HistoricalEvent(
                    resource_id=challenge["anchor_resource_id"],
                    workspace_id=workspace_id,
                    event_type="BASELINE_DECOMMISSIONED",
                    severity="WARNING",
                    summary=f"Legacy H1 baseline revision #{legacy_row.revision_number} permanently decommissioned in atomic transition to modern baseline #{cand_row.revision_number}",
                    payload={
                        "decommissioned_config_id": legacy_row.id,
                        "revision_number": legacy_row.revision_number,
                        "actor": actor,
                        "target_digest": target_digest,
                        "promoted_candidate_id": cand_row.id,
                        "promoted_revision": cand_row.revision_number,
                    },
                    occurred_at=now,
                )
            )

            # 4. Insert Promotion AuditLog & HistoricalEvent (Ratified 8-Key Initial Tuple)
            promo_audit = AuditLog(
                workspace_id=workspace_id,
                resource_id=challenge["anchor_resource_id"],
                actor=actor,
                action_name="HARNESS_BASELINE_PROMOTED",
                risk_level="CONFIRMED",
                execution_status="SUCCEEDED",
                sanitized_params={
                    "candidate_id": cand_row.id,
                    "revision_number": cand_row.revision_number,
                    "snapshot_hash": cand_payload.get("snapshot_hash"),
                    "evidence_digest": challenge["expected_evidence_digest"],
                    "superseded_id": None,
                    "superseded_revision": None,
                    "validated_at": gating["evaluated_at"],
                    "promoted_at": promoted_at_iso,
                },
                outcome_summary=f"Baseline #{cand_row.revision_number} successfully promoted to active state (Initial Modern Baseline).",
                duration_ms=0,
                executed_at=now,
            )
            db.add(promo_audit)

            db.add(
                HistoricalEvent(
                    resource_id=challenge["anchor_resource_id"],
                    workspace_id=workspace_id,
                    event_type="BASELINE_PROMOTED",
                    severity="INFO",
                    summary=f"Candidate baseline #{cand_row.revision_number} promoted to VALIDATED active status (Initial Modern Baseline)",
                    payload={
                        "baseline_id": cand_row.id,
                        "revision_number": cand_row.revision_number,
                        "snapshot_hash": cand_payload.get("snapshot_hash"),
                        "actor": actor,
                        "superseded_revision": None,
                    },
                    occurred_at=now,
                )
            )

            db.flush()
    finally:
        _PROMOTION_CONCURRENCY_LOCK.release()

    return {
        "workspace_id": workspace_id,
        "anchor_resource_id": challenge["anchor_resource_id"],
        "legacy_config_id": legacy_row.id,
        "legacy_revision_number": legacy_row.revision_number,
        "candidate_id": cand_row.id,
        "candidate_revision_number": cand_row.revision_number,
        "status": "VALIDATED",
        "is_active": True,
        "snapshot_hash": cand_payload.get("snapshot_hash", ""),
        "promoted_at": promoted_at_iso,
        "actor": actor,
        "decommission_audit_id": decom_audit.id,
        "promotion_audit_id": promo_audit.id,
        "change_reason": cand_row.change_reason,
    }


def get_transition_status(
    db: Session,
    workspace_id: str,
    candidate_id: str,
    expected_target_digest: str,
    legacy_id: str | None = None,
    anchor_resource_id: str | None = None,
) -> dict[str, Any]:
    """
    Phase H2.5-D.3 Stage C (R2 Status Inquiry): Read-only, side-effect-free inquiry.
    Evaluates exact active baseline cardinality and audit trail completeness.
    Resolves: COMMITTED, NOT_COMMITTED, INDETERMINATE, INTEGRITY_ERROR.
    Zero state mutations; zero nonce emissions or consumptions.
    """
    anchor = _find_anchor_resource(db, workspace_id, anchor_resource_id)
    anchor_id = anchor.id

    # 1. Query ALL active configurations on anchor (NEVER use .first())
    active_rows = (
        db.query(ResourceConfig)
        .filter(
            ResourceConfig.workspace_id == workspace_id,
            ResourceConfig.resource_id == anchor_id,
            ResourceConfig.is_active == True,
        )
        .all()
    )
    active_cardinality = len(active_rows)
    active_baseline = active_rows[0] if active_cardinality == 1 else None

    # 2. Query Candidate and Legacy rows
    candidate_row = (
        db.query(ResourceConfig)
        .filter(ResourceConfig.id == candidate_id, ResourceConfig.workspace_id == workspace_id)
        .first()
    )
    cand_payload = candidate_row.config_payload or {} if candidate_row else {}

    legacy_row = None
    if legacy_id:
        legacy_row = (
            db.query(ResourceConfig)
            .filter(ResourceConfig.id == legacy_id, ResourceConfig.workspace_id == workspace_id)
            .first()
        )
    else:
        leg_configs = (
            db.query(ResourceConfig)
            .filter(ResourceConfig.workspace_id == workspace_id, ResourceConfig.resource_id == anchor_id)
            .all()
        )
        for cfg in leg_configs:
            if is_legacy_h1_baseline(cfg):
                legacy_row = cfg
                break
    leg_payload = legacy_row.config_payload or {} if legacy_row else {}

    # 3. Query audit and event records
    decom_audits = (
        db.query(AuditLog)
        .filter(
            AuditLog.workspace_id == workspace_id,
            AuditLog.resource_id == anchor_id,
            AuditLog.action_name == "HARNESS_BASELINE_DECOMMISSIONED",
            AuditLog.execution_status == "SUCCEEDED",
        )
        .all()
    )
    matching_decom_audits = [
        a for a in decom_audits
        if a.sanitized_params and a.sanitized_params.get("target_digest") == expected_target_digest
    ]

    promo_audits = (
        db.query(AuditLog)
        .filter(
            AuditLog.workspace_id == workspace_id,
            AuditLog.resource_id == anchor_id,
            AuditLog.action_name == "HARNESS_BASELINE_PROMOTED",
            AuditLog.execution_status == "SUCCEEDED",
        )
        .all()
    )
    matching_promo_audits = [
        a for a in promo_audits
        if a.sanitized_params and a.sanitized_params.get("candidate_id") == candidate_id
    ]

    decom_events = (
        db.query(HistoricalEvent)
        .filter(
            HistoricalEvent.workspace_id == workspace_id,
            HistoricalEvent.resource_id == anchor_id,
            HistoricalEvent.event_type == "BASELINE_DECOMMISSIONED",
        )
        .all()
    )
    matching_decom_events = [
        e for e in decom_events
        if e.payload and e.payload.get("target_digest") == expected_target_digest
    ]

    promo_events = (
        db.query(HistoricalEvent)
        .filter(
            HistoricalEvent.workspace_id == workspace_id,
            HistoricalEvent.resource_id == anchor_id,
            HistoricalEvent.event_type == "BASELINE_PROMOTED",
        )
        .all()
    )
    matching_promo_events = [
        e for e in promo_events
        if e.payload and e.payload.get("baseline_id") == candidate_id
    ]

    audit_records_found = {
        "decommission_audits_count": len(matching_decom_audits),
        "promotion_audits_count": len(matching_promo_audits),
        "decommission_events_count": len(matching_decom_events),
        "promotion_events_count": len(matching_promo_events),
    }

    # Evaluation of Integrity Error
    # A. Cardinality anomaly
    if active_cardinality != 1:
        return {
            "status": "INTEGRITY_ERROR",
            "workspace_id": workspace_id,
            "anchor_resource_id": anchor_id,
            "active_cardinality": active_cardinality,
            "active_baseline_id": None,
            "active_revision_number": None,
            "active_status": None,
            "is_provenance_verified": False,
            "legacy_id": legacy_row.id if legacy_row else None,
            "legacy_revision": legacy_row.revision_number if legacy_row else None,
            "candidate_id": candidate_id,
            "candidate_revision": candidate_row.revision_number if candidate_row else None,
            "audit_records_found": audit_records_found,
            "detail": f"Active baseline cardinality on anchor is {active_cardinality} (expected exactly 1)",
        }

    # B. Check for COMMITTED state
    if active_baseline.id == candidate_id and active_baseline.revision_number == candidate_row.revision_number:
        cand_ok = (candidate_row.is_active is True and cand_payload.get("status") == "VALIDATED")
        leg_ok = (legacy_row is not None and legacy_row.is_active is False and leg_payload.get("status") == "DECOMMISSIONED")
        audits_ok = (
            len(matching_decom_audits) == 1
            and len(matching_promo_audits) == 1
            and len(matching_decom_events) == 1
            and len(matching_promo_events) == 1
        )

        if not (cand_ok and leg_ok and audits_ok):
            return {
                "status": "INTEGRITY_ERROR",
                "workspace_id": workspace_id,
                "anchor_resource_id": anchor_id,
                "active_cardinality": active_cardinality,
                "active_baseline_id": active_baseline.id,
                "active_revision_number": active_baseline.revision_number,
                "active_status": cand_payload.get("status"),
                "is_provenance_verified": False,
                "legacy_id": legacy_row.id if legacy_row else None,
                "legacy_revision": legacy_row.revision_number if legacy_row else None,
                "candidate_id": candidate_id,
                "candidate_revision": candidate_row.revision_number,
                "audit_records_found": audit_records_found,
                "detail": "Candidate is active but transition records are incomplete or legacy state is inconsistent",
            }

        prov_ok = False
        try:
            verify_active_baseline_audit_provenance(db, active_baseline)
            prov_ok = True
        except Exception as exc:
            return {
                "status": "INTEGRITY_ERROR",
                "workspace_id": workspace_id,
                "anchor_resource_id": anchor_id,
                "active_cardinality": active_cardinality,
                "active_baseline_id": active_baseline.id,
                "active_revision_number": active_baseline.revision_number,
                "active_status": cand_payload.get("status"),
                "is_provenance_verified": False,
                "legacy_id": legacy_row.id if legacy_row else None,
                "legacy_revision": legacy_row.revision_number if legacy_row else None,
                "candidate_id": candidate_id,
                "candidate_revision": candidate_row.revision_number,
                "audit_records_found": audit_records_found,
                "detail": f"Active baseline failed P5 audit provenance: {exc}",
            }

        promo_params = matching_promo_audits[0].sanitized_params or {}
        if promo_params.get("superseded_id") is not None or promo_params.get("superseded_revision") is not None:
            return {
                "status": "INTEGRITY_ERROR",
                "workspace_id": workspace_id,
                "anchor_resource_id": anchor_id,
                "active_cardinality": active_cardinality,
                "active_baseline_id": active_baseline.id,
                "active_revision_number": active_baseline.revision_number,
                "active_status": cand_payload.get("status"),
                "is_provenance_verified": False,
                "legacy_id": legacy_row.id if legacy_row else None,
                "legacy_revision": legacy_row.revision_number if legacy_row else None,
                "candidate_id": candidate_id,
                "candidate_revision": candidate_row.revision_number,
                "audit_records_found": audit_records_found,
                "detail": "Promotion AuditLog violated initial baseline lineage: expected null supersession fields",
            }

        return {
            "status": "COMMITTED",
            "workspace_id": workspace_id,
            "anchor_resource_id": anchor_id,
            "active_cardinality": active_cardinality,
            "active_baseline_id": active_baseline.id,
            "active_revision_number": active_baseline.revision_number,
            "active_status": cand_payload.get("status"),
            "is_provenance_verified": prov_ok,
            "legacy_id": legacy_row.id if legacy_row else None,
            "legacy_revision": legacy_row.revision_number if legacy_row else None,
            "candidate_id": candidate_id,
            "candidate_revision": candidate_row.revision_number,
            "audit_records_found": audit_records_found,
            "detail": "Atomic transition successfully committed with verified provenance and full audit trail.",
        }

    # C. Check for NOT_COMMITTED state
    if legacy_row and active_baseline.id == legacy_row.id:
        if (
            len(matching_decom_audits) > 0
            or len(matching_promo_audits) > 0
            or len(matching_decom_events) > 0
            or len(matching_promo_events) > 0
        ):
            return {
                "status": "INTEGRITY_ERROR",
                "workspace_id": workspace_id,
                "anchor_resource_id": anchor_id,
                "active_cardinality": active_cardinality,
                "active_baseline_id": active_baseline.id,
                "active_revision_number": active_baseline.revision_number,
                "active_status": leg_payload.get("status"),
                "is_provenance_verified": False,
                "legacy_id": legacy_row.id,
                "legacy_revision": legacy_row.revision_number,
                "candidate_id": candidate_id,
                "candidate_revision": candidate_row.revision_number if candidate_row else None,
                "audit_records_found": audit_records_found,
                "detail": "Legacy baseline is active but contradictory transition audit records exist",
            }

        if candidate_row and (candidate_row.is_active or cand_payload.get("status") != "CANDIDATE"):
            return {
                "status": "INTEGRITY_ERROR",
                "workspace_id": workspace_id,
                "anchor_resource_id": anchor_id,
                "active_cardinality": active_cardinality,
                "active_baseline_id": active_baseline.id,
                "active_revision_number": active_baseline.revision_number,
                "active_status": leg_payload.get("status"),
                "is_provenance_verified": False,
                "legacy_id": legacy_row.id,
                "legacy_revision": legacy_row.revision_number,
                "candidate_id": candidate_id,
                "candidate_revision": candidate_row.revision_number,
                "audit_records_found": audit_records_found,
                "detail": "Legacy is active but candidate state is corrupt or active",
            }

        return {
            "status": "NOT_COMMITTED",
            "workspace_id": workspace_id,
            "anchor_resource_id": anchor_id,
            "active_cardinality": active_cardinality,
            "active_baseline_id": active_baseline.id,
            "active_revision_number": active_baseline.revision_number,
            "active_status": leg_payload.get("status"),
            "is_provenance_verified": False,
            "legacy_id": legacy_row.id,
            "legacy_revision": legacy_row.revision_number,
            "candidate_id": candidate_id,
            "candidate_revision": candidate_row.revision_number if candidate_row else None,
            "audit_records_found": audit_records_found,
            "detail": "Legacy baseline remains active and candidate remains inactive. Transition was not committed or rolled back cleanly.",
        }

    # D. Any other state is INDETERMINATE (Fail-closed)
    return {
        "status": "INDETERMINATE",
        "workspace_id": workspace_id,
        "anchor_resource_id": anchor_id,
        "active_cardinality": active_cardinality,
        "active_baseline_id": active_baseline.id if active_baseline else None,
        "active_revision_number": active_baseline.revision_number if active_baseline else None,
        "active_status": active_baseline.config_payload.get("status") if active_baseline else None,
        "is_provenance_verified": False,
        "legacy_id": legacy_row.id if legacy_row else None,
        "legacy_revision": legacy_row.revision_number if legacy_row else None,
        "candidate_id": candidate_id,
        "candidate_revision": candidate_row.revision_number if candidate_row else None,
        "audit_records_found": audit_records_found,
        "detail": "Anchor active baseline has progressed or diverged outside expected transition binary outcomes",
    }

