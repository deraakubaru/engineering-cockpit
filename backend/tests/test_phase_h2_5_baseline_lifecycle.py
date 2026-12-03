"""
Phase H2.5-C: Baseline Lifecycle and CCBH-1 Governance Test Suite.
Aligned with ADR-059, ADR-060, Phase H2.5-B.3.3, and Phase H2.5-C Acceptance Criteria.

Covers:
1. Complete 12-Case Empirical Determinism Matrix (Cases 0 to 11).
2. CCBH-1 Structural Schema Validation and Non-JSON Type Rejection.
3. Canonical URN Digest 7-Step Procedure and Verified SHA-256 Digest.
4. Transaction Lifecycle, Mutex Concurrency, and Rollback Invalidation.
5. End-to-End Baseline Lifecycle: Candidate -> Validation -> Promotion -> Active Swap -> Deactivation -> History.
6. Legacy Baseline Fingerprint Isolation and Revision 3 Sequencing.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import json
import pytest
from unittest.mock import MagicMock, patch
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker
from sqlalchemy.exc import OperationalError

from app.db.models import (
    Base,
    Workspace,
    Resource,
    WorkspaceResource,
    ResourceRelationship,
    ResourceConfig,
    HistoricalEvent,
    AuditLog,
)
from app.domains.governance.canonical_hasher import (
    compute_ccbh1_snapshot_hash,
    compute_urn_set_digest,
    validate_ccbh1_preimage_structure,
    canonicalize_unicode_nfc_recursive,
    sort_canonical_collections,
    assert_no_unsupported_types_recursive,
    CanonicalHashCollisionError,
    DuplicateURNAcceptanceError,
    StructuralValidationError,
)
from app.domains.governance.baseline_service import (
    atomic_promotion_transaction,
    is_legacy_h1_baseline,
    is_legacy_h1_baseline_predicate,
    get_next_baseline_revision,
    create_candidate_baseline,
    validate_candidate_baseline,
    promote_candidate_baseline,
    deactivate_active_baseline,
    get_active_baseline,
    get_baseline_history,
    BaselineBusyError,
    BaselineGatingError,
    _BASELINE_PROMOTION_LOCK,
)


# ---------------------------------------------------------------------------
# Fixture: In-Memory SQLite Test Database with WAL/Isolation
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def isolate_test_database_bindings(monkeypatch, test_db):
    """
    WP-A.2.14: Isolate all database engine and sessionmaker bindings to test_db's in-memory SQLite engine.
    Prevents TestClient(app) lifespan and baseline_service out-of-band failure logging
    from accessing or mutating persistent .cockpit_data/cockpit.sqlite3.
    Restored automatically after each test by pytest monkeypatch.
    """
    import app.main
    import app.db.session
    import app.domains.governance.baseline_service

    # 1. Suppress initial workspace bootstrapping on persistent engine during app lifespan
    monkeypatch.setattr("app.main.bootstrap_initial_workspace", lambda: None)

    # 2. Redirect all SessionLocal factories to test_db's in-memory engine sessionmaker
    in_memory_session_factory = sessionmaker(
        bind=test_db.get_bind(),
        autoflush=False,
        autocommit=False,
        future=True,
    )
    monkeypatch.setattr("app.db.session.SessionLocal", in_memory_session_factory)
    monkeypatch.setattr("app.domains.governance.baseline_service.SessionLocal", in_memory_session_factory)


@pytest.fixture
def test_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def seeded_db(test_db):
    """Seed minimal test workspace with anchor gateway and consumers."""
    ws = Workspace(
        id="ws-test-001",
        name="Test Workspace",
        slug="test-workspace",
        description="Test workspace for baseline lifecycle",
    )
    test_db.add(ws)

    # Anchor gateway
    anchor = Resource(
        id="res-anchor-gateway",
        canonical_name="local-sandbox-gateway",
        resource_type="GATEWAY",
        fingerprint="fp-gateway-001",
        registry_status="REGISTERED",
    )
    # Consumer repo
    consumer = Resource(
        id="res-consumer-web",
        canonical_name="web-daily",
        resource_type="REPOSITORY",
        fingerprint="fp-web-001",
        registry_status="REGISTERED",
    )
    test_db.add_all([anchor, consumer])
    test_db.flush()

    # Workspace Resource Associations
    wr_anchor = WorkspaceResource(
        id="wr-anchor",
        workspace_id="ws-test-001",
        resource_id="res-anchor-gateway",
        association_type="SHARED",
    )
    wr_consumer = WorkspaceResource(
        id="wr-consumer",
        workspace_id="ws-test-001",
        resource_id="res-consumer-web",
        association_type="PRIMARY",
    )
    test_db.add_all([wr_anchor, wr_consumer])
    test_db.flush()

    # Relationship: web-daily DEPENDS_ON local-sandbox-gateway
    rel = ResourceRelationship(
        id="rel-001",
        source_resource_id="res-consumer-web",
        target_resource_id="res-anchor-gateway",
        relationship_type="DEPENDS_ON",
    )
    test_db.add(rel)
    test_db.commit()
    return test_db


# ---------------------------------------------------------------------------
# Base Payload for Determinism Tests
# ---------------------------------------------------------------------------

BASE_DETERMINISM_PAYLOAD = {
    "anchor_resource_id": "7b0502bf-5b9f-4931-acb7-fe5a48f8538f",
    "captured_at": "2026-11-18T02:00:00.000000Z",
    "domain_evidence_hashes": {
        "HTTP": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
        "DATABASE": "49ace586c359c3773431ceda84c9aae3a0983ed2834b0232d543a2fe37b0d294",
        "ENVIRONMENT": "7350e11745e311ada592ff3d1048ae21c93d903c4e6f572fffd15751ccd09140"
    },
    "governance_summary": {"contract_status": "DRIFT_DETECTED", "total_findings_count": 2},
    "integrity_score": Decimal("0.9231"),
    "revision_number": 3,
    "workspace_id": "3a4ecffb-f52a-496a-9f6e-01138c1f31f5",
    "unified_evidence_digest": "8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
    "scoped_resources": [
        {"resource_id": "res-002", "canonical_name": "web-daily", "resource_type": "REPOSITORY", "association_type": "PRIMARY"},
        {"resource_id": "res-001", "canonical_name": "local-sandbox-gateway", "resource_type": "SERVICE", "association_type": "SHARED"}
    ],
    "scoped_edges": [
        {
            "relationship_id": "rel-002",
            "consumer_canonical_name": "web-daily",
            "consumer_resource_id": "res-002",
            "consumer_association_type": "PRIMARY",
            "relationship_type": "DEPENDS_ON",
            "target_canonical_name": "local-sandbox-gateway",
            "target_resource_id": "res-001",
            "target_association_type": "SHARED"
        },
        {
            "relationship_id": "rel-001",
            "consumer_canonical_name": "backend-pos-daily",
            "consumer_resource_id": "res-003",
            "consumer_association_type": "PRIMARY",
            "relationship_type": "DEPENDS_ON",
            "target_canonical_name": "local-sandbox-gateway",
            "target_resource_id": "res-001",
            "target_association_type": "SHARED"
        }
    ],
    "drift_acceptance_records": [
        {
            "record_id": "acc-002",
            "scope_type": "CLASSIFICATION_SCOPE",
            "scope_identifier": "web-daily:HTTP:MISSING_FROM_GATEWAY",
            "finding_urn": None,
            "resource_canonical_name": "web-daily",
            "domain": "HTTP",
            "classification_code": "MISSING_FROM_GATEWAY",
            "accepted_by": "lead_architect",
            "rationale": "WireMock stub in progress",
            "accepted_at": "2026-11-18T02:15:00.000000Z",
            "expires_at": "2026-12-01T00:00:00.000000Z",
            "evidence_digest_bound": "8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
            "matched_findings_count": 2,
            "covered_findings": [
                {"finding_urn": "urn:cockpit:drift:3a4ecffb:HTTP:web-daily:POST/api/v1/auth:MISSING_FROM_GATEWAY", "severity": "HIGH", "confidence": "CONFIRMED"},
                {"finding_urn": "urn:cockpit:drift:3a4ecffb:HTTP:web-daily:GET/api/v1/status:MISSING_FROM_GATEWAY", "severity": "MEDIUM", "confidence": "CONFIRMED"}
            ]
        }
    ],
    "evidence_acknowledgments": [
        {
            "record_id": "ack-001",
            "domain": "HTTP",
            "limitation_category": "PARTIAL_DYNAMIC_AST",
            "acknowledged_by": "lead_architect",
            "rationale": "Dynamic routes reviewed",
            "acknowledged_at": "2026-11-18T02:15:00.000000Z",
            "evidence_digest_bound": "8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88"
        }
    ]
}


# ===========================================================================
# 1. THE COMPLETE 12-CASE EMPIRICAL DETERMINISM TEST MATRIX (CASES 0-11)
# ===========================================================================

def test_full_12_case_determinism_matrix():
    """Verify all 12 cases (0 through 11) of the empirical determinism matrix."""
    # Case 0: Baseline Reference Hash
    h_base = compute_ccbh1_snapshot_hash(BASE_DETERMINISM_PAYLOAD)
    assert h_base == "6dfa191c29c8cbdfb2ce5bf7fe75ef81fb8d2b317dc6cc8bb1c1311f9f9d5fe3"

    # Case 1: Collection Permutation (Top-level scoped_resources & scoped_edges reversed)
    p_c1 = copy.deepcopy(BASE_DETERMINISM_PAYLOAD)
    p_c1["scoped_resources"].reverse()
    p_c1["scoped_edges"].reverse()
    h_c1 = compute_ccbh1_snapshot_hash(p_c1)
    assert h_c1 == h_base, "Case 1 failed: Collection permutation produced different hash!"

    # Case 2: Nested Collection Permutation (covered_findings reversed within acceptance record)
    p_c2 = copy.deepcopy(BASE_DETERMINISM_PAYLOAD)
    p_c2["drift_acceptance_records"][0]["covered_findings"].reverse()
    h_c2 = compute_ccbh1_snapshot_hash(p_c2)
    assert h_c2 == h_base, "Case 2 failed: Nested collection permutation produced different hash!"

    # Case 3: Severity Mutation
    p_c3 = copy.deepcopy(BASE_DETERMINISM_PAYLOAD)
    p_c3["drift_acceptance_records"][0]["covered_findings"][0]["severity"] = "LOW"
    h_c3 = compute_ccbh1_snapshot_hash(p_c3)
    assert h_c3 != h_base, "Case 3 failed: Severity mutation did not alter hash!"
    assert h_c3 == "58f5c4ea7b800d6932d5bf114315924ce01094b7f5ce50cfb3dbf9f4a1060fd2"

    # Case 4: Confidence Mutation
    p_c4 = copy.deepcopy(BASE_DETERMINISM_PAYLOAD)
    p_c4["drift_acceptance_records"][0]["covered_findings"][0]["confidence"] = "NEEDS_REVIEW"
    h_c4 = compute_ccbh1_snapshot_hash(p_c4)
    assert h_c4 != h_base, "Case 4 failed: Confidence mutation did not alter hash!"
    assert h_c4 == "e80041c500707577b8c80aec65cb58162ca4613c06c41d5734729da8b43e78b0"

    # Case 5: URN Mutation
    p_c5 = copy.deepcopy(BASE_DETERMINISM_PAYLOAD)
    p_c5["drift_acceptance_records"][0]["covered_findings"][0]["finding_urn"] = (
        "urn:cockpit:drift:3a4ecffb:HTTP:web-daily:POST/api/v1/auth_MUTATED:MISSING_FROM_GATEWAY"
    )
    h_c5 = compute_ccbh1_snapshot_hash(p_c5)
    assert h_c5 != h_base, "Case 5 failed: URN mutation did not alter hash!"
    assert h_c5 == "1010b3ee504aeefa0b995447da53df5f262424c3adc2436567a2707ec6bf4fe6"

    # Case 6: Acceptance Mutation (Rationale change)
    p_c6 = copy.deepcopy(BASE_DETERMINISM_PAYLOAD)
    p_c6["drift_acceptance_records"][0]["rationale"] = "Updated rationale in Sprint 43"
    h_c6 = compute_ccbh1_snapshot_hash(p_c6)
    assert h_c6 != h_base, "Case 6 failed: Acceptance rationale mutation did not alter hash!"
    assert h_c6 == "682bc4dafd8924697fb46ad88524b2bc895a07c33b44c33bd0cabe7d5c1aad55"

    # Case 7: Evidence Mutation (unified_evidence_digest change)
    p_c7 = copy.deepcopy(BASE_DETERMINISM_PAYLOAD)
    p_c7["unified_evidence_digest"] = "9c4cc564d01ea45c600d62ba86992b455717102ebb8ab00ae52fe6e7877f7304"
    h_c7 = compute_ccbh1_snapshot_hash(p_c7)
    assert h_c7 != h_base, "Case 7 failed: Evidence mutation did not alter hash!"
    assert h_c7 == "554a6ed784274d5658cc5d81c31d0cab39d1afdd3356c95937721c502ee465e4"

    # Case 8: NFC Equivalence (Decomposed NFD vs Precomposed NFC)
    p_c8 = copy.deepcopy(BASE_DETERMINISM_PAYLOAD)
    p_c8["drift_acceptance_records"][0]["rationale"] = "WireMock cafe\u0301 stub"  # NFD
    h_c8_nfd = compute_ccbh1_snapshot_hash(p_c8)
    p_c8["drift_acceptance_records"][0]["rationale"] = "WireMock café stub"        # NFC
    h_c8_nfc = compute_ccbh1_snapshot_hash(p_c8)
    assert h_c8_nfd == h_c8_nfc, "Case 8 failed: NFD vs NFC produced different hash!"
    assert h_c8_nfc == "de96f5ed8de978e58aa1d41a7bd8adfab16952f5ed54d7095045a078a7c0e8c2"

    # Case 9: NFC Key Collision
    p_c9 = copy.deepcopy(BASE_DETERMINISM_PAYLOAD)
    p_c9["governance_summary"] = {"cafe\u0301": 1, "café": 2}
    with pytest.raises(CanonicalHashCollisionError, match="NFC dictionary key collision"):
        compute_ccbh1_snapshot_hash(p_c9)

    # Case 10: Duplicate URN Rejection
    p_c10 = copy.deepcopy(BASE_DETERMINISM_PAYLOAD)
    p_c10["drift_acceptance_records"][0]["covered_findings"].append(
        {"finding_urn": "urn:cockpit:drift:3a4ecffb:HTTP:web-daily:POST/api/v1/auth:MISSING_FROM_GATEWAY", "severity": "HIGH", "confidence": "CONFIRMED"}
    )
    p_c10["drift_acceptance_records"][0]["matched_findings_count"] = 3
    with pytest.raises(DuplicateURNAcceptanceError, match="Duplicate finding_urn"):
        compute_ccbh1_snapshot_hash(p_c10)

    # Case 11: Negative-Zero Quantization Rejection
    p_c11 = copy.deepcopy(BASE_DETERMINISM_PAYLOAD)
    p_c11["integrity_score"] = Decimal("-0.00001")  # Rounds to -0.0000
    with pytest.raises(ValueError, match="Negative zero rejected post-quantization"):
        compute_ccbh1_snapshot_hash(p_c11)


# ===========================================================================
# 2. SCHEMA & STRUCTURAL VALIDATION CONTRACT TESTS
# ===========================================================================

def test_missing_top_level_field_rejected():
    """Verify that omitting any required top-level schema key raises StructuralValidationError."""
    payload = copy.deepcopy(BASE_DETERMINISM_PAYLOAD)
    del payload["unified_evidence_digest"]
    with pytest.raises(StructuralValidationError, match="missing required top-level keys"):
        compute_ccbh1_snapshot_hash(payload)


def test_invalid_collection_type_rejected():
    """Verify that non-list collections are rejected."""
    payload = copy.deepcopy(BASE_DETERMINISM_PAYLOAD)
    payload["scoped_edges"] = "not-a-list"
    with pytest.raises(StructuralValidationError, match="scoped_edges must be a list"):
        compute_ccbh1_snapshot_hash(payload)


def test_duplicate_scoped_edge_id_rejected():
    """Verify that duplicate relationship_id in scoped_edges is rejected."""
    payload = copy.deepcopy(BASE_DETERMINISM_PAYLOAD)
    payload["scoped_edges"][1]["relationship_id"] = payload["scoped_edges"][0]["relationship_id"]
    with pytest.raises(StructuralValidationError, match="Duplicate relationship_id in scoped_edges"):
        compute_ccbh1_snapshot_hash(payload)


def test_duplicate_scoped_resource_id_rejected():
    """Verify that duplicate resource_id in scoped_resources is rejected."""
    payload = copy.deepcopy(BASE_DETERMINISM_PAYLOAD)
    payload["scoped_resources"][1]["resource_id"] = payload["scoped_resources"][0]["resource_id"]
    with pytest.raises(StructuralValidationError, match="Duplicate resource_id in scoped_resources"):
        compute_ccbh1_snapshot_hash(payload)


def test_matched_count_mismatch_rejected():
    """Verify that matched_findings_count != len(covered_findings) is rejected."""
    payload = copy.deepcopy(BASE_DETERMINISM_PAYLOAD)
    payload["drift_acceptance_records"][0]["matched_findings_count"] = 99
    with pytest.raises(StructuralValidationError, match="does not match len"):
        compute_ccbh1_snapshot_hash(payload)


def test_raw_float_forbidden():
    """Verify that raw float values are strictly forbidden in preimage."""
    payload = copy.deepcopy(BASE_DETERMINISM_PAYLOAD)
    payload["integrity_score"] = 0.95  # raw float
    with pytest.raises(TypeError, match="Raw float forbidden"):
        compute_ccbh1_snapshot_hash(payload)


# ===========================================================================
# 3. URN DIGEST 7-STEP CANONICAL ENCODING TEST
# ===========================================================================

def test_urn_digest_7_step_canonical_encoding():
    """
    Verify exact 7-step procedure for URN set digest:
    Encoded as canonical JSON arrays [urn, severity, confidence], sorted, joined with \\n.
    """
    findings = [
        {
            "finding_urn": "urn:cockpit:drift:3a4ecffb-f52a-496a-9f6e-01138c1f31f5:HTTP:1041e90e-1d2f-4805-8086-bb53986a5b5a:%7B%22method%22%3A%22POST%22%2C%22path%22%3A%22%2Fapi%2Fv1%2Fauth%22%7D:MISSING_FROM_GATEWAY",
            "severity": "HIGH",
            "confidence": "CONFIRMED",
        },
        {
            "finding_urn": "urn:cockpit:drift:3a4ecffb-f52a-496a-9f6e-01138c1f31f5:HTTP:1041e90e-1d2f-4805-8086-bb53986a5b5a:%7B%22method%22%3A%22GET%22%2C%22path%22%3A%22%2Fapi%2Fv1%2Fstatus%22%7D:MISSING_FROM_GATEWAY",
            "severity": "MEDIUM",
            "confidence": "CONFIRMED",
        },
    ]

    digest = compute_urn_set_digest(findings)
    # Bit-exact verified SHA-256 digest
    assert digest == "b992f7f7a450771adbc61dac15b8fbd6a5bd3a747b18476ae5d63a916edcd388"

    # Permuted findings produce identical digest
    permuted = list(reversed(findings))
    assert compute_urn_set_digest(permuted) == digest


# ===========================================================================
# 4. TRANSACTION LIFECYCLE, MUTEX CONCURRENCY & FAILURE PATH TESTS
# ===========================================================================

def test_atomic_promotion_transaction_commit_success(test_db):
    """Verify that successful transaction commits and leaves session intact."""
    with atomic_promotion_transaction(test_db) as conn:
        res = conn.exec_driver_sql("SELECT 1").scalar()
        assert res == 1


def test_atomic_promotion_transaction_rollback_and_connection_invalidation(test_db):
    """
    Verify failure path:
    If transaction body raises an exception, rollback is executed.
    If rollback fails, connection is invalidated so poisoned connection is discarded.
    Caller-owned session is NOT closed by service code (no db.close()).
    """
    mock_conn = MagicMock()
    mock_conn.exec_driver_sql.return_value = None
    mock_conn.invalidate = MagicMock()

    mock_session = MagicMock()
    mock_session.dirty = set()
    mock_session.new = set()
    mock_session.deleted = set()
    mock_session.in_transaction.return_value = False
    mock_session.connection.return_value = mock_conn
    mock_session.rollback.side_effect = RuntimeError("Simulated broken pipe during rollback")

    with pytest.raises(ValueError, match="Body failure"):
        with atomic_promotion_transaction(mock_session):
            raise ValueError("Body failure")

    # Assert connection.invalidate() was called when rollback raised
    mock_conn.invalidate.assert_called_once()
    mock_session.close.assert_not_called()


def test_atomic_promotion_transaction_connection_checkout_failure():
    """Verify that connection checkout failure propagates original error and does not close caller session."""
    mock_session = MagicMock()
    mock_session.dirty = set()
    mock_session.new = set()
    mock_session.deleted = set()
    mock_session.in_transaction.return_value = False
    mock_session.connection.side_effect = OperationalError("connection pool checkout timeout", None, None)

    with pytest.raises(OperationalError, match="checkout timeout"):
        with atomic_promotion_transaction(mock_session):
            pass

    mock_session.close.assert_not_called()
    mock_session.rollback.assert_not_called()


def test_atomic_promotion_transaction_commit_failure():
    """Verify that commit failure executes rollback and propagates commit error without closing caller session."""
    mock_conn = MagicMock()
    mock_conn.exec_driver_sql.return_value = None

    mock_session = MagicMock()
    mock_session.dirty = set()
    mock_session.new = set()
    mock_session.deleted = set()
    mock_session.in_transaction.return_value = False
    mock_session.connection.return_value = mock_conn
    mock_session.commit.side_effect = OperationalError("disk I/O error during commit", None, None)

    with pytest.raises(OperationalError, match="disk I/O error during commit"):
        with atomic_promotion_transaction(mock_session):
            pass

    mock_session.rollback.assert_called_once()
    mock_session.close.assert_not_called()


def test_atomic_promotion_transaction_sqlite_busy_lock_timeout():
    """Verify that SQLite locked/busy OperationalError during BEGIN IMMEDIATE translates to BaselineBusyError."""
    mock_conn = MagicMock()
    mock_conn.exec_driver_sql.side_effect = OperationalError("database is locked", None, None)

    mock_session = MagicMock()
    mock_session.dirty = set()
    mock_session.new = set()
    mock_session.deleted = set()
    mock_session.in_transaction.return_value = False
    mock_session.connection.return_value = mock_conn

    with pytest.raises(BaselineBusyError, match="SQLite write reservation lock busy/timeout"):
        with atomic_promotion_transaction(mock_session):
            pass

    mock_session.rollback.assert_called_once()
    mock_session.close.assert_not_called()


def test_promotion_mutex_busy_error():
    """Verify that concurrent promotion attempt raises BaselineBusyError when mutex is held."""
    with patch("app.domains.governance.baseline_service.validate_candidate_baseline") as mock_val:
        mock_val.return_value = {
            "can_promote": True,
            "anchor_resource_id": "res-anchor-gateway",
            "gating_reasons": [],
        }
        with _BASELINE_PROMOTION_LOCK:
            # Mutex is locked; second attempt must raise BaselineBusyError immediately
            mock_db = MagicMock()
            with pytest.raises(BaselineBusyError, match="Another baseline promotion is currently in progress"):
                promote_candidate_baseline(
                    db=mock_db,
                    workspace_id="ws-test",
                    candidate_id="cand-1",
                    expected_evidence_digest="dummy",
                    actor="test_user",
                )


# ===========================================================================
# 5. LEGACY H1 BASELINE FINGERPRINT ISOLATION & REVISION 3 PROOF
# ===========================================================================

def test_legacy_h1_fingerprint_predicate():
    """Verify that literal legacy predicate identifies H1 baselines and excludes toolchains."""
    # Verified legacy H1 baseline candidate (Revision 1 or 2)
    assert is_legacy_h1_baseline_predicate(
        revision_number=2,
        status="CANDIDATE",
        snapshot_hash="452fe81861053efc1e13a072049e29a99f1fa68c28ae2361fc37ef5805562085",
        summary={"total_registered_consumers": 4},
        config_type=None,
        schema_version=None,
    ) is True

    # Runtime toolchain configuration (must be excluded)
    assert is_legacy_h1_baseline_predicate(
        revision_number=1,
        status="ACTIVE",
        snapshot_hash=None,
        summary=None,
        config_type="TOOLCHAIN_CONFIG",
        schema_version="1.0.0",
    ) is False

    # Modern baseline configuration (not legacy)
    assert is_legacy_h1_baseline_predicate(
        revision_number=3,
        status="VALIDATED",
        snapshot_hash="6dfa191c29c8cbdfb2ce5bf7fe75ef81fb8d2b317dc6cc8bb1c1311f9f9d5fe3",
        summary={"contract_status": "NORMAL"},
        config_type="HARNESS_BASELINE",
        schema_version="1.0.0",
    ) is False


def test_monotonic_revision_sequencing_strictly_revision_3(seeded_db):
    """
    Verify that with Revisions 1 and 2 seeded as legacy H1 baselines,
    get_next_baseline_revision deterministically returns Revision 3.
    """
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    # Seed legacy Revision 1
    rev1 = ResourceConfig(
        id="cfg-rev1",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={
            "status": "CANDIDATE",
            "snapshot_hash": "452fe81861053efc1e13a072049e29a99f1fa68c28ae2361fc37ef5805562085",
            "summary": {"total_registered_consumers": 4},
        },
        is_active=False,
    )
    # Seed legacy Revision 2 (current active)
    rev2 = ResourceConfig(
        id="cfg-rev2",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=2,
        config_payload={
            "status": "CANDIDATE",
            "snapshot_hash": "452fe81861053efc1e13a072049e29a99f1fa68c28ae2361fc37ef5805562085",
            "summary": {"total_registered_consumers": 4},
        },
        is_active=True,
    )
    # Seed unrelated runtime toolchain config with revision 10
    runtime_toolchain = ResourceConfig(
        id="cfg-toolchain",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=10,
        config_payload={
            "config_type": "PHP_RUNTIME_CONFIG",
            "php_version": "8.2.0",
        },
        is_active=True,
    )
    seeded_db.add_all([rev1, rev2, runtime_toolchain])
    seeded_db.commit()

    next_rev = get_next_baseline_revision(seeded_db, ws_id, anchor_id)
    assert next_rev == 3, f"Expected next revision to be strictly Revision 3, got {next_rev}"


# ===========================================================================
# 6. END-TO-END BASELINE LIFECYCLE TESTS
# ===========================================================================

@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_full_baseline_lifecycle_candidate_to_promotion(mock_audit_drift, seeded_db):
    """
    Test complete lifecycle:
    1. Create candidate baseline -> status CANDIDATE, is_active False.
    2. Validate candidate baseline against mock live evidence -> can_promote True.
    3. Promote candidate baseline -> active swap, previous baseline superseded.
    4. Deactivate baseline -> is_active False.
    5. Query baseline history -> correct revisions and historical events.
    """
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"

    # Mock live evidence: 0 CRITICAL, 0 unaccepted HIGH
    mock_audit_drift.return_value = {
        "unified_evidence_digest": "8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
        "extractor_execution": {
            "HTTP": {"evidence_hash": "hash_http"},
            "DATABASE": {"evidence_hash": "hash_db"},
            "ENVIRONMENT": {"evidence_hash": "hash_env"},
        },
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    # 1. Create candidate baseline
    candidate = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="lead_engineer",
        anchor_resource_id=anchor_id,
        note="Initial candidate test",
    )
    assert candidate["status"] == "CANDIDATE"
    assert candidate["is_active"] is False
    assert candidate["revision_number"] == 1
    cand_id = candidate["candidate_id"]
    cand_hash = candidate["snapshot_hash"]

    # 2. Validate candidate
    val = validate_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        candidate_id=cand_id,
        expected_evidence_digest="8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
    )
    assert val["hash_verified"] is True
    assert val["can_promote"] is True
    assert val["gating_status"] == "PASSED"

    # 3. Promote candidate
    promoted = promote_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        candidate_id=cand_id,
        expected_evidence_digest="8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
        actor="lead_engineer",
        change_reason="Production baseline verification",
    )
    assert promoted["status"] == "VALIDATED"
    assert promoted["is_active"] is True
    assert promoted["revision_number"] == 1

    # Verify active baseline
    active = get_active_baseline(seeded_db, ws_id)
    assert active["has_active_baseline"] is True
    assert active["active_baseline"]["id"] == cand_id
    assert active["active_baseline"]["is_active"] is True

    # 4. Deactivate baseline
    deactivated = deactivate_active_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="lead_engineer",
        reason="Manual test deactivation",
    )
    assert deactivated["is_active"] is False

    active_after = get_active_baseline(seeded_db, ws_id)
    assert active_after["has_active_baseline"] is False

    # 5. History query
    history = get_baseline_history(seeded_db, ws_id)
    assert history["total_revisions"] == 1
    assert len(history["revisions"]) == 1
    assert len(history["recent_events"]) >= 3  # CANDIDATE_CREATED, PROMOTED, DEACTIVATED


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_gating_blocks_confirmed_critical_drift(mock_audit_drift, seeded_db):
    """Verify that confirmed CRITICAL drift blocks promotion."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"

    mock_audit_drift.return_value = {
        "unified_evidence_digest": "digest_123",
        "extractor_execution": {},
        "governance_status": {},
        "total_findings_count": 1,
        "findings": [
            {
                "finding_urn": "urn:cockpit:drift:test:HTTP:web:CRITICAL_FAIL",
                "severity": "CRITICAL",
                "confidence": "CONFIRMED",
            }
        ],
    }

    candidate = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="lead_engineer",
        anchor_resource_id=anchor_id,
    )
    cand_id = candidate["candidate_id"]

    val = validate_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        candidate_id=cand_id,
    )
    assert val["can_promote"] is False
    assert val["gating_status"] == "BLOCKED"
    assert any("confirmed CRITICAL drift" in r for r in val["gating_reasons"])

    # Attempting promotion must raise BaselineGatingError
    with pytest.raises(BaselineGatingError, match="promotion blocked"):
        promote_candidate_baseline(
            db=seeded_db,
            workspace_id=ws_id,
            candidate_id=cand_id,
            expected_evidence_digest="digest_123",
            actor="lead_engineer",
        )


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_drift_acceptance_allows_high_drift_promotion(mock_audit_drift, seeded_db):
    """Verify that confirmed HIGH drift can be promoted when covered by valid DriftAcceptanceRecord."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    now = datetime.now(timezone.utc)
    future = now + timedelta(days=14)

    live_finding = {
        "finding_urn": "urn:cockpit:drift:test:HTTP:web:MISSING_ROUTE",
        "severity": "HIGH",
        "confidence": "CONFIRMED",
        "domain": "HTTP",
        "resource_canonical_name": "web-daily",
        "classification_code": "MISSING_FROM_GATEWAY",
    }

    mock_audit_drift.return_value = {
        "unified_evidence_digest": "digest_high_drift",
        "extractor_execution": {},
        "governance_status": {},
        "total_findings_count": 1,
        "findings": [live_finding],
    }

    covered_findings = [
        {
            "finding_urn": live_finding["finding_urn"],
            "severity": "HIGH",
            "confidence": "CONFIRMED",
        }
    ]
    urn_digest = compute_urn_set_digest(covered_findings)

    acceptance_record = {
        "record_id": "acc-valid-001",
        "scope_type": "CLASSIFICATION_SCOPE",
        "scope_identifier": "web-daily:HTTP:MISSING_FROM_GATEWAY",
        "finding_urn": None,
        "resource_canonical_name": "web-daily",
        "domain": "HTTP",
        "classification_code": "MISSING_FROM_GATEWAY",
        "accepted_by": "sec_architect",
        "rationale": "Temporary gateway stub under development",
        "accepted_at": now.isoformat(),
        "expires_at": future.isoformat(),
        "evidence_digest_bound": "digest_high_drift",
        "urn_set_digest": urn_digest,
        "matched_findings_count": 1,
        "covered_findings": covered_findings,
    }

    candidate = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="lead_engineer",
        anchor_resource_id=anchor_id,
        drift_acceptance_records=[acceptance_record],
    )
    cand_id = candidate["candidate_id"]

    val = validate_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        candidate_id=cand_id,
        expected_evidence_digest="digest_high_drift",
    )
    assert val["can_promote"] is True
    assert val["gating_status"] == "PASSED"
    assert len(val["gating_reasons"]) == 0

    # Promotion succeeds
    promoted = promote_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        candidate_id=cand_id,
        expected_evidence_digest="digest_high_drift",
        actor="lead_engineer",
    )
    assert promoted["status"] == "VALIDATED"
    assert promoted["is_active"] is True


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_expired_acceptance_record_blocks_promotion(mock_audit_drift, seeded_db):
    """Verify that an expired DriftAcceptanceRecord is rejected and blocks promotion."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    now = datetime.now(timezone.utc)
    past = now - timedelta(days=1)

    live_finding = {
        "finding_urn": "urn:cockpit:drift:test:HTTP:web:MISSING_ROUTE",
        "severity": "HIGH",
        "confidence": "CONFIRMED",
        "domain": "HTTP",
        "resource_canonical_name": "web-daily",
        "classification_code": "MISSING_FROM_GATEWAY",
    }

    mock_audit_drift.return_value = {
        "unified_evidence_digest": "digest_expired",
        "extractor_execution": {},
        "governance_status": {},
        "total_findings_count": 1,
        "findings": [live_finding],
    }

    covered_findings = [
        {
            "finding_urn": live_finding["finding_urn"],
            "severity": "HIGH",
            "confidence": "CONFIRMED",
        }
    ]
    acceptance_record = {
        "record_id": "acc-expired-001",
        "scope_type": "CLASSIFICATION_SCOPE",
        "scope_identifier": "web-daily:HTTP:MISSING_FROM_GATEWAY",
        "finding_urn": None,
        "resource_canonical_name": "web-daily",
        "domain": "HTTP",
        "classification_code": "MISSING_FROM_GATEWAY",
        "accepted_by": "sec_architect",
        "rationale": "Expired waiver",
        "accepted_at": (past - timedelta(days=7)).isoformat(),
        "expires_at": past.isoformat(),
        "evidence_digest_bound": "digest_expired",
        "urn_set_digest": compute_urn_set_digest(covered_findings),
        "matched_findings_count": 1,
        "covered_findings": covered_findings,
    }

    candidate = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="lead_engineer",
        anchor_resource_id=anchor_id,
        drift_acceptance_records=[acceptance_record],
    )
    cand_id = candidate["candidate_id"]

    val = validate_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        candidate_id=cand_id,
    )
    assert val["can_promote"] is False
    assert val["gating_status"] == "BLOCKED"
    assert any("has expired" in r for r in val["gating_reasons"])


