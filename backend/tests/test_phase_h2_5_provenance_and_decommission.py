"""
Phase H2.5-D.2.3.13 / WP-B.3: Generic Writer Isolation, RBAC & Trusted Provenance Test Suite.
Aligned with ADR-059, ADR-060, WP-B.2.6 Final Contract Alignment, and WP-B.3 Implementation Specification.

Test Categories:
1. Section 9.1: Generic Configuration Writer Isolation & Anchor Protection (D1 Predicates A-E)
2. Section 9.2: RBAC Positive Authorization Envelopes & Domain Guard Compatibility (Decision D2)
3. Section 9.3: P5 Trusted Baseline Provenance & Supersession Verification
4. Section 9.4: Legacy Decommission Challenge Ceremony (OCC-CHALLENGE-01 to OCC-CHALLENGE-12)

Zero persistent database access: Uses isolated in-memory SQLite fixtures with monkeypatched engine/sessionmaker bindings.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone, timedelta
import json
import threading
import pytest
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.db.session import get_db
from app.api.v1.router import get_current_user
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
    compute_decommission_target_digest,
)
from app.domains.governance.baseline_service import (
    classify_and_verify_active_anchors,
    verify_active_baseline_audit_provenance,
    preview_legacy_decommission,
    issue_legacy_decommission_challenge,
    confirm_legacy_decommission,
    BaselineConflictError,
    _CHALLENGE_STORE_LOCK,
    _ACTIVE_CHALLENGES,
)
from app.domains.runtime.manager import (
    create_config_revision,
    rollback_config_revision,
    is_designated_workspace_anchor,
)
from app.core.security import (
    PERMISSION_CONFIG_MUTATE,
    PERMISSION_CONFIG_ROLLBACK,
    PERMISSION_BASELINE_LEGACY_DECOMMISSION,
)


# ---------------------------------------------------------------------------
# Fixtures: In-Memory SQLite Test Database with WAL/Isolation
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def isolate_test_database_bindings(monkeypatch, test_db):
    """
    WP-A.2.14 / WP-B.3: Isolate all database engine and sessionmaker bindings to test_db's in-memory SQLite engine.
    Prevents TestClient(app) lifespan and background failure logging
    from accessing or mutating persistent .cockpit_data/cockpit.sqlite3.
    Restored automatically after each test by pytest monkeypatch.
    """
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

    # 3. Clear challenge store before and after test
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


@pytest.fixture
def seeded_db(test_db):
    """Seed test workspace with anchor gateway and consumer child repo."""
    ws = Workspace(
        id="ws-test-001",
        name="Test Workspace",
        slug="test-workspace",
        description="Test workspace for governance hardening",
    )
    test_db.add(ws)

    # Designated Anchor Gateway (local-sandbox-gateway)
    anchor = Resource(
        id="res-anchor-gateway",
        canonical_name="local-sandbox-gateway",
        resource_type="GATEWAY",
        fingerprint="fp-gateway-001",
        registry_status="REGISTERED",
    )
    # Child Repository
    consumer_repo = Resource(
        id="res-child-repo",
        canonical_name="retail-daily-app",
        resource_type="REPOSITORY",
        fingerprint="fp-repo-001",
        registry_status="REGISTERED",
    )
    test_db.add_all([anchor, consumer_repo])
    test_db.flush()

    # Link workspace resources
    wr_anchor = WorkspaceResource(id="wr-anchor", workspace_id=ws.id, resource_id=anchor.id)
    wr_repo = WorkspaceResource(id="wr-repo", workspace_id=ws.id, resource_id=consumer_repo.id)
    test_db.add_all([wr_anchor, wr_repo])

    # Direct edge: child repo DEPENDS_ON anchor
    rel = ResourceRelationship(
        source_resource_id=consumer_repo.id,
        target_resource_id=anchor.id,
        relationship_type="DEPENDS_ON",
    )
    test_db.add(rel)
    test_db.commit()
    return test_db


# ===========================================================================
# 1. SECTION 9.1: GENERIC CONFIGURATION WRITER ISOLATION & ANCHOR PROTECTION
# ===========================================================================

def test_generic_writer_modern_active_baseline_blocks_create(seeded_db):
    """Scenario 1: Modern active baseline on anchor blocks generic create with E_RESOURCE_HAS_ACTIVE_BASELINE (409)."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    # Seed modern active baseline
    baseline_cfg = ResourceConfig(
        id="cfg-active-modern",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={"config_type": "HARNESS_BASELINE", "status": "VALIDATED"},
        is_active=True,
    )
    seeded_db.add(baseline_cfg)
    seeded_db.commit()

    with pytest.raises(BaselineConflictError) as exc_info:
        create_config_revision(
            db=seeded_db,
            resource_id=anchor_id,
            config_payload={"toolchain": "generic"},
            change_reason="Attempt generic create on active anchor",
            workspace_id=ws_id,
        )
    assert exc_info.value.error_code == "E_RESOURCE_HAS_ACTIVE_BASELINE"
    # Ensure active baseline was NOT deactivated
    seeded_db.refresh(baseline_cfg)
    assert baseline_cfg.is_active is True


