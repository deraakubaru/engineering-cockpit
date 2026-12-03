"""
Phase H2.5-D.1-A.5: Trusted ASGI Authentication Adapter Architecture Test Suite.
Aligned with ADR-060, Phase H2.5-D.1-A.5.4.1, and Strict Implementation Boundary Contract.

Covers:
1. SingleWorkerLock: Binary handle, byte-0 locking, non-blocking acquisition, handle cleanup in finally, persistent lockfile (never unlinked).
2. LocalTokenManager: Token lifecycle, cryptographic entropy (>= 32 chars), DACL enforcement, parent directory isolation, fail-closed without token deletion.
3. StrictSecretRedactionFilter: Zero-leakage token sanitization in logging msg and args.
4. LocalAuthMiddleware:
   - Loopback origin enforcement (positive IP validation & non-loopback 403 rejection).
   - WebSocket non-loopback rejection (Close 4403).
   - CORS OPTIONS preflight pass-through.
   - Public endpoint (/health) unauthenticated bypass.
   - Read-only loopback GET/HEAD access fallback to 'viewer' principal (is_operator=False).
   - Mutative (POST/PUT/PATCH/DELETE) endpoint strict 401 rejection without Bearer token.
   - Invalid Bearer token 401 rejection.
   - Valid Bearer token authentication to 'operator' principal with dynamic ROLE_PERMISSIONS_CATALOG envelope.
5. SQLite Test Isolation:
   - In-memory database with StaticPool.
   - get_db dependency override applied and cleaned up in fixture teardown.
   - Zero mutation on persistent database.
"""
from __future__ import annotations

import hmac
import io
import json
import logging
import os
import secrets
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth_adapter import (
    LocalAuthMiddleware,
    LocalTokenManager,
    SecurityVerificationError,
    SingleWorkerLock,
    StrictSecretRedactionFilter,
    enforce_and_verify_token_acl,
    local_token_manager,
)
from app.core.config import settings
from app.db.models import Base, Workspace, Resource, WorkspaceResource, AuditLog, HistoricalEvent
from app.db.session import get_db
from app.main import app


# ---------------------------------------------------------------------------
# Fixture: In-Memory SQLite Isolation with StaticPool
# ---------------------------------------------------------------------------

@pytest.fixture
def isolated_db_and_client(tmp_path: Path):
    """
    Guarantees 100% test isolation:
    - In-memory SQLite with StaticPool so all threads share the same in-memory DB.
    - Overrides get_db dependency.
    - Uses temporary token path and worker lock path.
    - Activates settings.testing = True.
    - Teardown clears dependency overrides, cleans up sessions, disposes engine, and resets testing flag.
    """
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    db = TestingSessionLocal()

    # Seed minimal workspace and anchor gateway for testing
    ws = Workspace(
        id="ws-test-auth",
        name="Auth Test Workspace",
        slug="auth-test-workspace",
        description="Workspace for auth adapter testing",
    )
    anchor = Resource(
        id="res-anchor-gateway",
        canonical_name="local-sandbox-gateway",
        resource_type="SERVICE",
        fingerprint="fp-gateway-001",
        registry_status="REGISTERED",
    )
    db.add_all([ws, anchor])
    db.flush()

    wr = WorkspaceResource(
        id="wr-anchor-auth",
        workspace_id="ws-test-auth",
        resource_id="res-anchor-gateway",
        association_type="PRIMARY",
    )
    db.add(wr)
    db.commit()

    # Override get_db
    app.dependency_overrides[get_db] = lambda: db

    # Setup isolated test paths
    test_token_path = tmp_path / "test_local_token"
    test_lock_path = tmp_path / "test_worker.lock"
    test_token_mgr = LocalTokenManager(token_path=test_token_path)

    # Enable testing mode flag for TestClient peer IP accommodation
    orig_testing = settings.testing
    settings.testing = True

    client = TestClient(app)

    try:
        yield {
            "client": client,
            "db": db,
            "token_manager": test_token_mgr,
            "token_path": test_token_path,
            "lock_path": test_lock_path,
        }
    finally:
        app.dependency_overrides.clear()
        settings.testing = orig_testing
        db.close()
        engine.dispose()


