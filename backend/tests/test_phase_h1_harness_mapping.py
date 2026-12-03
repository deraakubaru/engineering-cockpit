"""
Phase H1 Verification Suite: Harness Resource Mapping & Relational Graphing.
Aligned with ADR-059 (Contract-Centric Mapping) & ADR-060 (Drift Baseline Lifecycle).

Verifies the 6 Readiness Exit Criteria:
1. All registered harness resources uniquely identified (Gateway, Databases, Environment, Test Configs).
2. Explicit ResourceRelationship edges wired (DEPENDS_ON, RUNS_AS, DEPLOYED_TO, TESTS, PRODUCES).
3. Bidirectional graph traversal verified (Downstream dependency tree + Upstream blast radius).
4. Unknown / unmapped items flagged as UNASSIGNED.
5. Reproducible discovery snapshot with deterministic SHA-256 hash across runs.
6. Strict Tier 1 Read-Only boundary: Zero file modifications on managed resources on harddisk.
Plus:
- Concurrency protection: _BASELINE_PROMOTION_LOCK & BaselineBusyError (HTTP 409).
- Immutable validated/candidate baseline lifecycle in ResourceConfig & HistoricalEvent.
- Multi-tenant workspace isolation.
"""

import hashlib
import json
import os
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.session import Base
from app.db.models import (
    AuditLog,
    HistoricalEvent,
    Resource,
    ResourceConfig,
    ResourceCurrentState,
    ResourceRelationship,
    Workspace,
    WorkspaceResource,
)
from app.domains.governance.harness_mapper import (
    BaselineBusyError,
    _BASELINE_PROMOTION_LOCK,
    build_workspace_harness_graph,
    create_harness_mapping_snapshot,
    get_workspace_harness_mapping,
    query_harness_blast_radius,
)
from app.main import app


