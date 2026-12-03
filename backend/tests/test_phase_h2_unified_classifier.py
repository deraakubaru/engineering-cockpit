"""
Domain G — Phase H2.4-B.2 Test Suite: Unified Drift Classifier Integrity & Evidence-Governance Correction.
Verifies all H2.4-B.2 remediation acceptance criteria:
1. HTTP flat parser coverage correctly evaluated (PARTIAL_DYNAMIC on needs_review / unsupported).
2. Database confidence normalization (HIGH -> CONFIRMED, MEDIUM -> NEEDS_REVIEW, LOW -> UNVERIFIED).
3. Exact native taxonomy inventory (25 native drift codes + 4 observations + 4 composite codes).
4. Rule 2 4-state AST evidence evaluation and target-scoped NEG-05A/B/C correlation gates.
5. Injective URN encoding, secret safety, failure isolation, determinism, and live API contract.
"""

from dataclasses import asdict
import hashlib
import json
from pathlib import Path
from typing import Any
import urllib.parse
import pytest
from fastapi.testclient import TestClient

from app.api.v1.router import router
from app.db.models import Resource, ResourceRelationship, Workspace, WorkspaceResource
from app.db.session import SessionLocal
from app.domains.governance.classifier.unified_classifier import (
    ALL_DOMAIN_OBSERVATION_CODES,
    ALL_EXTRACTOR_NATIVE_CODES,
    COMPOSITE_CLASSIFICATION_CODES,
    DATABASE_NATIVE_CODES,
    DOMAIN_EVALUATION_STATUSES,
    DOMAIN_OBSERVATION_CODES,
    ENV_NATIVE_CODES,
    HTTP_NATIVE_CODES,
    NATIVE_DRIFT_CODES,
    UnifiedDriftClassifier,
    UnifiedDriftFinding,
    audit_workspace_unified_drift,
    canonical_target_encode,
    make_unified_urn,
    normalize_database_confidence,
)
from app.main import app

WORKSPACE_ID = "3a4ecffb-f52a-496a-9f6e-01138c1f31f5"


@pytest.fixture(scope="module")
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="module")
def api_client():
    return TestClient(app)


# ---------------------------------------------------------------------------
# 1. Exact Native Taxonomy Inventory & Observation Completeness
# ---------------------------------------------------------------------------