def test_generic_writer_modern_active_baseline_blocks_rollback(seeded_db):
    """Scenario 1: Modern active baseline on anchor blocks generic rollback with E_RESOURCE_HAS_ACTIVE_BASELINE (409)."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    hist_cfg = ResourceConfig(
        id="cfg-hist-0",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={"toolchain": "generic_v1"},
        is_active=False,
    )
    baseline_cfg = ResourceConfig(
        id="cfg-active-modern",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=2,
        config_payload={"config_type": "HARNESS_BASELINE", "status": "VALIDATED"},
        is_active=True,
    )
    seeded_db.add_all([hist_cfg, baseline_cfg])
    seeded_db.commit()

    with pytest.raises(BaselineConflictError) as exc_info:
        rollback_config_revision(
            db=seeded_db,
            resource_id=anchor_id,
            target_revision=1,
            confirmed=True,
        )
    assert exc_info.value.error_code == "E_RESOURCE_HAS_ACTIVE_BASELINE"
    seeded_db.refresh(baseline_cfg)
    assert baseline_cfg.is_active is True


def test_generic_writer_legacy_active_baseline_blocks_create_and_rollback(seeded_db):
    """Scenario 2: Ambiguous legacy H1 active baseline blocks generic create & rollback with E_RESOURCE_HAS_ACTIVE_BASELINE (409)."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    legacy_cfg = ResourceConfig(
        id="cfg-active-legacy",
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
    seeded_db.add(legacy_cfg)
    seeded_db.commit()

    # Create blocked
    with pytest.raises(BaselineConflictError) as exc_create:
        create_config_revision(
            db=seeded_db,
            resource_id=anchor_id,
            config_payload={"toolchain": "generic"},
            change_reason="Generic create attempt",
            workspace_id=ws_id,
        )
    assert exc_create.value.error_code == "E_RESOURCE_HAS_ACTIVE_BASELINE"

    # Rollback blocked
    with pytest.raises(BaselineConflictError) as exc_rb:
        rollback_config_revision(
            db=seeded_db,
            resource_id=anchor_id,
            target_revision=1,
            confirmed=True,
        )
    assert exc_rb.value.error_code == "E_RESOURCE_HAS_ACTIVE_BASELINE"


def test_generic_writer_empty_anchor_blocks_non_baseline_write(seeded_db):
    """Scenario 3: Empty anchor gateway (0 active baselines) blocks non-baseline write with E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED (409)."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    # Gateway has 0 active configs
    with pytest.raises(BaselineConflictError) as exc_info:
        create_config_revision(
            db=seeded_db,
            resource_id=anchor_id,
            config_payload={"php_version": "8.2", "extensions": ["pdo"]},
            change_reason="Attempt toolchain configuration on root gateway",
            workspace_id=ws_id,
        )
    assert exc_info.value.error_code == "E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED"


def test_generic_writer_reserved_config_type_blocked_on_all_resources(seeded_db):
    """Scenario 4 & 5: Reserved HARNESS_BASELINE config_type blocked on create (403) and rollback (403)."""
    repo_id = "res-child-repo"
    ws_id = "ws-test-001"

    # Create with reserved type blocked
    with pytest.raises(BaselineConflictError) as exc_create:
        create_config_revision(
            db=seeded_db,
            resource_id=repo_id,
            config_payload={"config_type": "HARNESS_BASELINE", "data": "forgery"},
            change_reason="Attempt generic forgery of baseline",
            workspace_id=ws_id,
        )
    assert exc_create.value.error_code == "E_GENERIC_CONFIG_TYPE_RESERVED"

    # Seed an inactive row with reserved type
    reserved_row = ResourceConfig(
        id="cfg-reserved-hist",
        resource_id=repo_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={"config_type": "HARNESS_BASELINE", "data": "hist"},
        is_active=False,
    )
    current_row = ResourceConfig(
        id="cfg-curr",
        resource_id=repo_id,
        workspace_id=ws_id,
        revision_number=2,
        config_payload={"toolchain": "php81"},
        is_active=True,
    )
    seeded_db.add_all([reserved_row, current_row])
    seeded_db.commit()

    # Rollback to reserved type blocked
    with pytest.raises(BaselineConflictError) as exc_rb:
        rollback_config_revision(
            db=seeded_db,
            resource_id=repo_id,
            target_revision=1,
            confirmed=True,
        )
    assert exc_rb.value.error_code == "E_GENERIC_CONFIG_TYPE_RESERVED"


def test_generic_writer_legacy_baseline_rollback_prohibited(seeded_db):
    """Scenario 6: Generic rollback to historical legacy H1 baseline blocked with E_GENERIC_ROLLBACK_LEGACY_PROHIBITED (409)."""
    repo_id = "res-child-repo"
    ws_id = "ws-test-001"

    legacy_hist = ResourceConfig(
        id="cfg-legacy-hist",
        resource_id=repo_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={
            "status": "VALIDATED",
            "snapshot_hash": "a" * 64,
            "summary": {"total_registered_consumers": 2},
        },
        is_active=False,
    )
    current_row = ResourceConfig(
        id="cfg-curr-repo",
        resource_id=repo_id,
        workspace_id=ws_id,
        revision_number=2,
        config_payload={"toolchain": "php82"},
        is_active=True,
    )
    seeded_db.add_all([legacy_hist, current_row])
    seeded_db.commit()

    with pytest.raises(BaselineConflictError) as exc_rb:
        rollback_config_revision(
            db=seeded_db,
            resource_id=repo_id,
            target_revision=1,
            confirmed=True,
        )
    assert exc_rb.value.error_code == "E_GENERIC_ROLLBACK_LEGACY_PROHIBITED"


def test_generic_writer_child_repo_toolchain_mutation_allowed(seeded_db):
    """Scenario 7: Child REPOSITORY resource with 0 active baselines allows toolchain mutation (200 OK)."""
    repo_id = "res-child-repo"
    ws_id = "ws-test-001"

    created = create_config_revision(
        db=seeded_db,
        resource_id=repo_id,
        config_payload={"toolchain": "php82", "framework": "laravel"},
        change_reason="Standard toolchain configuration update",
        workspace_id=ws_id,
        actor="developer_alice",
    )
    assert created["revision_number"] == 1
    assert created["is_active"] is True
    assert created["config_payload"]["toolchain"] == "php82"

    # Rollback on repo succeeds
    created2 = create_config_revision(
        db=seeded_db,
        resource_id=repo_id,
        config_payload={"toolchain": "php83"},
        change_reason="Upgrade to php83",
        workspace_id=ws_id,
        actor="developer_alice",
    )
    assert created2["revision_number"] == 2

    rb = rollback_config_revision(
        db=seeded_db,
        resource_id=repo_id,
        target_revision=1,
        confirmed=True,
        actor="developer_alice",
    )
    assert rb["rolled_back_to"] == 1
    assert rb["new_active_revision"]["revision_number"] == 3


def test_generic_writer_operator_cannot_bypass_domain_guards(seeded_db):
    """Scenario 8: Operator and Governance Officer principals cannot bypass domain guards."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    # Modern active baseline on anchor
    baseline_cfg = ResourceConfig(
        id="cfg-active-modern",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={"config_type": "HARNESS_BASELINE", "status": "VALIDATED"},
        is_active=True,
    )
    seeded_db.add(baseline_cfg)
    seeded_db.commit()

    # Call REST API with operator credentials
    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "super_operator",
        "role": "operator",
    }
    client = TestClient(app)

    try:
        resp = client.post(
            f"/api/v1/resources/{anchor_id}/configs",
            json={
                "workspace_id": ws_id,
                "config_payload": {"arbitrary": "data"},
                "change_reason": "Operator attempt to overwrite baseline",
            },
        )
        assert resp.status_code == 409
        body = resp.json()
        assert body["detail"]["error_code"] == "E_RESOURCE_HAS_ACTIVE_BASELINE"
    finally:
        app.dependency_overrides.clear()