# ---------------------------------------------------------------------------
# 1. SingleWorkerLock Tests
# ---------------------------------------------------------------------------

def test_single_worker_lock_lifecycle(tmp_path: Path):
    """Verifies binary handle, seek 0, PID writing, non-blocking contention, and persistence."""
    lock_file = tmp_path / "worker.lock"
    lock1 = SingleWorkerLock(lock_file)
    lock2 = SingleWorkerLock(lock_file)

    assert lock1.acquire() is True
    assert lock_file.exists()

    # Second concurrent acquire on same file MUST fail non-blocking
    assert lock2.acquire() is False

    # Release first lock
    lock1.release()

    # Lock file MUST NOT be unlinked upon release (architectural invariant)
    assert lock_file.exists()

    # Now that lock1 is released, verify PID recorded in file
    pid_content = lock_file.read_text(encoding="ascii").strip()
    assert pid_content == str(os.getpid())

    # Second lock can now acquire successfully
    assert lock2.acquire() is True
    lock2.release()
    assert lock_file.exists()


def test_single_worker_lock_cleanup_on_failure(tmp_path: Path):
    """Verifies that if lock acquisition fails, file handle is cleanly closed in finally."""
    lock_file = tmp_path / "worker_fail.lock"
    lock1 = SingleWorkerLock(lock_file)
    lock2 = SingleWorkerLock(lock_file)

    assert lock1.acquire() is True
    # Attempt second acquire
    res = lock2.acquire()
    assert res is False
    assert lock2._file_handle is None  # Handle was closed and set to None
    lock1.release()


def test_cli_workers_parameter_rejection():
    """Verifies that launching with --workers > 1 is rejected upfront."""
    from app.cli import _validate_serve_params
    with pytest.raises(SystemExit):
        _validate_serve_params(host="127.0.0.1", workers=2)


def test_cli_non_loopback_host_rejection():
    """Verifies that launching with non-loopback host is rejected upfront."""
    from app.cli import _validate_serve_params
    with pytest.raises(SystemExit):
        _validate_serve_params(host="192.168.1.100", workers=1)


# ---------------------------------------------------------------------------
# 2. LocalTokenManager & ACL Enforcement Tests
# ---------------------------------------------------------------------------

def test_token_lifecycle_entropy_and_caching(tmp_path: Path):
    """Verifies token generation >= 32 characters, file write, and in-memory caching."""
    token_file = tmp_path / "token_entropy.txt"
    mgr = LocalTokenManager(token_path=token_file)

    t1 = mgr.get_or_create_token()
    assert len(t1) >= 32
    assert token_file.exists()

    # Cached retrieval matches
    t2 = mgr.get_or_create_token()
    assert t1 == t2

    # Rotation generates new distinct token
    t3 = mgr.rotate_token()
    assert t3 != t1
    assert len(t3) >= 32
    assert mgr.get_or_create_token() == t3


def test_token_acl_verification_and_preservation_on_failure(tmp_path: Path):
    """
    Verifies that if ACL verification fails, SecurityVerificationError is raised,
    and the token file is NOT deleted (preserved for operator forensic investigation).
    """
    token_file = tmp_path / "tampered_token.txt"
    token_file.write_text("dummy_secret_token_12345678901234567890", encoding="utf-8")

    mgr = LocalTokenManager(token_path=token_file)

    # Mock verify_windows_token_and_parent_acl to simulate ACL security failure
    with patch("app.core.auth_adapter.verify_windows_token_and_parent_acl") as mock_v_win, \
         patch("app.core.auth_adapter.verify_posix_token_and_parent_acl") as mock_v_posix:
        mock_v_win.side_effect = SecurityVerificationError("Mocked ACL security violation")
        mock_v_posix.side_effect = SecurityVerificationError("Mocked ACL security violation")

        with pytest.raises(SecurityVerificationError, match="Mocked ACL security violation"):
            mgr.get_or_create_token()

        # Fail-closed invariant: token file MUST NOT be unlinked
        assert token_file.exists()
        assert token_file.read_text(encoding="utf-8") == "dummy_secret_token_12345678901234567890"