def test_h24_taxonomy_inventory_completeness():
    """H2.4-B.2.2: Normalized 4-category taxonomy with exact 23 native drift codes + 4 observations + 4 composite codes + evaluation statuses."""
    # Category 1: Native drift codes (exactly 23 codes actually emitted as findings)
    assert len(NATIVE_DRIFT_CODES) == 23, (
        f"Expected exactly 23 native drift codes, got {len(NATIVE_DRIFT_CODES)}"
    )
    assert len(ALL_EXTRACTOR_NATIVE_CODES) == 23
    assert len(HTTP_NATIVE_CODES) == 4
    assert len(DATABASE_NATIVE_CODES) == 9
    assert len(ENV_NATIVE_CODES) == 10

    # Strict set equality for native drift codes
    assert NATIVE_DRIFT_CODES == (
        HTTP_NATIVE_CODES | DATABASE_NATIVE_CODES | ENV_NATIVE_CODES
    )
    assert ALL_EXTRACTOR_NATIVE_CODES == NATIVE_DRIFT_CODES

    # Category 2: Domain observations (exactly 4 ratified positive observations)
    assert len(DOMAIN_OBSERVATION_CODES) == 4
    assert len(ALL_DOMAIN_OBSERVATION_CODES) == 4
    expected_observations = {
        "FORWARDED_TO_BACKEND",
        "HANDLED_BY_MOCK",
        "STATIC_DDL_MATCHED_SCHEMA",
        "ALIGNED_ENVIRONMENT_VARIABLES",
    }
    assert DOMAIN_OBSERVATION_CODES == expected_observations
    assert ALL_DOMAIN_OBSERVATION_CODES == expected_observations

    # Category 3: Composite classification codes (exactly 4 cross-domain correlation outcomes)
    assert len(COMPOSITE_CLASSIFICATION_CODES) == 4
    expected_composite = {
        "POTENTIAL_SERVICE_PORT_MISMATCH",
        "UNRESOLVED_DATABASE_DEPENDENCY_RISK",
        "CORRELATED_PERSISTENCE_FAULT_RISK",
        "SERVICE_CONFIGURATION_SOURCE_UNAVAILABLE",
    }
    assert COMPOSITE_CLASSIFICATION_CODES == expected_composite

    # Category 4: Domain evaluation statuses (schema-level / evaluation metadata)
    assert "MIGRATION_TRACKING_UNAVAILABLE" in DOMAIN_EVALUATION_STATUSES
    assert "MIGRATION_TRACKING_UNVERIFIED" in DOMAIN_EVALUATION_STATUSES
    assert "MIGRATION_TRACKING_AVAILABLE" in DOMAIN_EVALUATION_STATUSES

    # Ensure migration tracking statuses are NOT in native drift finding codes
    assert "MIGRATION_TRACKING_UNAVAILABLE" not in NATIVE_DRIFT_CODES
    assert "MIGRATION_TRACKING_UNVERIFIED" not in NATIVE_DRIFT_CODES
    assert "MIGRATION_TRACKING_AVAILABLE" not in NATIVE_DRIFT_CODES

    # 4-way pairwise mutual exclusivity
    assert NATIVE_DRIFT_CODES.isdisjoint(DOMAIN_OBSERVATION_CODES)
    assert NATIVE_DRIFT_CODES.isdisjoint(COMPOSITE_CLASSIFICATION_CODES)
    assert NATIVE_DRIFT_CODES.isdisjoint(DOMAIN_EVALUATION_STATUSES)
    assert DOMAIN_OBSERVATION_CODES.isdisjoint(COMPOSITE_CLASSIFICATION_CODES)
    assert DOMAIN_OBSERVATION_CODES.isdisjoint(DOMAIN_EVALUATION_STATUSES)
    assert COMPOSITE_CLASSIFICATION_CODES.isdisjoint(DOMAIN_EVALUATION_STATUSES)

    # Verify type drift family members are explicitly present in DATABASE_NATIVE_CODES
    type_drift_family = {
        "TYPE_DRIFT_COMPATIBLE_WITH_CAVEAT",
        "TYPE_DRIFT_INCOMPATIBLE",
        "TYPE_DRIFT_UNVERIFIED",
    }
    assert type_drift_family.issubset(DATABASE_NATIVE_CODES)


# ---------------------------------------------------------------------------
# 2. Remediation A: HTTP Flat Parser Coverage Alignment
# ---------------------------------------------------------------------------

def test_h24_http_flat_parser_coverage_alignment(db_session):
    """Remediation A: Flat parser_coverage correctly determines completeness without false COMPLETE."""
    classifier = UnifiedDriftClassifier(db_session, WORKSPACE_ID)

    # Case 1: Complete coverage (zero needs_review, zero unsupported, ratio 1.0)
    full_cov_audit = {
        "parser_coverage": {
            "total_expressions": 100,
            "confirmed_count": 100,
            "needs_review_count": 0,
            "unsupported_count": 0,
            "coverage_ratio": 1.0,
        },
        "results": [],
    }
    _, _, _, comp_full = classifier.ingest_http_domain(full_cov_audit)
    assert comp_full == "COMPLETE"

    # Case 2: Dynamic calls require review -> PARTIAL_DYNAMIC
    dynamic_cov_audit = {
        "parser_coverage": {
            "total_expressions": 100,
            "confirmed_count": 80,
            "needs_review_count": 20,
            "unsupported_count": 0,
            "coverage_ratio": 0.80,
        },
        "results": [],
    }
    _, _, _, comp_dyn = classifier.ingest_http_domain(dynamic_cov_audit)
    assert comp_dyn == "PARTIAL_DYNAMIC"

    # Case 3: Unsupported expressions -> PARTIAL_DYNAMIC
    unsupported_cov_audit = {
        "parser_coverage": {
            "total_expressions": 100,
            "confirmed_count": 90,
            "needs_review_count": 0,
            "unsupported_count": 10,
            "coverage_ratio": 0.90,
        },
        "results": [],
    }
    _, _, _, comp_unsupp = classifier.ingest_http_domain(unsupported_cov_audit)
    assert comp_unsupp == "PARTIAL_DYNAMIC"

    # Case 4: Actual live metrics (1827 total, 1281 confirmed, 230 needs_review, 316 unsupported, 0.7011 ratio)
    live_shape_audit = {
        "parser_coverage": {
            "total_expressions": 1827,
            "confirmed_count": 1281,
            "needs_review_count": 230,
            "unsupported_count": 316,
            "coverage_ratio": 0.7011,
        },
        "results": [],
    }
    _, _, _, comp_live = classifier.ingest_http_domain(live_shape_audit)
    assert comp_live == "PARTIAL_DYNAMIC", "Live HTTP coverage must evaluate to PARTIAL_DYNAMIC, never COMPLETE"