# ===========================================================================
# 2. SECTION 9.2: RBAC MATRIX & POSITIVE AUTHORIZATION ENVELOPES (DECISION D2)
# ===========================================================================

@pytest.mark.parametrize(
    "role,can_mutate,can_rollback,can_decom",
    [
        ("operator", True, True, True),
        ("governance_officer", True, True, True),
        ("lead_engineer", True, True, False),
        ("promoter", False, False, False),
        ("deactivator", False, False, False),
        ("author", True, False, False),
        ("viewer", False, False, False),
        ("guest", False, False, False),
    ],
)
def test_rbac_8_role_matrix(seeded_db, role, can_mutate, can_rollback, can_decom):
    """Verify exact 8-role RBAC permission matrix for config:mutate, config:rollback, baseline:legacy:decommission."""
    repo_id = "res-child-repo"
    ws_id = "ws-test-001"

    # Seed config revision 1 on child repo for rollback test
    c1 = ResourceConfig(
        id=f"cfg-{role}-1",
        resource_id=repo_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={"env": "dev"},
        is_active=True,
    )
    seeded_db.add(c1)
    seeded_db.commit()

    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {
        "username": f"user_{role}",
        "role": role,
    }
    client = TestClient(app)

    try:
        # Test 1: config:mutate (POST /resources/{id}/configs)
        resp_mutate = client.post(
            f"/api/v1/resources/{repo_id}/configs",
            json={
                "workspace_id": ws_id,
                "config_payload": {"env": "staging"},
                "change_reason": f"Mutation by {role}",
            },
        )
        if can_mutate:
            assert resp_mutate.status_code == 200, f"Role {role} failed mutate: {resp_mutate.text}"
        else:
            assert resp_mutate.status_code == 403, f"Role {role} should be 403 on mutate: {resp_mutate.text}"

        # Test 2: config:rollback (POST /resources/{id}/configs/{rev}/rollback)
        resp_rb = client.post(
            f"/api/v1/resources/{repo_id}/configs/1/rollback?confirmed=true",
        )
        if can_rollback:
            assert resp_rb.status_code == 200, f"Role {role} failed rollback: {resp_rb.text}"
        else:
            assert resp_rb.status_code == 403, f"Role {role} should be 403 on rollback: {resp_rb.text}"

        # Test 3: baseline:legacy:decommission (POST /workspaces/{id}/harness/baseline/legacy/decommission/challenge)
        resp_decom = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/legacy/decommission/challenge",
        )
        if can_decom:
            # Anchor has no legacy baseline seeded, so domain logic gives 409, but NOT 403 RBAC deny!
            assert resp_decom.status_code != 403, f"Role {role} unexpectedly denied 403 on challenge"
        else:
            assert resp_decom.status_code == 403, f"Role {role} should be 403 on challenge: {resp_decom.text}"
    finally:
        app.dependency_overrides.clear()