@pytest.fixture
def isolated_db(tmp_path):
    """Provides a fresh, isolated SQLite test database with all 11 canonical tables."""
    db_file = tmp_path / "test_h1.sqlite3"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def seeded_harness_environment(isolated_db):
    """
    Sets up a realistic multi-repo workspace representing the Daily Ecosystem:
    - Workspace: 'Anyar Retail Daily'
    - Repositories:
        * web-daily (Consumer)
        * backend-pos-daily (Consumer)
        * backend-wms-daily (Consumer)
        * unassigned-repo (Consumer with NO harness links)
    - Harness Components:
        * local-sandbox-gateway (:8090) (SERVICE)
        * sandbox_daily_pos (DATABASE)
        * sandbox_web_daily (DATABASE)
        * local-sandbox-env (ENVIRONMENT)
        * backend-pos-daily-tests (TEST_CONFIG)
    - Relationships:
        * web-daily -> local-sandbox-gateway (DEPENDS_ON)
        * backend-pos-daily -> local-sandbox-gateway (DEPENDS_ON)
        * backend-pos-daily -> sandbox_daily_pos (DEPENDS_ON)
        * backend-wms-daily -> sandbox_daily_pos (DEPENDS_ON)
        * local-sandbox-gateway -> sandbox_daily_pos (DEPENDS_ON)
        * backend-pos-daily-tests -> backend-pos-daily (TESTS)
        * backend-pos-daily -> local-sandbox-env (DEPLOYED_TO)
    """
    db = isolated_db

    ws = Workspace(
        id="ws-daily-001",
        slug="anyar-retail-daily",
        name="Anyar Retail Daily",
        description="Ecosystem Workspace",
        lifecycle_status="ACTIVE",
        root_paths=["C:/laragon/www"],
    )
    db.add(ws)

    # 1. Consumer Repositories
    repo_web = Resource(
        id="res-repo-web",
        resource_type="REPOSITORY",
        canonical_name="web-daily",
        fingerprint="repo_web_daily_fingerprint",
        physical_path="C:/laragon/www/web-daily",
        registry_status="REGISTERED",
    )
    repo_pos = Resource(
        id="res-repo-pos",
        resource_type="REPOSITORY",
        canonical_name="backend-pos-daily",
        fingerprint="repo_pos_daily_fingerprint",
        physical_path="C:/laragon/www/backend-pos-daily",
        registry_status="REGISTERED",
    )
    repo_wms = Resource(
        id="res-repo-wms",
        resource_type="REPOSITORY",
        canonical_name="backend-wms-daily",
        fingerprint="repo_wms_daily_fingerprint",
        physical_path="C:/laragon/www/backend-wms-daily",
        registry_status="REGISTERED",
    )
    repo_unassigned = Resource(
        id="res-repo-orphan",
        resource_type="REPOSITORY",
        canonical_name="standalone-orphan-repo",
        fingerprint="repo_orphan_fingerprint",
        physical_path="C:/laragon/www/standalone-orphan-repo",
        registry_status="REGISTERED",
    )

    # 2. Harness Components
    harness_gw = Resource(
        id="res-harness-gw",
        resource_type="SERVICE",
        canonical_name="local-sandbox-gateway (:8090)",
        fingerprint="svc_local_sandbox_gateway_8090",
        physical_path="C:/laragon/www/local-sandbox",
        registry_status="REGISTERED",
    )
    harness_db_pos = Resource(
        id="res-harness-db-pos",
        resource_type="DATABASE",
        canonical_name="sandbox_daily_pos",
        fingerprint="db_mysql_sandbox_daily_pos",
        registry_status="REGISTERED",
    )
    harness_db_web = Resource(
        id="res-harness-db-web",
        resource_type="DATABASE",
        canonical_name="sandbox_web_daily",
        fingerprint="db_mysql_sandbox_web_daily",
        registry_status="REGISTERED",
    )
    harness_env = Resource(
        id="res-harness-env",
        resource_type="ENVIRONMENT",
        canonical_name="local-sandbox-env (.env.sandbox)",
        fingerprint="env_local_sandbox_profile",
        registry_status="REGISTERED",
    )
    harness_test_pos = Resource(
        id="res-harness-test-pos",
        resource_type="TEST_CONFIG",
        canonical_name="backend-pos-daily-tests",
        fingerprint="test_backend_pos_daily",
        registry_status="REGISTERED",
    )

    all_resources = [
        repo_web, repo_pos, repo_wms, repo_unassigned,
        harness_gw, harness_db_pos, harness_db_web, harness_env, harness_test_pos
    ]
    for r in all_resources:
        db.add(r)

    # Workspace Memberships (ADR-008/ADR-009)
    # Repositories are PRIMARY
    for r in [repo_web, repo_pos, repo_wms, repo_unassigned]:
        db.add(WorkspaceResource(workspace_id=ws.id, resource_id=r.id, association_type="PRIMARY"))
    # Harness items are SHARED
    db.add(WorkspaceResource(workspace_id=ws.id, resource_id=harness_gw.id, association_type="SHARED"))

    # Explicit Relationships (ADR-015, ADR-059)
    relationships = [
        ResourceRelationship(source_resource_id=repo_web.id, target_resource_id=harness_gw.id, relationship_type="DEPENDS_ON"),
        ResourceRelationship(source_resource_id=repo_pos.id, target_resource_id=harness_gw.id, relationship_type="DEPENDS_ON"),
        ResourceRelationship(source_resource_id=repo_pos.id, target_resource_id=harness_db_pos.id, relationship_type="DEPENDS_ON"),
        ResourceRelationship(source_resource_id=repo_wms.id, target_resource_id=harness_db_pos.id, relationship_type="DEPENDS_ON"),
        ResourceRelationship(source_resource_id=harness_gw.id, target_resource_id=harness_db_pos.id, relationship_type="DEPENDS_ON"),
        ResourceRelationship(source_resource_id=harness_gw.id, target_resource_id=harness_db_web.id, relationship_type="DEPENDS_ON"),
        ResourceRelationship(source_resource_id=harness_test_pos.id, target_resource_id=repo_pos.id, relationship_type="TESTS"),
        ResourceRelationship(source_resource_id=repo_pos.id, target_resource_id=harness_env.id, relationship_type="DEPLOYED_TO"),
    ]
    for rel in relationships:
        db.add(rel)

    db.commit()
    return ws


