"""Active-baseline lookup is anchor- and type-scoped; lifecycle conflicts surface as 409.

resource_configs also stores non-baseline configs (toolchain overrides). Before the fix,
GET /baseline/active and POST /baseline/deactivate took the first active row in the
workspace, so they could return or deactivate a PHP toolchain config.
"""
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import Resource, ResourceConfig, Workspace, WorkspaceResource

LEGACY_HASH = "a" * 64


def _setup(db: Session) -> tuple[str, Resource, Resource]:
    ws = Workspace(slug="ws-scope", name="ws-scope")
    db.add(ws)
    db.commit()
    gateway = Resource(canonical_name="gateway", resource_type="SERVICE", fingerprint="fp-gw", registry_status="REGISTERED")
    repo = Resource(canonical_name="repo", resource_type="REPOSITORY", fingerprint="fp-repo", registry_status="REGISTERED")
    db.add_all([gateway, repo])
    db.commit()
    db.add_all([
        WorkspaceResource(workspace_id=ws.id, resource_id=gateway.id),
        WorkspaceResource(workspace_id=ws.id, resource_id=repo.id),
    ])
    # A toolchain override that is active but is not a baseline.
    db.add(ResourceConfig(
        resource_id=repo.id, workspace_id=ws.id, revision_number=1, is_active=True,
        config_payload={"toolchain_binary_path": "C:/php/php.exe", "framework": "Laravel"},
        change_reason="toolchain",
    ))
    db.commit()
    return ws.id, gateway, repo


def _toolchain(db: Session) -> ResourceConfig:
    db.expire_all()
    return db.query(ResourceConfig).filter(ResourceConfig.change_reason == "toolchain").one()


def test_active_ignores_non_baseline_configs(client: TestClient, db_session: Session) -> None:
    ws_id, _, _ = _setup(db_session)

    body = client.get(f"/api/v1/workspaces/{ws_id}/harness/baseline/active").json()
    assert body == {"has_active_baseline": False, "active_baseline": None}


def test_deactivate_never_touches_toolchain_config(client: TestClient, db_session: Session) -> None:
    ws_id, _, _ = _setup(db_session)

    resp = client.post(f"/api/v1/workspaces/{ws_id}/harness/baseline/deactivate", json={})
    assert resp.status_code == 404
    assert _toolchain(db_session).is_active is True


def test_active_and_deactivate_target_modern_baseline_on_anchor(client: TestClient, db_session: Session) -> None:
    ws_id, gateway, _ = _setup(db_session)
    modern = ResourceConfig(
        resource_id=gateway.id, workspace_id=ws_id, revision_number=3, is_active=True,
        config_payload={"config_type": "HARNESS_BASELINE", "status": "VALIDATED", "snapshot_hash": "b" * 64},
    )
    db_session.add(modern)
    db_session.commit()

    active = client.get(f"/api/v1/workspaces/{ws_id}/harness/baseline/active").json()
    assert active["active_baseline"]["id"] == modern.id
    assert active["active_baseline"]["config_type"] == "HARNESS_BASELINE"

    resp = client.post(f"/api/v1/workspaces/{ws_id}/harness/baseline/deactivate", json={"reason": "test"})
    assert resp.status_code == 200
    assert resp.json()["baseline_id"] == modern.id
    db_session.refresh(modern)
    assert modern.is_active is False
    assert _toolchain(db_session).is_active is True


def test_legacy_active_is_reported_and_cannot_be_plainly_deactivated(
    client: TestClient, db_session: Session
) -> None:
    ws_id, gateway, _ = _setup(db_session)
    legacy = ResourceConfig(
        resource_id=gateway.id, workspace_id=ws_id, revision_number=2, is_active=True,
        config_payload={"status": "CANDIDATE", "snapshot_hash": LEGACY_HASH, "summary": {"mapped_consumers": 1}},
    )
    db_session.add(legacy)
    db_session.commit()

    active = client.get(f"/api/v1/workspaces/{ws_id}/harness/baseline/active").json()
    assert active["active_baseline"]["id"] == legacy.id
    assert active["active_baseline"]["config_type"] == "LEGACY_H1"

    resp = client.post(f"/api/v1/workspaces/{ws_id}/harness/baseline/deactivate", json={})
    assert resp.status_code == 409
    assert resp.json()["detail"]["error_code"] == "E_LEGACY_REQUIRES_DECOMMISSION"
    db_session.refresh(legacy)
    assert legacy.is_active is True


def test_validate_against_legacy_anchor_is_a_structured_409(client: TestClient, db_session: Session) -> None:
    ws_id, gateway, _ = _setup(db_session)
    db_session.add(ResourceConfig(
        resource_id=gateway.id, workspace_id=ws_id, revision_number=2, is_active=True,
        config_payload={"status": "CANDIDATE", "snapshot_hash": LEGACY_HASH, "summary": {}},
    ))
    db_session.commit()

    cand = client.post(f"/api/v1/workspaces/{ws_id}/harness/baseline/candidate", json={"note": "t"})
    assert cand.status_code == 200, cand.text
    cid = cand.json()["candidate_id"]
    digest = cand.json()["config_payload"]["unified_evidence_digest"]

    resp = client.post(f"/api/v1/workspaces/{ws_id}/harness/baseline/validate",
                       json={"candidate_id": cid, "expected_evidence_digest": digest})
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["error_code"]

    resp = client.post(f"/api/v1/workspaces/{ws_id}/harness/baseline/promote", json={
        "candidate_id": cid, "expected_evidence_digest": digest,
        "expected_active_id": None, "expected_active_revision": None,
    })
    assert resp.status_code in (409, 422), resp.text