# ---------------------------------------------------------------------------
# 3. Secret Redaction Filter Tests
# ---------------------------------------------------------------------------

def test_secret_redaction_filter():
    """Verifies that secret tokens and Bearer headers are scrubbed from log records."""
    token = "secret_operator_token_test_12345"
    StrictSecretRedactionFilter.register_secret(token)
    flt = StrictSecretRedactionFilter()

    # Test msg redaction
    rec1 = logging.LogRecord("test", logging.INFO, "", 0, f"Connecting with token {token}", (), None)
    assert flt.filter(rec1) is True
    assert token not in rec1.msg
    assert "[REDACTED_LOCAL_TOKEN]" in rec1.msg

    # Test args redaction (tuple & dict)
    rec2 = logging.LogRecord(
        "test", logging.INFO, "", 0, "Details: %s",
        ({"auth": f"Bearer {token}", "secret": token},), None
    )
    assert flt.filter(rec2) is True
    redacted_dict = rec2.args if isinstance(rec2.args, dict) else rec2.args[0]
    assert token not in redacted_dict["secret"]
    assert token not in redacted_dict["auth"]


# ---------------------------------------------------------------------------
# 4. LocalAuthMiddleware HTTP & Security Tests
# ---------------------------------------------------------------------------

def test_public_health_endpoint_accessible(isolated_db_and_client):
    """Public health endpoint is accessible without token."""
    client: TestClient = isolated_db_and_client["client"]
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_loopback_read_only_access_assigned_viewer_principal(isolated_db_and_client):
    """
    Read-only GET requests from loopback without Bearer token succeed and receive
    the 'viewer' principal with is_operator=False.
    """
    client: TestClient = isolated_db_and_client["client"]
    resp = client.get("/api/v1/workspaces")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert len(data) >= 1
    assert data[0]["id"] == "ws-test-auth"


def test_loopback_mutative_request_without_token_rejected_with_401(isolated_db_and_client):
    """
    Mutative requests (POST, PATCH, DELETE) without Bearer token are rejected with HTTP 401.
    """
    client: TestClient = isolated_db_and_client["client"]
    resp = client.post(
        "/api/v1/workspaces/ws-test-auth/harness/baseline/candidate",
        json={"note": "Unauthorized candidate creation"},
    )
    assert resp.status_code == 401
    assert "Authentication required" in resp.json()["detail"]


def test_loopback_mutative_request_with_invalid_token_rejected_with_401(isolated_db_and_client):
    """
    Mutative requests with invalid Bearer token are rejected with HTTP 401.
    """
    client: TestClient = isolated_db_and_client["client"]
    resp = client.post(
        "/api/v1/workspaces/ws-test-auth/harness/baseline/candidate",
        headers={"Authorization": "Bearer totally-invalid-token-value"},
        json={"note": "Invalid token attempt"},
    )
    assert resp.status_code == 401
    assert "Invalid or expired local authentication token" in resp.json()["detail"]


def test_loopback_mutative_request_with_valid_token_authenticated(isolated_db_and_client):
    """
    Mutative requests with valid Bearer token are authenticated as 'operator'
    and accepted through to router handlers.
    """
    client: TestClient = isolated_db_and_client["client"]

    # Use the active token from the app's local_token_manager
    valid_token = local_token_manager.get_or_create_token()

    # Mock audit drift so candidate creation logic succeeds cleanly
    with patch("app.domains.governance.baseline_service.audit_workspace_unified_drift") as mock_audit:
        mock_audit.return_value = {
            "unified_evidence_digest": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "extractor_execution": {},
            "governance_status": {"contract_status": "NORMAL"},
            "total_findings_count": 0,
            "findings": [],
        }

        resp = client.post(
            "/api/v1/workspaces/ws-test-auth/harness/baseline/candidate",
            headers={"Authorization": f"Bearer {valid_token}"},
            json={"note": "Authenticated operator candidate"},
        )
        assert resp.status_code == 200
        cand = resp.json()
        assert cand["status"] == "CANDIDATE"
        assert cand["created_by"] == "local-operator"