def test_rbac_unauthenticated_request_rejected_401(seeded_db):
    """ADR-060: Unauthenticated requests to mutative config endpoints return 401 Unauthorized."""
    repo_id = "res-child-repo"
    ws_id = "ws-test-001"

    app.dependency_overrides[get_db] = lambda: seeded_db
    # get_current_user is NOT overridden -> anonymous request
    client = TestClient(app)

    try:
        resp = client.post(
            f"/api/v1/resources/{repo_id}/configs",
            json={"workspace_id": ws_id, "config_payload": {}, "change_reason": "anon"},
        )
        assert resp.status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_rbac_unknown_role_rejected_403(seeded_db):
    """Unknown roles outside catalog fail closed with 403 Forbidden."""
    repo_id = "res-child-repo"
    ws_id = "ws-test-001"

    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "intruder",
        "role": "hacker_admin",
    }
    client = TestClient(app)

    try:
        resp = client.post(
            f"/api/v1/resources/{repo_id}/configs",
            json={"workspace_id": ws_id, "config_payload": {}, "change_reason": "hack"},
        )
        assert resp.status_code == 403
        assert "unknown role" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_rbac_explicit_permission_expansion_rejected_403(seeded_db):
    """Explicit permission claims exceeding role envelope fail closed with 403 Forbidden."""
    repo_id = "res-child-repo"
    ws_id = "ws-test-001"

    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "junior_author",
        "role": "author",
        "permissions": ["config:rollback"],  # author only has config:mutate and candidate:create!
    }
    client = TestClient(app)

    try:
        resp = client.post(
            f"/api/v1/resources/{repo_id}/configs",
            json={"workspace_id": ws_id, "config_payload": {}, "change_reason": "test"},
        )
        assert resp.status_code == 403
        assert "exceed allowable envelope" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


# ===========================================================================
# 3. SECTION 9.3: P5 TRUSTED BASELINE PROVENANCE & LINEAGE VERIFICATION
# ===========================================================================

def test_p5_initial_baseline_provenance_verified(seeded_db):
    """Valid initial baseline (superseded_id=None, rev=1) passes P5 verification."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()

    snapshot_hash = "11" * 32
    evidence_digest = "22" * 32

    # Active baseline
    active_baseline = ResourceConfig(
        id="cfg-init-active",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={
            "config_type": "HARNESS_BASELINE",
            "status": "VALIDATED",
            "snapshot_hash": snapshot_hash,
            "unified_evidence_digest": evidence_digest,
            "promoted_at": now_iso,
            "promoted_by": "operator_alice",
        },
        is_active=True,
    )
    # Matching AuditLog
    audit = AuditLog(
        workspace_id=ws_id,
        resource_id=anchor_id,
        actor="operator_alice",
        action_name="HARNESS_BASELINE_PROMOTED",
        risk_level="CONFIRMED",
        execution_status="SUCCEEDED",
        sanitized_params={
            "candidate_id": "cfg-init-active",
            "revision_number": 1,
            "snapshot_hash": snapshot_hash,
            "evidence_digest": evidence_digest,
            "superseded_id": None,
            "superseded_revision": None,
            "promoted_at": now_iso,
        },
        executed_at=now,
    )
    # Matching HistoricalEvent
    event = HistoricalEvent(
        resource_id=anchor_id,
        workspace_id=ws_id,
        event_type="BASELINE_PROMOTED",
        severity="INFO",
        summary="Candidate baseline promoted",
        payload={
            "baseline_id": "cfg-init-active",
            "revision_number": 1,
            "superseded_revision": None,
        },
        occurred_at=now,
    )
    seeded_db.add_all([active_baseline, audit, event])
    seeded_db.commit()

    # Must pass without raising exception
    verify_active_baseline_audit_provenance(seeded_db, active_baseline)


def test_p5_replacement_baseline_provenance_verified(seeded_db):
    """Valid replacement baseline (superseded_id='cfg-prev', rev=2) passes P5 verification."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()

    snapshot_hash = "33" * 32
    evidence_digest = "44" * 32

    # Superseded historic row
    prev_baseline = ResourceConfig(
        id="cfg-prev-1",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={"config_type": "HARNESS_BASELINE", "status": "VALIDATED"},
        is_active=False,
    )
    # Replacement active row
    active_baseline = ResourceConfig(
        id="cfg-active-2",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=2,
        config_payload={
            "config_type": "HARNESS_BASELINE",
            "status": "VALIDATED",
            "snapshot_hash": snapshot_hash,
            "unified_evidence_digest": evidence_digest,
            "promoted_at": now_iso,
            "promoted_by": "operator_alice",
        },
        is_active=True,
    )
    # AuditLog with supersession
    audit = AuditLog(
        workspace_id=ws_id,
        resource_id=anchor_id,
        actor="operator_alice",
        action_name="HARNESS_BASELINE_PROMOTED",
        risk_level="CONFIRMED",
        execution_status="SUCCEEDED",
        sanitized_params={
            "candidate_id": "cfg-active-2",
            "revision_number": 2,
            "snapshot_hash": snapshot_hash,
            "evidence_digest": evidence_digest,
            "superseded_id": "cfg-prev-1",
            "superseded_revision": 1,
            "promoted_at": now_iso,
        },
        executed_at=now,
    )
    # HistoricalEvent BASELINE_SUPERSEDED
    event = HistoricalEvent(
        resource_id=anchor_id,
        workspace_id=ws_id,
        event_type="BASELINE_SUPERSEDED",
        severity="INFO",
        summary="Baseline revision superseded",
        payload={
            "superseded_baseline_id": "cfg-prev-1",
            "superseded_revision": 1,
            "new_baseline_id": "cfg-active-2",
            "new_revision": 2,
        },
        occurred_at=now,
    )
    seeded_db.add_all([prev_baseline, active_baseline, audit, event])
    seeded_db.commit()

    verify_active_baseline_audit_provenance(seeded_db, active_baseline)


