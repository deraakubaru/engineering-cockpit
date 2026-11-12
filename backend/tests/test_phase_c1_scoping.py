import subprocess
from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.workspace_scope import resolve_resource_by_path
from app.db.models import Resource, WorkspaceResource
from app.domains.quality import engine as quality_engine


def _init_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=str(repo_dir), check=True)
    (repo_dir / "composer.json").write_text('{"name": "test/pkg", "require": {"laravel/framework": "^10.0"}}', encoding="utf-8")
    (repo_dir / "artisan").write_text("<?php\n", encoding="utf-8")
    (repo_dir / "phpunit.xml").write_text("<phpunit/>", encoding="utf-8")


def test_c1_central_workspace_scope_and_nested_path_resolution(
    client: TestClient, db_session: Session, tmp_path: Path
) -> None:
    ws_a = client.post(
        "/api/v1/workspaces",
        json={"name": "WS A", "slug": "c1-ws-a", "description": "A", "root_paths": []},
    ).json()["workspace"]["id"]
    ws_b = client.post(
        "/api/v1/workspaces",
        json={"name": "WS B", "slug": "c1-ws-b", "description": "B", "root_paths": []},
    ).json()["workspace"]["id"]

    web_dir = tmp_path / "web-daily"
    nested_dir = web_dir / "local-sandbox"
    sibling_dir = tmp_path / "web-daily-extra"
    web_dir.mkdir(parents=True, exist_ok=True)
    nested_dir.mkdir(parents=True, exist_ok=True)
    sibling_dir.mkdir(parents=True, exist_ok=True)

    r_web = Resource(
        canonical_name="web-daily",
        resource_type="REPOSITORY",
        fingerprint="fp-c1-web",
        registry_status="REGISTERED",
        physical_path=str(web_dir),
    )
    r_nested = Resource(
        canonical_name="local-sandbox-gateway (:8090)",
        resource_type="SERVICE",
        fingerprint="fp-c1-nested",
        registry_status="REGISTERED",
        physical_path=str(nested_dir),
    )
    r_sibling = Resource(
        canonical_name="web-daily-extra",
        resource_type="REPOSITORY",
        fingerprint="fp-c1-sibling",
        registry_status="REGISTERED",
        physical_path=str(sibling_dir),
    )
    r_orphan = Resource(
        canonical_name="orphan-unassigned",
        resource_type="REPOSITORY",
        fingerprint="fp-c1-orphan",
        registry_status="CANDIDATE",
        physical_path=str(tmp_path / "orphan"),
    )
    db_session.add_all([r_web, r_nested, r_sibling, r_orphan])
    db_session.commit()
    db_session.refresh(r_web)
    db_session.refresh(r_nested)
    db_session.refresh(r_sibling)

    client.post(f"/api/v1/workspaces/{ws_a}/resources", json={"resource_id": r_web.id, "association_type": "PRIMARY"})
    client.post(f"/api/v1/workspaces/{ws_a}/resources", json={"resource_id": r_nested.id, "association_type": "PRIMARY"})
    client.post(f"/api/v1/workspaces/{ws_b}/resources", json={"resource_id": r_sibling.id, "association_type": "PRIMARY"})

    # Longest normalized path prefix resolves nested directory over parent
    matched_nested = resolve_resource_by_path(db_session, nested_dir / "mock-services" / "server.cjs", workspace_id=ws_a)
    assert matched_nested is not None and matched_nested.id == r_nested.id

    matched_parent = resolve_resource_by_path(db_session, web_dir / "src" / "App.tsx", workspace_id=ws_a)
    assert matched_parent is not None and matched_parent.id == r_web.id

    # Sibling folder must not collide with web-daily, and ws_a cannot see ws_b sibling or orphan
    assert resolve_resource_by_path(db_session, sibling_dir / "index.ts", workspace_id=ws_a) is None
    assert resolve_resource_by_path(db_session, sibling_dir / "index.ts", workspace_id=ws_b).id == r_sibling.id
    assert resolve_resource_by_path(db_session, tmp_path / "orphan" / "README.md", workspace_id=ws_a) is None