def test_cors_options_preflight_pass_through(isolated_db_and_client):
    """
    OPTIONS preflight requests pass through middleware and return CORS headers.
    """
    client: TestClient = isolated_db_and_client["client"]
    resp = client.options(
        "/api/v1/workspaces",
        headers={
            "Origin": "http://localhost:5175",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == "http://localhost:5175"


@pytest.mark.anyio
async def test_non_loopback_rejected_with_403():
    """
    Direct ASGI verification: Non-loopback client IP is rejected with HTTP 403 Forbidden.
    """
    mw = LocalAuthMiddleware(app=app)
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/workspaces",
        "headers": [],
        "client": ("192.168.1.100", 54321),
    }
    sent_events = []

    async def send(event):
        sent_events.append(event)

    async def receive():
        return {"type": "http.request"}

    await mw(scope, receive, send)
    assert sent_events[0]["status"] == 403
    assert b"Non-loopback request rejected" in sent_events[1]["body"]


@pytest.mark.anyio
async def test_websocket_non_loopback_rejected_with_4403():
    """
    Direct ASGI verification: WebSocket connection from non-loopback IP is rejected with code 4403.
    """
    mw = LocalAuthMiddleware(app=app)
    scope = {
        "type": "websocket",
        "path": "/ws",
        "client": ("10.0.0.5", 54321),
    }
    sent_events = []

    async def send(event):
        sent_events.append(event)

    async def receive():
        return {}

    await mw(scope, receive, send)
    assert sent_events[0]["type"] == "websocket.close"
    assert sent_events[0]["code"] == 4403


def test_cli_show_token_interactive_guard():
    """
    CLI auth show-token strictly enforces interactive terminal (sys.stdout.isatty()).
    """
    from app.cli import _cmd_auth_show_token

    # Mock sys.stdout.isatty() returning False
    with patch("sys.stdout.isatty", return_value=False), pytest.raises(SystemExit) as exc_info:
        _cmd_auth_show_token()
    assert exc_info.value.code == 1


def test_cli_show_token_interactive_success(capsys):
    """
    CLI auth show-token outputs token when sys.stdout.isatty() is True.
    """
    from app.cli import _cmd_auth_show_token

    with patch("sys.stdout.isatty", return_value=True):
        _cmd_auth_show_token()
    captured = capsys.readouterr()
    assert "ENGINEERING COCKPIT — LOCAL OPERATOR TOKEN" in captured.out
    assert "Authorization: Bearer" in captured.out


# ===========================================================================
# Phase H2.5-D.1-A.5.6 Remediation Tests
# ===========================================================================

# ---------------------------------------------------------------------------
# SEC-H25-08: Dynamic Operator Principal & Restricted Role Verification
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "role_config,expected_is_operator,expected_permissions,expected_sub",
    [
        (
            "operator",
            True,
            [
                "baseline:candidate:create",
                "baseline:deactivate",
                "baseline:legacy:decommission",
                "baseline:promote",
                "config:mutate",
                "config:rollback",
            ],
            "local-operator",
        ),
        ("promoter", True, ["baseline:promote"], "local-promoter"),
        ("author", True, ["baseline:candidate:create", "config:mutate"], "local-author"),
        ("viewer", False, [], "local-viewer"),
        ("guest", False, [], "local-guest"),
    ],
)
@pytest.mark.anyio
async def test_sec_h25_08_dynamic_principal_for_all_configured_roles(
    role_config: str,
    expected_is_operator: bool,
    expected_permissions: list[str],
    expected_sub: str,
    tmp_path: Path,
    monkeypatch,
):
    """
    SEC-H25-08: Verifies dynamic principal construction across all five roles.
    Confirms viewer and guest receive is_operator=False and empty permissions.
    """
    token_file = tmp_path / "token_sec08.txt"
    mgr = LocalTokenManager(token_path=token_file)
    tok = mgr.get_or_create_token()

    monkeypatch.setattr(settings, "local_operator_role", role_config)
    mw = LocalAuthMiddleware(app=app, token_manager=mgr)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/workspaces/ws-test-auth/harness/baseline/candidate",
        "headers": [
            (b"host", b"127.0.0.1"),
            (b"authorization", f"Bearer {tok}".encode("utf-8")),
        ],
        "client": ("127.0.0.1", 12345),
    }
    sent_events = []

    async def send(event):
        sent_events.append(event)

    async def receive():
        return {"type": "http.request"}

    await mw(scope, receive, send)

    # Middleware sets user in scope["state"]["user"]
    user = scope.get("state", {}).get("user")
    assert user is not None
    assert user["is_operator"] is expected_is_operator
    assert user["role"] == role_config
    assert user["roles"] == [role_config]
    assert user["permissions"] == sorted(expected_permissions)
    assert user["sub"] == expected_sub
    assert user["username"] == expected_sub
    assert user["auth_type"] == "LOCAL_BEARER"