# ===========================================================================
# 7. REST API ENDPOINTS & AUTHENTICATED ACTOR TESTS
# ===========================================================================

@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_api_baseline_lifecycle_endpoints(mock_audit_drift, seeded_db):
    """
    Test REST API endpoints using FastAPI TestClient:
    - Verifies candidate creation, validation, promotion, active query, deactivation, history.
    - Verifies that actor is bound to verified authenticated principal dependency (ADR-060).
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db
    from app.api.v1.router import get_current_user

    # Override get_db and get_current_user dependencies to simulate authenticated operator session
    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "security_officer_42",
        "role": "operator",
    }

    mock_audit_drift.return_value = {
        "unified_evidence_digest": "8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        # 1. Create candidate via POST /harness/baseline/candidate
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/candidate",
            json={"note": "API candidate test"},
        )
        assert resp.status_code == 200, resp.text
        cand_data = resp.json()
        assert cand_data["status"] == "CANDIDATE"
        assert cand_data["is_active"] is False
        assert cand_data["created_by"] == "security_officer_42"
        cand_id = cand_data["candidate_id"]

        # 2. Validate candidate via POST /harness/baseline/validate
        resp_val = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/validate",
            json={"candidate_id": cand_id},
        )
        assert resp_val.status_code == 200, resp_val.text
        val_data = resp_val.json()
        assert val_data["can_promote"] is True

        # 3. Promote candidate via POST /harness/baseline/promote
        resp_prom = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/promote",
            json={
                "candidate_id": cand_id,
                "expected_evidence_digest": "8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
                "expected_active_id": None,
                "expected_active_revision": None,
                "change_reason": "Promoted via REST API",
            },
        )
        assert resp_prom.status_code == 200, resp_prom.text
        prom_data = resp_prom.json()
        assert prom_data["status"] == "VALIDATED"
        assert prom_data["is_active"] is True
        # Verify authenticated actor was bound from dependency
        assert prom_data["promoted_by"] == "security_officer_42"

        # 4. Query active baseline via GET /harness/baseline/active
        resp_act = client.get(f"/api/v1/workspaces/{ws_id}/harness/baseline/active")
        assert resp_act.status_code == 200, resp_act.text
        act_data = resp_act.json()
        assert act_data["has_active_baseline"] is True
        assert act_data["active_baseline"]["id"] == cand_id

        # 5. Deactivate baseline via POST /harness/baseline/deactivate
        resp_deact = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/deactivate",
            json={"reason": "Deactivated via REST API"},
        )
        assert resp_deact.status_code == 200, resp_deact.text
        deact_data = resp_deact.json()
        assert deact_data["is_active"] is False

        # 6. Query baseline history via GET /harness/baseline/history
        resp_hist = client.get(f"/api/v1/workspaces/{ws_id}/harness/baseline/history")
        assert resp_hist.status_code == 200, resp_hist.text
        hist_data = resp_hist.json()
        assert hist_data["total_revisions"] >= 1
    finally:
        app.dependency_overrides.clear()


def test_api_unauthenticated_request_rejected(seeded_db):
    """
    ADR-060: Verify that requests without a verified authenticated principal
    fail closed with HTTP 401 Unauthorized across all mutative baseline endpoints.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db

    # Only override get_db; get_current_actor remains un-overridden
    app.dependency_overrides[get_db] = lambda: seeded_db

    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        # POST /candidate without auth -> 401
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/candidate",
            json={"note": "Unauthorized candidate attempt"},
        )
        assert resp.status_code == 401, f"Expected 401, got {resp.status_code}: {resp.text}"
        assert "Authentication required" in resp.json()["detail"]

        # POST /promote without auth -> 401
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/promote",
            json={
                "candidate_id": "cfg-any",
                "expected_evidence_digest": "any_digest",
                "change_reason": "Unauthorized promote attempt",
            },
        )
        assert resp.status_code == 401, f"Expected 401, got {resp.status_code}: {resp.text}"
        assert "Authentication required" in resp.json()["detail"]

        # POST /deactivate without auth -> 401
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/deactivate",
            json={"reason": "Unauthorized deactivate attempt"},
        )
        assert resp.status_code == 401, f"Expected 401, got {resp.status_code}: {resp.text}"
        assert "Authentication required" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_api_spoofed_headers_ignored_and_rejected(seeded_db):
    """
    ADR-060: Verify that caller-provided headers (X-Operator-Principal, X-Actor)
    are strictly ignored and rejected when no authenticated session exists.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db

    app.dependency_overrides[get_db] = lambda: seeded_db

    client = TestClient(app)
    ws_id = "ws-test-001"
    spoofed_headers = {
        "X-Operator-Principal": "superadmin_hacker",
        "X-Actor": "root_intruder",
    }

    try:
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/candidate",
            json={"note": "Spoofed header attempt"},
            headers=spoofed_headers,
        )
        assert resp.status_code == 401, f"Expected 401, got {resp.status_code}: {resp.text}"
        assert "Authentication required" in resp.json()["detail"]

        resp_prom = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/promote",
            json={
                "candidate_id": "cfg-any",
                "expected_evidence_digest": "any_digest",
                "change_reason": "Spoofed promote attempt",
            },
            headers=spoofed_headers,
        )
        assert resp_prom.status_code == 401, f"Expected 401, got {resp_prom.status_code}: {resp_prom.text}"
        assert "Authentication required" in resp_prom.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_legacy_h1_fingerprint_strict_hex_validation():
    """
    Verify strict 64-character lowercase hexadecimal SHA-256 validation
    in the legacy Phase H1 baseline predicate.
    """
    valid_hash = "452fe81861053efc1e13a072049e29a99f1fa68c28ae2361fc37ef5805562085"
    summary = {"total_registered_consumers": 4}

    # 1. Valid lowercase 64-character hex -> True
    assert is_legacy_h1_baseline_predicate(
        revision_number=2,
        status="CANDIDATE",
        snapshot_hash=valid_hash,
        summary=summary,
        config_type=None,
        schema_version=None,
    ) is True

    # 2. Non-hex characters (e.g. 'z') -> False
    invalid_chars_hash = "452fe81861053efc1e13a072049e29a99f1fa68c28ae2361fc37ef580556208z"
    assert is_legacy_h1_baseline_predicate(
        revision_number=2,
        status="CANDIDATE",
        snapshot_hash=invalid_chars_hash,
        summary=summary,
        config_type=None,
        schema_version=None,
    ) is False

    # 3. Uppercase hex characters -> False (strict lowercase required)
    uppercase_hash = valid_hash.upper()
    assert is_legacy_h1_baseline_predicate(
        revision_number=2,
        status="CANDIDATE",
        snapshot_hash=uppercase_hash,
        summary=summary,
        config_type=None,
        schema_version=None,
    ) is False

    # 4. Truncated hash (63 chars) -> False
    assert is_legacy_h1_baseline_predicate(
        revision_number=2,
        status="CANDIDATE",
        snapshot_hash=valid_hash[:63],
        summary=summary,
        config_type=None,
        schema_version=None,
    ) is False

    # 5. Overlong hash (65 chars) -> False
    assert is_legacy_h1_baseline_predicate(
        revision_number=2,
        status="CANDIDATE",
        snapshot_hash=valid_hash + "a",
        summary=summary,
        config_type=None,
        schema_version=None,
    ) is False

    # 6. None or non-string hash -> False
    assert is_legacy_h1_baseline_predicate(
        revision_number=2,
        status="CANDIDATE",
        snapshot_hash=None,
        summary=summary,
        config_type=None,
        schema_version=None,
    ) is False


def test_monotonic_revision_sequencing_beyond_revision_3(seeded_db):
    """
    Verify that get_next_baseline_revision is dynamically monotonic:
    if Revision 3 (or higher) already exists, it calculates max(revisions) + 1.
    """
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    # Seed modern baseline Revision 3
    rev3 = ResourceConfig(
        id="cfg-modern-rev3",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=3,
        config_payload={
            "status": "VALIDATED",
            "config_type": "HARNESS_BASELINE",
            "schema_version": "1.0.0",
            "snapshot_hash": "6dfa191c29c8cbdfb2ce5bf7fe75ef81fb8d2b317dc6cc8bb1c1311f9f9d5fe3",
            "summary": {"contract_status": "NORMAL"},
        },
        is_active=False,
    )
    seeded_db.add(rev3)
    seeded_db.commit()

    next_rev = get_next_baseline_revision(seeded_db, ws_id, anchor_id)
    assert next_rev == 4, f"Expected Revision 4, got {next_rev}"

    # Seed modern baseline Revision 7
    rev7 = ResourceConfig(
        id="cfg-modern-rev7",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=7,
        config_payload={
            "status": "VALIDATED",
            "config_type": "HARNESS_BASELINE",
            "schema_version": "1.0.0",
            "snapshot_hash": "7dfa191c29c8cbdfb2ce5bf7fe75ef81fb8d2b317dc6cc8bb1c1311f9f9d5fe3",
            "summary": {"contract_status": "NORMAL"},
        },
        is_active=False,
    )
    seeded_db.add(rev7)
    seeded_db.commit()

    next_rev_after = get_next_baseline_revision(seeded_db, ws_id, anchor_id)
    assert next_rev_after == 8, f"Expected Revision 8, got {next_rev_after}"


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_single_active_baseline_invariant(mock_audit_drift, seeded_db):
    """
    Verify the Single Active Baseline Invariant:
    When a new candidate baseline is promoted, any previously active baseline
    for the same anchor is atomically superseded and set to is_active=False.
    The database must contain exactly ONE active baseline at all times.
    """
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest = "8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88"

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    # 1. Create and promote Baseline A
    cand_a = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        note="Baseline A",
    )
    prom_a = promote_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        candidate_id=cand_a["candidate_id"],
        expected_evidence_digest=digest,
        actor="operator_1",
        change_reason="Promotion A",
    )
    assert prom_a["is_active"] is True

    # Verify exactly 1 active baseline in DB
    active_rows_1 = (
        seeded_db.query(ResourceConfig)
        .filter(
            ResourceConfig.workspace_id == ws_id,
            ResourceConfig.resource_id == anchor_id,
            ResourceConfig.is_active == True,
        )
        .all()
    )
    assert len(active_rows_1) == 1
    assert active_rows_1[0].id == cand_a["candidate_id"]

    # 2. Create and promote Baseline B
    cand_b = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_2",
        anchor_resource_id=anchor_id,
        note="Baseline B",
    )
    prom_b = promote_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        candidate_id=cand_b["candidate_id"],
        expected_evidence_digest=digest,
        expected_active_id=prom_a["baseline_id"],
        expected_active_revision=prom_a["revision_number"],
        actor="operator_2",
        change_reason="Promotion B (supersedes A)",
    )
    assert prom_b["is_active"] is True

    # Verify exactly 1 active baseline in DB post-promotion
    active_rows_2 = (
        seeded_db.query(ResourceConfig)
        .filter(
            ResourceConfig.workspace_id == ws_id,
            ResourceConfig.resource_id == anchor_id,
            ResourceConfig.is_active == True,
        )
        .all()
    )
    assert len(active_rows_2) == 1
    assert active_rows_2[0].id == cand_b["candidate_id"]

    # Verify Baseline A was deactivated
    cfg_a = seeded_db.query(ResourceConfig).filter(ResourceConfig.id == cand_a["candidate_id"]).first()
    assert cfg_a.is_active is False

    # Verify supersession HistoricalEvent was recorded
    superseded_events = (
        seeded_db.query(HistoricalEvent)
        .filter(
            HistoricalEvent.resource_id == anchor_id,
            HistoricalEvent.event_type == "BASELINE_SUPERSEDED",
        )
        .all()
    )
    assert len(superseded_events) >= 1
    assert superseded_events[0].payload["superseded_baseline_id"] == cand_a["candidate_id"]
    assert superseded_events[0].payload["new_baseline_id"] == cand_b["candidate_id"]


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_stale_evidence_digest_blocks_promotion(mock_audit_drift, seeded_db):
    """
    Verify Optimistic Concurrency Control on Evidence Digest:
    If the expected_evidence_digest passed at promotion does not match
    the live unified_evidence_digest at the instant of promotion,
    the promotion is aborted with BaselineGatingError (E_DIGEST_DESYNCHRONIZED).
    """
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "1111111111111111111111111111111111111111111111111111111111111111"
    digest_stale = "2222222222222222222222222222222222222222222222222222222222222222"

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="lead_dev",
        anchor_resource_id=anchor_id,
    )

    with pytest.raises(BaselineGatingError) as exc_info:
        promote_candidate_baseline(
            db=seeded_db,
            workspace_id=ws_id,
            candidate_id=cand["candidate_id"],
            expected_evidence_digest=digest_stale,
            actor="lead_dev",
            change_reason="Stale digest promotion attempt",
        )

    assert exc_info.value.error_code == "E_DIGEST_DESYNCHRONIZED"
    assert "Live evidence digest desynchronized" in str(exc_info.value)

    # Candidate status must remain CANDIDATE and not active
    cfg = seeded_db.query(ResourceConfig).filter(ResourceConfig.id == cand["candidate_id"]).first()
    assert cfg.config_payload["status"] == "CANDIDATE"
    assert cfg.is_active is False


# ===========================================================================
# 8. PHASE H2.5-D.1-A: FAIL-CLOSED OPERATOR AUTHORIZATION TESTS
# ===========================================================================

def test_auth_1_unauthenticated_request_rejected(seeded_db):
    """
    ADR-060 & H2.5-D.1-A (Test 1): Verify missing authenticated principal
    strictly fails closed with HTTP 401 across all mutative baseline endpoints.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db

    app.dependency_overrides[get_db] = lambda: seeded_db

    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        # POST /candidate -> 401
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/candidate",
            json={"note": "Unauthenticated candidate attempt"},
        )
        assert resp.status_code == 401, f"Expected 401, got {resp.status_code}: {resp.text}"
        assert "Authentication required" in resp.json()["detail"]

        # POST /promote -> 401
        resp_prom = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/promote",
            json={
                "candidate_id": "cfg-any",
                "expected_evidence_digest": "any_digest",
                "change_reason": "Unauthenticated promote attempt",
            },
        )
        assert resp_prom.status_code == 401, f"Expected 401, got {resp_prom.status_code}: {resp_prom.text}"
        assert "Authentication required" in resp_prom.json()["detail"]

        # POST /deactivate -> 401
        resp_deact = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/deactivate",
            json={"reason": "Unauthenticated deactivate attempt"},
        )
        assert resp_deact.status_code == 401, f"Expected 401, got {resp_deact.status_code}: {resp_deact.text}"
        assert "Authentication required" in resp_deact.json()["detail"]
    finally:
        app.dependency_overrides.clear()


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_auth_2_explicit_authorized_operator_allowed(mock_audit_drift, seeded_db):
    """
    ADR-060 & H2.5-D.1-A (Test 2): Verify explicit authorized operator possessing
    required permissions is allowed (HTTP 200) to execute lifecycle actions.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db
    from app.api.v1.router import get_current_user

    mock_audit_drift.return_value = {
        "unified_evidence_digest": "8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "lead_operator",
        "role": "operator",
    }

    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        # POST /candidate with operator role -> 200 OK
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/candidate",
            json={"note": "Authorized candidate creation"},
        )
        assert resp.status_code == 200, resp.text
        cand_id = resp.json()["candidate_id"]

        # POST /promote with operator role -> 200 OK
        resp_prom = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/promote",
            json={
                "candidate_id": cand_id,
                "expected_evidence_digest": "8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
                "expected_active_id": None,
                "expected_active_revision": None,
                "change_reason": "Authorized promotion",
            },
        )
        assert resp_prom.status_code == 200, resp_prom.text
        assert resp_prom.json()["is_active"] is True

        # POST /deactivate with operator role -> 200 OK
        resp_deact = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/deactivate",
            json={"reason": "Authorized deactivation"},
        )
        assert resp_deact.status_code == 200, resp_deact.text
        assert resp_deact.json()["is_active"] is False
    finally:
        app.dependency_overrides.clear()


def test_auth_3_viewer_role_rejected_with_403(seeded_db):
    """
    ADR-060 & H2.5-D.1-A (Test 3): Verify authenticated principal with viewer role
    is rejected with HTTP 403 Forbidden across all mutative endpoints.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db
    from app.api.v1.router import get_current_user

    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "auditor_viewer",
        "role": "viewer",
    }

    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        # POST /candidate -> 403
        resp_cand = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/candidate",
            json={"note": "Viewer candidate attempt"},
        )
        assert resp_cand.status_code == 403, f"Expected 403, got {resp_cand.status_code}"
        assert "Forbidden" in resp_cand.json()["detail"]

        # POST /promote -> 403
        resp_prom = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/promote",
            json={
                "candidate_id": "cfg-any",
                "expected_evidence_digest": "any",
                "change_reason": "Viewer promote attempt",
            },
        )
        assert resp_prom.status_code == 403, f"Expected 403, got {resp_prom.status_code}"
        assert "Forbidden" in resp_prom.json()["detail"]

        # POST /deactivate -> 403
        resp_deact = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/deactivate",
            json={"reason": "Viewer deactivate attempt"},
        )
        assert resp_deact.status_code == 403, f"Expected 403, got {resp_deact.status_code}"
        assert "Forbidden" in resp_deact.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_auth_4_unknown_role_rejected_with_403(seeded_db):
    """
    ADR-060 & H2.5-D.1-A (Test 4): Verify unknown role strictly fails closed with HTTP 403 Forbidden.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db
    from app.api.v1.router import get_current_user

    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "external_dev",
        "role": "unrecognized_contractor",
    }

    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/candidate",
            json={"note": "Unknown role attempt"},
        )
        assert resp.status_code == 403
        assert "unknown role" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_auth_5_missing_role_and_permission_rejected_with_403(seeded_db):
    """
    ADR-060 & H2.5-D.1-A (Test 5): Verify authenticated user with missing role/permission claims
    fails closed with HTTP 403 Forbidden.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db
    from app.api.v1.router import get_current_user

    app.dependency_overrides[get_db] = lambda: seeded_db
    # User dictionary has identity but zero role or permission claims
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "bare_identity_user",
    }

    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/promote",
            json={"candidate_id": "c1", "expected_evidence_digest": "e1"},
        )
        assert resp.status_code == 403
        assert "no assigned roles or permissions" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_auth_6_malformed_authorization_claims_rejected_with_403(seeded_db):
    """
    ADR-060 & H2.5-D.1-A (Test 6): Verify malformed authorization claims (non-list permissions or non-str role)
    strictly fail closed with HTTP 403 Forbidden.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db
    from app.api.v1.router import get_current_user

    app.dependency_overrides[get_db] = lambda: seeded_db

    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        # Non-list permissions claim (integer)
        app.dependency_overrides[get_current_user] = lambda: {
            "username": "malformed_perms_user",
            "permissions": 99999,
        }
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/candidate",
            json={"note": "Malformed permissions attempt"},
        )
        assert resp.status_code == 403
        assert "malformed authorization claims" in resp.json()["detail"]

        # Malformed role claim (integer)
        app.dependency_overrides[get_current_user] = lambda: {
            "username": "malformed_role_user",
            "role": 12345,
        }
        resp_role = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/candidate",
            json={"note": "Malformed role attempt"},
        )
        assert resp_role.status_code == 403
        assert "malformed role structure" in resp_role.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_auth_7_spoofed_headers_never_grant_authorization(seeded_db):
    """
    ADR-060 & H2.5-D.1-A (Test 7): Verify caller-sent headers (X-Actor, X-Operator-Principal)
    without authenticated session never grant authorization and result in HTTP 401.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db

    app.dependency_overrides[get_db] = lambda: seeded_db

    client = TestClient(app)
    ws_id = "ws-test-001"
    spoofed = {
        "X-Operator-Principal": "root_superadmin",
        "X-Actor": "cluster_admin",
        "X-Role": "operator",
    }

    try:
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/candidate",
            json={"note": "Spoofed header attempt"},
            headers=spoofed,
        )
        assert resp.status_code == 401
        assert "Authentication required" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_auth_8_candidate_creation_without_permission_rejected_with_403(seeded_db):
    """
    ADR-060 & H2.5-D.1-A (Test 8): Verify user possessing promotion permission
    lacking candidate-create permission is rejected with HTTP 403 Forbidden on POST /candidate.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db
    from app.api.v1.router import get_current_user

    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "promoter_only",
        "role": "promoter",
        "permissions": ["baseline:promote"],
    }

    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/candidate",
            json={"note": "Candidate attempt without candidate:create permission"},
        )
        assert resp.status_code == 403
        assert "lacks required permission 'baseline:candidate:create'" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_auth_9_promotion_permission_does_not_grant_deactivation(seeded_db):
    """
    ADR-060 & H2.5-D.1-A (Test 9): Verify promotion permission does not implicitly grant
    deactivation permission (POST /deactivate returns HTTP 403 Forbidden).
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db
    from app.api.v1.router import get_current_user

    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "promoter_only",
        "role": "promoter",
        "permissions": ["baseline:promote"],
    }

    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/deactivate",
            json={"reason": "Unauthorized deactivate attempt by promoter"},
        )
        assert resp.status_code == 403
        assert "lacks required permission 'baseline:deactivate'" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_auth_10_deactivation_permission_does_not_grant_promotion(seeded_db):
    """
    ADR-060 & H2.5-D.1-A (Test 10): Verify deactivation permission does not implicitly grant
    promotion permission (POST /promote returns HTTP 403 Forbidden).
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db
    from app.api.v1.router import get_current_user

    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "deactivator_only",
        "role": "deactivator",
        "permissions": ["baseline:deactivate"],
    }

    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/promote",
            json={
                "candidate_id": "cfg-any",
                "expected_evidence_digest": "any_digest",
                "change_reason": "Unauthorized promote attempt by deactivator",
            },
        )
        assert resp.status_code == 403
        assert "lacks required permission 'baseline:promote'" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_auth_11_readonly_validation_does_not_mutate_sqlite_state(mock_audit_drift, seeded_db):
    """
    ADR-060 & H2.5-D.1-A (Test 11): Verify that POST /validate is strictly read-only
    and causes exactly zero mutations to SQLite database state.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db

    mock_audit_drift.return_value = {
        "unified_evidence_digest": "8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"

    # Pre-seed candidate directly in db
    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="setup_script",
        anchor_resource_id=anchor_id,
    )
    cand_id = cand["candidate_id"]

    # Record state of all tables prior to validation
    counts_before = {
        "resource_configs": seeded_db.query(ResourceConfig).count(),
        "historical_events": seeded_db.query(HistoricalEvent).count(),
        "audit_logs": seeded_db.query(AuditLog).count(),
    }
    cand_row_before = seeded_db.query(ResourceConfig).filter(ResourceConfig.id == cand_id).first()
    cand_active_before = cand_row_before.is_active
    cand_status_before = cand_row_before.config_payload["status"]

    app.dependency_overrides[get_db] = lambda: seeded_db
    client = TestClient(app)

    try:
        # Call POST /validate
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/validate",
            json={"candidate_id": cand_id},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["can_promote"] is True

        # Assert table row counts are 100% identical post-validation
        counts_after = {
            "resource_configs": seeded_db.query(ResourceConfig).count(),
            "historical_events": seeded_db.query(HistoricalEvent).count(),
            "audit_logs": seeded_db.query(AuditLog).count(),
        }
        assert counts_after == counts_before, f"Table mutations detected! Before: {counts_before}, After: {counts_after}"

        # Assert candidate row fields are 100% unaltered
        cand_row_after = seeded_db.query(ResourceConfig).filter(ResourceConfig.id == cand_id).first()
        assert cand_row_after.is_active == cand_active_before
        assert cand_row_after.config_payload["status"] == cand_status_before
    finally:
        app.dependency_overrides.clear()