def test_p5_missing_audit_log_fails_closed(seeded_db):
    """P5: Row created without AuditLog (e.g. direct DB injection or generic forgery) fails closed (409)."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    active_baseline = ResourceConfig(
        id="cfg-forged",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={
            "config_type": "HARNESS_BASELINE",
            "status": "VALIDATED",
            "snapshot_hash": "aa" * 32,
            "unified_evidence_digest": "bb" * 32,
            "promoted_by": "hacker",
        },
        is_active=True,
    )
    seeded_db.add(active_baseline)
    seeded_db.commit()

    with pytest.raises(BaselineConflictError) as exc_info:
        verify_active_baseline_audit_provenance(seeded_db, active_baseline)
    assert exc_info.value.error_code == "E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED"


def test_p5_duplicate_audit_log_fails_closed(seeded_db):
    """P5: Duplicate AuditLogs for same candidate fail closed (AuditLog cardinality != 1)."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()

    active_baseline = ResourceConfig(
        id="cfg-dup",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={
            "config_type": "HARNESS_BASELINE",
            "status": "VALIDATED",
            "snapshot_hash": "55" * 32,
            "unified_evidence_digest": "66" * 32,
            "promoted_at": now_iso,
            "promoted_by": "operator_alice",
        },
        is_active=True,
    )
    a1 = AuditLog(
        workspace_id=ws_id,
        resource_id=anchor_id,
        actor="operator_alice",
        action_name="HARNESS_BASELINE_PROMOTED",
        risk_level="CONFIRMED",
        execution_status="SUCCEEDED",
        sanitized_params={"candidate_id": "cfg-dup", "revision_number": 1},
        executed_at=now,
    )
    a2 = AuditLog(
        workspace_id=ws_id,
        resource_id=anchor_id,
        actor="operator_alice",
        action_name="HARNESS_BASELINE_PROMOTED",
        risk_level="CONFIRMED",
        execution_status="SUCCEEDED",
        sanitized_params={"candidate_id": "cfg-dup", "revision_number": 1},
        executed_at=now,
    )
    seeded_db.add_all([active_baseline, a1, a2])
    seeded_db.commit()

    with pytest.raises(BaselineConflictError) as exc_info:
        verify_active_baseline_audit_provenance(seeded_db, active_baseline)
    assert exc_info.value.error_code == "E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED"


def test_p5_snapshot_hash_mismatch_fails_closed(seeded_db):
    """P5: Hash mismatch between active baseline payload and AuditLog fails closed."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()

    active_baseline = ResourceConfig(
        id="cfg-tampered",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={
            "config_type": "HARNESS_BASELINE",
            "status": "VALIDATED",
            "snapshot_hash": "ff" * 32,  # Tampered
            "unified_evidence_digest": "66" * 32,
            "promoted_at": now_iso,
            "promoted_by": "operator_alice",
        },
        is_active=True,
    )
    audit = AuditLog(
        workspace_id=ws_id,
        resource_id=anchor_id,
        actor="operator_alice",
        action_name="HARNESS_BASELINE_PROMOTED",
        risk_level="CONFIRMED",
        execution_status="SUCCEEDED",
        sanitized_params={
            "candidate_id": "cfg-tampered",
            "revision_number": 1,
            "snapshot_hash": "00" * 32,  # Different
            "evidence_digest": "66" * 32,
            "superseded_id": None,
            "superseded_revision": None,
            "promoted_at": now_iso,
        },
        executed_at=now,
    )
    seeded_db.add_all([active_baseline, audit])
    seeded_db.commit()

    with pytest.raises(BaselineConflictError) as exc_info:
        verify_active_baseline_audit_provenance(seeded_db, active_baseline)
    assert exc_info.value.error_code == "E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED"


def test_p5_superseded_row_still_active_fails_closed(seeded_db):
    """P5: Replacement baseline whose declared superseded row is still is_active=True fails closed."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()

    prev_baseline = ResourceConfig(
        id="cfg-prev",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={"config_type": "HARNESS_BASELINE"},
        is_active=True,  # Active violation!
    )
    active_baseline = ResourceConfig(
        id="cfg-active",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=2,
        config_payload={
            "config_type": "HARNESS_BASELINE",
            "status": "VALIDATED",
            "snapshot_hash": "aa" * 32,
            "unified_evidence_digest": "bb" * 32,
            "promoted_at": now_iso,
            "promoted_by": "operator_alice",
        },
        is_active=True,
    )
    audit = AuditLog(
        workspace_id=ws_id,
        resource_id=anchor_id,
        actor="operator_alice",
        action_name="HARNESS_BASELINE_PROMOTED",
        risk_level="CONFIRMED",
        execution_status="SUCCEEDED",
        sanitized_params={
            "candidate_id": "cfg-active",
            "revision_number": 2,
            "snapshot_hash": "aa" * 32,
            "evidence_digest": "bb" * 32,
            "superseded_id": "cfg-prev",
            "superseded_revision": 1,
            "promoted_at": now_iso,
        },
        executed_at=now,
    )
    seeded_db.add_all([prev_baseline, active_baseline, audit])
    seeded_db.commit()

    with pytest.raises(BaselineConflictError) as exc_info:
        verify_active_baseline_audit_provenance(seeded_db, active_baseline)
    assert exc_info.value.error_code == "E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED"