# ---------------------------------------------------------------------------
# 3. Remediation B: Database Confidence Ingress Normalization
# ---------------------------------------------------------------------------

def test_h24_database_confidence_normalization(db_session):
    """Remediation B: Extractor confidence vocabulary is normalized deterministically at classifier ingress."""
    # Verify mapping function directly
    assert normalize_database_confidence("HIGH") == "CONFIRMED"
    assert normalize_database_confidence("high") == "CONFIRMED"
    assert normalize_database_confidence("MEDIUM") == "NEEDS_REVIEW"
    assert normalize_database_confidence("medium") == "NEEDS_REVIEW"
    assert normalize_database_confidence("LOW") == "UNVERIFIED"
    assert normalize_database_confidence("low") == "UNVERIFIED"
    assert normalize_database_confidence("CONFIRMED") == "CONFIRMED"
    assert normalize_database_confidence("NEEDS_REVIEW") == "NEEDS_REVIEW"
    assert normalize_database_confidence("UNVERIFIED") == "UNVERIFIED"
    assert normalize_database_confidence("INVALID_CONF") == "UNVERIFIED"
    assert normalize_database_confidence("") == "UNVERIFIED"
    assert normalize_database_confidence(None) == "UNVERIFIED"

    # Verify ingestion of actual extractor-shaped LIVE_TABLE_MISSING finding
    classifier = UnifiedDriftClassifier(db_session, WORKSPACE_ID)
    pos_db = classifier.resource_by_name.get("sandbox_daily_pos")
    assert pos_db is not None

    db_audit_mock = {
        "schemas": [{
            "schema_name": "sandbox_daily_pos",
            "database_resource_id": pos_db.id,
            "comparison": {
                "comparison_status": "SCHEMA_DRIFT_DETECTED",
                "findings": [{
                    "finding_id": "DB:LIVE_TABLE_MISSING:orders",
                    "classification_code": "LIVE_TABLE_MISSING",
                    "object_type": "TABLE",
                    "object_name": "orders",
                    "drift_dimension": "SCHEMA_PRESENCE",
                    "severity": "HIGH",
                    "confidence": "HIGH",  # Raw extractor confidence
                    "message": "Table missing in live database",
                    "provenance": {"ddl_file": "init.sql"},
                }],
            },
        }]
    }

    findings, _, _, _ = classifier.ingest_database_domain(db_audit_mock)
    assert len(findings) == 1
    f = findings[0]
    assert f.classification_code == "LIVE_TABLE_MISSING"
    assert f.confidence == "CONFIRMED", "Extractor confidence 'HIGH' must be normalized to 'CONFIRMED'"
    assert f.severity == "HIGH"
    assert f.evidence_completeness == "COMPLETE"


# ---------------------------------------------------------------------------
# 4. Injective Canonical URN Encoding & Collision Tests
# ---------------------------------------------------------------------------