def test_auth_12_auditor_viewer_with_explicit_promote_rejected_with_403(seeded_db):
    """
    Phase H2.5-D.1-A.3 (Test 12): Verify auditor with restricted role 'viewer'
    and explicit 'baseline:promote' permission is strictly rejected with HTTP 403 Forbidden.
    Restricted roles act as a hard deny boundary and cannot exercise baseline mutations.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db
    from app.api.v1.router import get_current_user

    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "auditor",
        "role": "viewer",
        "permissions": ["baseline:promote"],
    }

    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/promote",
            json={
                "candidate_id": "cfg-any",
                "expected_evidence_digest": "any_digest",
                "change_reason": "Viewer promote attempt",
            },
        )
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"
        assert "restricted role(s) 'viewer' cannot exercise baseline mutation permissions" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_auth_13_guest_with_explicit_deactivate_rejected_with_403(seeded_db):
    """
    Phase H2.5-D.1-A.3 (Test 13): Verify guest with restricted role 'guest'
    and explicit 'baseline:deactivate' permission is strictly rejected with HTTP 403 Forbidden.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db
    from app.api.v1.router import get_current_user

    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "guest_user",
        "role": "guest",
        "permissions": ["baseline:deactivate"],
    }

    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/deactivate",
            json={"reason": "Guest deactivate attempt"},
        )
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"
        assert "restricted role(s) 'guest' cannot exercise baseline mutation permissions" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_auth_14_promoter_with_explicit_deactivate_envelope_exceeded_rejected_with_403(seeded_db):
    """
    Phase H2.5-D.1-A.3 (Test 14): Verify promoter attempting to exercise explicit
    deactivation permission is rejected with HTTP 403 Forbidden because explicit permissions
    cannot expand outside the assigned role envelope.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db
    from app.api.v1.router import get_current_user

    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "promoter_user",
        "role": "promoter",
        "permissions": ["baseline:deactivate"],
    }

    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/deactivate",
            json={"reason": "Promoter deactivate envelope expansion attempt"},
        )
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"
        assert "exceed allowable envelope for role(s) 'promoter'" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_auth_15_conflicting_role_and_roles_claims_rejected_with_403(seeded_db):
    """
    Phase H2.5-D.1-A.3 (Test 15): Verify conflicting 'role' and 'roles' claims
    are strictly rejected with HTTP 403 Forbidden without truthiness shadowing.
    Matching 'role' and 'roles' claims are permitted.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db
    from app.api.v1.router import get_current_user

    app.dependency_overrides[get_db] = lambda: seeded_db
    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        # Conflicting role and roles
        app.dependency_overrides[get_current_user] = lambda: {
            "username": "conflict_user",
            "role": "viewer",
            "roles": ["operator"],
        }
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/candidate",
            json={"note": "Conflicting roles candidate attempt"},
        )
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"
        assert "conflicting 'role' and 'roles' claims in request context" in resp.json()["detail"]

        # Matching role and roles (operator and [operator]) -> permitted
        app.dependency_overrides[get_current_user] = lambda: {
            "username": "consistent_user",
            "role": "operator",
            "roles": ["operator"],
        }
        resp_ok = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/candidate",
            json={"note": "Consistent roles candidate creation"},
        )
        assert resp_ok.status_code == 200, resp_ok.text
    finally:
        app.dependency_overrides.clear()