# =========================================================================
# CRITERION 1: All registered harness resources uniquely identified
# =========================================================================
def test_h1_exit_criterion_1_unique_identification(isolated_db, seeded_harness_environment):
    """Verify that all harness resources are uniquely identified and categorized by type."""
    db = isolated_db
    ws = seeded_harness_environment

    graph = build_workspace_harness_graph(db, ws.id)
    harness = graph["harness_components"]

    assert len(harness["gateways"]) == 1
    assert harness["gateways"][0]["canonical_name"] == "local-sandbox-gateway (:8090)"
    assert harness["gateways"][0]["fingerprint"] == "svc_local_sandbox_gateway_8090"

    assert len(harness["databases"]) == 2
    db_names = {d["canonical_name"] for d in harness["databases"]}
    assert "sandbox_daily_pos" in db_names
    assert "sandbox_web_daily" in db_names

    assert len(harness["environments"]) == 1
    assert harness["environments"][0]["canonical_name"] == "local-sandbox-env (.env.sandbox)"

    assert len(harness["test_runners"]) == 1
    assert harness["test_runners"][0]["canonical_name"] == "backend-pos-daily-tests"


# =========================================================================
# CRITERION 2: Explicit ResourceRelationship edges wired
# =========================================================================
def test_h1_exit_criterion_2_explicit_relationship_wiring(isolated_db, seeded_harness_environment):
    """Verify that explicit ResourceRelationship edges are correctly represented without heuristic matching."""
    db = isolated_db
    ws = seeded_harness_environment

    graph = build_workspace_harness_graph(db, ws.id)
    edges = graph["scoped_edges"]

    rel_tuples = {
        (e["source_canonical_name"], e["relationship_type"], e["target_canonical_name"])
        for e in edges
    }

    assert ("web-daily", "DEPENDS_ON", "local-sandbox-gateway (:8090)") in rel_tuples
    assert ("backend-pos-daily", "DEPENDS_ON", "local-sandbox-gateway (:8090)") in rel_tuples
    assert ("backend-pos-daily", "DEPENDS_ON", "sandbox_daily_pos") in rel_tuples
    assert ("backend-wms-daily", "DEPENDS_ON", "sandbox_daily_pos") in rel_tuples
    assert ("local-sandbox-gateway (:8090)", "DEPENDS_ON", "sandbox_daily_pos") in rel_tuples
    assert ("backend-pos-daily-tests", "TESTS", "backend-pos-daily") in rel_tuples
    assert ("backend-pos-daily", "DEPLOYED_TO", "local-sandbox-env (.env.sandbox)") in rel_tuples


# =========================================================================
# CRITERION 3: Bidirectional graph traversal verified
# =========================================================================
def test_h1_exit_criterion_3_bidirectional_traversal(isolated_db, seeded_harness_environment):
    """Verify downstream dependency lookup and upstream blast radius traversal."""
    db = isolated_db
    ws = seeded_harness_environment

    # Downstream: Check backend-pos-daily dependencies
    graph = build_workspace_harness_graph(db, ws.id)
    pos_consumer = next(c for c in graph["consumers"] if c["canonical_name"] == "backend-pos-daily")
    deps = pos_consumer["harness_dependencies"]

    assert "local-sandbox-gateway (:8090)" in deps["gateway"]
    assert "sandbox_daily_pos" in deps["databases"]
    assert "local-sandbox-env (.env.sandbox)" in deps["environment"]
    assert "backend-pos-daily-tests" in deps["tests"]

    # Upstream: Check blast radius of local-sandbox-gateway
    gw = graph["harness_components"]["gateways"][0]
    gw_blast = query_harness_blast_radius(db, ws.id, gw["id"])
    impacted = {c["canonical_name"] for c in gw_blast["impacted_consumers"]}

    assert "web-daily" in impacted
    assert "backend-pos-daily" in impacted
    assert gw_blast["blast_radius_score"] >= 2

    # Upstream: Check blast radius of sandbox_daily_pos (direct + transitive via gateway)
    pos_db = next(d for d in graph["harness_components"]["databases"] if d["canonical_name"] == "sandbox_daily_pos")
    db_blast = query_harness_blast_radius(db, ws.id, pos_db["id"])
    db_impacted = {c["canonical_name"] for c in db_blast["impacted_consumers"]}

    # Direct: backend-pos-daily, backend-wms-daily
    # Transitive via gateway: web-daily
    assert "backend-pos-daily" in db_impacted
    assert "backend-wms-daily" in db_impacted
    assert "web-daily" in db_impacted


