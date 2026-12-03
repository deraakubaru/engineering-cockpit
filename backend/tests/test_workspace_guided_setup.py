from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import Resource, ResourceCurrentState, Workspace, WorkspaceResource, AuditLog


def test_preview_scan_workspace_roots(client: TestClient, tmp_path: Path):
    # Setup mock git repo in tmp_path
    repo1 = tmp_path / "service-alpha"
    repo1.mkdir()
    (repo1 / ".git").mkdir()
    (repo1 / "package.json").write_text('{"name": "service-alpha", "dependencies": {"react": "^18.0.0"}}', encoding="utf-8")

    fake_missing_path = tmp_path / "does-not-exist"

    res = client.post(
        "/api/v1/workspaces/preview-scan",
        json={"root_paths": [str(tmp_path), str(fake_missing_path)]},
    )
    assert res.status_code == 200
    data = res.json()
    assert str(tmp_path) in data["valid_paths"]
    assert any(inv["path"] == str(fake_missing_path) for inv in data["invalid_paths"])
    assert any(item["canonical_name"] == "service-alpha" for item in data["discovered_items"])


def test_atomic_workspace_create_with_initial_members(client: TestClient, db_session: Session, tmp_path: Path):
    # 1. Pre-register an existing resource in db
    existing_res = Resource(
        canonical_name="legacy-core-repo",
        resource_type="REPOSITORY",
        fingerprint="fp_legacy_core_123",
        physical_path=str(tmp_path / "legacy-core"),
        registry_status="REGISTERED",
        metadata_json={},
    )
    db_session.add(existing_res)
    db_session.flush()

    # Pre-create old workspace where legacy-core is PRIMARY
    old_ws = Workspace(
        name="Old Primary Workspace",
        slug="old-primary-ws",
        root_paths=[],
        lifecycle_status="ACTIVE",
    )
    db_session.add(old_ws)
    db_session.flush()

    old_assoc = WorkspaceResource(
        workspace_id=old_ws.id,
        resource_id=existing_res.id,
        association_type="PRIMARY",
    )
    db_session.add(old_assoc)
    db_session.commit()

    # 2. Call POST /api/v1/workspaces with initial_members
    # It should demote legacy-core to SHARED in old_ws, assign PRIMARY to new ws,
    # and create new discovered resource as SHARED.
    payload = {
        "name": "New Logistics Workspace",
        "slug": "new-logistics-ws",
        "description": "Logistics domain isolated workspace",
        "root_paths": [str(tmp_path)],
        "isolation_policy": {
            "enforce_workspace_boundary": True,
            "read_only_default": True,
        },
        "initial_members": [
            {
                "resource_id": existing_res.id,
                "association_type": "PRIMARY",
            },
            {
                "canonical_name": "discovered-worker",
                "resource_type": "REPOSITORY",
                "discovered_fingerprint": "fp_disc_worker_456",
                "physical_path": str(tmp_path / "discovered-worker"),
                "association_type": "SHARED",
                "auto_register": True,
            },
        ],
    }

    resp = client.post("/api/v1/workspaces", json=payload)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["workspace"]["slug"] == "new-logistics-ws"
    assert data["initial_members_assigned"] == 2

    new_ws_id = data["workspace"]["id"]

    # Check database associations
    db_session.expire_all()
    # legacy-core in new_ws is PRIMARY
    new_assoc = db_session.query(WorkspaceResource).filter_by(
        workspace_id=new_ws_id, resource_id=existing_res.id
    ).first()
    assert new_assoc is not None
    assert new_assoc.association_type == "PRIMARY"

    # legacy-core in old_ws should be demoted to SHARED
    old_assoc_updated = db_session.query(WorkspaceResource).filter_by(
        workspace_id=old_ws.id, resource_id=existing_res.id
    ).first()
    assert old_assoc_updated.association_type == "SHARED"

    # Check newly created resource
    new_res = db_session.query(Resource).filter_by(canonical_name="discovered-worker").first()
    assert new_res is not None
    assert new_res.registry_status == "REGISTERED"

    worker_assoc = db_session.query(WorkspaceResource).filter_by(
        workspace_id=new_ws_id, resource_id=new_res.id
    ).first()
    assert worker_assoc is not None
    assert worker_assoc.association_type == "SHARED"

    # Verify audit event logged
    audit = db_session.query(AuditLog).filter_by(action_name="workspace.create").first()
    assert audit is not None
    assert audit.workspace_id == new_ws_id