def test_auth_16_bare_permission_without_role_rejected_with_403(seeded_db):
    """
    Phase H2.5-D.1-A.3 (Test 16): Verify explicit permission claims without a recognized
    governance role (bare permissions) strictly fail closed with HTTP 403 Forbidden.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db
    from app.api.v1.router import get_current_user

    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "bare_perm_user",
        "permissions": ["baseline:promote"],
    }

    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/promote",
            json={
                "candidate_id": "cfg-any",
                "expected_evidence_digest": "any_digest",
                "change_reason": "Bare permission promote attempt",
            },
        )
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"
        assert "explicit permission claims require a valid governance role" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_auth_17_unrecognized_permission_string_rejected_with_403(seeded_db):
    """
    Phase H2.5-D.1-A.3 (Test 17): Verify permission string outside the canonical vocabulary
    strictly fails closed with HTTP 403 Forbidden.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db
    from app.api.v1.router import get_current_user

    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "bad_perm_user",
        "role": "operator",
        "permissions": ["baseline:super_admin_override"],
    }

    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/candidate",
            json={"note": "Unrecognized permission attempt"},
        )
        assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"
        assert "unrecognized baseline permission 'baseline:super_admin_override'" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_auth_18_cors_allowed_frontend_origin_receives_access_control_headers(seeded_db):
    """
    Phase H2.5-D.1-A.4 (Test 18): Verify authorized frontend origins (e.g. http://localhost:5175,
    http://127.0.0.1:5175) receive valid CORS Access-Control-Allow-Origin headers.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db

    app.dependency_overrides[get_db] = lambda: seeded_db
    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        for origin in ["http://localhost:5175", "http://127.0.0.1:5175"]:
            resp = client.get(
                f"/api/v1/workspaces/{ws_id}/harness/baseline/history",
                headers={"Origin": origin},
            )
            assert resp.headers.get("access-control-allow-origin") == origin, (
                f"Expected Access-Control-Allow-Origin: {origin}, got {resp.headers.get('access-control-allow-origin')}"
            )
    finally:
        app.dependency_overrides.clear()


def test_auth_19_cors_malicious_origin_rejected_without_access_control_headers(seeded_db):
    """
    Phase H2.5-D.1-A.4 (Test 19): Verify untrusted/malicious origins (e.g. https://evil.example.com)
    do NOT receive Access-Control-Allow-Origin headers, preventing browser cross-origin exfiltration.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db

    app.dependency_overrides[get_db] = lambda: seeded_db
    client = TestClient(app)
    ws_id = "ws-test-001"
    malicious_origin = "https://evil.example.com"

    try:
        # GET request with malicious origin must not have Access-Control-Allow-Origin
        resp = client.get(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/history",
            headers={"Origin": malicious_origin},
        )
        assert resp.headers.get("access-control-allow-origin") is None, (
            f"Expected no Access-Control-Allow-Origin header for {malicious_origin}, got {resp.headers.get('access-control-allow-origin')}"
        )

        # Preflight OPTIONS request with malicious origin must be rejected (HTTP 400, no ACAO header)
        resp_options = client.options(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/history",
            headers={
                "Origin": malicious_origin,
                "Access-Control-Request-Method": "GET",
            },
        )
        assert resp_options.status_code == 400
        assert resp_options.headers.get("access-control-allow-origin") is None
    finally:
        app.dependency_overrides.clear()


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_evidence_acknowledgment_digest_mismatch_blocks_promotion(mock_audit_drift, seeded_db):
    """
    Verify that an EvidenceAcknowledgment bound to an outdated evidence digest
    blocks candidate promotion via gating rule.
    """
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88"

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    stale_ack = {
        "record_id": "ack-stale-001",
        "domain": "HTTP",
        "limitation_category": "EPHEMERAL_ENVIRONMENT",
        "acknowledged_by": "sec_lead",
        "rationale": "Acknowledged under previous deployment state",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": "outdated_digest_123456",
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        evidence_acknowledgments=[stale_ack],
    )

    val = validate_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        candidate_id=cand["candidate_id"],
    )
    assert val["can_promote"] is False
    assert val["gating_status"] == "BLOCKED"
    assert any("Evidence acknowledgment 'ack-stale-001' bound digest does not match" in r for r in val["gating_reasons"])

    with pytest.raises(BaselineGatingError, match="promotion blocked"):
        promote_candidate_baseline(
            db=seeded_db,
            workspace_id=ws_id,
            candidate_id=cand["candidate_id"],
            expected_evidence_digest=digest_live,
            actor="operator_1",
        )


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_acceptance_record_severity_shift_blocks_promotion(mock_audit_drift, seeded_db):
    """
    Verify that if a live finding's severity shifts from the accepted severity
    (e.g. accepted as HIGH, but live telemetry escalated to CRITICAL), promotion is blocked.
    """
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest = "8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88"
    finding_urn = "urn:cockpit:drift:test:HTTP:web:ROUTE_MISMATCH"

    # Live telemetry reports the finding has escalated to CRITICAL
    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 1,
        "findings": [
            {
                "finding_urn": finding_urn,
                "severity": "CRITICAL",
                "confidence": "CONFIRMED",
            }
        ],
    }

    covered_findings = [
        {
            "finding_urn": finding_urn,
            "severity": "HIGH",
            "confidence": "CONFIRMED",
        }
    ]
    urn_digest = compute_urn_set_digest(covered_findings)

    acceptance_record = {
        "record_id": "acc-shift-001",
        "scope_type": "FINDING_SCOPE",
        "scope_identifier": finding_urn,
        "finding_urn": finding_urn,
        "accepted_by": "sec_lead",
        "rationale": "Accepted at HIGH severity",
        "accepted_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        "evidence_digest_bound": digest,
        "urn_set_digest": urn_digest,
        "matched_findings_count": 1,
        "covered_findings": covered_findings,
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        drift_acceptance_records=[acceptance_record],
    )

    val = validate_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        candidate_id=cand["candidate_id"],
    )
    assert val["can_promote"] is False
    assert val["gating_status"] == "BLOCKED"
    assert any("Severity shift on accepted finding" in r for r in val["gating_reasons"])

    with pytest.raises(BaselineGatingError, match="promotion blocked"):
        promote_candidate_baseline(
            db=seeded_db,
            workspace_id=ws_id,
            candidate_id=cand["candidate_id"],
            expected_evidence_digest=digest,
            actor="operator_1",
        )


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_acceptance_record_confidence_shift_blocks_promotion(mock_audit_drift, seeded_db):
    """
    Verify that if a live finding's confidence shifts from the accepted confidence
    (e.g. accepted as CONFIRMED, but live telemetry reports NEEDS_REVIEW), promotion is blocked.
    """
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest = "8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88"
    finding_urn = "urn:cockpit:drift:test:HTTP:web:ROUTE_MISMATCH"

    # Live telemetry reports confidence is NEEDS_REVIEW
    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 1,
        "findings": [
            {
                "finding_urn": finding_urn,
                "severity": "HIGH",
                "confidence": "NEEDS_REVIEW",
            }
        ],
    }

    covered_findings = [
        {
            "finding_urn": finding_urn,
            "severity": "HIGH",
            "confidence": "CONFIRMED",
        }
    ]
    urn_digest = compute_urn_set_digest(covered_findings)

    acceptance_record = {
        "record_id": "acc-shift-002",
        "scope_type": "FINDING_SCOPE",
        "scope_identifier": finding_urn,
        "finding_urn": finding_urn,
        "accepted_by": "sec_lead",
        "rationale": "Accepted at CONFIRMED confidence",
        "accepted_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        "evidence_digest_bound": digest,
        "urn_set_digest": urn_digest,
        "matched_findings_count": 1,
        "covered_findings": covered_findings,
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        drift_acceptance_records=[acceptance_record],
    )

    val = validate_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        candidate_id=cand["candidate_id"],
    )
    assert val["can_promote"] is False
    assert val["gating_status"] == "BLOCKED"
    assert any("Confidence shift on accepted finding" in r for r in val["gating_reasons"])


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_hash_tampering_and_payload_mutation_blocks_promotion(mock_audit_drift, seeded_db):
    """
    Verify that tampering with candidate snapshot payload (or stored hash)
    causes CCBH-1 hash integrity verification to fail, strictly blocking promotion.
    """
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest = "8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88"

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
    )
    cand_id = cand["candidate_id"]

    # Tamper with snapshot in DB: inject an unauthorized scoped resource
    cfg = seeded_db.query(ResourceConfig).filter(ResourceConfig.id == cand_id).first()
    tampered_payload = copy.deepcopy(cfg.config_payload)
    tampered_payload["scoped_resources"].append({
        "resource_id": "malicious-injected-resource",
        "canonical_name": "malicious-service",
        "resource_type": "SERVICE",
        "association_type": "PRIMARY",
    })
    cfg.config_payload = tampered_payload
    seeded_db.commit()

    # Validation must detect hash mismatch
    val = validate_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        candidate_id=cand_id,
    )
    assert val["hash_verified"] is False
    assert val["can_promote"] is False
    assert val["gating_status"] == "BLOCKED"
    assert any("Candidate CCBH-1 snapshot hash failed integrity verification" in r for r in val["gating_reasons"])

    # Attempting promotion must fail
    with pytest.raises(BaselineGatingError, match="promotion blocked"):
        promote_candidate_baseline(
            db=seeded_db,
            workspace_id=ws_id,
            candidate_id=cand_id,
            expected_evidence_digest=digest,
            actor="operator_1",
        )





# ===========================================================================
# WP-A AUTHORIZED IMPLEMENTATION TESTS (SECTION 4 SPECIFICATION)
# ===========================================================================

import pytest
from pydantic import ValidationError
from app.domains.governance.baseline_schemas import BaselinePromoteRequest, BaselineValidationResponse
from app.domains.governance.baseline_service import (
    classify_and_verify_active_anchors,
    BaselineConflictError,
    _PROMOTION_CONCURRENCY_LOCK,
)


def test_wpa_schema_occ_omitted_rejected():
    """WP-A 4.1: Both OCC fields omitted fails Pydantic schema validation (HTTP 422)."""
    with pytest.raises(ValidationError) as exc_info:
        BaselinePromoteRequest(
            candidate_id="b0129d43-c2c6-4ae1-b0fb-b745c8c6eff6",
            expected_evidence_digest="8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
        )
    errors = exc_info.value.errors()
    missing_fields = {e["loc"][0] for e in errors if e["type"] == "missing"}
    assert "expected_active_id" in missing_fields
    assert "expected_active_revision" in missing_fields


def test_wpa_schema_occ_explicit_null_accepted():
    """WP-A 4.1: Both OCC fields explicitly supplied as None is valid (initial promotion)."""
    req = BaselinePromoteRequest(
        candidate_id="b0129d43-c2c6-4ae1-b0fb-b745c8c6eff6",
        expected_evidence_digest="8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
        expected_active_id=None,
        expected_active_revision=None,
    )
    assert req.expected_active_id is None
    assert req.expected_active_revision is None


def test_wpa_schema_occ_partial_pairing_rejected():
    """WP-A 4.1: Supplying only one OCC field must fail validation (both must be null or both non-null)."""
    # Only expected_active_id
    with pytest.raises(ValidationError, match="expected_active_id and expected_active_revision must both be null or both be non-null"):
        BaselinePromoteRequest(
            candidate_id="b0129d43-c2c6-4ae1-b0fb-b745c8c6eff6",
            expected_evidence_digest="8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
            expected_active_id="7b0502bf-5b9f-4931-acb7-fe5a48f8538f",
            expected_active_revision=None,
        )

    # Only expected_active_revision
    with pytest.raises(ValidationError, match="expected_active_id and expected_active_revision must both be null or both be non-null"):
        BaselinePromoteRequest(
            candidate_id="b0129d43-c2c6-4ae1-b0fb-b745c8c6eff6",
            expected_evidence_digest="8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
            expected_active_id=None,
            expected_active_revision=1,
        )


def test_wpa_schema_occ_valid_pair_accepted():
    """WP-A 4.1: Valid non-null OCC pair is accepted."""
    req = BaselinePromoteRequest(
        candidate_id="b0129d43-c2c6-4ae1-b0fb-b745c8c6eff6",
        expected_evidence_digest="8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
        expected_active_id="7b0502bf-5b9f-4931-acb7-fe5a48f8538f",
        expected_active_revision=2,
    )
    assert req.expected_active_id == "7b0502bf-5b9f-4931-acb7-fe5a48f8538f"
    assert req.expected_active_revision == 2