# =========================================================================
# CRITERION 4: Unknown / unmapped items flagged as UNASSIGNED
# =========================================================================
def test_h1_exit_criterion_4_unassigned_flagging(isolated_db, seeded_harness_environment):
    """Verify that consumer repositories with zero harness links are flagged as UNASSIGNED."""
    db = isolated_db
    ws = seeded_harness_environment

    graph = build_workspace_harness_graph(db, ws.id)
    unassigned = graph["unassigned_consumers"]

    assert len(unassigned) == 1
    assert unassigned[0]["canonical_name"] == "standalone-orphan-repo"
    assert unassigned[0]["is_unassigned"] is True

    # 3 mapped out of 4 total consumers -> score is 0.75
    assert graph["integrity_score"] == 0.75
    assert graph["summary"]["mapped_consumers"] == 3
    assert graph["summary"]["unassigned_consumers"] == 1


# =========================================================================
# CRITERION 5: Reproducible discovery snapshot with deterministic hash
# =========================================================================
def test_h1_exit_criterion_5_deterministic_snapshot_hash(isolated_db, seeded_harness_environment):
    """Verify that multiple snapshot generations on identical graph state produce identical SHA-256 hashes."""
    db = isolated_db
    ws = seeded_harness_environment

    snap1 = create_harness_mapping_snapshot(db, ws.id, actor="test_runner", note="First run")
    hash1 = snap1["snapshot_hash"]
    assert len(hash1) == 64  # Valid SHA-256 length

    snap2 = create_harness_mapping_snapshot(db, ws.id, actor="test_runner", note="Second run")
    hash2 = snap2["snapshot_hash"]

    assert hash1 == hash2, "Snapshot hash must be 100% deterministic and reproducible across identical graphs"
    assert snap2["revision_number"] == snap1["revision_number"] + 1


# =========================================================================
# CRITERION 6: Zero file mutations on managed resources (Tier 1 Boundary)
# =========================================================================
def test_h1_exit_criterion_6_zero_managed_resource_mutations(isolated_db, seeded_harness_environment, tmp_path):
    """
    Verify strict Tier 1 read-only compliance:
    Creating graph mappings and candidate snapshots does NOT touch, create, or modify any files
    in repository or sandbox directories.
    """
    db = isolated_db
    ws = seeded_harness_environment

    # Create dummy mock filesystem for a repo
    repo_dir = tmp_path / "mock_web_daily"
    repo_dir.mkdir()
    sample_file = repo_dir / "routes.json"
    sample_file.write_text('{"test": true}', encoding="utf-8")
    mtime_before = os.path.getmtime(sample_file)

    # Point repo physical_path to this directory
    repo = db.query(Resource).filter(Resource.canonical_name == "web-daily").first()
    repo.physical_path = str(repo_dir)
    db.commit()

    # Execute graph mapping and snapshotting
    build_workspace_harness_graph(db, ws.id)
    create_harness_mapping_snapshot(db, ws.id)

    # Verify zero mutations
    assert sample_file.exists()
    assert os.path.getmtime(sample_file) == mtime_before
    assert sample_file.read_text(encoding="utf-8") == '{"test": true}'
    assert len(list(repo_dir.iterdir())) == 1  # No temporary or audit files created in managed repo