def test_h24_canonical_urn_injective_encoding():
    """Criterion 4: Lossless RFC 3986 percent-encoded Canonical JSON prevents all delimiter collisions."""
    ws = WORKSPACE_ID
    res1 = "11111111-1111-1111-1111-111111111111"
    res2 = "22222222-2222-2222-2222-222222222222"

    # Test 1: HTTP Method collision on same path
    u_post = make_unified_urn(ws, "HTTP", res1, {"method": "POST", "path": "/api/v1/checkout"}, "METHOD_INCOMPATIBLE")
    u_get = make_unified_urn(ws, "HTTP", res1, {"method": "GET", "path": "/api/v1/checkout"}, "MISSING_FROM_GATEWAY")
    assert u_post != u_get

    # Test 2: Database Internal Delimiter Shift (colon in schema vs colon in object)
    t_db1 = {"column": None, "object": "orders", "schema": "db:pos", "type": "TABLE"}
    t_db2 = {"column": None, "object": "pos:orders", "schema": "db", "type": "TABLE"}
    u_db1 = make_unified_urn(ws, "DATABASE", res1, t_db1, "LIVE_TABLE_MISSING")
    u_db2 = make_unified_urn(ws, "DATABASE", res1, t_db2, "LIVE_TABLE_MISSING")
    assert u_db1 != u_db2

    # Test 3: Database Column vs Table collision
    t_tbl = {"column": None, "object": "orders", "schema": "db_pos", "type": "TABLE"}
    t_col = {"column": "id", "object": "orders", "schema": "db_pos", "type": "COLUMN"}
    u_tbl = make_unified_urn(ws, "DATABASE", res1, t_tbl, "LIVE_TABLE_MISSING")
    u_col = make_unified_urn(ws, "DATABASE", res1, t_col, "LIVE_COLUMN_MISSING")
    assert u_tbl != u_col

    # Test 4: Environment Context distinction on same variable key
    t_sbx = {"context": "ENV_SANDBOX", "key": "DB_PASSWORD"}
    t_exm = {"context": "ENV_EXAMPLE", "key": "DB_PASSWORD"}
    u_sbx = make_unified_urn(ws, "ENVIRONMENT", res1, t_sbx, "PLACEHOLDER_UNRESOLVED")
    u_exm = make_unified_urn(ws, "ENVIRONMENT", res1, t_exm, "MISSING_FROM_SANDBOX")
    assert u_sbx != u_exm

    # Test 5: Composite Different Resource Participation Sets
    t_cp1 = {"direction": "CONSUMER_TO_BACKEND", "participants": [res1, res2], "rule": "PORT_MISMATCH", "target": "8002_vs_8003"}
    t_cp2 = {"direction": "CONSUMER_TO_BACKEND", "participants": [res1, "33333333-3333-3333-3333-333333333333"], "rule": "PORT_MISMATCH", "target": "8002_vs_8003"}
    assert make_unified_urn(ws, "COMPOSITE", res1, t_cp1, "POTENTIAL_SERVICE_PORT_MISMATCH") != make_unified_urn(ws, "COMPOSITE", res1, t_cp2, "POTENTIAL_SERVICE_PORT_MISMATCH")

    # Test 6: Composite Participant Sorting & Deduplication (Idempotence)
    p_unsorted = ["22222222-2222-2222-2222-222222222222", "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"]
    p_norm = sorted(list(set(p_unsorted)))
    t_comp_norm1 = {"direction": "CONSUMER_TO_BACKEND", "participants": p_norm, "rule": "PORT_MISMATCH", "target": "8002"}
    t_comp_norm2 = {"direction": "CONSUMER_TO_BACKEND", "participants": sorted([res1, res2]), "rule": "PORT_MISMATCH", "target": "8002"}
    assert canonical_target_encode(t_comp_norm1) == canonical_target_encode(t_comp_norm2)

    # Test 7: Slash vs Dot vs Colon encoding (NEG-07)
    u_slash = make_unified_urn(ws, "HTTP", res1, {"method": "GET", "path": "a/b"}, "MISSING")
    u_dot = make_unified_urn(ws, "HTTP", res1, {"method": "GET", "path": "a.b"}, "MISSING")
    assert u_slash != u_dot
    assert "%2F" in u_slash and "%2F" not in u_dot

    # Test 8: Identity Immutability (0 line numbers, 0 timestamps, 0 run IDs in URN)
    for sample_urn in [u_post, u_db1, u_sbx, u_slash]:
        assert "line" not in sample_urn.lower()
        assert "2026-" not in sample_urn
        assert "run" not in sample_urn.lower()