def test_wpa_schema_uuid_v4_strict_regex_boundary():
    """WP-A 4.1: UUID v4 regex rejects uppercase, trailing newline, extra chars, or non-v4."""
    # Trailing newline rejected
    with pytest.raises(ValidationError):
        BaselinePromoteRequest(
            candidate_id="b0129d43-c2c6-4ae1-b0fb-b745c8c6eff6\n",
            expected_evidence_digest="8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
            expected_active_id=None,
            expected_active_revision=None,
        )

    # Uppercase hex rejected
    with pytest.raises(ValidationError):
        BaselinePromoteRequest(
            candidate_id="B0129D43-C2C6-4AE1-B0FB-B745C8C6EFF6",
            expected_evidence_digest="8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
            expected_active_id=None,
            expected_active_revision=None,
        )

    # Non-v4 UUID (version 1) rejected
    with pytest.raises(ValidationError):
        BaselinePromoteRequest(
            candidate_id="b0129d43-c2c6-1ae1-b0fb-b745c8c6eff6",
            expected_evidence_digest="8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
            expected_active_id=None,
            expected_active_revision=None,
        )


def test_wpa_schema_boolean_revision_rejected():
    """WP-A 4.1: Boolean revision (e.g. True/False) is rejected by StrictInt."""
    with pytest.raises(ValidationError):
        BaselinePromoteRequest(
            candidate_id="b0129d43-c2c6-4ae1-b0fb-b745c8c6eff6",
            expected_evidence_digest="8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
            expected_active_id="7b0502bf-5b9f-4931-acb7-fe5a48f8538f",
            expected_active_revision=True,  # bool passed where StrictInt required
        )


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_wpa_router_forwards_both_occ_fields(mock_audit_drift, seeded_db):
    """WP-A 4.1: Router forwards both OCC fields to service without dropping or transforming."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import get_db
    from app.api.v1.router import get_current_user

    mock_audit_drift.return_value = {
        "unified_evidence_digest": "8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {"username": "lead_operator", "role": "operator"}
    client = TestClient(app)
    ws_id = "ws-test-001"

    try:
        # Create candidate
        resp_c = client.post(f"/api/v1/workspaces/{ws_id}/harness/baseline/candidate", json={})
        assert resp_c.status_code == 200
        cand_id = resp_c.json()["candidate_id"]

        with patch("app.api.v1.routes.governance.promote_candidate_baseline") as mock_promote:
            mock_promote.return_value = {
                "baseline_id": cand_id,
                "workspace_id": ws_id,
                "anchor_resource_id": "res-anchor-gateway",
                "revision_number": 1,
                "status": "VALIDATED",
                "is_active": True,
                "snapshot_hash": "hash",
                "promoted_at": "2026-11-20T12:00:00Z",
                "promoted_by": "lead_operator",
                "change_reason": "testing router forward",
                "superseded_baseline_id": "7b0502bf-5b9f-4931-acb7-fe5a48f8538f",
                "superseded_revision_number": 1,
            }

            resp = client.post(
                f"/api/v1/workspaces/{ws_id}/harness/baseline/promote",
                json={
                    "candidate_id": cand_id,
                    "expected_evidence_digest": "8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
                    "expected_active_id": "7b0502bf-5b9f-4931-acb7-fe5a48f8538f",
                    "expected_active_revision": 1,
                    "change_reason": "testing router forward",
                },
            )
            assert resp.status_code == 200, resp.text
            mock_promote.assert_called_once()
            _, kwargs = mock_promote.call_args
            assert kwargs["expected_active_id"] == "7b0502bf-5b9f-4931-acb7-fe5a48f8538f"
            assert kwargs["expected_active_revision"] == 1
    finally:
        app.dependency_overrides.clear()


# ===========================================================================
# 2. Identity Classification Tests (5 Tiers & CCBH-1 Integrity)
# ===========================================================================

def test_wpa_identity_tier1_malformed(seeded_db):
    """WP-A 4.3: Tier 1 - Non-dict payload fails closed with BaselineConflictError."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"
    row = ResourceConfig(
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload="malformed string not a dict",
        change_reason="malformed config",
        is_active=True,
    )
    with pytest.raises(BaselineConflictError, match="malformed"):
        classify_and_verify_active_anchors([row])


def test_wpa_identity_tier2_unknown(seeded_db):
    """WP-A 4.3: Tier 2 - Unrecognized config_type fails closed with BaselineConflictError."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"
    row = ResourceConfig(
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={"config_type": "MYSTERY_CUSTOM_TYPE"},
        change_reason="unknown config",
        is_active=True,
    )
    with pytest.raises(BaselineConflictError, match="unrecognized config_type"):
        classify_and_verify_active_anchors([row])


def test_wpa_identity_tier3a_ambiguous_legacy_h1(seeded_db):
    """WP-A 4.3: Tier 3-A - Ambiguous legacy H1 fails closed with E_ACTIVE_AMBIGUOUS_LEGACY_CONFIG."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"
    row = ResourceConfig(
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={
            # Lacks config_type, matches historical H1 baseline fingerprint
            "status": "CANDIDATE",
            "snapshot_hash": "a" * 64,
            "integrity_score": 1.0,
            "summary": {"total_registered_consumers": 3},
            "consumers_mapped": ["web-daily", "backend-pos-daily"],
            "unassigned_consumers": [],
        },
        change_reason="Historical H1 mapping snapshot",
        is_active=True,
    )
    with pytest.raises(BaselineConflictError) as exc_info:
        classify_and_verify_active_anchors([row])
    assert exc_info.value.error_code == "E_ACTIVE_AMBIGUOUS_LEGACY_CONFIG"


def test_wpa_identity_tier3b_pure_unclassified(seeded_db):
    """WP-A 4.3: Tier 3-B - Pure unclassified identity (no config_type, no legacy fingerprint)."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"
    row = ResourceConfig(
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={"random_key": "some_value"},
        change_reason="unclassified config",
        is_active=True,
    )
    with pytest.raises(BaselineConflictError, match="unclassified"):
        classify_and_verify_active_anchors([row])


def test_wpa_identity_tier4_explicit_non_baseline(seeded_db):
    """WP-A 4.3: Tier 4 - Explicit non-baseline types fail closed."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"
    for nb_type in ["HARNESS_ENVIRONMENT", "RUNTIME_CONFIG", "ENV_SANDBOX"]:
        row = ResourceConfig(
            resource_id=anchor_id,
            workspace_id=ws_id,
            revision_number=1,
            config_payload={"config_type": nb_type},
            change_reason="non-baseline",
            is_active=True,
        )
        with pytest.raises(BaselineConflictError, match="explicit non-baseline"):
            classify_and_verify_active_anchors([row])


def test_wpa_identity_tier5_multiple_active(seeded_db):
    """WP-A 4.3: Tier 5 - Multiple active baseline rows violate single-active cardinality."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"
    row1 = ResourceConfig(
        resource_id=anchor_id, workspace_id=ws_id, revision_number=1,
        config_payload={"config_type": "HARNESS_BASELINE"}, is_active=True,
    )
    row2 = ResourceConfig(
        resource_id=anchor_id, workspace_id=ws_id, revision_number=2,
        config_payload={"config_type": "HARNESS_BASELINE"}, is_active=True,
    )
    with pytest.raises(BaselineConflictError, match="cardinality violation: 2 active"):
        classify_and_verify_active_anchors([row1, row2])


def test_wpa_identity_precedence_ordering(seeded_db):
    """WP-A 4.3: Mixed identity verifies exact precedence: Malformed > Unknown > Legacy."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"
    malformed_row = ResourceConfig(
        resource_id=anchor_id, workspace_id=ws_id, revision_number=1,
        config_payload="not a dict", is_active=True,
    )
    unknown_row = ResourceConfig(
        resource_id=anchor_id, workspace_id=ws_id, revision_number=2,
        config_payload={"config_type": "UNKNOWN_CUSTOM"}, is_active=True,
    )
    legacy_row = ResourceConfig(
        resource_id=anchor_id, workspace_id=ws_id, revision_number=3,
        config_payload={
            "status": "CANDIDATE", "snapshot_hash": "a" * 64, "integrity_score": 1.0,
            "summary": {"total_registered_consumers": 3},
            "consumers_mapped": ["web-daily"], "unassigned_consumers": [],
        },
        is_active=True,
    )
    # Malformed takes precedence over unknown and legacy
    with pytest.raises(BaselineConflictError, match="malformed"):
        classify_and_verify_active_anchors([unknown_row, legacy_row, malformed_row])

    # Unknown takes precedence over legacy
    with pytest.raises(BaselineConflictError, match="unrecognized config_type"):
        classify_and_verify_active_anchors([legacy_row, unknown_row])


# ===========================================================================
# 3. Active Modern Baseline Integrity Tests
# ===========================================================================

def test_wpa_active_integrity_invalid_hash_format():
    """WP-A 4.4: Active baseline with non-64-hex snapshot hash fails closed."""
    row = ResourceConfig(
        resource_id="anchor", workspace_id="ws", revision_number=1,
        config_payload={"config_type": "HARNESS_BASELINE", "snapshot_hash": "short_hash"},
        is_active=True,
    )
    with pytest.raises(BaselineConflictError, match="snapshot hash format invalid"):
        classify_and_verify_active_anchors([row])


def test_wpa_active_integrity_ccbh1_hash_mismatch():
    """WP-A 4.4: Tampered active baseline payload causes CCBH-1 recomputed hash mismatch."""
    valid_payload = {
        "algorithm": "CCBH-1",
        "anchor_resource_id": "anchor-1",
        "captured_at": "2026-11-20T12:00:00+00:00",
        "config_type": "HARNESS_BASELINE",
        "domain_evidence_hashes": {},
        "drift_acceptance_records": [],
        "evidence_acknowledgments": [],
        "governance_summary": {},
        "integrity_score": "1.0000",
        "revision_number": 1,
        "schema_version": "1.0.0",
        "scoped_edges": [],
        "scoped_resources": [{"resource_id": "anchor-1", "canonical_name": "anchor", "resource_type": "SERVICE", "association_type": "SHARED"}],
        "unified_evidence_digest": "a" * 64,
        "workspace_id": "ws-1",
    }
    from app.domains.governance.baseline_service import compute_ccbh1_snapshot_hash
    computed = compute_ccbh1_snapshot_hash(valid_payload)
    valid_payload["snapshot_hash"] = computed

    # Tamper with payload
    tampered_payload = dict(valid_payload)
    tampered_payload["integrity_score"] = "0.5000"

    row = ResourceConfig(
        resource_id="anchor-1", workspace_id="ws-1", revision_number=1,
        config_payload=tampered_payload, is_active=True,
    )
    with pytest.raises(BaselineConflictError, match="snapshot hash mismatch"):
        classify_and_verify_active_anchors([row])


def test_wpa_active_integrity_invalid_evidence_digest_format():
    """WP-A 4.4: Active baseline with invalid unified_evidence_digest fails closed."""
    valid_payload = {
        "algorithm": "CCBH-1",
        "anchor_resource_id": "anchor-1",
        "captured_at": "2026-11-20T12:00:00+00:00",
        "config_type": "HARNESS_BASELINE",
        "domain_evidence_hashes": {},
        "drift_acceptance_records": [],
        "evidence_acknowledgments": [],
        "governance_summary": {},
        "integrity_score": "1.0000",
        "revision_number": 1,
        "schema_version": "1.0.0",
        "scoped_edges": [],
        "scoped_resources": [{"resource_id": "anchor-1", "canonical_name": "anchor", "resource_type": "SERVICE", "association_type": "SHARED"}],
        "unified_evidence_digest": "not_64_hex_digits",
        "workspace_id": "ws-1",
    }
    from app.domains.governance.baseline_service import compute_ccbh1_snapshot_hash
    computed = compute_ccbh1_snapshot_hash(valid_payload)
    valid_payload["snapshot_hash"] = computed

    row = ResourceConfig(
        resource_id="anchor-1", workspace_id="ws-1", revision_number=1,
        config_payload=valid_payload, is_active=True,
    )
    with pytest.raises(BaselineConflictError, match="evidence digest format invalid"):
        classify_and_verify_active_anchors([row])


# ===========================================================================
# 4. Evidence and Temporal Tests
# ===========================================================================

@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_wpa_evidence_d1_ne_d2_rejected(mock_audit_drift, seeded_db):
    """WP-A 4.5: D1 != D2 causes validation to block promotion (E_DIGEST_DESYNCHRONIZED)."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    d1 = "a" * 64
    d2 = "b" * 64

    mock_audit_drift.return_value = {
        "unified_evidence_digest": d1,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    cand = create_candidate_baseline(seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id)
    cand_id = cand["candidate_id"]

    # Now live telemetry shifts to d2
    mock_audit_drift.return_value["unified_evidence_digest"] = d2

    val = validate_candidate_baseline(seeded_db, ws_id, cand_id, expected_evidence_digest=d1)
    assert val["can_promote"] is False
    assert any("Live evidence digest desynchronized" in r for r in val["gating_reasons"])


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_wpa_evidence_phase3_live_evidence_drift(mock_audit_drift, seeded_db):
    """WP-A 4.5: Phase 3 revalidation detects live evidence change after Phase 1 passes."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    d1 = "a" * 64
    d2_drift = "b" * 64

    # Initial candidate creation call
    report_initial = {
        "unified_evidence_digest": d1,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }
    report_phase1 = dict(report_initial)
    report_phase3_drift = dict(report_initial)
    report_phase3_drift["unified_evidence_digest"] = d2_drift

    # Sequence: candidate creation (report_initial), Phase 1 validation (report_phase1), Phase 3 under lock (report_phase3_drift)
    mock_audit_drift.side_effect = [report_initial, report_phase1, report_phase3_drift]

    cand = create_candidate_baseline(seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id)
    cand_id = cand["candidate_id"]

    # Phase 1 passes inside promote_candidate_baseline, Phase 3 detects drift under lock
    with pytest.raises(BaselineConflictError) as exc_info:
        promote_candidate_baseline(
            seeded_db, ws_id, cand_id, expected_evidence_digest=d1,
            expected_active_id=None, expected_active_revision=None,
        )
    assert exc_info.value.error_code == "E_DIGEST_DESYNCHRONIZED"


# ===========================================================================
# 5. OCC and Concurrency Tests
# ===========================================================================