# =========================================================================
# Concurrency Protection & Candidate Baseline Immutability (ADR-060)
# =========================================================================
def test_baseline_concurrency_lock_and_lifecycle(isolated_db, seeded_harness_environment):
    """
    WP-A Section 3.3 & 4.2 Verification:
    1. _BASELINE_PROMOTION_LOCK is shared with baseline_service._PROMOTION_CONCURRENCY_LOCK.
    2. Concurrency lock prevents concurrent snapshot creation (BaselineBusyError / HTTP 409).
    3. Candidate baseline is STRICTLY inactive (is_active=False).
    4. Pre-existing active baseline is NEVER deactivated by candidate creation.
    5. Monotonic revision sequencing under lock (rev 1, rev 2, ...).
    6. Candidate payloads are immutable.
    7. HistoricalEvent and AuditLog entries are created.
    """
    from app.domains.governance.baseline_service import _PROMOTION_CONCURRENCY_LOCK
    assert _BASELINE_PROMOTION_LOCK is _PROMOTION_CONCURRENCY_LOCK, "Lock identity must be identical"

    db = isolated_db
    ws = seeded_harness_environment

    # 1. Test Mutex Lock Protection
    acquired = _BASELINE_PROMOTION_LOCK.acquire(blocking=False)
    assert acquired is True
    try:
        with pytest.raises(BaselineBusyError, match="Another baseline or harness mapping operation is currently in progress"):
            create_harness_mapping_snapshot(db, ws.id)
    finally:
        _BASELINE_PROMOTION_LOCK.release()

    # Pre-seed an active baseline to verify candidate creation does NOT deactivate it
    gw = db.query(Resource).filter(Resource.canonical_name == "local-sandbox-gateway (:8090)").first()
    anchor_id = gw.id if gw else "res-anchor-gateway"
    active_preexisting = ResourceConfig(
        resource_id=anchor_id,
        workspace_id=ws.id,
        revision_number=1,
        config_payload={"status": "VALIDATED", "config_type": "HARNESS_BASELINE"},
        change_reason="Pre-existing active baseline",
        is_active=True,
    )
    db.add(active_preexisting)
    db.commit()

    # 2. Candidate Baseline Lifecycle & Immutability
    snap1 = create_harness_mapping_snapshot(db, ws.id, actor="engineer_a", note="Baseline Candidate v1")
    assert snap1["status"] == "CANDIDATE"

    cfg1 = db.query(ResourceConfig).filter(ResourceConfig.id == snap1["baseline_id"]).first()
    # WP-A: Candidates are strictly inactive
    assert cfg1.is_active is False
    assert cfg1.revision_number == 2
    payload1_original = dict(cfg1.config_payload)
    assert payload1_original["is_active"] is False

    # Verify pre-existing active baseline remains active (NEVER deactivated)
    db.refresh(active_preexisting)
    assert active_preexisting.is_active is True

    # Create candidate revision 3
    snap2 = create_harness_mapping_snapshot(db, ws.id, actor="engineer_b", note="Baseline Candidate v2")
    cfg2 = db.query(ResourceConfig).filter(ResourceConfig.id == snap2["baseline_id"]).first()

    # Reload cfg1 and active_preexisting from DB
    db.refresh(cfg1)
    db.refresh(active_preexisting)
    assert cfg1.is_active is False
    assert cfg2.is_active is False
    assert cfg2.revision_number == 3
    assert active_preexisting.is_active is True
    # Verify cfg1 payload was NOT mutated (immutability guarantee)
    assert cfg1.config_payload == payload1_original

    # 3. HistoricalEvent and AuditLog verification
    events = db.query(HistoricalEvent).filter(HistoricalEvent.workspace_id == ws.id).all()
    assert len(events) >= 2
    assert all(e.event_type == "HARNESS_MAPPING_SNAPSHOT" for e in events)

    audits = db.query(AuditLog).filter(AuditLog.workspace_id == ws.id).all()
    assert len(audits) >= 2
    assert all(a.action_name == "HARNESS_MAPPING_SNAPSHOT_CREATED" for a in audits)
    assert all(a.risk_level == "READ_ONLY" for a in audits)