def test_p5_timestamp_divergence_fails_closed(seeded_db):
    """P5: Timestamp divergence between AuditLog and HistoricalEvent fails closed."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    different_time = now - timedelta(seconds=10)

    active_baseline = ResourceConfig(
        id="cfg-time-mismatch",
        resource_id=anchor_id,
        workspace_id=ws_id,
        revision_number=1,
        config_payload={
            "config_type": "HARNESS_BASELINE",
            "status": "VALIDATED",
            "snapshot_hash": "aa" * 32,
            "unified_evidence_digest": "bb" * 32,
            "promoted_at": now_iso,
            "promoted_by": "operator_alice",
        },
        is_active=True,
    )
    audit = AuditLog(
        workspace_id=ws_id,
        resource_id=anchor_id,
        actor="operator_alice",
        action_name="HARNESS_BASELINE_PROMOTED",
        risk_level="CONFIRMED",
        execution_status="SUCCEEDED",
        sanitized_params={
            "candidate_id": "cfg-time-mismatch",
            "revision_number": 1,
            "snapshot_hash": "aa" * 32,
            "evidence_digest": "bb" * 32,
            "superseded_id": None,
            "superseded_revision": None,
            "promoted_at": now_iso,
        },
        executed_at=now,
    )
    event = HistoricalEvent(
        resource_id=anchor_id,
        workspace_id=ws_id,
        event_type="BASELINE_PROMOTED",
        severity="INFO",
        summary="Promotion event",
        payload={
            "baseline_id": "cfg-time-mismatch",
            "revision_number": 1,
            "superseded_revision": None,
        },
        occurred_at=different_time,  # Divergent instant!
    )
    seeded_db.add_all([active_baseline, audit, event])
    seeded_db.commit()

    with pytest.raises(BaselineConflictError) as exc_info:
        verify_active_baseline_audit_provenance(seeded_db, active_baseline)
    assert exc_info.value.error_code == "E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED"


# ===========================================================================
# 4. SECTION 9.4: LEGACY DECOMMISSION CHALLENGE CEREMONY
# ===========================================================================

def test_occ_challenge_01_preview_is_side_effect_free(seeded_db):
    """OCC-CHALLENGE-01: GET preview executed 10 times creates 0 challenges and returns 200 OK."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    legacy_cfg = ResourceConfig(
        id="cfg-legacy-act",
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
    seeded_db.add(legacy_cfg)
    seeded_db.commit()

    for _ in range(10):
        preview = preview_legacy_decommission(seeded_db, ws_id)
        assert preview["eligible_for_decommission"] is True
        assert preview["revision_number"] == 2
        assert preview["is_legacy"] is True

    # Assert 0 challenges recorded
    with _CHALLENGE_STORE_LOCK:
        assert len(_ACTIVE_CHALLENGES) == 0


def test_occ_challenge_02_explicit_challenge_issuance(seeded_db):
    """OCC-CHALLENGE-02: POST challenge generates nonce, records challenge with 300s TTL."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    legacy_cfg = ResourceConfig(
        id="cfg-legacy-act",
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
    seeded_db.add(legacy_cfg)
    seeded_db.commit()

    challenge = issue_legacy_decommission_challenge(seeded_db, ws_id, actor="operator_alice")
    nonce = challenge["challenge_nonce"]
    assert len(nonce) == 32
    assert challenge["ttl_seconds"] == 300
    assert challenge["actor"] == "operator_alice"
    assert "I CONFIRM PERMANENT DECOMMISSION OF PHASE H1 LEGACY BASELINE REVISION 2" in challenge["required_statement"]

    with _CHALLENGE_STORE_LOCK:
        assert nonce in _ACTIVE_CHALLENGES
        assert _ACTIVE_CHALLENGES[nonce]["actor"] == "operator_alice"


def test_occ_challenge_03_sequential_replay_rejected(seeded_db):
    """OCC-CHALLENGE-03: Submitting same nonce twice succeeds first, fails second with E_LEGACY_MIGRATION_ACK_STALE (409)."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    legacy_cfg = ResourceConfig(
        id="cfg-legacy-act",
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
    seeded_db.add(legacy_cfg)
    seeded_db.commit()

    challenge = issue_legacy_decommission_challenge(seeded_db, ws_id, actor="operator_alice")
    nonce = challenge["challenge_nonce"]
    target_digest = challenge["target_digest"]
    statement = challenge["required_statement"]

    # First confirmation succeeds
    res1 = confirm_legacy_decommission(
        db=seeded_db,
        workspace_id=ws_id,
        nonce=nonce,
        target_digest=target_digest,
        affirmation=statement,
        actor="operator_alice",
    )
    assert res1["status"] == "DECOMMISSIONED"

    # Second confirmation with same nonce fails closed
    with pytest.raises(BaselineConflictError) as exc_info:
        confirm_legacy_decommission(
            db=seeded_db,
            workspace_id=ws_id,
            nonce=nonce,
            target_digest=target_digest,
            affirmation=statement,
            actor="operator_alice",
        )
    assert exc_info.value.error_code == "E_LEGACY_MIGRATION_ACK_STALE"