@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_wpa_occ_initial_promotion_fails_if_active_exists(mock_audit_drift, seeded_db):
    """WP-A 4.6: Initial promotion (null/null) fails with OCC mismatch if an active baseline exists."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest = "a" * 64

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    cand1 = create_candidate_baseline(seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id)
    prom1 = promote_candidate_baseline(
        seeded_db, ws_id, cand1["candidate_id"], expected_evidence_digest=digest,
        expected_active_id=None, expected_active_revision=None,
    )
    assert prom1["is_active"] is True

    # Attempt second promotion with null/null -> MUST FAIL WITH OCC MISMATCH
    cand2 = create_candidate_baseline(seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id)
    with pytest.raises(BaselineConflictError) as exc_info:
        promote_candidate_baseline(
            seeded_db, ws_id, cand2["candidate_id"], expected_evidence_digest=digest,
            expected_active_id=None, expected_active_revision=None,
        )
    assert exc_info.value.error_code == "E_OCC_MISMATCH"


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_wpa_occ_superseding_stale_revision_fails(mock_audit_drift, seeded_db):
    """WP-A 4.6: Superseding promotion with stale expected_active_revision fails."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest = "a" * 64

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    cand1 = create_candidate_baseline(seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id)
    prom1 = promote_candidate_baseline(
        seeded_db, ws_id, cand1["candidate_id"], expected_evidence_digest=digest,
        expected_active_id=None, expected_active_revision=None,
    )

    cand2 = create_candidate_baseline(seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id)
    # Pass correct active id but STALE revision (999 instead of 1)
    with pytest.raises(BaselineConflictError) as exc_info:
        promote_candidate_baseline(
            seeded_db, ws_id, cand2["candidate_id"], expected_evidence_digest=digest,
            expected_active_id=prom1["baseline_id"], expected_active_revision=999,
        )
    assert exc_info.value.error_code == "E_OCC_MISMATCH"


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_wpa_occ_candidate_b_stale_after_candidate_a(mock_audit_drift, seeded_db):
    """WP-A 4.6: Candidate B validated against empty anchor becomes stale after Candidate A promotion."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest = "a" * 64

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    cand_a = create_candidate_baseline(seeded_db, ws_id, actor="op_a", anchor_resource_id=anchor_id)
    cand_b = create_candidate_baseline(seeded_db, ws_id, actor="op_b", anchor_resource_id=anchor_id)

    # Both validated when anchor was empty
    val_a = validate_candidate_baseline(seeded_db, ws_id, cand_a["candidate_id"], expected_evidence_digest=digest)
    val_b = validate_candidate_baseline(seeded_db, ws_id, cand_b["candidate_id"], expected_evidence_digest=digest)
    assert val_a["active_baseline_revision"] is None
    assert val_b["active_baseline_revision"] is None

    # Candidate A promoted
    prom_a = promote_candidate_baseline(
        seeded_db, ws_id, cand_a["candidate_id"], expected_evidence_digest=digest,
        expected_active_id=None, expected_active_revision=None,
    )

    # Candidate B attempts promotion with stale OCC (null/null) -> FAILS
    with pytest.raises(BaselineConflictError) as exc_info:
        promote_candidate_baseline(
            seeded_db, ws_id, cand_b["candidate_id"], expected_evidence_digest=digest,
            expected_active_id=None, expected_active_revision=None,
        )
    assert exc_info.value.error_code == "E_OCC_MISMATCH"


def test_wpa_lock_release_after_exception():
    """WP-A 4.6: Concurrency lock is guaranteed to be released even after an unexpected exception."""
    from app.domains.governance.baseline_service import _PROMOTION_CONCURRENCY_LOCK
    # Ensure lock is not held initially
    assert not _PROMOTION_CONCURRENCY_LOCK.locked()

    with patch("app.domains.governance.baseline_service.validate_candidate_baseline") as mock_val:
        mock_val.return_value = {"can_promote": True, "anchor_resource_id": "anchor-1", "gating_reasons": []}
        with patch("app.domains.governance.baseline_service.atomic_promotion_transaction") as mock_txn:
            mock_txn.side_effect = RuntimeError("Simulated crash inside lock")

            mock_db = MagicMock()
            with pytest.raises(RuntimeError, match="Simulated crash"):
                promote_candidate_baseline(
                    mock_db, "ws-1", "cand-1", expected_evidence_digest="d",
                    expected_active_id=None, expected_active_revision=None,
                )

    # Lock must be released
    assert not _PROMOTION_CONCURRENCY_LOCK.locked()


# ===========================================================================
# 6. Transaction & Session Safety Tests
# ===========================================================================

def test_wpa_session_cleanliness_check_rejects_dirty_session(seeded_db):
    """WP-A 4.7: Session with uncommitted modifications is rejected before entering transaction."""
    # Add an uncommitted object to session
    uncommitted = Resource(
        canonical_name="uncommitted-res",
        resource_type="SERVICE",
    )
    seeded_db.add(uncommitted)
    assert len(seeded_db.new) > 0

    with pytest.raises(BaselineConflictError, match="Session has pending uncommitted changes"):
        with atomic_promotion_transaction(seeded_db):
            pass

    # Clean up session
    seeded_db.rollback()


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_wpa_no_service_level_session_close(mock_audit_drift, seeded_db):
    """WP-A 4.7: Service-level baseline promotion never calls db.close() on caller session."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest = "a" * 64

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    cand = create_candidate_baseline(seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id)
    with patch.object(seeded_db, "close", wraps=seeded_db.close) as mock_close:
        promote_candidate_baseline(
            seeded_db, ws_id, cand["candidate_id"], expected_evidence_digest=digest,
            expected_active_id=None, expected_active_revision=None,
        )
        mock_close.assert_not_called()


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_wpa_audit_and_event_atomicity_in_transaction(mock_audit_drift, seeded_db):
    """WP-A 4.7: HistoricalEvents and AuditLog are atomically committed with the baseline swap."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest = "a" * 64

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    cand = create_candidate_baseline(seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id)
    prom = promote_candidate_baseline(
        seeded_db, ws_id, cand["candidate_id"], expected_evidence_digest=digest,
        expected_active_id=None, expected_active_revision=None,
    )

    # Verify HistoricalEvent BASELINE_PROMOTED was created
    event = seeded_db.query(HistoricalEvent).filter(
        HistoricalEvent.resource_id == anchor_id,
        HistoricalEvent.event_type == "BASELINE_PROMOTED",
    ).first()
    assert event is not None
    assert event.payload["baseline_id"] == cand["candidate_id"]

    # Verify AuditLog HARNESS_BASELINE_PROMOTED was created with exact 8 keys
    audit = seeded_db.query(AuditLog).filter(
        AuditLog.resource_id == anchor_id,
        AuditLog.action_name == "HARNESS_BASELINE_PROMOTED",
    ).first()
    assert audit is not None
    params = audit.sanitized_params
    assert set(params.keys()) == {
        "candidate_id",
        "revision_number",
        "snapshot_hash",
        "evidence_digest",
        "superseded_id",
        "superseded_revision",
        "validated_at",
        "promoted_at",
    }


# ===========================================================================
# ADDITIONAL TARGETED OCC, IDENTITY, TEMPORAL & INTEGRITY TESTS
# ===========================================================================

@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_wpa_identity_parity_phase1_and_phase3(mock_audit_drift, seeded_db):
    """WP-A 4.3: Identity classification failure behaves identically in Phase 1 and Phase 3."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest = "a" * 64

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    cand = create_candidate_baseline(seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id)
    cand_id = cand["candidate_id"]

    # Seed an ambiguous legacy baseline on the anchor
    legacy_row = ResourceConfig(
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={
            "status": "CANDIDATE",
            "snapshot_hash": "a" * 64,
            "integrity_score": 1.0,
            "summary": {"total_registered_consumers": 3},
            "consumers_mapped": ["web-daily"],
            "unassigned_consumers": [],
        },
        change_reason="Legacy H1 baseline",
        is_active=True,
    )
    seeded_db.add(legacy_row)
    seeded_db.commit()

    # 1. Phase 1 validation must raise BaselineConflictError with E_ACTIVE_AMBIGUOUS_LEGACY_CONFIG
    with pytest.raises(BaselineConflictError) as exc_phase1:
        validate_candidate_baseline(seeded_db, ws_id, cand_id, expected_evidence_digest=digest)
    assert exc_phase1.value.error_code == "E_ACTIVE_AMBIGUOUS_LEGACY_CONFIG"

    # 2. Phase 3 promotion must also fail closed with E_ACTIVE_AMBIGUOUS_LEGACY_CONFIG
    with pytest.raises(BaselineConflictError) as exc_phase3:
        promote_candidate_baseline(
            seeded_db, ws_id, cand_id, expected_evidence_digest=digest,
            expected_active_id=None, expected_active_revision=None,
        )
    assert exc_phase3.value.error_code == "E_ACTIVE_AMBIGUOUS_LEGACY_CONFIG"

    # 3. Legacy row must remain active (zero mutation on failure)
    seeded_db.refresh(legacy_row)
    assert legacy_row.is_active is True


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_wpa_failure_leaves_active_state_unchanged(mock_audit_drift, seeded_db):
    """WP-A 4.3: All failure classifications leave active anchor state unchanged."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest = "a" * 64

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    cand = create_candidate_baseline(seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id)
    cand_id = cand["candidate_id"]

    # Seed an unknown config type
    unknown_row = ResourceConfig(
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={"config_type": "UNKNOWN_STRANGE_CONFIG"},
        change_reason="Unknown config",
        is_active=True,
    )
    seeded_db.add(unknown_row)
    seeded_db.commit()

    with pytest.raises(BaselineConflictError):
        promote_candidate_baseline(
            seeded_db, ws_id, cand_id, expected_evidence_digest=digest,
            expected_active_id=None, expected_active_revision=None,
        )

    # Active state unchanged
    seeded_db.refresh(unknown_row)
    assert unknown_row.is_active is True
    cand_row = seeded_db.query(ResourceConfig).filter(ResourceConfig.id == cand_id).first()
    assert cand_row.is_active is False


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_wpa_active_digest_not_compared_with_candidate_digest(mock_audit_drift, seeded_db):
    """WP-A 4.4: Historical active baseline evidence digest is NOT compared against candidate D1/D2/D3."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_rev1 = "1" * 64
    digest_rev2 = "2" * 64

    # Rev 1 created and promoted with digest_rev1
    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_rev1,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }
    cand1 = create_candidate_baseline(seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id)
    prom1 = promote_candidate_baseline(
        seeded_db, ws_id, cand1["candidate_id"], expected_evidence_digest=digest_rev1,
        expected_active_id=None, expected_active_revision=None,
    )

    # Telemetry moves to digest_rev2. Candidate 2 created and promoted with digest_rev2.
    # Active baseline has digest_rev1. Promotion of Candidate 2 must succeed because
    # active baseline evidence integrity only requires valid 64-hex format, NOT equality to candidate's digest!
    mock_audit_drift.return_value["unified_evidence_digest"] = digest_rev2
    cand2 = create_candidate_baseline(seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id)
    prom2 = promote_candidate_baseline(
        seeded_db, ws_id, cand2["candidate_id"], expected_evidence_digest=digest_rev2,
        expected_active_id=prom1["baseline_id"], expected_active_revision=prom1["revision_number"],
    )
    assert prom2["is_active"] is True
    assert prom2["revision_number"] == 2
    assert prom2["superseded_baseline_id"] == prom1["baseline_id"]


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_wpa_temporal_contract_and_decision_consistency(mock_audit_drift, seeded_db):
    """WP-A 4.5: Single decision timestamp consistency across promoted_at, AuditLog, and HistoricalEvent."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest = "a" * 64

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    cand = create_candidate_baseline(seeded_db, ws_id, actor="lead_op", anchor_resource_id=anchor_id)
    cand_id = cand["candidate_id"]

    prom = promote_candidate_baseline(
        seeded_db, ws_id, cand_id, expected_evidence_digest=digest,
        expected_active_id=None, expected_active_revision=None,
    )
    promoted_at = prom["promoted_at"]

    # Verify AuditLog.executed_at matches decision timestamp exactly
    audit = seeded_db.query(AuditLog).filter(
        AuditLog.resource_id == anchor_id,
        AuditLog.action_name == "HARNESS_BASELINE_PROMOTED",
    ).first()
    exec_dt = audit.executed_at if audit.executed_at.tzinfo else audit.executed_at.replace(tzinfo=timezone.utc)
    assert exec_dt.isoformat() == promoted_at
    assert audit.sanitized_params["promoted_at"] == promoted_at

    # Verify HistoricalEvent.occurred_at matches decision timestamp exactly
    event = seeded_db.query(HistoricalEvent).filter(
        HistoricalEvent.resource_id == anchor_id,
        HistoricalEvent.event_type == "BASELINE_PROMOTED",
    ).first()
    occ_dt = event.occurred_at if event.occurred_at.tzinfo else event.occurred_at.replace(tzinfo=timezone.utc)
    assert occ_dt.isoformat() == promoted_at


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_wpa_occ_superseding_stale_id_fails(mock_audit_drift, seeded_db):
    """WP-A 4.6: Superseding promotion with stale expected_active_id fails."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest = "a" * 64

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    cand1 = create_candidate_baseline(seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id)
    prom1 = promote_candidate_baseline(
        seeded_db, ws_id, cand1["candidate_id"], expected_evidence_digest=digest,
        expected_active_id=None, expected_active_revision=None,
    )

    cand2 = create_candidate_baseline(seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id)
    # Stale expected_active_id
    stale_id = "00000000-0000-4000-8000-000000000000"
    with pytest.raises(BaselineConflictError) as exc_info:
        promote_candidate_baseline(
            seeded_db, ws_id, cand2["candidate_id"], expected_evidence_digest=digest,
            expected_active_id=stale_id, expected_active_revision=prom1["revision_number"],
        )
    assert exc_info.value.error_code == "E_OCC_MISMATCH"


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_wpa_acceptance_expiration_under_lock(mock_audit_drift, seeded_db):
    """WP-A 4.5: Acceptance record expiring before decision timestamp fails closed under lock."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest = "a" * 64

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    from datetime import timedelta
    from app.domains.governance.baseline_service import _now
    now = _now()
    now = _now()
    past_time = (now - timedelta(minutes=5)).isoformat()
    f_urn = "urn:cockpit:drift:http:test:1"
    covered = [{"finding_urn": f_urn, "severity": "HIGH", "confidence": "CONFIRMED"}]
    from app.domains.governance.baseline_service import compute_urn_set_digest
    u_digest = compute_urn_set_digest(covered)
    expired_record = {
        "record_id": "rec-expired-under-lock",
        "scope_type": "FINDING_SCOPE",
        "scope_identifier": f_urn,
        "finding_urn": f_urn,
        "accepted_by": "sec_architect",
        "rationale": "Testing expired under lock",
        "accepted_at": (now - timedelta(hours=1)).isoformat(),
        "expires_at": past_time,
        "evidence_digest_bound": digest,
        "urn_set_digest": u_digest,
        "matched_findings_count": 1,
        "covered_findings": covered,
    }
    cand = create_candidate_baseline(
        seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id,
        drift_acceptance_records=[expired_record],
    )

    # Promotion blocked under lock by expired acceptance record
    with pytest.raises(Exception) as exc_info:
        promote_candidate_baseline(
            seeded_db, ws_id, cand["candidate_id"], expected_evidence_digest=digest,
            expected_active_id=None, expected_active_revision=None,
        )
    assert "expired" in str(exc_info.value).lower()


# ===========================================================================
# 8. WP-A.2.10: ACCEPTANCE EXPIRY FAIL-CLOSED RUNTIME PATH REGRESSION SUITE
# ===========================================================================

@pytest.mark.parametrize(
    "case_name,record_payload,expect_fail,expected_error_code",
    [
        ("no_acceptance_records", None, False, None),
        ("missing_expires_at", {"record_id": "r-missing", "scope_type": "FINDING_SCOPE"}, True, "E_ACCEPTANCE_EXPIRED_PRE_COMMIT"),
        ("expires_at_none", {"record_id": "r-none", "expires_at": None}, True, "E_ACCEPTANCE_EXPIRED_PRE_COMMIT"),
        ("empty_string", {"record_id": "r-empty", "expires_at": ""}, True, "E_ACCEPTANCE_EXPIRED_PRE_COMMIT"),
        ("whitespace_only", {"record_id": "r-ws", "expires_at": "   "}, True, "E_ACCEPTANCE_EXPIRED_PRE_COMMIT"),
        ("integer_timestamp", {"record_id": "r-int", "expires_at": 1732093200}, True, "E_ACCEPTANCE_EXPIRED_PRE_COMMIT"),
        ("float_timestamp", {"record_id": "r-float", "expires_at": 1732093200.5}, True, "E_ACCEPTANCE_EXPIRED_PRE_COMMIT"),
        ("boolean_timestamp", {"record_id": "r-bool", "expires_at": True}, True, "E_ACCEPTANCE_EXPIRED_PRE_COMMIT"),
        ("malformed_string", {"record_id": "r-malformed", "expires_at": "not-a-valid-timestamp"}, True, "E_ACCEPTANCE_EXPIRED_PRE_COMMIT"),
        ("naive_timestamp", {"record_id": "r-naive", "expires_at": "2026-11-20T12:00:00"}, True, "E_ACCEPTANCE_EXPIRED_PRE_COMMIT"),
        ("undisclosed_negative_zero_offset", {"record_id": "r-neg-zero", "expires_at": "2026-11-20T12:00:00-00:00"}, True, "E_ACCEPTANCE_EXPIRED_PRE_COMMIT"),
        ("expired_timestamp", {"record_id": "r-expired", "expires_at": "2026-11-20T10:00:00Z"}, True, "E_ACCEPTANCE_EXPIRED_PRE_COMMIT"),
        ("exact_t_decision_boundary", {"record_id": "r-boundary", "expires_at": "EXACT_NOW"}, True, "E_ACCEPTANCE_EXPIRED_PRE_COMMIT"),
        ("valid_future_utc", {"record_id": "r-future-utc", "expires_at": "2026-11-20T14:00:00Z"}, False, None),
        ("valid_future_offset", {"record_id": "r-future-offset", "expires_at": "2026-11-20T16:00:00+02:00"}, False, None),
        ("non_dictionary_record", "not-a-dict", True, "E_ACCEPTANCE_EXPIRED_PRE_COMMIT"),
    ],
)
@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_wpa_acceptance_expiry_fail_closed_matrix(
    mock_audit_drift, seeded_db, case_name, record_payload, expect_fail, expected_error_code
):
    """
    WP-A.2.10: Exhaustive verification of acceptance expiry fail-closed validation under lock.
    Covers all 16 required input conditions across record structure, timestamp format, and expiry boundary.
    """
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest = "a" * 64

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    # Fixed reference decision instant: 2026-11-20T12:00:00Z
    ref_now = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)

    # 1. Create a clean candidate
    cand = create_candidate_baseline(seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id)
    cand_id = cand["candidate_id"]

    # 2. Mutate candidate payload in DB to inject the specific test record
    cand_row = seeded_db.query(ResourceConfig).filter(ResourceConfig.id == cand_id).first()
    payload = copy.deepcopy(cand_row.config_payload)

    if record_payload == "EXACT_NOW" or (isinstance(record_payload, dict) and record_payload.get("expires_at") == "EXACT_NOW"):
        rec = copy.deepcopy(record_payload)
        rec["expires_at"] = ref_now.strftime("%Y-%m-%dT%H:%M:%SZ")
        payload["drift_acceptance_records"] = [rec]
    elif record_payload is not None:
        payload["drift_acceptance_records"] = [record_payload]
    else:
        payload["drift_acceptance_records"] = []

    # Keep capture timestamp valid and synchronized with ref_now
    payload["captured_at"] = (ref_now - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cand_row.config_payload = payload
    seeded_db.commit()

    # Simulated passing Phase 1 validation at T_eval = ref_now - 5m
    val_report = {
        "candidate_id": cand_id,
        "workspace_id": ws_id,
        "anchor_resource_id": anchor_id,
        "revision_number": cand_row.revision_number,
        "status": "CANDIDATE",
        "snapshot_hash": payload.get("snapshot_hash"),
        "hash_verified": True,
        "live_evidence_digest": digest,
        "candidate_evidence_digest": digest,
        "digest_matches": True,
        "can_promote": True,
        "gating_status": "PASSED",
        "gating_reasons": [],
        "active_baseline_revision": None,
        "active_baseline_id": None,
        "evaluated_at": (ref_now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    with patch("app.domains.governance.baseline_service._now", return_value=ref_now), \
         patch("app.domains.governance.baseline_service.validate_candidate_baseline", return_value=val_report), \
         patch("app.domains.governance.baseline_service.compute_ccbh1_snapshot_hash", return_value=payload.get("snapshot_hash")):

        if expect_fail:
            with pytest.raises(BaselineConflictError) as exc_info:
                promote_candidate_baseline(
                    seeded_db,
                    ws_id,
                    cand_id,
                    expected_evidence_digest=digest,
                    expected_active_id=None,
                    expected_active_revision=None,
                )
            assert exc_info.value.error_code == expected_error_code

            # Integrity Assertions: No partial mutations, events, or audit success records
            seeded_db.expire_all()
            fresh_cand = seeded_db.query(ResourceConfig).filter(ResourceConfig.id == cand_id).first()
            assert fresh_cand.is_active is False

            assert (
                seeded_db.query(HistoricalEvent)
                .filter(
                    HistoricalEvent.workspace_id == ws_id,
                    HistoricalEvent.event_type == "BASELINE_PROMOTED",
                )
                .count()
                == 0
            )

            assert (
                seeded_db.query(AuditLog)
                .filter(
                    AuditLog.workspace_id == ws_id,
                    AuditLog.action_name == "HARNESS_BASELINE_PROMOTED",
                    AuditLog.execution_status == "SUCCEEDED",
                )
                .count()
                == 0
            )

            assert (
                seeded_db.query(ResourceConfig)
                .filter(
                    ResourceConfig.workspace_id == ws_id,
                    ResourceConfig.resource_id == anchor_id,
                    ResourceConfig.is_active == True,
                )
                .count()
                == 0
            )
        else:
            promoted = promote_candidate_baseline(
                seeded_db,
                ws_id,
                cand_id,
                expected_evidence_digest=digest,
                expected_active_id=None,
                expected_active_revision=None,
            )
            assert promoted["is_active"] is True

            seeded_db.expire_all()
            fresh_cand = seeded_db.query(ResourceConfig).filter(ResourceConfig.id == cand_id).first()
            assert fresh_cand.is_active is True


@pytest.mark.parametrize(
    "case_name,container_value,expect_fail,expected_error_code",
    [
        ("container_none", None, True, "E_ACCEPTANCE_EXPIRED_PRE_COMMIT"),
        ("container_int", 12345, True, "E_ACCEPTANCE_EXPIRED_PRE_COMMIT"),
        ("container_str", "not_a_list", True, "E_ACCEPTANCE_EXPIRED_PRE_COMMIT"),
        ("container_dict", {"record_id": "r1"}, True, "E_ACCEPTANCE_EXPIRED_PRE_COMMIT"),
        ("container_empty_list", [], False, None),
        ("container_valid_list", "VALID_LIST", False, None),
        ("container_missing_key", "MISSING_KEY", False, None),
    ],
)
@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_wpa_acceptance_container_fail_closed_matrix(
    mock_audit_drift, seeded_db, case_name, container_value, expect_fail, expected_error_code
):
    """
    WP-A.2.12: Exhaustive verification of drift_acceptance_records top-level container validation.
    Enforces fail-closed rejection of non-list containers before canonical CCBH-1 hashing executes.
    """
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest = "a" * 64

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest,
        "extractor_execution": {},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": 0,
        "findings": [],
    }

    ref_now = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)

    # 1. Create a clean candidate
    cand = create_candidate_baseline(seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id)
    cand_id = cand["candidate_id"]

    # 2. Mutate candidate payload in DB to inject the specific container value
    cand_row = seeded_db.query(ResourceConfig).filter(ResourceConfig.id == cand_id).first()
    payload = copy.deepcopy(cand_row.config_payload)

    if container_value == "VALID_LIST":
        payload["drift_acceptance_records"] = [
            {
                "record_id": "rec-valid-01",
                "expires_at": (ref_now + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        ]
    elif container_value == "MISSING_KEY":
        payload.pop("drift_acceptance_records", None)
    else:
        payload["drift_acceptance_records"] = container_value

    # Synchronize capture timestamp to satisfy temporal window
    payload["captured_at"] = (ref_now - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cand_row.config_payload = payload
    seeded_db.commit()

    val_report = {
        "candidate_id": cand_id,
        "workspace_id": ws_id,
        "anchor_resource_id": anchor_id,
        "revision_number": cand_row.revision_number,
        "status": "CANDIDATE",
        "snapshot_hash": payload.get("snapshot_hash"),
        "hash_verified": True,
        "live_evidence_digest": digest,
        "candidate_evidence_digest": digest,
        "digest_matches": True,
        "can_promote": True,
        "gating_status": "PASSED",
        "gating_reasons": [],
        "active_baseline_revision": None,
        "active_baseline_id": None,
        "evaluated_at": (ref_now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    with patch("app.domains.governance.baseline_service._now", return_value=ref_now), \
         patch("app.domains.governance.baseline_service.validate_candidate_baseline", return_value=val_report), \
         patch("app.domains.governance.baseline_service.compute_ccbh1_snapshot_hash", return_value=payload.get("snapshot_hash")):

        if expect_fail:
            with pytest.raises(BaselineConflictError) as exc_info:
                promote_candidate_baseline(
                    seeded_db,
                    ws_id,
                    cand_id,
                    expected_evidence_digest=digest,
                    expected_active_id=None,
                    expected_active_revision=None,
                )
            assert exc_info.value.error_code == expected_error_code
            assert "container must be a list" in str(exc_info.value)

            # Integrity Assertions: No partial mutations, events, or audit success records
            seeded_db.expire_all()
            fresh_cand = seeded_db.query(ResourceConfig).filter(ResourceConfig.id == cand_id).first()
            assert fresh_cand.is_active is False

            assert (
                seeded_db.query(HistoricalEvent)
                .filter(
                    HistoricalEvent.workspace_id == ws_id,
                    HistoricalEvent.event_type == "BASELINE_PROMOTED",
                )
                .count()
                == 0
            )

            assert (
                seeded_db.query(AuditLog)
                .filter(
                    AuditLog.workspace_id == ws_id,
                    AuditLog.action_name == "HARNESS_BASELINE_PROMOTED",
                    AuditLog.execution_status == "SUCCEEDED",
                )
                .count()
                == 0
            )

            assert (
                seeded_db.query(ResourceConfig)
                .filter(
                    ResourceConfig.workspace_id == ws_id,
                    ResourceConfig.resource_id == anchor_id,
                    ResourceConfig.is_active == True,
                )
                .count()
                == 0
            )
        else:
            promoted = promote_candidate_baseline(
                seeded_db,
                ws_id,
                cand_id,
                expected_evidence_digest=digest,
                expected_active_id=None,
                expected_active_revision=None,
            )
            assert promoted["is_active"] is True

            seeded_db.expire_all()
            fresh_cand = seeded_db.query(ResourceConfig).filter(ResourceConfig.id == cand_id).first()
            assert fresh_cand.is_active is True


def test_wpa_canonical_hasher_missing_key_equivalence(seeded_db):
    """
    WP-A.2.14: Verify canonical hasher contract for absent drift_acceptance_records key:
    1. Without mocking compute_ccbh1_snapshot_hash, proves that an absent key evaluates
       to the identical bit-exact SHA-256 snapshot hash as an explicit empty list ([]).
    2. Proves that direct validate_ccbh1_preimage_structure strictly rejects an absent key,
       preserving the canonical schema's distinct validation contract.
    """
    from app.domains.governance.canonical_hasher import (
        compute_ccbh1_snapshot_hash,
        validate_ccbh1_preimage_structure,
        StructuralValidationError,
    )

    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    cand = create_candidate_baseline(seeded_db, ws_id, actor="op", anchor_resource_id=anchor_id)
    cand_row = seeded_db.query(ResourceConfig).filter(ResourceConfig.id == cand["candidate_id"]).first()

    # Base valid payload with explicit empty list
    payload_with_empty_list = copy.deepcopy(cand_row.config_payload)
    payload_with_empty_list["drift_acceptance_records"] = []

    # Identical payload without the key
    payload_without_key = copy.deepcopy(payload_with_empty_list)
    del payload_without_key["drift_acceptance_records"]

    # Assertion 1: Unmocked compute_ccbh1_snapshot_hash bit-exact hash parity
    hash_empty_list = compute_ccbh1_snapshot_hash(payload_with_empty_list)
    hash_missing_key = compute_ccbh1_snapshot_hash(payload_without_key)
    assert hash_missing_key == hash_empty_list
    assert len(hash_missing_key) == 64

    # Assertion 2: Direct validate_ccbh1_preimage_structure contract preservation
    # Direct preimage structural validation strictly requires all REQUIRED_PREIMAGE_KEYS
    with pytest.raises(StructuralValidationError, match="drift_acceptance_records"):
        validate_ccbh1_preimage_structure(payload_without_key)


# ===========================================================================
# Phase H2.5-D.3.6: Semantic Acknowledgment Coverage and PARTIAL Gating Tests
# ===========================================================================

from app.domains.governance.baseline_schemas import (
    EvidenceAcknowledgmentSchema,
    VALID_LIMITATION_CATEGORIES_BY_DOMAIN,
)
from pydantic import ValidationError


def _make_sample_unverified_findings(ws_id: str = "ws-test-001"):
    """Generate representative unverified HTTP and COMPOSITE findings for testing."""
    f_http1 = {
        "finding_urn": f"urn:cockpit:drift:{ws_id}:HTTP:web-daily:%7B%22method%22%3A%22GET%22%2C%22path%22%3A%22%2Fapi%2Fusers%22%7D:UNVERIFIED_EXPRESSION",
        "domain": "HTTP",
        "classification_code": "UNVERIFIED_EXPRESSION",
        "severity": "HIGH",
        "confidence": "NEEDS_REVIEW",
    }
    f_http2 = {
        "finding_urn": f"urn:cockpit:drift:{ws_id}:HTTP:web-daily:%7B%22method%22%3A%22POST%22%2C%22path%22%3A%22%2Fapi%2Forders%22%7D:UNVERIFIED_EXPRESSION",
        "domain": "HTTP",
        "classification_code": "UNVERIFIED_EXPRESSION",
        "severity": "HIGH",
        "confidence": "NEEDS_REVIEW",
    }
    f_comp1 = {
        "finding_urn": f"urn:cockpit:drift:{ws_id}:COMPOSITE:web-daily:%7B%22rule%22%3A%22DYNAMIC_SQL%22%2C%22target%22%3A%22users%22%7D:UNRESOLVED_DATABASE_DEPENDENCY_RISK",
        "domain": "COMPOSITE",
        "classification_code": "UNRESOLVED_DATABASE_DEPENDENCY_RISK",
        "severity": "HIGH",
        "confidence": "NEEDS_REVIEW",
    }
    return [f_http1, f_http2], [f_comp1]


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_h2_5_d3_6_exact_http_acknowledgment_coverage(mock_audit_drift, seeded_db):
    """Positive: Exact HTTP acknowledgment covers all HTTP unverified findings."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495"
    http_findings, _ = _make_sample_unverified_findings(ws_id)

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {
            "HTTP": {"execution_status": "PARTIAL_SUCCESS", "completeness": "PARTIAL_DYNAMIC", "evidence_hash": "hash-http"},
            "DATABASE": {"execution_status": "SUCCESS", "completeness": "COMPLETE", "evidence_hash": "hash-db"},
            "ENVIRONMENT": {"execution_status": "SUCCESS", "completeness": "COMPLETE", "evidence_hash": "hash-env"},
        },
        "governance_status": {"contract_status": "NORMAL", "audit_completeness": "PARTIAL", "has_unverified_findings": True},
        "total_findings_count": len(http_findings),
        "findings": http_findings,
    }

    http_tuples = [{"finding_urn": f["finding_urn"], "severity": f["severity"], "confidence": f["confidence"]} for f in http_findings]
    http_urn_digest = compute_urn_set_digest(http_tuples)

    ack_http = {
        "record_id": "ack-http-01",
        "domain": "HTTP",
        "limitation_category": "AST_GRAMMAR_COVERAGE",
        "classification_code": "UNVERIFIED_EXPRESSION",
        "matched_findings_count": len(http_findings),
        "urn_set_digest": http_urn_digest,
        "acknowledged_by": "lead_architect",
        "rationale": "Grammar coverage for dynamic route expressions verified",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": digest_live,
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        evidence_acknowledgments=[ack_http],
    )

    val = validate_candidate_baseline(db=seeded_db, workspace_id=ws_id, candidate_id=cand["candidate_id"])
    assert val["can_promote"] is True
    assert val["gating_status"] == "PASSED"
    assert len(val["gating_reasons"]) == 0


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_h2_5_d3_6_exact_composite_acknowledgment_coverage(mock_audit_drift, seeded_db):
    """Positive: Exact COMPOSITE acknowledgment covers all COMPOSITE unverified findings."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495"
    _, comp_findings = _make_sample_unverified_findings(ws_id)

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {
            "HTTP": {"execution_status": "SUCCESS", "completeness": "COMPLETE", "evidence_hash": "hash-http"},
            "DATABASE": {"execution_status": "SUCCESS", "completeness": "COMPLETE", "evidence_hash": "hash-db"},
            "ENVIRONMENT": {"execution_status": "SUCCESS", "completeness": "COMPLETE", "evidence_hash": "hash-env"},
        },
        "governance_status": {"contract_status": "NORMAL", "audit_completeness": "COMPLETE", "has_unverified_findings": True},
        "total_findings_count": len(comp_findings),
        "findings": comp_findings,
    }

    comp_tuples = [{"finding_urn": f["finding_urn"], "severity": f["severity"], "confidence": f["confidence"]} for f in comp_findings]
    comp_urn_digest = compute_urn_set_digest(comp_tuples)

    ack_comp = {
        "record_id": "ack-comp-01",
        "domain": "COMPOSITE",
        "limitation_category": "DYNAMIC_OR_AMBIGUOUS_SQL_AST",
        "classification_code": "UNRESOLVED_DATABASE_DEPENDENCY_RISK",
        "matched_findings_count": len(comp_findings),
        "urn_set_digest": comp_urn_digest,
        "acknowledged_by": "db_lead",
        "rationale": "Dynamic table variable queries reviewed against schema",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": digest_live,
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        evidence_acknowledgments=[ack_comp],
    )

    val = validate_candidate_baseline(db=seeded_db, workspace_id=ws_id, candidate_id=cand["candidate_id"])
    assert val["can_promote"] is True
    assert val["gating_status"] == "PASSED"
    assert len(val["gating_reasons"]) == 0


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_h2_5_d3_6_both_acknowledgments_together_pass(mock_audit_drift, seeded_db):
    """Positive: Both HTTP and COMPOSITE acknowledgments together pass gating and promote."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495"
    http_findings, comp_findings = _make_sample_unverified_findings(ws_id)
    all_findings = http_findings + comp_findings

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {
            "HTTP": {"execution_status": "PARTIAL_SUCCESS", "completeness": "PARTIAL_DYNAMIC", "evidence_hash": "hash-http"},
            "DATABASE": {"execution_status": "SUCCESS", "completeness": "COMPLETE", "evidence_hash": "hash-db"},
            "ENVIRONMENT": {"execution_status": "SUCCESS", "completeness": "COMPLETE", "evidence_hash": "hash-env"},
        },
        "governance_status": {"contract_status": "NORMAL", "audit_completeness": "PARTIAL", "has_unverified_findings": True},
        "total_findings_count": len(all_findings),
        "findings": all_findings,
    }

    http_tuples = [{"finding_urn": f["finding_urn"], "severity": f["severity"], "confidence": f["confidence"]} for f in http_findings]
    comp_tuples = [{"finding_urn": f["finding_urn"], "severity": f["severity"], "confidence": f["confidence"]} for f in comp_findings]

    ack_http = {
        "record_id": "ack-http-01",
        "domain": "HTTP",
        "limitation_category": "AST_GRAMMAR_COVERAGE",
        "classification_code": "UNVERIFIED_EXPRESSION",
        "matched_findings_count": len(http_findings),
        "urn_set_digest": compute_urn_set_digest(http_tuples),
        "acknowledged_by": "lead_architect",
        "rationale": "HTTP route grammar coverage approved",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": digest_live,
    }

    ack_comp = {
        "record_id": "ack-comp-01",
        "domain": "COMPOSITE",
        "limitation_category": "DYNAMIC_OR_AMBIGUOUS_SQL_AST",
        "classification_code": "UNRESOLVED_DATABASE_DEPENDENCY_RISK",
        "matched_findings_count": len(comp_findings),
        "urn_set_digest": compute_urn_set_digest(comp_tuples),
        "acknowledged_by": "lead_architect",
        "rationale": "Dynamic SQL table variables verified manually",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": digest_live,
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        evidence_acknowledgments=[ack_http, ack_comp],
    )

    val = validate_candidate_baseline(db=seeded_db, workspace_id=ws_id, candidate_id=cand["candidate_id"])
    assert val["can_promote"] is True
    assert val["gating_status"] == "PASSED"
    assert len(val["gating_reasons"]) == 0

    prom = promote_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        candidate_id=cand["candidate_id"],
        expected_evidence_digest=digest_live,
    )
    assert prom["is_active"] is True
    assert prom["status"] == "VALIDATED"


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_h2_5_d3_6_duplicate_raw_findings_deduplicated_consistently(mock_audit_drift, seeded_db):
    """Positive: Duplicate raw findings sharing same finding_urn do not inflate unique count."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495"
    http_findings, _ = _make_sample_unverified_findings(ws_id)
    # Inject raw duplicate of http_findings[0]
    duplicate_raw = copy.deepcopy(http_findings[0])
    raw_findings = [http_findings[0], http_findings[1], duplicate_raw]

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {
            "HTTP": {"execution_status": "PARTIAL_SUCCESS", "completeness": "PARTIAL_DYNAMIC", "evidence_hash": "hash-http"},
        },
        "governance_status": {"contract_status": "NORMAL", "audit_completeness": "PARTIAL", "has_unverified_findings": True},
        "total_findings_count": len(raw_findings),
        "findings": raw_findings,
    }

    http_tuples = [{"finding_urn": f["finding_urn"], "severity": f["severity"], "confidence": f["confidence"]} for f in http_findings]
    unique_digest = compute_urn_set_digest(http_tuples)

    # Acknowledgment expects the 2 unique findings, NOT 3
    ack_http = {
        "record_id": "ack-http-dedup",
        "domain": "HTTP",
        "limitation_category": "AST_GRAMMAR_COVERAGE",
        "classification_code": "UNVERIFIED_EXPRESSION",
        "matched_findings_count": 2,
        "urn_set_digest": unique_digest,
        "acknowledged_by": "operator",
        "rationale": "Deduplicated unique findings acknowledged",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": digest_live,
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        evidence_acknowledgments=[ack_http],
    )

    val = validate_candidate_baseline(db=seeded_db, workspace_id=ws_id, candidate_id=cand["candidate_id"])
    assert val["can_promote"] is True
    assert val["gating_status"] == "PASSED"


def test_h2_5_d3_6_historical_payload_without_composite_scope_remains_readable(seeded_db):
    """Positive: Historical baseline payload with minimal acknowledgments and no new fields parses cleanly."""
    historical_raw_ack = {
        "record_id": "ack-hist-001",
        "domain": "HTTP",
        "limitation_category": "PARTIAL_DYNAMIC_AST",
        "acknowledged_by": "lead_architect",
        "rationale": "Legacy historical acknowledgment",
        "acknowledged_at": "2026-11-18T02:15:00.000000Z",
        "evidence_digest_bound": "8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88",
    }
    # Validate with EvidenceAcknowledgmentSchema
    ack_obj = EvidenceAcknowledgmentSchema(**historical_raw_ack)
    assert ack_obj.domain == "HTTP"
    assert ack_obj.classification_code is None
    assert ack_obj.matched_findings_count is None
    assert ack_obj.urn_set_digest is None
    assert ack_obj.expires_at is None


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_h2_5_d3_6_http_only_while_composite_exists_blocked(mock_audit_drift, seeded_db):
    """Negative: Acknowledging HTTP only while COMPOSITE findings exist blocks promotion."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495"
    http_findings, comp_findings = _make_sample_unverified_findings(ws_id)
    all_findings = http_findings + comp_findings

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {"HTTP": {"execution_status": "SUCCESS"}},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": len(all_findings),
        "findings": all_findings,
    }

    http_tuples = [{"finding_urn": f["finding_urn"], "severity": f["severity"], "confidence": f["confidence"]} for f in http_findings]
    ack_http = {
        "record_id": "ack-http-only",
        "domain": "HTTP",
        "limitation_category": "AST_GRAMMAR_COVERAGE",
        "classification_code": "UNVERIFIED_EXPRESSION",
        "matched_findings_count": len(http_findings),
        "urn_set_digest": compute_urn_set_digest(http_tuples),
        "acknowledged_by": "operator",
        "rationale": "Only HTTP acknowledged",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": digest_live,
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        evidence_acknowledgments=[ack_http],
    )

    val = validate_candidate_baseline(db=seeded_db, workspace_id=ws_id, candidate_id=cand["candidate_id"])
    assert val["can_promote"] is False
    assert val["gating_status"] == "BLOCKED"
    assert any("Missing required evidence acknowledgment for domain 'COMPOSITE'" in r for r in val["gating_reasons"])


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_h2_5_d3_6_composite_only_while_http_exists_blocked(mock_audit_drift, seeded_db):
    """Negative: Acknowledging COMPOSITE only while HTTP findings exist blocks promotion."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495"
    http_findings, comp_findings = _make_sample_unverified_findings(ws_id)
    all_findings = http_findings + comp_findings

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {"HTTP": {"execution_status": "SUCCESS"}},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": len(all_findings),
        "findings": all_findings,
    }

    comp_tuples = [{"finding_urn": f["finding_urn"], "severity": f["severity"], "confidence": f["confidence"]} for f in comp_findings]
    ack_comp = {
        "record_id": "ack-comp-only",
        "domain": "COMPOSITE",
        "limitation_category": "DYNAMIC_OR_AMBIGUOUS_SQL_AST",
        "classification_code": "UNRESOLVED_DATABASE_DEPENDENCY_RISK",
        "matched_findings_count": len(comp_findings),
        "urn_set_digest": compute_urn_set_digest(comp_tuples),
        "acknowledged_by": "operator",
        "rationale": "Only COMPOSITE acknowledged",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": digest_live,
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        evidence_acknowledgments=[ack_comp],
    )

    val = validate_candidate_baseline(db=seeded_db, workspace_id=ws_id, candidate_id=cand["candidate_id"])
    assert val["can_promote"] is False
    assert val["gating_status"] == "BLOCKED"
    assert any("Missing required evidence acknowledgment for domain 'HTTP'" in r for r in val["gating_reasons"])


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_h2_5_d3_6_wrong_domain_blocked(mock_audit_drift, seeded_db):
    """Negative: Acknowledgment targeting wrong domain is rejected."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495"
    http_findings, _ = _make_sample_unverified_findings(ws_id)

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {"HTTP": {"execution_status": "SUCCESS"}},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": len(http_findings),
        "findings": http_findings,
    }

    ack_db = {
        "record_id": "ack-wrong-dom",
        "domain": "DATABASE",
        "limitation_category": "SCHEMA_INTROSPECTION_LIMITATION",
        "classification_code": "UNVERIFIED_EXPRESSION",
        "matched_findings_count": 2,
        "urn_set_digest": "0" * 64,
        "acknowledged_by": "operator",
        "rationale": "Wrong domain test",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": digest_live,
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        evidence_acknowledgments=[ack_db],
    )

    val = validate_candidate_baseline(db=seeded_db, workspace_id=ws_id, candidate_id=cand["candidate_id"])
    assert val["can_promote"] is False
    assert any("Missing required evidence acknowledgment for domain 'HTTP'" in r for r in val["gating_reasons"])
    assert any("covers unrelated or unneeded scope" in r for r in val["gating_reasons"])


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_h2_5_d3_6_wrong_classification_blocked(mock_audit_drift, seeded_db):
    """Negative: Acknowledgment specifying mismatched classification code is rejected."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495"
    http_findings, _ = _make_sample_unverified_findings(ws_id)

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {"HTTP": {"execution_status": "SUCCESS"}},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": len(http_findings),
        "findings": http_findings,
    }

    ack_bad_cls = {
        "record_id": "ack-bad-cls",
        "domain": "HTTP",
        "limitation_category": "AST_GRAMMAR_COVERAGE",
        "classification_code": "WRONG_CLASSIFICATION_CODE",
        "matched_findings_count": 2,
        "urn_set_digest": "0" * 64,
        "acknowledged_by": "operator",
        "rationale": "Mismatched classification",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": digest_live,
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        evidence_acknowledgments=[ack_bad_cls],
    )

    val = validate_candidate_baseline(db=seeded_db, workspace_id=ws_id, candidate_id=cand["candidate_id"])
    assert val["can_promote"] is False
    assert any("invalid or mismatched classification code" in r for r in val["gating_reasons"])


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_h2_5_d3_6_wrong_urn_count_blocked(mock_audit_drift, seeded_db):
    """Negative: Acknowledgment specifying incorrect URN count is rejected."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495"
    http_findings, _ = _make_sample_unverified_findings(ws_id)

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {"HTTP": {"execution_status": "SUCCESS"}},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": len(http_findings),
        "findings": http_findings,
    }

    http_tuples = [{"finding_urn": f["finding_urn"], "severity": f["severity"], "confidence": f["confidence"]} for f in http_findings]
    ack_bad_count = {
        "record_id": "ack-bad-count",
        "domain": "HTTP",
        "limitation_category": "AST_GRAMMAR_COVERAGE",
        "classification_code": "UNVERIFIED_EXPRESSION",
        "matched_findings_count": 99,  # Live is 2
        "urn_set_digest": compute_urn_set_digest(http_tuples),
        "acknowledged_by": "operator",
        "rationale": "Wrong count test",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": digest_live,
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        evidence_acknowledgments=[ack_bad_count],
    )

    val = validate_candidate_baseline(db=seeded_db, workspace_id=ws_id, candidate_id=cand["candidate_id"])
    assert val["can_promote"] is False
    assert any("matched_findings_count mismatch" in r for r in val["gating_reasons"])


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_h2_5_d3_6_wrong_urn_digest_blocked(mock_audit_drift, seeded_db):
    """Negative: Acknowledgment specifying incorrect URN-set digest is rejected."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495"
    http_findings, _ = _make_sample_unverified_findings(ws_id)

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {"HTTP": {"execution_status": "SUCCESS"}},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": len(http_findings),
        "findings": http_findings,
    }

    ack_bad_digest = {
        "record_id": "ack-bad-digest",
        "domain": "HTTP",
        "limitation_category": "AST_GRAMMAR_COVERAGE",
        "classification_code": "UNVERIFIED_EXPRESSION",
        "matched_findings_count": 2,
        "urn_set_digest": "a" * 64,  # Live digest doesn't match
        "acknowledged_by": "operator",
        "rationale": "Wrong digest test",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": digest_live,
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        evidence_acknowledgments=[ack_bad_digest],
    )

    val = validate_candidate_baseline(db=seeded_db, workspace_id=ws_id, candidate_id=cand["candidate_id"])
    assert val["can_promote"] is False
    assert any("URN set digest mismatch" in r for r in val["gating_reasons"])


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_h2_5_d3_6_stale_evidence_digest_blocked(mock_audit_drift, seeded_db):
    """Negative: Acknowledgment bound to outdated live evidence digest is rejected."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495"
    http_findings, _ = _make_sample_unverified_findings(ws_id)

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {"HTTP": {"execution_status": "SUCCESS"}},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": len(http_findings),
        "findings": http_findings,
    }

    http_tuples = [{"finding_urn": f["finding_urn"], "severity": f["severity"], "confidence": f["confidence"]} for f in http_findings]
    ack_stale = {
        "record_id": "ack-stale-d1",
        "domain": "HTTP",
        "limitation_category": "AST_GRAMMAR_COVERAGE",
        "classification_code": "UNVERIFIED_EXPRESSION",
        "matched_findings_count": 2,
        "urn_set_digest": compute_urn_set_digest(http_tuples),
        "acknowledged_by": "operator",
        "rationale": "Stale digest test",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": "stale_live_digest_value_123456",
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        evidence_acknowledgments=[ack_stale],
    )

    val = validate_candidate_baseline(db=seeded_db, workspace_id=ws_id, candidate_id=cand["candidate_id"])
    assert val["can_promote"] is False
    assert any("bound digest does not match live evidence digest" in r for r in val["gating_reasons"])


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_h2_5_d3_6_missing_acknowledgment_blocked(mock_audit_drift, seeded_db):
    """Negative: Unverified findings present without acknowledgment blocks candidate."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495"
    http_findings, _ = _make_sample_unverified_findings(ws_id)

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {"HTTP": {"execution_status": "SUCCESS"}},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": len(http_findings),
        "findings": http_findings,
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        evidence_acknowledgments=[],  # Missing
    )

    val = validate_candidate_baseline(db=seeded_db, workspace_id=ws_id, candidate_id=cand["candidate_id"])
    assert val["can_promote"] is False
    assert any("Missing required evidence acknowledgment for domain 'HTTP'" in r for r in val["gating_reasons"])


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_h2_5_d3_6_duplicate_acknowledgment_same_scope_blocked(mock_audit_drift, seeded_db):
    """Negative: Duplicate acknowledgments for the same scope are rejected."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495"
    http_findings, _ = _make_sample_unverified_findings(ws_id)

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {"HTTP": {"execution_status": "SUCCESS"}},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": len(http_findings),
        "findings": http_findings,
    }

    http_tuples = [{"finding_urn": f["finding_urn"], "severity": f["severity"], "confidence": f["confidence"]} for f in http_findings]
    ack1 = {
        "record_id": "ack-http-01",
        "domain": "HTTP",
        "limitation_category": "AST_GRAMMAR_COVERAGE",
        "classification_code": "UNVERIFIED_EXPRESSION",
        "matched_findings_count": 2,
        "urn_set_digest": compute_urn_set_digest(http_tuples),
        "acknowledged_by": "operator",
        "rationale": "Primary ack",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": digest_live,
    }
    ack2 = {
        "record_id": "ack-http-02",
        "domain": "HTTP",
        "limitation_category": "AST_GRAMMAR_COVERAGE",
        "classification_code": "UNVERIFIED_EXPRESSION",
        "matched_findings_count": 2,
        "urn_set_digest": compute_urn_set_digest(http_tuples),
        "acknowledged_by": "operator",
        "rationale": "Duplicate ack for same scope",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": digest_live,
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        evidence_acknowledgments=[ack1, ack2],
    )

    val = validate_candidate_baseline(db=seeded_db, workspace_id=ws_id, candidate_id=cand["candidate_id"])
    assert val["can_promote"] is False
    assert any("Multiple duplicate or conflicting evidence acknowledgments" in r for r in val["gating_reasons"])


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_h2_5_d3_6_overlapping_or_conflicting_scope_blocked(mock_audit_drift, seeded_db):
    """Negative: Duplicate record_id across acknowledgments is rejected."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495"
    http_findings, _ = _make_sample_unverified_findings(ws_id)

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {"HTTP": {"execution_status": "SUCCESS"}},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": len(http_findings),
        "findings": http_findings,
    }

    ack1 = {
        "record_id": "ack-same-id",
        "domain": "HTTP",
        "limitation_category": "AST_GRAMMAR_COVERAGE",
        "classification_code": "UNVERIFIED_EXPRESSION",
        "matched_findings_count": 2,
        "urn_set_digest": "0" * 64,
        "acknowledged_by": "operator",
        "rationale": "First ack",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": digest_live,
    }
    ack2 = {
        "record_id": "ack-same-id",  # Duplicate record_id
        "domain": "HTTP",
        "limitation_category": "AST_GRAMMAR_COVERAGE",
        "classification_code": "UNVERIFIED_EXPRESSION",
        "matched_findings_count": 2,
        "urn_set_digest": "0" * 64,
        "acknowledged_by": "operator",
        "rationale": "Second ack with same record_id",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": digest_live,
    }

    # CCBH-1 structural validator rejects duplicate record_id at creation or hashing
    with pytest.raises(Exception):
        create_candidate_baseline(
            db=seeded_db,
            workspace_id=ws_id,
            actor="operator_1",
            anchor_resource_id=anchor_id,
            evidence_acknowledgments=[ack1, ack2],
        )


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_h2_5_d3_6_expired_acknowledgment_blocked(mock_audit_drift, seeded_db):
    """Negative: Acknowledgment with expires_at in the past is rejected."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495"
    http_findings, _ = _make_sample_unverified_findings(ws_id)

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {"HTTP": {"execution_status": "SUCCESS"}},
        "governance_status": {"contract_status": "NORMAL"},
        "total_findings_count": len(http_findings),
        "findings": http_findings,
    }

    http_tuples = [{"finding_urn": f["finding_urn"], "severity": f["severity"], "confidence": f["confidence"]} for f in http_findings]
    ack_expired = {
        "record_id": "ack-expired-01",
        "domain": "HTTP",
        "limitation_category": "AST_GRAMMAR_COVERAGE",
        "classification_code": "UNVERIFIED_EXPRESSION",
        "matched_findings_count": 2,
        "urn_set_digest": compute_urn_set_digest(http_tuples),
        "acknowledged_by": "operator",
        "rationale": "Expired ack test",
        "acknowledged_at": "2020-01-01T00:00:00Z",
        "expires_at": "2020-01-02T00:00:00Z",  # Expired
        "evidence_digest_bound": digest_live,
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        evidence_acknowledgments=[ack_expired],
    )

    val = validate_candidate_baseline(db=seeded_db, workspace_id=ws_id, candidate_id=cand["candidate_id"])
    assert val["can_promote"] is False
    assert any("has expired at" in r for r in val["gating_reasons"])