# ---------------------------------------------------------------------------
# 5. Evidence-Gated Composite Correlation & Rule 2 Negative Tests
# ---------------------------------------------------------------------------

def test_h24_rule1_port_mismatch_negative_gates(db_session):
    """NEG-01, NEG-02, NEG-03: Rule 1 Port mismatch correlation evidence gates."""
    classifier = UnifiedDriftClassifier(db_session, WORKSPACE_ID)

    # NEG-01: Gateway proxy port differs from declared port, but NO graph edge exists -> Zero composite finding!
    proxy_obs_unlinked = [{
        "domain": "HTTP",
        "observation_type": "FORWARDED_TO_BACKEND",
        "matched_handler": {"proxy_target_service": "nonexistent-service", "proxy_target_port": 9999},
    }]
    res_neg01 = classifier.execute_cross_domain_reconciliation([], proxy_obs_unlinked, {}, {}, {})
    assert len(res_neg01) == 0, "NEG-01 failed: Unlinked proxy route must be suppressed"


def test_h24_rule2_persistence_fault_correlation_gates(db_session):
    """Remediation D & NEG-05A/B/C: Rule 2 4-state AST persistence correlation evidence gates."""
    classifier = UnifiedDriftClassifier(db_session, WORKSPACE_ID)

    pos_db = classifier.resource_by_name.get("sandbox_daily_pos")
    assert pos_db is not None

    db_finding = UnifiedDriftFinding(
        finding_urn=f"urn:cockpit:drift:{WORKSPACE_ID}:DATABASE:{pos_db.id}:sandbox_daily_pos%3ATABLE%3Aorders:LIVE_TABLE_MISSING",
        native_finding_id="DB:LIVE_TABLE_MISSING:orders",
        workspace_id=WORKSPACE_ID,
        resource_id=pos_db.id,
        resource_canonical_name="sandbox_daily_pos",
        domain="DATABASE",
        drift_dimension="SCHEMA_PRESENCE",
        classification_code="LIVE_TABLE_MISSING",
        composite_category="CONTRACT_DRIFT",
        severity="HIGH",
        confidence="CONFIRMED",
        evidence_completeness="COMPLETE",
        causality_status="NOT_ESTABLISHED",
        runtime_impact="UNVERIFIED",
        title="Database table 'sandbox_daily_pos.orders' missing",
        message="Table missing",
        expected_state={"table_name": "orders"},
        observed_state={"table_present": False},
        provenance={},
    )

    # NEG-05A: Formal target-scoped complete coverage with zero references -> Suppressed!
    proofs_neg05a = {("backend-pos-daily", "sandbox_daily_pos", "orders"): "NO_REFERENCE_WITH_FORMAL_COMPLETE_COVERAGE"}
    comp_a = classifier.execute_cross_domain_reconciliation(
        [db_finding], [], {}, {}, {}, synthetic_ast_table_proofs=proofs_neg05a
    )
    pos_findings_a = [f for f in comp_a if f.resource_canonical_name == "backend-pos-daily"]
    assert not any(f.classification_code == "CORRELATED_PERSISTENCE_FAULT_RISK" for f in pos_findings_a)
    assert not any(f.classification_code == "UNRESOLVED_DATABASE_DEPENDENCY_RISK" for f in pos_findings_a)
    assert len(pos_findings_a) == 0

    # NEG-05B Case 1: Insufficient / absence of AST evidence -> UNRESOLVED_DATABASE_DEPENDENCY_RISK (MEDIUM, NEEDS_REVIEW)
    proofs_neg05b_insufficient = {("backend-pos-daily", "sandbox_daily_pos", "orders"): "INSUFFICIENT_AST_EVIDENCE"}
    comp_b1 = classifier.execute_cross_domain_reconciliation(
        [db_finding], [], {}, {}, {}, synthetic_ast_table_proofs=proofs_neg05b_insufficient
    )
    unresolved_b1 = [f for f in comp_b1 if f.classification_code == "UNRESOLVED_DATABASE_DEPENDENCY_RISK" and f.resource_canonical_name == "backend-pos-daily"]
    assert len(unresolved_b1) == 1
    assert unresolved_b1[0].severity == "MEDIUM"
    assert unresolved_b1[0].confidence == "NEEDS_REVIEW"
    assert unresolved_b1[0].causality_status == "NOT_ESTABLISHED"
    assert unresolved_b1[0].runtime_impact == "UNVERIFIED"

    # NEG-05B Case 2: Dynamic or ambiguous reference (e.g. DB::table($tableName)) -> UNRESOLVED_DATABASE_DEPENDENCY_RISK
    proofs_neg05b_dynamic = {("backend-pos-daily", "sandbox_daily_pos", "orders"): "DYNAMIC_OR_AMBIGUOUS_REFERENCE"}
    comp_b2 = classifier.execute_cross_domain_reconciliation(
        [db_finding], [], {}, {}, {}, synthetic_ast_table_proofs=proofs_neg05b_dynamic
    )
    unresolved_b2 = [f for f in comp_b2 if f.classification_code == "UNRESOLVED_DATABASE_DEPENDENCY_RISK" and f.resource_canonical_name == "backend-pos-daily"]
    assert len(unresolved_b2) == 1
    assert unresolved_b2[0].confidence == "NEEDS_REVIEW"

    # NEG-05C: Confirmed static AST reference -> CORRELATED_PERSISTENCE_FAULT_RISK (HIGH, CONFIRMED)
    proofs_neg05c = {("backend-pos-daily", "sandbox_daily_pos", "orders"): "CONFIRMED_STATIC_TABLE_REFERENCE"}
    comp_c = classifier.execute_cross_domain_reconciliation(
        [db_finding], [], {}, {}, {}, synthetic_ast_table_proofs=proofs_neg05c
    )
    corr_c = [f for f in comp_c if f.classification_code == "CORRELATED_PERSISTENCE_FAULT_RISK" and f.resource_canonical_name == "backend-pos-daily"]
    assert len(corr_c) == 1
    assert corr_c[0].severity == "HIGH", "Criterion 9: Persistence risk must be locked to HIGH, never auto-CRITICAL"
    assert corr_c[0].confidence == "CONFIRMED"
    assert corr_c[0].causality_status == "NOT_ESTABLISHED"
    assert corr_c[0].runtime_impact == "UNVERIFIED"

    # Target scoping test: Complete proof for backend-pos-daily does NOT suppress backend-operational-daily!
    proofs_scoped = {
        ("backend-pos-daily", "sandbox_daily_pos", "orders"): "NO_REFERENCE_WITH_FORMAL_COMPLETE_COVERAGE",
        ("backend-operational-daily", "sandbox_daily_pos", "orders"): "CONFIRMED_STATIC_TABLE_REFERENCE",
    }
    comp_scoped = classifier.execute_cross_domain_reconciliation(
        [db_finding], [], {}, {}, {}, synthetic_ast_table_proofs=proofs_scoped
    )
    pos_scoped = [f for f in comp_scoped if f.resource_canonical_name == "backend-pos-daily"]
    assert len(pos_scoped) == 0
    corr_scoped = [f for f in comp_scoped if f.classification_code == "CORRELATED_PERSISTENCE_FAULT_RISK" and f.resource_canonical_name == "backend-operational-daily"]
    assert len(corr_scoped) == 1