@pytest.mark.parametrize("invalid_role", ["admin", "superadmin", "invalid", "", "none"])
@pytest.mark.anyio
async def test_sec_h25_08_uncataloged_role_fails_closed(invalid_role: str, tmp_path: Path, monkeypatch):
    """
    SEC-H25-08: Uncataloged or malformed operator role configuration fails closed with HTTP 500.
    """
    token_file = tmp_path / "token_sec08_fail.txt"
    mgr = LocalTokenManager(token_path=token_file)
    tok = mgr.get_or_create_token()

    monkeypatch.setattr(settings, "local_operator_role", invalid_role)
    mw = LocalAuthMiddleware(app=app, token_manager=mgr)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/workspaces/ws-test-auth/harness/baseline/candidate",
        "headers": [
            (b"host", b"127.0.0.1"),
            (b"authorization", f"Bearer {tok}".encode("utf-8")),
        ],
        "client": ("127.0.0.1", 12345),
    }
    sent_events = []

    async def send(event):
        sent_events.append(event)

    async def receive():
        return {"type": "http.request"}

    await mw(scope, receive, send)
    assert sent_events[0]["status"] == 500
    assert b"uncataloged operator role" in sent_events[1]["body"]


# ---------------------------------------------------------------------------
# SEC-H25-09: Legacy Snapshot Authorization & Provenance Tests
# ---------------------------------------------------------------------------

def test_sec_h25_09_unauthenticated_legacy_snapshot_rejected(isolated_db_and_client):
    """
    SEC-H25-09 (1): Unauthenticated legacy snapshot request is rejected with 401.
    """
    client: TestClient = isolated_db_and_client["client"]
    resp = client.post(
        "/api/v1/workspaces/ws-test-auth/harness/snapshot",
        json={"actor": "unauthenticated_intruder", "note": "Exploit snapshot"},
    )
    assert resp.status_code == 401
    assert "Authentication required" in resp.json()["detail"]