def test_occ_challenge_04_concurrent_thread_replay_rejected(seeded_db):
    """OCC-CHALLENGE-04: Concurrent threads submitting same nonce serialize via mutex: exactly 1 succeeds, 1 fails."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    legacy_cfg = ResourceConfig(
        id="cfg-legacy-act",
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
    seeded_db.add(legacy_cfg)
    seeded_db.commit()

    challenge = issue_legacy_decommission_challenge(seeded_db, ws_id, actor="operator_alice")
    nonce = challenge["challenge_nonce"]
    target_digest = challenge["target_digest"]
    statement = challenge["required_statement"]

    results = []
    errors = []

    def worker():
        # Each thread gets its own session binding to the same in-memory engine
        engine = seeded_db.get_bind()
        SessionCls = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        db = SessionCls()
        try:
            res = confirm_legacy_decommission(
                db=db,
                workspace_id=ws_id,
                nonce=nonce,
                target_digest=target_digest,
                affirmation=statement,
                actor="operator_alice",
            )
            results.append(res)
        except BaselineConflictError as exc:
            errors.append(exc)
        finally:
            db.close()

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert len(results) == 1
    assert len(errors) == 1
    assert errors[0].error_code == "E_LEGACY_MIGRATION_ACK_STALE"


def test_occ_challenge_07_expired_challenge_rejected(seeded_db):
    """OCC-CHALLENGE-07: Challenge confirmed at T + 301s is rejected with E_LEGACY_MIGRATION_ACK_STALE."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    legacy_cfg = ResourceConfig(
        id="cfg-legacy-act",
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
    seeded_db.add(legacy_cfg)
    seeded_db.commit()

    challenge = issue_legacy_decommission_challenge(seeded_db, ws_id, actor="operator_alice")
    nonce = challenge["challenge_nonce"]

    # Artificially expire the challenge in the store
    with _CHALLENGE_STORE_LOCK:
        _ACTIVE_CHALLENGES[nonce]["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)

    with pytest.raises(BaselineConflictError) as exc_info:
        confirm_legacy_decommission(
            db=seeded_db,
            workspace_id=ws_id,
            nonce=nonce,
            target_digest=challenge["target_digest"],
            affirmation=challenge["required_statement"],
            actor="operator_alice",
        )
    assert exc_info.value.error_code == "E_LEGACY_MIGRATION_ACK_STALE"


def test_occ_challenge_08_target_mutated_after_challenge_aborts(seeded_db):
    """OCC-CHALLENGE-08: Target mutated after challenge issuance detected by CAS, aborts with E_LEGACY_MIGRATION_TARGET_STALE."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    legacy_cfg = ResourceConfig(
        id="cfg-legacy-act",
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
    seeded_db.add(legacy_cfg)
    seeded_db.commit()

    challenge = issue_legacy_decommission_challenge(seeded_db, ws_id, actor="operator_alice")
    nonce = challenge["challenge_nonce"]

    # Mutate target row in DB after challenge issued
    legacy_cfg.config_payload = {
        "status": "CANDIDATE",
        "snapshot_hash": "bb" * 32,  # Mutated hash!
        "summary": {"total_registered_consumers": 4},
    }
    seeded_db.commit()

    with pytest.raises(BaselineConflictError) as exc_info:
        confirm_legacy_decommission(
            db=seeded_db,
            workspace_id=ws_id,
            nonce=nonce,
            target_digest=challenge["target_digest"],
            affirmation=challenge["required_statement"],
            actor="operator_alice",
        )
    assert exc_info.value.error_code == "E_LEGACY_MIGRATION_TARGET_STALE"


def test_occ_challenge_10_audit_failure_preserves_target(seeded_db):
    """OCC-CHALLENGE-10: Injected error during primary AuditLog insert rolls back transaction and preserves target."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    legacy_cfg = ResourceConfig(
        id="cfg-legacy-act",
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
    seeded_db.add(legacy_cfg)
    seeded_db.commit()

    challenge = issue_legacy_decommission_challenge(seeded_db, ws_id, actor="operator_alice")
    nonce = challenge["challenge_nonce"]

    # Monkeypatch db.flush inside audit insert to fail
    original_add = seeded_db.add

    def failing_add(instance):
        if isinstance(instance, AuditLog):
            raise RuntimeError("Injected AuditLog database error")
        return original_add(instance)

    with patch.object(seeded_db, "add", side_effect=failing_add):
        with pytest.raises(BaselineConflictError) as exc_info:
            confirm_legacy_decommission(
                db=seeded_db,
                workspace_id=ws_id,
                nonce=nonce,
                target_digest=challenge["target_digest"],
                affirmation=challenge["required_statement"],
                actor="operator_alice",
            )
        assert exc_info.value.error_code == "E_LEGACY_MIGRATION_AUDIT_FAILED"

    # Verify target row remains active (0 mutations)
    seeded_db.refresh(legacy_cfg)
    assert legacy_cfg.is_active is True


def test_occ_challenge_11_actor_binding_enforced(seeded_db):
    """OCC-CHALLENGE-11: Operator B attempting to confirm challenge issued to Operator A returns 403 E_LEGACY_MIGRATION_ACTOR_MISMATCH."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    legacy_cfg = ResourceConfig(
        id="cfg-legacy-act",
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
    seeded_db.add(legacy_cfg)
    seeded_db.commit()

    challenge = issue_legacy_decommission_challenge(seeded_db, ws_id, actor="operator_alice")
    nonce = challenge["challenge_nonce"]

    with pytest.raises(BaselineConflictError) as exc_info:
        confirm_legacy_decommission(
            db=seeded_db,
            workspace_id=ws_id,
            nonce=nonce,
            target_digest=challenge["target_digest"],
            affirmation=challenge["required_statement"],
            actor="operator_bob",  # Mismatch!
        )
    assert exc_info.value.error_code == "E_LEGACY_MIGRATION_ACTOR_MISMATCH"


def test_occ_challenge_12_domain_separated_target_digest_mismatch(seeded_db):
    """OCC-CHALLENGE-12: Perturbed target digest fails bit-exact match with E_LEGACY_MIGRATION_DIGEST_MISMATCH (409)."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    legacy_cfg = ResourceConfig(
        id="cfg-legacy-act",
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
    seeded_db.add(legacy_cfg)
    seeded_db.commit()

    challenge = issue_legacy_decommission_challenge(seeded_db, ws_id, actor="operator_alice")
    nonce = challenge["challenge_nonce"]
    perturbed_digest = "00" * 32

    with pytest.raises(BaselineConflictError) as exc_info:
        confirm_legacy_decommission(
            db=seeded_db,
            workspace_id=ws_id,
            nonce=nonce,
            target_digest=perturbed_digest,
            affirmation=challenge["required_statement"],
            actor="operator_alice",
        )
    assert exc_info.value.error_code == "E_LEGACY_MIGRATION_DIGEST_MISMATCH"


def test_occ_challenge_invalid_affirmation_statement_rejected(seeded_db):
    """Affirmation statement mismatch fails closed with E_LEGACY_MIGRATION_STATEMENT_INVALID (422)."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    legacy_cfg = ResourceConfig(
        id="cfg-legacy-act",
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
    seeded_db.add(legacy_cfg)
    seeded_db.commit()

    challenge = issue_legacy_decommission_challenge(seeded_db, ws_id, actor="operator_alice")
    nonce = challenge["challenge_nonce"]

    with pytest.raises(BaselineConflictError) as exc_info:
        confirm_legacy_decommission(
            db=seeded_db,
            workspace_id=ws_id,
            nonce=nonce,
            target_digest=challenge["target_digest"],
            affirmation="yes please delete it",  # Invalid text!
            actor="operator_alice",
        )
    assert exc_info.value.error_code == "E_LEGACY_MIGRATION_STATEMENT_INVALID"


def test_legacy_decommission_e2e_ceremony_via_rest_api(seeded_db):
    """End-to-end decommission ceremony via REST API endpoints."""
    anchor_id = "res-anchor-gateway"
    ws_id = "ws-test-001"

    legacy_cfg = ResourceConfig(
        id="cfg-legacy-act",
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
    seeded_db.add(legacy_cfg)
    seeded_db.commit()

    app.dependency_overrides[get_db] = lambda: seeded_db
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "operator_charlie",
        "role": "operator",
    }
    client = TestClient(app)

    try:
        # 1. Preview
        resp_prev = client.get(f"/api/v1/workspaces/{ws_id}/harness/baseline/legacy/decommission/preview")
        assert resp_prev.status_code == 200
        prev_data = resp_prev.json()
        assert prev_data["eligible_for_decommission"] is True

        # 2. Challenge
        resp_chal = client.post(f"/api/v1/workspaces/{ws_id}/harness/baseline/legacy/decommission/challenge")
        assert resp_chal.status_code == 200
        chal_data = resp_chal.json()
        nonce = chal_data["challenge_nonce"]
        digest = chal_data["target_digest"]
        statement = chal_data["required_statement"]

        # 3. Confirm
        resp_conf = client.post(
            f"/api/v1/workspaces/{ws_id}/harness/baseline/legacy/decommission/confirm",
            json={
                "challenge_nonce": nonce,
                "target_digest": digest,
                "affirmation_statement": statement,
            },
        )
        assert resp_conf.status_code == 200
        conf_data = resp_conf.json()
        assert conf_data["status"] == "DECOMMISSIONED"
        assert conf_data["actor"] == "operator_charlie"

        # Verify DB state
        seeded_db.refresh(legacy_cfg)
        assert legacy_cfg.is_active is False
        assert legacy_cfg.config_payload["status"] == "DECOMMISSIONED"

        # Verify AuditLog written
        audit = (
            seeded_db.query(AuditLog)
            .filter(AuditLog.action_name == "HARNESS_BASELINE_DECOMMISSIONED")
            .first()
        )
        assert audit is not None
        assert audit.actor == "operator_charlie"
        assert audit.sanitized_params["decommissioned_config_id"] == legacy_cfg.id

        # Verify HistoricalEvent written
        event = (
            seeded_db.query(HistoricalEvent)
            .filter(HistoricalEvent.event_type == "BASELINE_DECOMMISSIONED")
            .first()
        )
        assert event is not None
        assert event.payload["decommissioned_config_id"] == legacy_cfg.id
    finally:
        app.dependency_overrides.clear()
