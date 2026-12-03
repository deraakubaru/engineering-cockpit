"""
Phase H2.5-D.3 Stage C: Atomic Legacy-to-Modern Baseline Transition Verification Suite.
Validates:
1. Canonical Challenge Framing (COCKPIT_TRANSITION_V1, UTF-8 lengths, colon delimiters, substitution resistance).
2. Decoupled Candidate Gating (_evaluate_candidate_gating_rules).
3. Atomic Transition Dual State Mutation (1-to-1 active cardinality, null supersession, 4 audit records).
4. Status Inquiry Contract (COMMITTED, NOT_COMMITTED, INDETERMINATE, INTEGRITY_ERROR, read-only).
5. Authorization Matrix (Dual permissions: baseline:legacy:decommission AND baseline:promote).
6. Strict Database Isolation (sqlite:///:memory: only; persistent DB untouched).
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone, timedelta
import hashlib
import json
import pytest
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.db.session import get_db
from app.api.v1.router import (
    get_current_user,
    PERMISSION_BASELINE_PROMOTE,
    PERMISSION_BASELINE_LEGACY_DECOMMISSION,
    PERMISSION_BASELINE_CANDIDATE_CREATE,
    ROLE_PERMISSIONS_CATALOG,
)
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
from app.domains.governance.canonical_hasher import compute_ccbh1_snapshot_hash
from app.domains.governance.baseline_service import (
    compute_transition_target_digest,
    _evaluate_candidate_gating_rules,
    create_candidate_baseline,
    issue_legacy_to_modern_transition_challenge,
    retire_legacy_and_promote_initial_baseline,
    get_transition_status,
    BaselineConflictError,
    BaselineGatingError,
    BaselineBusyError,
    _CHALLENGE_STORE_LOCK,
    _ACTIVE_CHALLENGES,
)


# ---------------------------------------------------------------------------
# Strict In-Memory Database Isolation Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def isolate_test_database_bindings(monkeypatch, test_db):
    """
    Ensure zero connection to persistent .cockpit_data/cockpit.sqlite3.
    Redirect all SessionLocal and session calls to an isolated in-memory SQLite engine.
    """
    bind_url = str(test_db.get_bind().url)
    assert "sqlite" in bind_url and (":memory:" in bind_url or "%3Amemory%3A" in bind_url or "test" in bind_url), (
        f"CRITICAL: Test attempted connection to non-isolated database: {bind_url}"
    )

    # Suppress bootstrap workspace creation and SingleWorkerLock during test app lifespan
    monkeypatch.setattr("app.core.config.settings.testing", True)
    monkeypatch.setattr("app.main.bootstrap_initial_workspace", lambda: None)

    # Redirect SessionLocal factories
    in_memory_session_factory = sessionmaker(
        bind=test_db.get_bind(),
        autoflush=False,
        autocommit=False,
        future=True,
    )
    monkeypatch.setattr("app.db.session.SessionLocal", in_memory_session_factory)
    monkeypatch.setattr("app.domains.governance.baseline_service.SessionLocal", in_memory_session_factory)

    # Clear challenge store
    with _CHALLENGE_STORE_LOCK:
        _ACTIVE_CHALLENGES.clear()
    yield
    with _CHALLENGE_STORE_LOCK:
        _ACTIVE_CHALLENGES.clear()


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


@pytest.fixture(autouse=True)
def mock_drift_audit(monkeypatch):
    """Autouse fixture returning clean mock live evidence matching candidate."""
    mock_rep = {
        "unified_evidence_digest": "evidence_digest_hex",
        "extractor_execution": {
            "HTTP": {"execution_status": "SUCCESS", "evidence_hash": "hash_http"},
            "DATABASE": {"execution_status": "SUCCESS", "evidence_hash": "hash_db"},
            "ENVIRONMENT": {"execution_status": "SUCCESS", "evidence_hash": "hash_env"},
        },
        "governance_status": {"contract_status": "NORMAL", "audit_completeness": "FULL"},
        "total_findings_count": 0,
        "findings": [],
    }
    monkeypatch.setattr(
        "app.domains.governance.baseline_service.audit_workspace_unified_drift",
        lambda db, workspace_id: copy.deepcopy(mock_rep),
    )
    return mock_rep


@pytest.fixture
def seeded_db(test_db):
    """
    Seed test workspace, anchor gateway, consumer repository,
    an active Legacy H1 baseline (Rev 2), and a modern CCBH-1 candidate baseline (Rev 3).
    """
    workspace_id = "ws-transition-001"
    anchor_id = "res-anchor-gateway-001"
    consumer_id = "res-consumer-repo-001"

    ws = Workspace(
        id=workspace_id,
        name="Anyar Transition Test Workspace",
        slug="anyar-transition-test",
        description="Workspace for H2.5-D.3 Stage C transition testing",
    )
    test_db.add(ws)

    anchor = Resource(
        id=anchor_id,
        canonical_name="local-sandbox-gateway (:8090)",
        resource_type="GATEWAY",
        fingerprint="fp-gateway-transition-001",
        registry_status="REGISTERED",
    )
    test_db.add(anchor)

    consumer = Resource(
        id=consumer_id,
        canonical_name="anyar-retail-daily-app",
        resource_type="REPOSITORY",
        fingerprint="fp-repo-transition-001",
        registry_status="REGISTERED",
    )
    test_db.add(consumer)
    test_db.flush()

    # Link resources to workspace
    test_db.add(WorkspaceResource(id="wr-anchor", workspace_id=workspace_id, resource_id=anchor_id))
    test_db.add(WorkspaceResource(id="wr-consumer", workspace_id=workspace_id, resource_id=consumer_id))

    # Relational dependency: consumer depends on anchor
    test_db.add(
        ResourceRelationship(
            id="rel-consumer-anchor",
            source_resource_id=consumer_id,
            target_resource_id=anchor_id,
            relationship_type="DEPENDS_ON",
        )
    )
    test_db.flush()

    # 1. Seed Active Legacy H1 Baseline (Revision 2)
    legacy_hash = "452fe81861053efc1e13a072049e29a99f1fa68c28ae2361fc37ef5805562085"
    legacy_payload = {
        "status": "VALIDATED",
        "snapshot_hash": legacy_hash,
        "summary": {"total_registered_consumers": 1},
    }
    legacy_config = ResourceConfig(
        id="cfg-legacy-rev2",
        resource_id=anchor_id,
        workspace_id=workspace_id,
        revision_number=2,
        config_payload=legacy_payload,
        is_active=True,
        change_reason="Legacy H1 baseline",
    )
    test_db.add(legacy_config)
    test_db.commit()

    # 2. Seed Modern CCBH-1 Candidate Baseline (Revision 3) using create_candidate_baseline
    candidate_dict = create_candidate_baseline(
        db=test_db,
        workspace_id=workspace_id,
        actor="test-operator",
        anchor_resource_id=anchor_id,
        note="Candidate modern CCBH-1 baseline",
    )

    return {
        "workspace_id": workspace_id,
        "anchor_id": anchor_id,
        "consumer_id": consumer_id,
        "legacy_id": legacy_config.id,
        "legacy_revision": 2,
        "legacy_hash": legacy_hash,
        "candidate_id": candidate_dict["candidate_id"],
        "candidate_revision": candidate_dict["revision_number"],
        "candidate_hash": candidate_dict["snapshot_hash"],
        "evidence_digest": candidate_dict["config_payload"]["unified_evidence_digest"],
    }


@pytest.fixture
def client(test_db):
    """TestClient overriding get_db to isolated in-memory session."""
    def _override_get_db():
        yield test_db

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Category 1: Canonical Challenge Framing Tests
# ---------------------------------------------------------------------------

class TestCanonicalChallengeFraming:
    def test_canonical_framing_exact_format(self):
        ws = "ws-001"
        anc = "anc-001"
        act = "test-operator"
        leg_id = "cfg-legacy-001"
        leg_rev = 2
        leg_hash = "legacy_hash_hex"
        cand_id = "cfg-cand-001"
        cand_rev = 3
        cand_hash = "cand_hash_hex"
        ev_dig = "evidence_digest_hex"
        nonce = "a" * 32
        issued_at = "2026-11-30T00:00:00.000000Z"

        digest = compute_transition_target_digest(
            workspace_id=ws,
            anchor_resource_id=anc,
            actor=act,
            legacy_config_id=leg_id,
            legacy_revision_number=leg_rev,
            legacy_snapshot_hash=leg_hash,
            candidate_id=cand_id,
            candidate_revision_number=cand_rev,
            candidate_snapshot_hash=cand_hash,
            expected_evidence_digest=ev_dig,
            challenge_nonce=nonce,
            issued_at_iso=issued_at,
        )

        expected_preimage = (
            f"COCKPIT_TRANSITION_V1:"
            f"{len(ws.encode('utf-8'))}:{ws}:"
            f"{len(anc.encode('utf-8'))}:{anc}:"
            f"{len(act.encode('utf-8'))}:{act}:"
            f"{len(leg_id.encode('utf-8'))}:{leg_id}:"
            f"{leg_rev}:{leg_hash}:"
            f"{len(cand_id.encode('utf-8'))}:{cand_id}:"
            f"{cand_rev}:{cand_hash}:"
            f"{len(ev_dig.encode('utf-8'))}:{ev_dig}:"
            f"{nonce}:{issued_at}"
        )
        expected_digest = hashlib.sha256(expected_preimage.encode("utf-8")).hexdigest()

        assert digest == expected_digest
        assert len(digest) == 64

    def test_canonical_framing_substitution_defense(self):
        base_args = {
            "workspace_id": "ws-001",
            "anchor_resource_id": "anc-001",
            "actor": "operator-alice",
            "legacy_config_id": "cfg-leg-2",
            "legacy_revision_number": 2,
            "legacy_snapshot_hash": "leg_hash",
            "candidate_id": "cfg-cand-3",
            "candidate_revision_number": 3,
            "candidate_snapshot_hash": "cand_hash",
            "expected_evidence_digest": "evidence_digest",
            "challenge_nonce": "0" * 32,
            "issued_at_iso": "2026-11-30T00:00:00.000000Z",
        }
        baseline_digest = compute_transition_target_digest(**base_args)

        # Vary each field independently; verify digest changes
        for key in base_args.keys():
            tampered = copy.deepcopy(base_args)
            if isinstance(tampered[key], int):
                tampered[key] += 1
            else:
                tampered[key] = tampered[key] + "_modified"
            tampered_digest = compute_transition_target_digest(**tampered)
            assert tampered_digest != baseline_digest, f"Digest failed to change when tampering {key}"

    def test_canonical_framing_multibyte_utf8_length(self):
        """Ensure byte length is used rather than character count."""
        multibyte_actor = "operator-✓-★"  # 12 chars, but 16 UTF-8 bytes
        args = {
            "workspace_id": "ws-001",
            "anchor_resource_id": "anc-001",
            "actor": multibyte_actor,
            "legacy_config_id": "cfg-leg-2",
            "legacy_revision_number": 2,
            "legacy_snapshot_hash": "leg_hash",
            "candidate_id": "cfg-cand-3",
            "candidate_revision_number": 3,
            "candidate_snapshot_hash": "cand_hash",
            "expected_evidence_digest": "evidence_digest",
            "challenge_nonce": "0" * 32,
            "issued_at_iso": "2026-11-30T00:00:00.000000Z",
        }
        digest = compute_transition_target_digest(**args)
        expected_len = len(multibyte_actor.encode("utf-8"))
        assert expected_len == 16
        assert len(multibyte_actor) == 12

        expected_preimage = (
            f"COCKPIT_TRANSITION_V1:6:ws-001:7:anc-001:{expected_len}:{multibyte_actor}:"
            f"9:cfg-leg-2:2:leg_hash:10:cfg-cand-3:3:cand_hash:15:evidence_digest:{'0'*32}:2026-11-30T00:00:00.000000Z"
        )
        assert digest == hashlib.sha256(expected_preimage.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Category 2: Decoupled Candidate Gating Tests
# ---------------------------------------------------------------------------

class TestDecoupledCandidateGating:
    def test_candidate_gating_passes_with_legacy_active_baseline(self, test_db, seeded_db):
        """Candidate gating passes cleanly despite active legacy baseline on anchor."""
        cand = test_db.query(ResourceConfig).filter(ResourceConfig.id == seeded_db["candidate_id"]).one()
        gating = _evaluate_candidate_gating_rules(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate=cand,
            expected_evidence_digest=seeded_db["evidence_digest"],
        )
        assert gating["can_promote"] is True
        assert len(gating["gating_reasons"]) == 0

    def test_candidate_gating_hash_mismatch_blocks(self, test_db, seeded_db):
        cand = test_db.query(ResourceConfig).filter(ResourceConfig.id == seeded_db["candidate_id"]).one()
        cand.config_payload = dict(cand.config_payload)
        cand.config_payload["snapshot_hash"] = "tampered_hash_value"

        gating = _evaluate_candidate_gating_rules(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate=cand,
            expected_evidence_digest=seeded_db["evidence_digest"],
        )
        assert gating["can_promote"] is False
        assert any("snapshot hash failed" in r.lower() for r in gating["gating_reasons"])

    def test_candidate_gating_critical_findings_blocks(self, monkeypatch, test_db, seeded_db):
        def mock_critical(db, ws_id):
            return {
                "unified_evidence_digest": seeded_db["evidence_digest"],
                "extractor_execution": {
                    "HTTP": {"execution_status": "SUCCESS"},
                    "DATABASE": {"execution_status": "SUCCESS"},
                    "ENVIRONMENT": {"execution_status": "SUCCESS"},
                },
                "governance_status": {"contract_status": "NORMAL", "audit_completeness": "FULL"},
                "findings": [{"finding_urn": "urn:crit:1", "severity": "CRITICAL", "confidence": "CONFIRMED"}],
            }
        monkeypatch.setattr("app.domains.governance.baseline_service.audit_workspace_unified_drift", mock_critical)

        cand = test_db.query(ResourceConfig).filter(ResourceConfig.id == seeded_db["candidate_id"]).one()
        gating = _evaluate_candidate_gating_rules(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate=cand,
            expected_evidence_digest=seeded_db["evidence_digest"],
        )
        assert gating["can_promote"] is False
        assert any("critical" in r.lower() for r in gating["gating_reasons"])

    def test_candidate_gating_expired_acceptance_blocks(self, test_db, seeded_db):
        from app.domains.governance.canonical_hasher import compute_urn_set_digest
        cand = test_db.query(ResourceConfig).filter(ResourceConfig.id == seeded_db["candidate_id"]).one()
        now = datetime.now(timezone.utc)
        cand_payload = copy.deepcopy(cand.config_payload)
        covered = [{"finding_urn": "urn:cockpit:drift:http:high:1", "severity": "HIGH", "confidence": "CONFIRMED"}]
        urn_digest = compute_urn_set_digest(covered)
        cand_payload["drift_acceptance_records"] = [
            {
                "record_id": "acc_expired_01",
                "scope_type": "RESOURCE",
                "scope_identifier": seeded_db["anchor_id"],
                "accepted_by": "test-operator",
                "rationale": "Temporary acceptance test",
                "accepted_at": (now - timedelta(days=1)).isoformat(),
                "expires_at": (now - timedelta(minutes=5)).isoformat(),
                "evidence_digest_bound": seeded_db["evidence_digest"],
                "covered_findings": covered,
                "matched_findings_count": 1,
                "urn_set_digest": urn_digest,
            }
        ]
        cand_payload["snapshot_hash"] = compute_ccbh1_snapshot_hash(cand_payload)
        cand.config_payload = cand_payload
        test_db.commit()

        gating = _evaluate_candidate_gating_rules(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate=cand,
            expected_evidence_digest=seeded_db["evidence_digest"],
        )
        assert gating["can_promote"] is False
        assert any("expired" in r.lower() for r in gating["gating_reasons"])


# ---------------------------------------------------------------------------
# Category 3: Challenge Issuance Tests
# ---------------------------------------------------------------------------

class TestChallengeIssuance:
    def test_issue_challenge_success(self, test_db, seeded_db):
        res = issue_legacy_to_modern_transition_challenge(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate_id=seeded_db["candidate_id"],
            expected_evidence_digest=seeded_db["evidence_digest"],
            actor="test-operator",
        )
        assert "challenge_nonce" in res
        assert len(res["challenge_nonce"]) == 32
        assert "target_digest" in res
        assert len(res["target_digest"]) == 64
        assert res["legacy_revision_number"] == 2
        assert res["candidate_revision_number"] == 3
        assert "I CONFIRM PERMANENT DECOMMISSION OF LEGACY BASELINE REVISION 2" in res["required_statement"]

        with _CHALLENGE_STORE_LOCK:
            assert res["challenge_nonce"] in _ACTIVE_CHALLENGES

        # Verify 0 DB mutations
        legacy = test_db.query(ResourceConfig).filter(ResourceConfig.id == seeded_db["legacy_id"]).one()
        candidate = test_db.query(ResourceConfig).filter(ResourceConfig.id == seeded_db["candidate_id"]).one()
        assert legacy.is_active is True
        assert candidate.is_active is False

    def test_issue_challenge_fails_if_anchor_has_no_legacy(self, test_db, seeded_db):
        legacy = test_db.query(ResourceConfig).filter(ResourceConfig.id == seeded_db["legacy_id"]).one()
        # Mutate legacy config so it fails is_legacy_h1_baseline
        legacy.config_payload = {"schema_version": "CCBH-1", "config_type": "HARNESS_BASELINE"}
        test_db.commit()

        with pytest.raises(BaselineConflictError) as exc_info:
            issue_legacy_to_modern_transition_challenge(
                db=test_db,
                workspace_id=seeded_db["workspace_id"],
                candidate_id=seeded_db["candidate_id"],
                expected_evidence_digest=seeded_db["evidence_digest"],
                actor="test-operator",
            )
        assert "E_LEGACY_MIGRATION_TARGET_STALE" in exc_info.value.error_code

    def test_issue_challenge_fails_if_candidate_already_active(self, test_db, seeded_db):
        cand = test_db.query(ResourceConfig).filter(ResourceConfig.id == seeded_db["candidate_id"]).one()
        cand.config_payload = dict(cand.config_payload)
        cand.config_payload["status"] = "VALIDATED"
        cand.is_active = True
        test_db.commit()

        with pytest.raises(BaselineConflictError) as exc_info:
            issue_legacy_to_modern_transition_challenge(
                db=test_db,
                workspace_id=seeded_db["workspace_id"],
                candidate_id=seeded_db["candidate_id"],
                expected_evidence_digest=seeded_db["evidence_digest"],
                actor="test-operator",
            )
        assert "E_CANDIDATE_INVALID_STATE" in exc_info.value.error_code


# ---------------------------------------------------------------------------
# Category 4: Atomic Transition Execution Tests
# ---------------------------------------------------------------------------

class TestAtomicTransitionExecution:
    def test_atomic_transition_positive_execution(self, test_db, seeded_db):
        actor = "authorized-operator"
        challenge = issue_legacy_to_modern_transition_challenge(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate_id=seeded_db["candidate_id"],
            expected_evidence_digest=seeded_db["evidence_digest"],
            actor=actor,
        )

        confirm_res = retire_legacy_and_promote_initial_baseline(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate_id=seeded_db["candidate_id"],
            challenge_nonce=challenge["challenge_nonce"],
            target_digest=challenge["target_digest"],
            affirmation_statement=challenge["required_statement"],
            expected_evidence_digest=seeded_db["evidence_digest"],
            actor=actor,
            change_reason="Ratified Stage C legacy-to-modern transition",
        )

        assert confirm_res["status"] == "VALIDATED"
        assert confirm_res["is_active"] is True
        assert confirm_res["candidate_revision_number"] == 3
        assert confirm_res["legacy_revision_number"] == 2

        # 1. Verify Active Cardinality Invariant: Exactly 1 active baseline
        active_configs = (
            test_db.query(ResourceConfig)
            .filter(ResourceConfig.resource_id == seeded_db["anchor_id"], ResourceConfig.is_active == True)
            .all()
        )
        assert len(active_configs) == 1
        assert active_configs[0].id == seeded_db["candidate_id"]
        assert active_configs[0].revision_number == 3
        assert active_configs[0].config_payload["status"] == "VALIDATED"

        # 2. Verify Legacy row is permanently decommissioned
        legacy = test_db.query(ResourceConfig).filter(ResourceConfig.id == seeded_db["legacy_id"]).one()
        assert legacy.is_active is False
        assert legacy.config_payload["status"] == "DECOMMISSIONED"

        # 3. Verify exactly 4 audit/event records emitted
        decom_audits = (
            test_db.query(AuditLog)
            .filter(AuditLog.action_name == "HARNESS_BASELINE_DECOMMISSIONED")
            .all()
        )
        assert len(decom_audits) == 1
        assert decom_audits[0].sanitized_params["decommissioned_config_id"] == seeded_db["legacy_id"]
        assert decom_audits[0].sanitized_params["target_digest"] == challenge["target_digest"]

        decom_events = (
            test_db.query(HistoricalEvent)
            .filter(HistoricalEvent.event_type == "BASELINE_DECOMMISSIONED")
            .all()
        )
        assert len(decom_events) == 1
        assert decom_events[0].payload["decommissioned_config_id"] == seeded_db["legacy_id"]

        prom_audits = (
            test_db.query(AuditLog)
            .filter(AuditLog.action_name == "HARNESS_BASELINE_PROMOTED")
            .all()
        )
        assert len(prom_audits) == 1
        # Ratified Initial 8-Key Tuple: superseded keys MUST be None
        p_params = prom_audits[0].sanitized_params
        assert p_params["candidate_id"] == seeded_db["candidate_id"]
        assert p_params["revision_number"] == 3
        assert p_params["superseded_id"] is None
        assert p_params["superseded_revision"] is None

        prom_events = (
            test_db.query(HistoricalEvent)
            .filter(HistoricalEvent.event_type == "BASELINE_PROMOTED")
            .all()
        )
        assert len(prom_events) == 1
        assert prom_events[0].payload["superseded_revision"] is None

        # 4. Challenge nonce burned
        with _CHALLENGE_STORE_LOCK:
            assert challenge["challenge_nonce"] not in _ACTIVE_CHALLENGES

    def test_atomic_transition_rollback_on_statement_mismatch(self, test_db, seeded_db):
        actor = "operator-alice"
        challenge = issue_legacy_to_modern_transition_challenge(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate_id=seeded_db["candidate_id"],
            expected_evidence_digest=seeded_db["evidence_digest"],
            actor=actor,
        )

        with pytest.raises(BaselineConflictError) as exc_info:
            retire_legacy_and_promote_initial_baseline(
                db=test_db,
                workspace_id=seeded_db["workspace_id"],
                candidate_id=seeded_db["candidate_id"],
                challenge_nonce=challenge["challenge_nonce"],
                target_digest=challenge["target_digest"],
                affirmation_statement="Wrong affirmation statement text",
                expected_evidence_digest=seeded_db["evidence_digest"],
                actor=actor,
            )
        assert "E_LEGACY_MIGRATION_STATEMENT_INVALID" in exc_info.value.error_code

        # Legacy Rev 2 remains the sole active baseline
        legacy = test_db.query(ResourceConfig).filter(ResourceConfig.id == seeded_db["legacy_id"]).one()
        assert legacy.is_active is True
        candidate = test_db.query(ResourceConfig).filter(ResourceConfig.id == seeded_db["candidate_id"]).one()
        assert candidate.is_active is False

    def test_atomic_transition_rollback_on_actor_mismatch(self, test_db, seeded_db):
        challenge = issue_legacy_to_modern_transition_challenge(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate_id=seeded_db["candidate_id"],
            expected_evidence_digest=seeded_db["evidence_digest"],
            actor="operator-alice",
        )

        with pytest.raises(BaselineConflictError) as exc_info:
            retire_legacy_and_promote_initial_baseline(
                db=test_db,
                workspace_id=seeded_db["workspace_id"],
                candidate_id=seeded_db["candidate_id"],
                challenge_nonce=challenge["challenge_nonce"],
                target_digest=challenge["target_digest"],
                affirmation_statement=challenge["required_statement"],
                expected_evidence_digest=seeded_db["evidence_digest"],
                actor="operator-bob",
            )
        assert "E_LEGACY_MIGRATION_ACTOR_MISMATCH" in exc_info.value.error_code

    def test_atomic_transition_rollback_on_evidence_desynchronization(self, monkeypatch, test_db, seeded_db):
        actor = "operator-alice"
        challenge = issue_legacy_to_modern_transition_challenge(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate_id=seeded_db["candidate_id"],
            expected_evidence_digest=seeded_db["evidence_digest"],
            actor=actor,
        )

        call_count = 0
        original_digest = seeded_db["evidence_digest"]
        def mock_live_drift_desync(db, ws_id):
            nonlocal call_count
            call_count += 1
            if call_count <= 1:
                return {
                    "unified_evidence_digest": original_digest,
                    "extractor_execution": {"HTTP": {"execution_status": "SUCCESS"}},
                    "governance_status": {"contract_status": "NORMAL", "audit_completeness": "FULL"},
                    "findings": [],
                }
            return {
                "unified_evidence_digest": "desynchronized_mutated_digest_999",
                "extractor_execution": {"HTTP": {"execution_status": "SUCCESS"}},
                "governance_status": {"contract_status": "NORMAL", "audit_completeness": "FULL"},
                "findings": [],
            }

        monkeypatch.setattr("app.domains.governance.baseline_service.audit_workspace_unified_drift", mock_live_drift_desync)

        with pytest.raises(BaselineConflictError) as exc_info:
            retire_legacy_and_promote_initial_baseline(
                db=test_db,
                workspace_id=seeded_db["workspace_id"],
                candidate_id=seeded_db["candidate_id"],
                challenge_nonce=challenge["challenge_nonce"],
                target_digest=challenge["target_digest"],
                affirmation_statement=challenge["required_statement"],
                expected_evidence_digest=seeded_db["evidence_digest"],
                actor=actor,
            )
        assert "E_DIGEST_DESYNCHRONIZED" in exc_info.value.error_code

        with _CHALLENGE_STORE_LOCK:
            assert challenge["challenge_nonce"] not in _ACTIVE_CHALLENGES
        legacy = test_db.query(ResourceConfig).filter(ResourceConfig.id == seeded_db["legacy_id"]).one()
        assert legacy.is_active is True


# ---------------------------------------------------------------------------
# Category 5: Status Inquiry Contract Tests
# ---------------------------------------------------------------------------

class TestStatusInquiryContract:
    def test_status_inquiry_not_committed_before_transition(self, test_db, seeded_db):
        target_digest = compute_transition_target_digest(
            workspace_id=seeded_db["workspace_id"],
            anchor_resource_id=seeded_db["anchor_id"],
            actor="operator",
            legacy_config_id=seeded_db["legacy_id"],
            legacy_revision_number=2,
            legacy_snapshot_hash=seeded_db["legacy_hash"],
            candidate_id=seeded_db["candidate_id"],
            candidate_revision_number=3,
            candidate_snapshot_hash=seeded_db["candidate_hash"],
            expected_evidence_digest=seeded_db["evidence_digest"],
            challenge_nonce="0" * 32,
            issued_at_iso="2026-11-30T00:00:00.000000Z",
        )

        status_rep = get_transition_status(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate_id=seeded_db["candidate_id"],
            expected_target_digest=target_digest,
            legacy_id=seeded_db["legacy_id"],
        )
        assert status_rep["status"] == "NOT_COMMITTED"
        assert status_rep["active_cardinality"] == 1
        assert status_rep["active_revision_number"] == 2

    def test_status_inquiry_committed_after_transition(self, test_db, seeded_db):
        actor = "test-operator"
        challenge = issue_legacy_to_modern_transition_challenge(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate_id=seeded_db["candidate_id"],
            expected_evidence_digest=seeded_db["evidence_digest"],
            actor=actor,
        )
        retire_legacy_and_promote_initial_baseline(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate_id=seeded_db["candidate_id"],
            challenge_nonce=challenge["challenge_nonce"],
            target_digest=challenge["target_digest"],
            affirmation_statement=challenge["required_statement"],
            expected_evidence_digest=seeded_db["evidence_digest"],
            actor=actor,
        )

        status_rep = get_transition_status(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate_id=seeded_db["candidate_id"],
            expected_target_digest=challenge["target_digest"],
            legacy_id=seeded_db["legacy_id"],
        )
        assert status_rep["status"] == "COMMITTED"
        assert status_rep["active_cardinality"] == 1
        assert status_rep["active_revision_number"] == 3
        assert status_rep["is_provenance_verified"] is True

    def test_status_inquiry_integrity_error_zero_active(self, test_db, seeded_db):
        test_db.query(ResourceConfig).filter(ResourceConfig.resource_id == seeded_db["anchor_id"]).update(
            {"is_active": False}
        )
        test_db.commit()

        status_rep = get_transition_status(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate_id=seeded_db["candidate_id"],
            expected_target_digest="any_digest",
        )
        assert status_rep["status"] == "INTEGRITY_ERROR"
        assert status_rep["active_cardinality"] == 0

    def test_status_inquiry_integrity_error_multi_active(self, test_db, seeded_db):
        cand = test_db.query(ResourceConfig).filter(ResourceConfig.id == seeded_db["candidate_id"]).one()
        cand.is_active = True
        test_db.commit()

        status_rep = get_transition_status(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate_id=seeded_db["candidate_id"],
            expected_target_digest="any_digest",
        )
        assert status_rep["status"] == "INTEGRITY_ERROR"
        assert status_rep["active_cardinality"] == 2

    def test_status_inquiry_read_only_invariance(self, test_db, seeded_db):
        """Calling get_transition_status mutates 0 rows and emits 0 challenges/audits."""
        audit_count_before = test_db.query(AuditLog).count()
        event_count_before = test_db.query(HistoricalEvent).count()

        get_transition_status(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate_id=seeded_db["candidate_id"],
            expected_target_digest="any_digest",
        )

        assert test_db.query(AuditLog).count() == audit_count_before
        assert test_db.query(HistoricalEvent).count() == event_count_before
        with _CHALLENGE_STORE_LOCK:
            assert len(_ACTIVE_CHALLENGES) == 0


# ---------------------------------------------------------------------------
# Category 6: API Routes & Authorization Matrix
# ---------------------------------------------------------------------------

class TestAPIRoutesAndAuthorization:
    def test_challenge_route_success_with_promote_operator(self, client, seeded_db):
        app.dependency_overrides[get_current_user] = lambda: {
            "username": "op-promoter",
            "role": "promoter",
            "roles": ["promoter"],
            "permissions": [PERMISSION_BASELINE_PROMOTE],
            "is_operator": True,
        }

        url = f"/api/v1/workspaces/{seeded_db['workspace_id']}/harness/baseline/transition-challenge"
        payload = {
            "candidate_id": seeded_db["candidate_id"],
            "expected_evidence_digest": seeded_db["evidence_digest"],
        }
        resp = client.post(url, json=payload)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert "challenge_nonce" in data
        assert "target_digest" in data

    def test_challenge_route_forbidden_for_viewer(self, client, seeded_db):
        app.dependency_overrides[get_current_user] = lambda: {
            "username": "guest-user",
            "role": "viewer",
            "roles": ["viewer"],
            "permissions": [],
            "is_operator": False,
        }

        url = f"/api/v1/workspaces/{seeded_db['workspace_id']}/harness/baseline/transition-challenge"
        payload = {
            "candidate_id": seeded_db["candidate_id"],
            "expected_evidence_digest": seeded_db["evidence_digest"],
        }
        resp = client.post(url, json=payload)
        assert resp.status_code == 403

    def test_transition_confirm_route_requires_dual_permissions(self, client, seeded_db, test_db):
        actor = "governance-admin"
        challenge = issue_legacy_to_modern_transition_challenge(
            db=test_db,
            workspace_id=seeded_db["workspace_id"],
            candidate_id=seeded_db["candidate_id"],
            expected_evidence_digest=seeded_db["evidence_digest"],
            actor=actor,
        )

        url = f"/api/v1/workspaces/{seeded_db['workspace_id']}/harness/baseline/retire-legacy-and-promote-initial"
        payload = {
            "candidate_id": seeded_db["candidate_id"],
            "challenge_nonce": challenge["challenge_nonce"],
            "target_digest": challenge["target_digest"],
            "affirmation_statement": challenge["required_statement"],
            "expected_evidence_digest": seeded_db["evidence_digest"],
            "change_reason": "Dual auth test",
        }

        # Case A: Promoter role only (lacks baseline:legacy:decommission) -> 403 Forbidden
        app.dependency_overrides[get_current_user] = lambda: {
            "username": actor,
            "role": "promoter",
            "roles": ["promoter"],
            "permissions": [PERMISSION_BASELINE_PROMOTE],
            "is_operator": True,
        }
        resp = client.post(url, json=payload)
        assert resp.status_code == 403
        assert "baseline:legacy:decommission" in resp.json()["detail"]

        # Case B: Decommissioner role only (lacks baseline:promote) -> 403 Forbidden
        app.dependency_overrides[get_current_user] = lambda: {
            "username": actor,
            "role": "decommissioner",
            "roles": ["decommissioner"],
            "permissions": [PERMISSION_BASELINE_LEGACY_DECOMMISSION],
            "is_operator": True,
        }
        resp = client.post(url, json=payload)
        assert resp.status_code == 403
        assert "baseline:promote" in resp.json()["detail"]

        # Case C: Operator role (has both permissions) -> 200 OK
        app.dependency_overrides[get_current_user] = lambda: {
            "username": actor,
            "role": "operator",
            "roles": ["operator"],
            "permissions": [
                PERMISSION_BASELINE_LEGACY_DECOMMISSION,
                PERMISSION_BASELINE_PROMOTE,
                PERMISSION_BASELINE_CANDIDATE_CREATE,
            ],
            "is_operator": True,
        }
        resp = client.post(url, json=payload)
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "VALIDATED"
        assert resp.json()["is_active"] is True

    def test_status_inquiry_route(self, client, seeded_db):
        app.dependency_overrides[get_current_user] = lambda: {
            "username": "viewer-user",
            "role": "viewer",
            "roles": ["viewer"],
            "permissions": [],
            "is_operator": False,
        }

        url = f"/api/v1/workspaces/{seeded_db['workspace_id']}/harness/baseline/transition-status"
        params = {
            "candidate_id": seeded_db["candidate_id"],
            "expected_target_digest": "any_test_digest",
            "legacy_id": seeded_db["legacy_id"],
        }
        resp = client.get(url, params=params)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["status"] in ("NOT_COMMITTED", "COMMITTED", "INDETERMINATE", "INTEGRITY_ERROR")
        assert data["workspace_id"] == seeded_db["workspace_id"]