def test_h2_5_d3_6_missing_rationale_or_actor_blocked():
    """Negative: Blank or whitespace-only actor or rationale fails schema validation."""
    with pytest.raises(ValidationError, match="acknowledged_by cannot be empty"):
        EvidenceAcknowledgmentSchema(
            record_id="ack-blank-actor",
            domain="HTTP",
            limitation_category="AST_GRAMMAR_COVERAGE",
            acknowledged_by="   ",
            rationale="Valid rationale",
            acknowledged_at="2026-11-30T00:00:00Z",
            evidence_digest_bound="6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495",
        )

    with pytest.raises(ValidationError, match="rationale cannot be empty"):
        EvidenceAcknowledgmentSchema(
            record_id="ack-blank-rat",
            domain="HTTP",
            limitation_category="AST_GRAMMAR_COVERAGE",
            acknowledged_by="operator",
            rationale="",
            acknowledged_at="2026-11-30T00:00:00Z",
            evidence_digest_bound="6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495",
        )


def test_h2_5_d3_6_unsupported_limitation_category_blocked():
    """Negative: Limitation category invalid for domain fails schema validation."""
    with pytest.raises(ValidationError, match="Limitation category 'INACCESSIBLE_SECRET_STORE' is invalid for domain 'HTTP'"):
        EvidenceAcknowledgmentSchema(
            record_id="ack-bad-cat",
            domain="HTTP",
            limitation_category="INACCESSIBLE_SECRET_STORE",  # Belongs to ENVIRONMENT
            acknowledged_by="operator",
            rationale="Invalid category",
            acknowledged_at="2026-11-30T00:00:00Z",
            evidence_digest_bound="6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495",
        )


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_h2_5_d3_6_degraded_extractor_blocked(mock_audit_drift, seeded_db):
    """Negative: DEGRADED extractor status blocks promotion regardless of acknowledgments."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495"
    http_findings, _ = _make_sample_unverified_findings(ws_id)

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {
            "HTTP": {"execution_status": "DEGRADED", "evidence_hash": "hash-http"},
            "DATABASE": {"execution_status": "SUCCESS", "evidence_hash": "hash-db"},
        },
        "governance_status": {"contract_status": "DEGRADED"},
        "total_findings_count": len(http_findings),
        "findings": http_findings,
    }

    http_tuples = [{"finding_urn": f["finding_urn"], "severity": f["severity"], "confidence": f["confidence"]} for f in http_findings]
    ack_http = {
        "record_id": "ack-http-degraded",
        "domain": "HTTP",
        "limitation_category": "AST_GRAMMAR_COVERAGE",
        "classification_code": "UNVERIFIED_EXPRESSION",
        "matched_findings_count": 2,
        "urn_set_digest": compute_urn_set_digest(http_tuples),
        "acknowledged_by": "operator",
        "rationale": "Valid ack but extractor degraded",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": digest_live,
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        evidence_acknowledgments=[ack_http],
    )

    val = validate_candidate_baseline(db=seeded_db, workspace_id=ws_id, candidate_id=cand["candidate_id"])
    assert val["can_promote"] is False
    assert any("Extractor 'HTTP' execution status is DEGRADED" in r for r in val["gating_reasons"])


@patch("app.domains.governance.baseline_service.audit_workspace_unified_drift")
def test_h2_5_d3_6_partial_caused_by_non_ast_limitation_blocked(mock_audit_drift, seeded_db):
    """Negative: PARTIAL_SUCCESS caused by non-AST limitation (e.g. TIMED_OUT) blocks promotion."""
    ws_id = "ws-test-001"
    anchor_id = "res-anchor-gateway"
    digest_live = "6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495"
    http_findings, _ = _make_sample_unverified_findings(ws_id)

    mock_audit_drift.return_value = {
        "unified_evidence_digest": digest_live,
        "extractor_execution": {
            "HTTP": {"execution_status": "PARTIAL_SUCCESS", "completeness": "TIMEOUT_FAILURE", "evidence_hash": "hash-http"},
        },
        "governance_status": {"contract_status": "NORMAL", "audit_completeness": "PARTIAL", "has_unverified_findings": True},
        "total_findings_count": len(http_findings),
        "findings": http_findings,
    }

    http_tuples = [{"finding_urn": f["finding_urn"], "severity": f["severity"], "confidence": f["confidence"]} for f in http_findings]
    ack_http = {
        "record_id": "ack-http-non-ast",
        "domain": "HTTP",
        "limitation_category": "AST_GRAMMAR_COVERAGE",
        "classification_code": "UNVERIFIED_EXPRESSION",
        "matched_findings_count": 2,
        "urn_set_digest": compute_urn_set_digest(http_tuples),
        "acknowledged_by": "operator",
        "rationale": "Non-AST partiality test",
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "evidence_digest_bound": digest_live,
    }

    cand = create_candidate_baseline(
        db=seeded_db,
        workspace_id=ws_id,
        actor="operator_1",
        anchor_resource_id=anchor_id,
        evidence_acknowledgments=[ack_http],
    )

    val = validate_candidate_baseline(db=seeded_db, workspace_id=ws_id, candidate_id=cand["candidate_id"])
    assert val["can_promote"] is False
    assert any("not solely attributable to AST grammar limitation" in r for r in val["gating_reasons"])


def test_h2_5_d3_6_composite_sql_ast_uncertainty_incorrectly_represented_as_http_ast():
    """Negative: Attempting to cover COMPOSITE uncertainty with HTTP limitation category fails schema validation."""
    with pytest.raises(ValidationError, match="Limitation category 'AST_GRAMMAR_COVERAGE' is invalid for domain 'COMPOSITE'"):
        EvidenceAcknowledgmentSchema(
            record_id="ack-bad-comp",
            domain="COMPOSITE",
            limitation_category="AST_GRAMMAR_COVERAGE",  # HTTP-only category
            classification_code="UNRESOLVED_DATABASE_DEPENDENCY_RISK",
            matched_findings_count=96,
            urn_set_digest="2671f5f618942eebea3d5b9c98485957ee9c951d9b0957f7f3ff7dfb98482a12",
            acknowledged_by="operator",
            rationale="Cross-domain AST misclassification",
            acknowledged_at="2026-11-30T00:00:00Z",
            evidence_digest_bound="6c9afeeeff86bb8abd79d96b29a36715ba9ec863fd720498e40912af20172495",
        )