def test_c1_discovery_rescan_never_silently_modifies_workspace_membership(
    client: TestClient, db_session: Session, tmp_path: Path
) -> None:
    root_dir = tmp_path / "laragon_root"
    repo_one = root_dir / "repo-one"
    repo_two = root_dir / "repo-two"
    _init_git_repo(repo_one)
    _init_git_repo(repo_two)

    ws_a = client.post(
        "/api/v1/workspaces",
        json={"name": "WS A", "slug": "scan-ws-a", "description": "A", "root_paths": [str(root_dir)], "link_discovered": True},
    )
    assert ws_a.status_code == 200
    ws_a_id = ws_a.json()["workspace"]["id"]

    # Onboarding with link_discovered=True linked repo-one/two to ws_a
    a_links_before = db_session.query(WorkspaceResource).filter(WorkspaceResource.workspace_id == ws_a_id).count()
    assert a_links_before >= 2

    # Second workspace scanning the same root WITHOUT link_discovered must NOT silently steal or add links
    ws_b = client.post(
        "/api/v1/workspaces",
        json={"name": "WS B", "slug": "scan-ws-b", "description": "B", "root_paths": [str(root_dir)]},
    )
    assert ws_b.status_code == 200
    ws_b_id = ws_b.json()["workspace"]["id"]

    assert db_session.query(WorkspaceResource).filter(WorkspaceResource.workspace_id == ws_b_id).count() == 0

    # Add a brand-new repo and trigger routine rescan on ws_a (link_discovered defaults to False)
    repo_three = root_dir / "repo-three"
    _init_git_repo(repo_three)
    rescan = client.post(f"/api/v1/workspaces/{ws_a_id}/scan")
    assert rescan.status_code == 200

    r_three = db_session.query(Resource).filter(Resource.canonical_name == "repo-three").first()
    assert r_three is not None
    assert r_three.registry_status == "CANDIDATE"
    assert (
        db_session.query(WorkspaceResource)
        .filter(WorkspaceResource.resource_id == r_three.id)
        .count()
        == 0
    )


def test_c1_log_source_deterministic_ownership_and_unbound_isolation(
    client: TestClient, db_session: Session, tmp_path: Path, monkeypatch
) -> None:
    data_dir = tmp_path / "cockpit_data"
    logs_dir = data_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "data_dir", data_dir)

    (logs_dir / "wms-svc-8001.log").write_text("[INFO] Service started\n[ERROR] Sample error\n", encoding="utf-8")
    (logs_dir / "mystery-orphan.log").write_text("[ERROR] Secret log without owner\n", encoding="utf-8")

    ws_a = client.post(
        "/api/v1/workspaces",
        json={"name": "Logs WS A", "slug": "logs-ws-a", "description": "A", "root_paths": []},
    ).json()["workspace"]["id"]
    ws_b = client.post(
        "/api/v1/workspaces",
        json={"name": "Logs WS B", "slug": "logs-ws-b", "description": "B", "root_paths": []},
    ).json()["workspace"]["id"]

    repo_a_dir = tmp_path / "repo-a"
    (repo_a_dir / "storage" / "logs").mkdir(parents=True, exist_ok=True)
    (repo_a_dir / "storage" / "logs" / "laravel.log").write_text("[ERROR] Repo A fail\n", encoding="utf-8")

    repo_b_dir = tmp_path / "repo-b"
    (repo_b_dir / "storage" / "logs").mkdir(parents=True, exist_ok=True)
    (repo_b_dir / "storage" / "logs" / "laravel.log").write_text("[ERROR] Repo B fail\n", encoding="utf-8")

    svc_a = Resource(
        canonical_name="wms-svc-8001",
        resource_type="SERVICE",
        fingerprint="fp-log-svc-a",
        registry_status="REGISTERED",
        metadata_json={"log_slug": "wms-svc-8001"},
    )
    repo_a = Resource(
        canonical_name="repo-a",
        resource_type="REPOSITORY",
        fingerprint="fp-log-repo-a",
        registry_status="REGISTERED",
        physical_path=str(repo_a_dir),
    )
    repo_b = Resource(
        canonical_name="repo-b",
        resource_type="REPOSITORY",
        fingerprint="fp-log-repo-b",
        registry_status="REGISTERED",
        physical_path=str(repo_b_dir),
    )
    db_session.add_all([svc_a, repo_a, repo_b])
    db_session.commit()
    db_session.refresh(svc_a)
    db_session.refresh(repo_a)
    db_session.refresh(repo_b)

    client.post(f"/api/v1/workspaces/{ws_a}/resources", json={"resource_id": svc_a.id, "association_type": "PRIMARY"})
    client.post(f"/api/v1/workspaces/{ws_a}/resources", json={"resource_id": repo_a.id, "association_type": "PRIMARY"})
    client.post(f"/api/v1/workspaces/{ws_b}/resources", json={"resource_id": repo_b.id, "association_type": "PRIMARY"})

    # Global list includes unbound log marked AMBIGUOUS_UNBOUND
    global_sources = client.get("/api/v1/logs/sources").json()
    unbound = [s for s in global_sources if s["source_id"] == "unbound:mystery-orphan"]
    assert len(unbound) == 1
    assert unbound[0]["ownership_status"] == "AMBIGUOUS_UNBOUND"
    assert unbound[0]["resource_id"] is None

    # Workspace A list contains ONLY BOUND sources for ws_a
    ws_a_sources = client.get(f"/api/v1/logs/sources?workspace_id={ws_a}").json()
    ids_a = {s["source_id"] for s in ws_a_sources}
    assert ids_a == {"managed:wms-svc-8001", "repo:repo-a:laravel.log"}
    assert all(s["ownership_status"] == "BOUND" for s in ws_a_sources)

    # Tailing an unbound or cross-workspace log within workspace_id scope is denied
    tail_unbound = client.get(f"/api/v1/logs/tail?source_id=unbound:mystery-orphan&workspace_id={ws_a}").json()
    assert tail_unbound["found"] is False
    tail_cross = client.get(f"/api/v1/logs/tail?source_id=repo:repo-b:laravel.log&workspace_id={ws_a}").json()
    assert tail_cross["found"] is False