# =========================================================================
# Multi-Tenant Workspace Isolation
# =========================================================================
def test_workspace_isolation_scoping(isolated_db, seeded_harness_environment):
    """
    Verify that harness mapping is strictly isolated to the specified workspace:
    Resources from another workspace do not pollute the relational graph.
    """
    db = isolated_db
    ws1 = seeded_harness_environment

    # Create separate workspace ws2
    ws2 = Workspace(
        id="ws-other-002",
        slug="other-workspace",
        name="Other Workspace",
        lifecycle_status="ACTIVE",
    )
    db.add(ws2)

    repo_other = Resource(
        id="res-repo-other",
        resource_type="REPOSITORY",
        canonical_name="other-unrelated-repo",
        fingerprint="repo_other_fingerprint",
        registry_status="REGISTERED",
    )
    db.add(repo_other)
    db.add(WorkspaceResource(workspace_id=ws2.id, resource_id=repo_other.id, association_type="PRIMARY"))
    db.commit()

    # Query ws1
    graph1 = build_workspace_harness_graph(db, ws1.id)
    ws1_consumer_names = {c["canonical_name"] for c in graph1["consumers"]}
    assert "other-unrelated-repo" not in ws1_consumer_names

    # Query ws2
    graph2 = build_workspace_harness_graph(db, ws2.id)
    ws2_consumer_names = {c["canonical_name"] for c in graph2["consumers"]}
    assert ws2_consumer_names == {"other-unrelated-repo"}
    assert graph2["integrity_score"] == 0.0  # other-unrelated-repo has zero harness links


# =========================================================================
# API Endpoints Integration Verification
# =========================================================================
def test_api_harness_endpoints(isolated_db, seeded_harness_environment, monkeypatch):
    """Verify REST API routes for mapping, snapshot, and blast-radius."""
    db = isolated_db
    ws = seeded_harness_environment

    # Override get_db dependency to use isolated_db
    from app.db.session import get_db
    from app.api.v1.router import get_current_user
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: {
        "sub": "local-operator",
        "username": "local-operator",
        "role": "operator",
        "roles": ["operator"],
        "permissions": [
            "baseline:candidate:create",
            "baseline:promote",
            "baseline:deactivate",
        ],
        "is_operator": True,
    }
    client = TestClient(app)

    try:
        # 1. GET /api/v1/workspaces/{workspace_id}/harness/mapping
        resp = client.get(f"/api/v1/workspaces/{ws.id}/harness/mapping")
        assert resp.status_code == 200
        data = resp.json()
        assert "graph" in data
        assert data["graph"]["workspace_slug"] == "anyar-retail-daily"
        assert data["graph"]["integrity_score"] == 0.75

        # 2. POST /api/v1/workspaces/{workspace_id}/harness/snapshot
        snap_resp = client.post(
            f"/api/v1/workspaces/{ws.id}/harness/snapshot",
            json={"actor": "rest_tester", "note": "API integration snapshot"},
        )
        assert snap_resp.status_code == 200
        snap_data = snap_resp.json()
        assert snap_data["status"] == "CANDIDATE"
        assert snap_data["revision_number"] >= 1
        assert len(snap_data["snapshot_hash"]) == 64

        # 3. GET /api/v1/workspaces/{workspace_id}/harness/blast-radius/{resource_id}
        gw_id = data["graph"]["harness_components"]["gateways"][0]["id"]
        br_resp = client.get(f"/api/v1/workspaces/{ws.id}/harness/blast-radius/{gw_id}")
        assert br_resp.status_code == 200
        br_data = br_resp.json()
        assert br_data["blast_radius_score"] >= 2
        assert "impacted_consumers" in br_data

        # 4. Non-existent workspace 404 check
        err_resp = client.get("/api/v1/workspaces/ws-non-existent/harness/mapping")
        assert err_resp.status_code == 404

    finally:
        app.dependency_overrides.clear()