def test_monorepo_subprojects_preview_and_creation(client: TestClient, db_session: Session, tmp_path: Path):
    from app.db.models import ResourceRelationship

    # Setup mock monorepo with backend and frontend
    mono_dir = tmp_path / "cockpit-monorepo"
    mono_dir.mkdir()
    (mono_dir / ".git").mkdir()

    be_dir = mono_dir / "backend"
    be_dir.mkdir()
    (be_dir / "requirements.txt").write_text("fastapi>=0.115.0\nuvicorn>=0.30.0", encoding="utf-8")

    fe_dir = mono_dir / "frontend"
    fe_dir.mkdir()
    (fe_dir / "package.json").write_text(
        '{"dependencies": {"react": "^18.3.0", "vite": "^5.4.0"}, "scripts": {"dev": "vite --port 5175"}}',
        encoding="utf-8"
    )

    # 1. Preview scan directly on the monorepo root
    res = client.post("/api/v1/workspaces/preview-scan", json={"root_paths": [str(mono_dir)]})
    assert res.status_code == 200
    data = res.json()
    items = data["discovered_items"]

    repo_item = next(it for it in items if it["resource_type"] == "REPOSITORY" and it["canonical_name"] == "cockpit-monorepo")
    assert repo_item["is_monorepo"] is True
    assert repo_item["subproject_count"] == 2

    be_item = next(it for it in items if it["canonical_name"] == "cockpit-monorepo-backend")
    assert be_item["resource_type"] == "SERVICE"
    assert be_item["is_subproject"] is True
    assert be_item["subfolder_name"] == "backend"

    fe_item = next(it for it in items if it["canonical_name"] == "cockpit-monorepo-frontend")
    assert fe_item["resource_type"] == "SERVICE"
    assert fe_item["is_subproject"] is True
    assert fe_item["subfolder_name"] == "frontend"
    assert fe_item["detected_port"] == 5175

    # 2. Atomic creation of the monorepo workspace
    create_payload = {
        "name": "Cockpit Monorepo Workspace",
        "slug": "cockpit-monorepo-ws",
        "root_paths": [str(mono_dir)],
        "initial_members": [
            {
                "canonical_name": repo_item["canonical_name"],
                "resource_type": "REPOSITORY",
                "discovered_fingerprint": repo_item["fingerprint"],
                "physical_path": repo_item["physical_path"],
                "association_type": "PRIMARY",
            },
            {
                "canonical_name": be_item["canonical_name"],
                "resource_type": "SERVICE",
                "discovered_fingerprint": be_item["fingerprint"],
                "physical_path": be_item["physical_path"],
                "association_type": "PRIMARY",
            },
            {
                "canonical_name": fe_item["canonical_name"],
                "resource_type": "SERVICE",
                "discovered_fingerprint": fe_item["fingerprint"],
                "physical_path": fe_item["physical_path"],
                "association_type": "PRIMARY",
            },
        ],
    }

    resp = client.post("/api/v1/workspaces", json=create_payload)
    assert resp.status_code == 200
    ws_data = resp.json()
    assert ws_data["initial_members_assigned"] == 3

    # Verify PRODUCES and DEPENDS_ON relationships created in DB
    db_session.expire_all()
    repo_res = db_session.query(Resource).filter_by(canonical_name="cockpit-monorepo").first()
    be_res = db_session.query(Resource).filter_by(canonical_name="cockpit-monorepo-backend").first()
    fe_res = db_session.query(Resource).filter_by(canonical_name="cockpit-monorepo-frontend").first()

    assert repo_res is not None and be_res is not None and fe_res is not None

    produces_be = db_session.query(ResourceRelationship).filter_by(
        source_resource_id=repo_res.id, target_resource_id=be_res.id, relationship_type="PRODUCES"
    ).first()
    assert produces_be is not None

    produces_fe = db_session.query(ResourceRelationship).filter_by(
        source_resource_id=repo_res.id, target_resource_id=fe_res.id, relationship_type="PRODUCES"
    ).first()
    assert produces_fe is not None

    depends_on = db_session.query(ResourceRelationship).filter_by(
        source_resource_id=fe_res.id, target_resource_id=be_res.id, relationship_type="DEPENDS_ON"
    ).first()
    assert depends_on is not None


def test_delete_workspace_endpoint(client: TestClient, db_session: Session):
    # Setup test workspace with a resource association
    ws = Workspace(name="Temporary Workspace", slug="temp-delete-ws", root_paths=[], lifecycle_status="ACTIVE")
    res = Resource(
        canonical_name="temp-repo",
        resource_type="REPOSITORY",
        fingerprint="fp_temp_delete_1",
        registry_status="REGISTERED",
    )
    db_session.add_all([ws, res])
    db_session.flush()

    link = WorkspaceResource(workspace_id=ws.id, resource_id=res.id, association_type="PRIMARY")
    db_session.add(link)
    db_session.commit()

    # Deleting without confirmed=True should return CONFIRMATION_REQUIRED
    resp1 = client.delete(f"/api/v1/workspaces/{ws.id}")
    assert resp1.status_code == 200
    assert resp1.json().get("status") == "CONFIRMATION_REQUIRED"

    # Deleting with confirmed=True and cleanup_orphaned_resources=True
    resp2 = client.delete(f"/api/v1/workspaces/{ws.id}?confirmed=true&cleanup_orphaned_resources=true")
    assert resp2.status_code == 200
    assert resp2.json().get("status") == "SUCCEEDED"

    # Verify workspace is removed from database
    db_session.expire_all()
    assert db_session.query(Workspace).filter_by(id=ws.id).first() is None
    assert db_session.query(WorkspaceResource).filter_by(workspace_id=ws.id).first() is None