def test_c1_quality_registry_uses_physical_path_and_workspace_scope(
    client: TestClient, db_session: Session, tmp_path: Path, monkeypatch
) -> None:
    history_file = tmp_path / "test_runs_history.json"
    monkeypatch.setattr(quality_engine, "TEST_HISTORY_FILE", history_file)

    ws_a = client.post(
        "/api/v1/workspaces",
        json={"name": "Qual WS A", "slug": "qual-ws-a", "description": "A", "root_paths": []},
    ).json()["workspace"]["id"]
    ws_b = client.post(
        "/api/v1/workspaces",
        json={"name": "Qual WS B", "slug": "qual-ws-b", "description": "B", "root_paths": []},
    ).json()["workspace"]["id"]

    custom_wms = tmp_path / "custom-root" / "backend-wms-daily"
    (custom_wms / "tests" / "Unit").mkdir(parents=True, exist_ok=True)
    (custom_wms / "phpunit.xml").write_text("<phpunit/>", encoding="utf-8")
    (custom_wms / "tests" / "Unit" / "ExampleTest.php").write_text("<?php\n", encoding="utf-8")

    custom_audit = tmp_path / "custom-root" / "backend-audit"
    custom_audit.mkdir(parents=True, exist_ok=True)

    r_wms = Resource(
        canonical_name="backend-wms-daily",
        resource_type="REPOSITORY",
        fingerprint="fp-q-wms",
        registry_status="REGISTERED",
        physical_path=str(custom_wms),
    )
    r_audit = Resource(
        canonical_name="backend-audit",
        resource_type="REPOSITORY",
        fingerprint="fp-q-audit",
        registry_status="REGISTERED",
        physical_path=str(custom_audit),
    )
    db_session.add_all([r_wms, r_audit])
    db_session.commit()
    db_session.refresh(r_wms)
    db_session.refresh(r_audit)

    client.post(f"/api/v1/workspaces/{ws_a}/resources", json={"resource_id": r_wms.id, "association_type": "PRIMARY"})
    client.post(f"/api/v1/workspaces/{ws_b}/resources", json={"resource_id": r_audit.id, "association_type": "PRIMARY"})

    history_file.write_text(
        f'[{{"run_id":"r1","workspace_id":"{ws_a}","repo_name":"backend-wms-daily","resource_id":"{r_wms.id}","status":"PASSED","passed_count":2,"failed_count":0,"regression_status":"BASELINE_PASS","executed_at":"2026-11-12T00:00:00Z"}},'
        f'{{"run_id":"r2","workspace_id":"{ws_b}","repo_name":"backend-audit","resource_id":"{r_audit.id}","status":"FAILED","passed_count":1,"failed_count":1,"regression_status":"STABLE_FAIL","executed_at":"2026-11-12T00:01:00Z"}}]',
        encoding="utf-8",
    )

    reg_a = client.get(f"/api/v1/quality/registry?workspace_id={ws_a}").json()
    assert [r["repo_name"] for r in reg_a] == ["backend-wms-daily"]
    assert reg_a[0]["physical_path"] == str(custom_wms)
    assert reg_a[0]["path_source"] == "RESOURCE_PHYSICAL_PATH"
    assert reg_a[0]["config_verified_on_disk"] is True
    assert "tests/Unit/ExampleTest.php" in reg_a[0]["available_test_files"]
    assert reg_a[0]["last_run"]["run_id"] == "r1"

    hist_a = client.get(f"/api/v1/quality/test-history?workspace_id={ws_a}").json()
    assert [h["run_id"] for h in hist_a] == ["r1"]

    # Executing out-of-workspace test or linter is rejected with 400
    assert (
        client.post(
            f"/api/v1/quality/test/backend-audit/run?workspace_id={ws_a}",
            json={},
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/v1/quality/sql-portability?repo_name=backend-audit&workspace_id={ws_a}"
        ).status_code
        == 400
    )