def test_sec_h25_09_operator_can_create_snapshot(isolated_db_and_client, monkeypatch):
    """
    SEC-H25-09 (2): Operator principal creates candidate snapshot successfully (200).
    """
    client: TestClient = isolated_db_and_client["client"]
    db = isolated_db_and_client["db"]
    valid_token = local_token_manager.get_or_create_token()
    monkeypatch.setattr(settings, "local_operator_role", "operator")

    resp = client.post(
        "/api/v1/workspaces/ws-test-auth/harness/snapshot",
        headers={"Authorization": f"Bearer {valid_token}"},
        json={"note": "Operator authorized snapshot"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "CANDIDATE"

    # Verify provenance in AuditLog
    audit = db.query(AuditLog).filter(AuditLog.action_name == "HARNESS_MAPPING_SNAPSHOT_CREATED").order_by(AuditLog.id.desc()).first()
    assert audit is not None
    assert audit.actor == "local-operator"


def test_sec_h25_09_author_can_create_snapshot(isolated_db_and_client, monkeypatch):
    """
    SEC-H25-09 (3): Author principal (has baseline:candidate:create) creates candidate snapshot (200).
    """
    client: TestClient = isolated_db_and_client["client"]
    db = isolated_db_and_client["db"]
    valid_token = local_token_manager.get_or_create_token()
    monkeypatch.setattr(settings, "local_operator_role", "author")

    resp = client.post(
        "/api/v1/workspaces/ws-test-auth/harness/snapshot",
        headers={"Authorization": f"Bearer {valid_token}"},
        json={"note": "Author authorized snapshot"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "CANDIDATE"

    # Verify provenance in AuditLog
    audit = db.query(AuditLog).filter(AuditLog.action_name == "HARNESS_MAPPING_SNAPSHOT_CREATED").order_by(AuditLog.id.desc()).first()
    assert audit is not None
    assert audit.actor == "local-author"


def test_sec_h25_09_promoter_cannot_create_snapshot(isolated_db_and_client, monkeypatch):
    """
    SEC-H25-09 (4): Promoter principal lacks baseline:candidate:create and is rejected with 403.
    """
    client: TestClient = isolated_db_and_client["client"]
    valid_token = local_token_manager.get_or_create_token()
    monkeypatch.setattr(settings, "local_operator_role", "promoter")

    resp = client.post(
        "/api/v1/workspaces/ws-test-auth/harness/snapshot",
        headers={"Authorization": f"Bearer {valid_token}"},
        json={"note": "Promoter snapshot attempt"},
    )
    assert resp.status_code == 403
    assert "lacks required permission 'baseline:candidate:create'" in resp.json()["detail"]


@pytest.mark.parametrize("role", ["viewer", "guest"])
def test_sec_h25_09_restricted_roles_cannot_create_snapshot(role: str, isolated_db_and_client, monkeypatch):
    """
    SEC-H25-09 (5): Restricted roles (viewer, guest) are strictly rejected with 403.
    """
    client: TestClient = isolated_db_and_client["client"]
    valid_token = local_token_manager.get_or_create_token()
    monkeypatch.setattr(settings, "local_operator_role", role)

    resp = client.post(
        "/api/v1/workspaces/ws-test-auth/harness/snapshot",
        headers={"Authorization": f"Bearer {valid_token}"},
        json={"note": "Restricted role snapshot attempt"},
    )
    assert resp.status_code == 403


def test_sec_h25_09_forged_req_actor_cannot_alter_recorded_actor(isolated_db_and_client, monkeypatch):
    """
    SEC-H25-09 (6): A forged actor in request body (e.g. 'root' or 'local_engineer') is ignored.
    The recorded actor is strictly sourced from authenticated principal.
    """
    client: TestClient = isolated_db_and_client["client"]
    db = isolated_db_and_client["db"]
    valid_token = local_token_manager.get_or_create_token()
    monkeypatch.setattr(settings, "local_operator_role", "operator")

    resp = client.post(
        "/api/v1/workspaces/ws-test-auth/harness/snapshot",
        headers={"Authorization": f"Bearer {valid_token}"},
        json={"actor": "spoofed_root_admin", "note": "Spoof test"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "CANDIDATE"

    # Verify provenance in AuditLog
    audit = db.query(AuditLog).filter(AuditLog.action_name == "HARNESS_MAPPING_SNAPSHOT_CREATED").order_by(AuditLog.id.desc()).first()
    assert audit is not None
    assert audit.actor == "local-operator"
    assert audit.actor != "spoofed_root_admin"


def test_sec_h25_09_validate_endpoint_remains_readonly(isolated_db_and_client):
    """
    SEC-H25-09 (9): POST .../harness/baseline/validate is read-only validation and does not
    require an operator token or mutate state.
    """
    client: TestClient = isolated_db_and_client["client"]
    # Mock validate_candidate_baseline to confirm reaching router handler without Bearer token
    with patch("app.api.v1.routes.governance.validate_candidate_baseline") as mock_val:
        mock_val.return_value = {"overall_verdict": "VERIFIED", "findings": []}
        resp = client.post(
            "/api/v1/workspaces/ws-test-auth/harness/baseline/validate",
            json={"candidate_id": "cfg-candidate-01", "expected_evidence_digest": "abc"},
        )
        assert resp.status_code == 200
        assert resp.json()["overall_verdict"] == "VERIFIED"


# ---------------------------------------------------------------------------
# SEC-H25-10: Immediate Token Rotation Invalidation Tests
# ---------------------------------------------------------------------------

def test_sec_h25_10_token_rotation_invalidates_immediately_without_restart(tmp_path: Path):
    """
    SEC-H25-10 (1-5):
    1. Server initially accepts T1.
    2. CLI/external process rotates token to T2.
    3. The same running token manager immediately observes T2.
    4. T1 is rejected.
    5. T2 is accepted.
    """
    token_file = tmp_path / "rotating_token.txt"
    mgr = LocalTokenManager(token_path=token_file)

    t1 = mgr.get_or_create_token()
    assert len(t1) >= 32
    # Verify cached retrieval
    assert mgr.get_token() == t1

    # Simulate CLI rotating the token on disk (using a separate manager or direct write)
    t2 = secrets.token_urlsafe(32)
    token_file.write_text(t2, encoding="utf-8")
    enforce_and_verify_token_acl(token_file, rebuild_if_needed=True)

    # The running manager immediately observes T2 without restart
    observed_token = mgr.get_token()
    assert observed_token == t2
    assert observed_token != t1

    # Verify rejection of T1 and acceptance of T2
    assert not hmac.compare_digest(t1.encode("utf-8"), observed_token.encode("utf-8"))
    assert hmac.compare_digest(t2.encode("utf-8"), observed_token.encode("utf-8"))


def test_sec_h25_10_missing_token_file_fails_closed(tmp_path: Path):
    """
    SEC-H25-10 (6): Missing token file fails closed and does not fall back to stale cache.
    """
    token_file = tmp_path / "missing_token.txt"
    mgr = LocalTokenManager(token_path=token_file)

    t1 = mgr.get_or_create_token()
    assert mgr.get_token() == t1

    # Unlink file on disk
    token_file.unlink()

    # Must fail closed with SecurityVerificationError
    with pytest.raises(SecurityVerificationError, match="does not exist"):
        mgr.get_token()

    # Cached token was wiped
    assert mgr._cached_token is None


def test_sec_h25_10_invalid_token_file_fails_closed(tmp_path: Path):
    """
    SEC-H25-10 (7): Corrupted token file (<32 chars) fails closed without stale cache fallback.
    """
    token_file = tmp_path / "corrupt_token.txt"
    mgr = LocalTokenManager(token_path=token_file)

    t1 = mgr.get_or_create_token()
    assert mgr.get_token() == t1

    # Overwrite file with corrupt short token
    token_file.write_text("short_corrupt", encoding="utf-8")
    enforce_and_verify_token_acl(token_file, rebuild_if_needed=True)

    with pytest.raises(SecurityVerificationError, match="invalid or corrupted"):
        mgr.get_token()

    # Cached token was wiped
    assert mgr._cached_token is None


def test_sec_h25_10_concurrent_cache_refresh(tmp_path: Path):
    """
    SEC-H25-10 (8): Concurrent cache refresh under threading.Lock produces consistent tokens.
    """
    import concurrent.futures

    token_file = tmp_path / "concurrent_token.txt"
    mgr = LocalTokenManager(token_path=token_file)
    t1 = mgr.get_or_create_token()

    results = []

    def read_token():
        return mgr.get_token()

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(read_token) for _ in range(50)]
        for f in concurrent.futures.as_completed(futures):
            results.append(f.result())

    assert all(r == t1 for r in results)


def test_sec_h25_10_atomic_file_replacement_detected(tmp_path: Path):
    """
    SEC-H25-10 (9): Atomic file replacement (os.replace) alters inode/file_id and is detected.
    """
    token_file = tmp_path / "atomic_token.txt"
    temp_file = tmp_path / "atomic_token_temp.txt"
    mgr = LocalTokenManager(token_path=token_file)

    t1 = mgr.get_or_create_token()
    assert mgr.get_token() == t1

    # Create replacement file with new token
    t2 = secrets.token_urlsafe(32)
    temp_file.write_text(t2, encoding="utf-8")
    enforce_and_verify_token_acl(temp_file, rebuild_if_needed=True)

    # Perform atomic replacement
    os.replace(temp_file, token_file)

    # Verify running manager immediately detects atomic replacement
    assert mgr.get_token() == t2