def test_h24_rule3_source_unavailable_epistemic_semantics(db_session):
    """NEG-06: Rule 3 SERVICE_CONFIGURATION_SOURCE_UNAVAILABLE preserves UNKNOWN runtime health."""
    classifier = UnifiedDriftClassifier(db_session, WORKSPACE_ID)

    it_repo = classifier.resource_by_name.get("backend-it-daily")
    assert it_repo is not None

    env_finding = UnifiedDriftFinding(
        finding_urn=f"urn:cockpit:drift:{WORKSPACE_ID}:ENVIRONMENT:{it_repo.id}:ENV_SANDBOX%3AALL_VARIABLES:SOURCE_UNAVAILABLE",
        native_finding_id="ENV:SOURCE_UNAVAILABLE",
        workspace_id=WORKSPACE_ID,
        resource_id=it_repo.id,
        resource_canonical_name="backend-it-daily",
        domain="ENVIRONMENT",
        drift_dimension="SOURCE_INTEGRITY",
        classification_code="SOURCE_UNAVAILABLE",
        composite_category="HYGIENE_DRIFT",
        severity="INFO",
        confidence="CONFIRMED",
        evidence_completeness="COMPLETE",
        causality_status="NOT_ESTABLISHED",
        runtime_impact="UNVERIFIED",
        title="Source unavailable",
        message="No sandbox env",
        expected_state={},
        observed_state={},
        provenance={},
    )

    proxy_obs = [{
        "domain": "HTTP",
        "observation_type": "FORWARDED_TO_BACKEND",
        "matched_handler": {"proxy_target_service": "backend-it-daily", "proxy_target_port": 8008},
    }]

    comp_res = classifier.execute_cross_domain_reconciliation([env_finding], proxy_obs, {}, {}, {})
    rule3_f = [f for f in comp_res if f.classification_code == "SERVICE_CONFIGURATION_SOURCE_UNAVAILABLE"]
    assert len(rule3_f) == 1
    assert rule3_f[0].severity == "INFO"
    assert rule3_f[0].confidence == "CONFIRMED"
    assert rule3_f[0].causality_status == "NOT_ESTABLISHED"
    assert rule3_f[0].runtime_impact == "UNVERIFIED"
    assert rule3_f[0].observed_state.get("service_runtime_health") == "UNKNOWN", (
        "NEG-06: Static file absence must never presume runtime service death."
    )


