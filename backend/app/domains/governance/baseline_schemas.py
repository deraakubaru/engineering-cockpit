"""
Pydantic Schemas for Controlled Baseline Lifecycle (Phase H2.5-C).
Aligned with ADR-059, ADR-060, and Phase H2.5-B.3.3.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field, StrictInt, field_validator, model_validator


UUID_V4_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"

# Ratified limitation categories per domain (H2.5-D.3.5 / H2.5-D.3.6)
VALID_LIMITATION_CATEGORIES_BY_DOMAIN: dict[str, frozenset[str]] = {
    "HTTP": frozenset({"AST_GRAMMAR_COVERAGE", "PARTIAL_DYNAMIC_AST", "EPHEMERAL_ENVIRONMENT"}),
    "COMPOSITE": frozenset({"DYNAMIC_OR_AMBIGUOUS_SQL_AST"}),
    "DATABASE": frozenset({"VIEW_METADATA_UNAVAILABLE", "STORED_PROCEDURE_COVERAGE", "SCHEMA_INTROSPECTION_LIMITATION"}),
    "ENVIRONMENT": frozenset({"INACCESSIBLE_SECRET_STORE", "UNRESOLVED_DYNAMIC_ENV_VARS", "EPHEMERAL_ENVIRONMENT"}),
}


class CoveredFindingSchema(BaseModel):
    """Schema for individual finding bound within an acceptance record."""
    finding_urn: str = Field(..., description="Canonical URN of the finding")
    severity: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"] = Field(..., description="Finding severity")
    confidence: Literal["CONFIRMED", "NEEDS_REVIEW", "UNSUPPORTED", "UNVERIFIED"] = Field(..., description="Classification confidence")


class DriftAcceptanceRecordSchema(BaseModel):
    """Schema for Drift Acceptance Records binding unaccepted drift."""
    record_id: str = Field(..., description="Unique record identifier")
    scope_type: Literal["CLASSIFICATION_SCOPE", "FINDING_SCOPE"] = Field(..., description="Acceptance scope")
    scope_identifier: str = Field(..., description="Target scope identifier")
    finding_urn: str | None = Field(default=None, description="Specific URN if FINDING_SCOPE")
    resource_canonical_name: str | None = Field(default=None, description="Resource canonical name")
    domain: Literal["HTTP", "DATABASE", "ENVIRONMENT", "COMPOSITE"] | None = Field(default=None, description="Domain")
    classification_code: str | None = Field(default=None, description="Taxonomy classification code")
    accepted_by: str = Field(..., description="Authorizing operator identifier")
    rationale: str = Field(..., description="Justification for accepting drift")
    accepted_at: str = Field(..., description="ISO 8601 acceptance timestamp")
    expires_at: str = Field(..., description="ISO 8601 expiration timestamp")
    evidence_digest_bound: str = Field(..., description="Live evidence digest bound at acceptance")
    urn_set_digest: str = Field(..., description="SHA-256 digest of covered URN tuples")
    matched_findings_count: int = Field(..., description="Count of covered findings")
    covered_findings: list[CoveredFindingSchema] = Field(default_factory=list, description="Bound findings list")


class EvidenceAcknowledgmentSchema(BaseModel):
    """Schema for Evidence Acknowledgments recognizing domain parser limitations."""
    record_id: str = Field(..., description="Unique acknowledgment identifier")
    domain: Literal["HTTP", "DATABASE", "ENVIRONMENT", "COMPOSITE"] = Field(..., description="Affected domain")
    limitation_category: str = Field(..., description="Category of known limitation (e.g. AST_GRAMMAR_COVERAGE, DYNAMIC_OR_AMBIGUOUS_SQL_AST)")
    classification_code: str | None = Field(default=None, description="Target taxonomy classification code")
    matched_findings_count: int | None = Field(default=None, description="Exact count of covered unverified findings")
    urn_set_digest: str | None = Field(default=None, description="Deterministic SHA-256 digest of covered unverified URNs")
    acknowledged_by: str = Field(..., description="Authorizing operator identifier")
    rationale: str = Field(..., description="Justification and mitigation explanation")
    acknowledged_at: str = Field(..., description="ISO 8601 acknowledgment timestamp")
    expires_at: str | None = Field(default=None, description="Optional ISO 8601 expiration timestamp")
    evidence_digest_bound: str = Field(..., description="Evidence digest bound at acknowledgment")

    @field_validator("acknowledged_by")
    @classmethod
    def validate_acknowledged_by(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("acknowledged_by cannot be empty or whitespace")
        return v

    @field_validator("rationale")
    @classmethod
    def validate_rationale(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("rationale cannot be empty or whitespace")
        return v

    @field_validator("matched_findings_count")
    @classmethod
    def validate_count(cls, v: int | None) -> int | None:
        if v is not None and v < 0:
            raise ValueError("matched_findings_count must be non-negative")
        return v

    @field_validator("urn_set_digest")
    @classmethod
    def validate_urn_digest(cls, v: str | None) -> str | None:
        if v is not None:
            if not isinstance(v, str) or len(v) != 64 or not re.fullmatch(r"^[0-9a-f]{64}$", v):
                raise ValueError("urn_set_digest must be a 64-character lowercase hex SHA-256 digest")
        return v

    @field_validator("expires_at")
    @classmethod
    def validate_expires_at(cls, v: str | None) -> str | None:
        if v is not None:
            try:
                datetime.fromisoformat(v)
            except Exception as e:
                raise ValueError(f"Invalid ISO 8601 format for expires_at: '{v}'") from e
        return v

    @model_validator(mode="after")
    def validate_limitation_category_for_domain(self) -> EvidenceAcknowledgmentSchema:
        allowed = VALID_LIMITATION_CATEGORIES_BY_DOMAIN.get(self.domain)
        if allowed is None or self.limitation_category not in allowed:
            allowed_list = sorted(allowed) if allowed else []
            raise ValueError(
                f"Limitation category '{self.limitation_category}' is invalid for domain '{self.domain}'. "
                f"Allowed categories: {allowed_list}"
            )
        return self


class BaselineCandidateCreateRequest(BaseModel):
    """Request to generate a new candidate baseline snapshot."""
    anchor_resource_id: str | None = Field(default=None, description="Optional anchor resource ID")
    note: str = Field(default="", description="Operator note describing candidate context")
    drift_acceptance_records: list[DriftAcceptanceRecordSchema] = Field(
        default_factory=list,
        description="Optional list of approved drift acceptance records"
    )
    evidence_acknowledgments: list[EvidenceAcknowledgmentSchema] = Field(
        default_factory=list,
        description="Optional list of approved evidence acknowledgments"
    )


class BaselineCandidateResponse(BaseModel):
    """Response returned upon candidate baseline snapshot creation."""
    candidate_id: str
    workspace_id: str
    anchor_resource_id: str
    revision_number: int
    status: str
    is_active: bool
    created_by: str
    snapshot_hash: str
    integrity_score: float
    captured_at: str
    summary: dict[str, Any]
    config_payload: dict[str, Any]


class BaselineValidationRequest(BaseModel):
    """Request to validate a candidate baseline against live evidence and gating rules."""
    candidate_id: str = Field(..., description="ID of the candidate ResourceConfig")
    expected_evidence_digest: str | None = Field(
        default=None,
        description="Optional expected evidence digest to verify against live state"
    )


class BaselineValidationResponse(BaseModel):
    """Detailed validation and gating evaluation report."""
    candidate_id: str
    workspace_id: str
    anchor_resource_id: str
    revision_number: int
    status: str
    snapshot_hash: str
    hash_verified: bool
    live_evidence_digest: str
    candidate_evidence_digest: str
    digest_matches: bool
    can_promote: bool
    gating_status: Literal["PASSED", "BLOCKED"]
    gating_reasons: list[str] = Field(default_factory=list)
    active_baseline_revision: int | None = None
    active_baseline_id: str | None = None
    evaluated_at: str


class BaselinePromoteRequest(BaseModel):
    """
    Request to promote a candidate baseline to active status.
    Actor is intentionally omitted; actor is strictly derived from authenticated principal.
    Both expected_active_id and expected_active_revision are required-but-nullable OCC preconditions.
    """
    candidate_id: str = Field(..., description="ID of the candidate ResourceConfig to promote")
    expected_evidence_digest: str = Field(..., description="Expected live evidence digest reviewed by operator")
    expected_active_id: str | None = Field(..., description="Expected active baseline ResourceConfig.id; null only for initial promotion")
    expected_active_revision: StrictInt | None = Field(..., description="Expected active baseline revision number; null only for initial promotion")
    change_reason: str = Field(default="", description="Operator justification for promotion")

    @field_validator("candidate_id")
    @classmethod
    def validate_candidate_uuid(cls, v: str) -> str:
        if not isinstance(v, str) or not re.fullmatch(UUID_V4_PATTERN, v):
            raise ValueError("candidate_id must be a valid canonical lowercase UUID v4")
        return v

    @field_validator("expected_active_id")
    @classmethod
    def validate_expected_active_uuid(cls, v: str | None) -> str | None:
        if v is not None and (not isinstance(v, str) or not re.fullmatch(UUID_V4_PATTERN, v)):
            raise ValueError("expected_active_id must be a valid canonical lowercase UUID v4 or null")
        return v

    @model_validator(mode="after")
    def validate_occ_pairing(self) -> BaselinePromoteRequest:
        if (self.expected_active_id is None) != (self.expected_active_revision is None):
            raise ValueError("expected_active_id and expected_active_revision must both be null or both be non-null")
        return self


class BaselinePromoteResponse(BaseModel):
    """Response returned upon successful atomic baseline promotion."""
    baseline_id: str
    workspace_id: str
    anchor_resource_id: str
    revision_number: int
    status: str
    is_active: bool
    snapshot_hash: str
    promoted_at: str
    promoted_by: str
    change_reason: str
    superseded_baseline_id: str | None = None
    superseded_revision_number: int | None = None


class BaselineDeactivateRequest(BaseModel):
    """Request to deactivate current active baseline."""
    reason: str = Field(default="Manual deactivation by operator", description="Deactivation reason")


class BaselineDeactivateResponse(BaseModel):
    """Response returned upon active baseline deactivation."""
    baseline_id: str
    workspace_id: str
    anchor_resource_id: str
    revision_number: int
    status: str
    is_active: bool
    deactivated_at: str
    reason: str


class BaselineActiveResponse(BaseModel):
    """Response returning current active baseline for workspace/anchor."""
    has_active_baseline: bool
    active_baseline: dict[str, Any] | None = None


class BaselineHistoryItem(BaseModel):
    """Single baseline revision item in historical query."""
    id: str
    revision_number: int
    status: str
    is_active: bool
    snapshot_hash: str | None
    created_at: str
    change_reason: str
    is_legacy: bool
    payload_summary: dict[str, Any] | None = None


class BaselineHistoryResponse(BaseModel):
    """Response returning complete baseline lifecycle history."""
    workspace_id: str
    anchor_resource_id: str
    active_revision: int | None = None
    total_revisions: int
    revisions: list[BaselineHistoryItem]
    recent_events: list[dict[str, Any]] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Phase H2.5-D.2.3.13: Legacy H1 Decommission Ceremony Schemas
# ---------------------------------------------------------------------------

class LegacyDecommissionPreviewResponse(BaseModel):
    """Side-effect-free preview of legacy H1 baseline decommission eligibility."""
    workspace_id: str
    anchor_resource_id: str
    legacy_config_id: str
    revision_number: int
    snapshot_hash: str
    status: str
    is_legacy: bool
    eligible_for_decommission: bool
    impact_summary: dict[str, Any] = Field(default_factory=dict)


class LegacyDecommissionChallengeResponse(BaseModel):
    """Single-use cryptographic challenge for legacy H1 baseline decommission."""
    challenge_nonce: str
    issued_at: str
    expires_at: str
    ttl_seconds: int = 300
    target_digest: str
    actor: str
    required_statement: str


class LegacyDecommissionConfirmRequest(BaseModel):
    """Request to confirm legacy H1 baseline decommission using issued challenge."""
    challenge_nonce: str = Field(..., description="32-char lowercase hex CSPRNG challenge nonce")
    target_digest: str = Field(..., description="64-char lowercase hex Target Identity Digest")
    affirmation_statement: str = Field(..., description="Operator affirmation statement exactly matching required text")


class LegacyDecommissionConfirmResponse(BaseModel):
    """Response returned upon successful atomic legacy baseline decommission."""
    workspace_id: str
    anchor_resource_id: str
    decommissioned_config_id: str
    revision_number: int
    status: str = "DECOMMISSIONED"
    decommissioned_at: str
    actor: str
    audit_id: str


# ---------------------------------------------------------------------------
# Phase H2.5-D.3 Stage C: Atomic Legacy-to-Modern Transition Schemas
# ---------------------------------------------------------------------------

class TransitionChallengeRequest(BaseModel):
    """Request to generate single-use challenge for atomic legacy-to-modern transition."""
    candidate_id: str = Field(..., description="ID of the candidate ResourceConfig to promote")
    expected_evidence_digest: str = Field(..., description="Expected live evidence digest reviewed by operator")
    workspace_id: str | None = Field(default=None, description="Optional workspace ID if not in path")
    anchor_resource_id: str | None = Field(default=None, description="Optional anchor resource ID")


class TransitionChallengeResponse(BaseModel):
    """Cryptographic challenge response for atomic legacy-to-modern baseline transition."""
    challenge_nonce: str
    issued_at: str
    expires_at: str
    ttl_seconds: int = 300
    target_digest: str
    actor: str
    required_statement: str
    workspace_id: str
    anchor_resource_id: str
    legacy_config_id: str
    legacy_revision_number: int
    legacy_snapshot_hash: str
    candidate_id: str
    candidate_revision_number: int
    candidate_snapshot_hash: str
    expected_evidence_digest: str


class TransitionConfirmRequest(BaseModel):
    """Request to confirm and execute atomic legacy-to-modern baseline transition."""
    candidate_id: str = Field(..., description="ID of the candidate ResourceConfig to promote")
    challenge_nonce: str = Field(..., description="32-char lowercase hex CSPRNG challenge nonce")
    target_digest: str = Field(..., description="64-char lowercase hex Target Identity Digest")
    affirmation_statement: str = Field(..., description="Operator affirmation statement exactly matching required text")
    expected_evidence_digest: str = Field(..., description="Expected live evidence digest matching challenge")
    workspace_id: str | None = Field(default=None, description="Optional workspace ID if not in path")
    anchor_resource_id: str | None = Field(default=None, description="Optional anchor resource ID")
    change_reason: str = Field(default="", description="Operator justification for initial modern promotion")


class TransitionConfirmResponse(BaseModel):
    """Response returned upon successful atomic legacy-to-modern baseline transition."""
    workspace_id: str
    anchor_resource_id: str
    legacy_config_id: str
    legacy_revision_number: int
    candidate_id: str
    candidate_revision_number: int
    status: str = "VALIDATED"
    is_active: bool = True
    snapshot_hash: str
    promoted_at: str
    actor: str
    decommission_audit_id: str
    promotion_audit_id: str
    change_reason: str


class TransitionStatusResponse(BaseModel):
    """Detailed report for transition status inquiry (read-only, side-effect-free)."""
    status: Literal["COMMITTED", "NOT_COMMITTED", "INDETERMINATE", "INTEGRITY_ERROR"]
    workspace_id: str
    anchor_resource_id: str
    active_cardinality: int
    active_baseline_id: str | None = None
    active_revision_number: int | None = None
    active_status: str | None = None
    is_provenance_verified: bool = False
    legacy_id: str | None = None
    legacy_revision: int | None = None
    candidate_id: str | None = None
    candidate_revision: int | None = None
    audit_records_found: dict[str, Any] = Field(default_factory=dict)
    detail: str = ""




class ReviewAcceptanceDecision(BaseModel):
    """Operator decision to accept every HIGH confirmed finding in one (domain, code) scope."""
    domain: Literal["HTTP", "DATABASE", "ENVIRONMENT", "COMPOSITE"]
    classification_code: str
    findings_count: StrictInt = Field(..., description="Count shown in the review plan (pins the reviewed scope)")
    urn_set_digest: str = Field(..., description="Digest shown in the review plan (pins the reviewed scope)")
    rationale: str
    expires_at: str = Field(..., description="RFC 3339 timestamp with timezone; required")


class ReviewAcknowledgmentDecision(BaseModel):
    """Operator decision to acknowledge one unverified (domain, code) scope as a known limitation."""
    domain: Literal["HTTP", "DATABASE", "ENVIRONMENT", "COMPOSITE"]
    classification_code: str
    findings_count: StrictInt
    urn_set_digest: str
    limitation_category: str
    rationale: str
    expires_at: str | None = None


class ReviewedCandidateCreateRequest(BaseModel):
    """Create a candidate whose acceptance/acknowledgment records are built server-side."""
    anchor_resource_id: str | None = None
    note: str = ""
    acceptances: list[ReviewAcceptanceDecision] = Field(default_factory=list)
    acknowledgments: list[ReviewAcknowledgmentDecision] = Field(default_factory=list)