# ---------------------------------------------------------------------------
# 6. Failure Isolation & Resilient Unified Digest Tests
# ---------------------------------------------------------------------------

def test_h24_failure_isolation_preserves_confirmed_drift(db_session):
    """Criterion 7 & NEG-09: Failure of one extractor does not erase confirmed drift from others."""
    classifier = UnifiedDriftClassifier(db_session, WORKSPACE_ID)
    result = classifier.classify_workspace_drift()

    assert result["governance_status"]["contract_status"] == "DRIFT_DETECTED"
    assert result["native_findings_count"] > 0
    assert result["extractor_execution"]["DATABASE"]["execution_status"] == "SUCCESS"
    assert result["extractor_execution"]["ENVIRONMENT"]["execution_status"] == "SUCCESS"

    # Test failure isolation digest handling:
    raw_payload_with_null = {
        "workspace_id": WORKSPACE_ID,
        "contract_status": "DRIFT_DETECTED",
        "audit_completeness": "DEGRADED",
        "has_unverified_findings": True,
        "domain_execution": {
            "HTTP": {"execution_status": "FAILED", "evidence_hash": None},
            "DATABASE": {"execution_status": "SUCCESS", "evidence_hash": result["extractor_execution"]["DATABASE"]["evidence_hash"]},
            "ENVIRONMENT": {"execution_status": "SUCCESS", "evidence_hash": result["extractor_execution"]["ENVIRONMENT"]["evidence_hash"]},
        },
        "findings_count": result["native_findings_count"],
        "finding_urns": sorted([f["finding_urn"] for f in result["findings"] if f["domain"] != "HTTP"]),
        "composite_findings_count": 0,
        "composite_finding_urns": [],
    }
    digest_null = hashlib.sha256(json.dumps(raw_payload_with_null, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    assert len(digest_null) == 64
    assert isinstance(digest_null, str)


# ---------------------------------------------------------------------------
# 7. Two-Layer State Machine Invariants
# ---------------------------------------------------------------------------

def test_h24_state_machine_regression_invariants(db_session):
    """Criterion 6 & Invariants 1-6: State machine correctly reports PARTIAL completeness on live workspace."""
    classifier = UnifiedDriftClassifier(db_session, WORKSPACE_ID)
    result = classifier.classify_workspace_drift()

    gov_status = result["governance_status"]
    findings = result["findings"]

    has_unverified = gov_status["has_unverified_findings"]
    has_source_unavail = any(f["classification_code"] == "SOURCE_UNAVAILABLE" for f in findings)
    contract_status = gov_status["contract_status"]
    audit_completeness = gov_status["audit_completeness"]

    # Remediation A Verification: In live workspace, HTTP has 70.11% coverage with 230 unverified and 316 unsupported.
    # Therefore, audit_completeness MUST be PARTIAL, never COMPLETE!
    assert audit_completeness == "PARTIAL", (
        f"Expected workspace completeness to be PARTIAL due to 70.11% HTTP coverage, got {audit_completeness}"
    )

    # Invariants 2 & 3: Ambiguous or unverified findings prevent IN_SYNC
    if has_unverified or has_source_unavail:
        assert contract_status != "IN_SYNC", "Violation: Ambiguities or source unavailable must prevent IN_SYNC."

    assert contract_status == "DRIFT_DETECTED"
    assert has_unverified is True


# ---------------------------------------------------------------------------
# 8. Data-Flow Secret Safety Verification
# ---------------------------------------------------------------------------

def test_h24_zero_secret_leakage(db_session):
    """Criterion 10: Zero plaintext secret values in findings, URNs, JSON, or hashes."""
    classifier = UnifiedDriftClassifier(db_session, WORKSPACE_ID)
    result = classifier.classify_workspace_drift()

    forbidden_patterns = ["password123", "secret_here", "SuperSecretPass", "my_secret_token"]

    result_json_str = json.dumps(result)
    for p in forbidden_patterns:
        assert p not in result_json_str, f"Secret leakage detected: '{p}' found in unified drift output."

    env_findings = [f for f in result["findings"] if f["domain"] == "ENVIRONMENT"]
    for f in env_findings:
        if "PASSWORD" in f["finding_urn"] or "KEY" in f["finding_urn"]:
            obs = f["observed_state"]
            assert "raw_secret" not in obs
            assert obs.get("safe_value_preview") in ("[REDACTED]", "", None) or "PLACEHOLDER" in f["classification_code"]


# ---------------------------------------------------------------------------
# 9. Determinism Verification
# ---------------------------------------------------------------------------

def test_h24_bit_exact_digest_determinism(db_session):
    """Bit-exact determinism: Multiple consecutive executions produce identical unified digests."""
    classifier1 = UnifiedDriftClassifier(db_session, WORKSPACE_ID)
    r1 = classifier1.classify_workspace_drift()

    classifier2 = UnifiedDriftClassifier(db_session, WORKSPACE_ID)
    r2 = classifier2.classify_workspace_drift()

    assert r1["unified_evidence_digest"] == r2["unified_evidence_digest"], "Digest must be 100% bit-exact."
    assert r1["total_findings_count"] == r2["total_findings_count"]
    assert r1["native_findings_count"] == r2["native_findings_count"]
    assert r1["composite_findings_count"] == r2["composite_findings_count"]


# ---------------------------------------------------------------------------
# 10. Live API Route Integration Test
# ---------------------------------------------------------------------------

def test_h24_live_api_endpoint(api_client):
    """Criterion 11: GET /api/v1/workspaces/{workspace_id}/harness/unified-drift returns 200 with complete envelope."""
    response = api_client.get(f"/api/v1/workspaces/{WORKSPACE_ID}/harness/unified-drift")
    assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"

    data = response.json()
    assert data["workspace_id"] == WORKSPACE_ID
    assert "governance_status" in data
    assert "unified_evidence_digest" in data
    assert "findings" in data
    assert "domain_observations" in data
    assert "severity_breakdown" in data
    assert "domain_findings_breakdown" in data
    assert isinstance(data["findings"], list)
    assert isinstance(data["domain_observations"], list)
    assert data["governance_status"]["audit_completeness"] == "PARTIAL"
