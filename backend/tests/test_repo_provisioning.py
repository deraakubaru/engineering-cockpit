"""Bringing repos into a workspace: name and URL rules, folder containment, clone, register, and audit."""
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import AuditLog, Resource, Workspace
from app.domains.repos.provisioning import (
    ProvisioningError,
    child_folder,
    clone_repo,
    validate_github_url,
    validate_name,
)


def _init_repo(path: Path) -> None:
    path.mkdir(parents=True)
    subprocess.run(["git", "-C", str(path), "init", "-q", "-b", "main"], check=True)
    (path / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(path), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "init"], check=True)


@pytest.mark.parametrize("url", ["https://github.com/owner/repo", "https://github.com/owner/repo.git", "git@github.com:owner/repo"])
def test_accepts_github_urls(url: str) -> None:
    assert validate_github_url(url) == url


@pytest.mark.parametrize("url", ["https://evil.com/owner/repo", "https://github.com/owner", "ext::sh -c evil", "file:///etc/passwd"])
def test_refuses_anything_that_is_not_github(url: str) -> None:
    with pytest.raises(ProvisioningError):
        validate_github_url(url)


@pytest.mark.parametrize("name", ["../x", "a/b", "..", "", "-rf", "a b"])
def test_refuses_unsafe_folder_names(name: str) -> None:
    with pytest.raises(ProvisioningError):
        validate_name(name)


def test_folder_must_stay_directly_inside_the_root(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    assert child_folder(root, "new-repo") == (root / "new-repo").resolve()
    with pytest.raises(ProvisioningError):
        child_folder(root, "../escape")


def test_clone_creates_a_working_checkout(tmp_path: Path) -> None:
    source = tmp_path / "source"
    _init_repo(source)
    dest = tmp_path / "copy"
    clone_repo(source.as_uri(), dest)
    assert (dest / ".git").exists() and (dest / "README.md").exists()
    with pytest.raises(ProvisioningError):
        clone_repo(source.as_uri(), dest)  # already exists


@pytest.fixture()
def ws_root(db_session: Session, tmp_path: Path) -> tuple[str, Path]:
    root = tmp_path / "www"
    root.mkdir()
    ws = Workspace(slug="ws-provision", name="ws-provision", root_paths=[str(root)])
    db_session.add(ws)
    db_session.commit()
    return ws.id, root


def test_register_links_an_existing_repo_to_the_workspace(client: TestClient, db_session: Session, ws_root) -> None:
    ws_id, root = ws_root
    _init_repo(root / "legacy-service")

    resp = client.post(f"/api/v1/workspaces/{ws_id}/repositories/register", json={"path": str(root / "legacy-service")})
    assert resp.status_code == 200, resp.text
    assert resp.json()["canonical_name"] == "legacy-service"
    assert db_session.query(Resource).filter(Resource.canonical_name == "legacy-service").count() == 1

    again = client.post(f"/api/v1/workspaces/{ws_id}/repositories/register", json={"path": str(root / "legacy-service")})
    assert again.status_code == 200
    assert db_session.query(Resource).filter(Resource.canonical_name == "legacy-service").count() == 1


def test_register_refuses_folders_that_are_not_git_repos(client: TestClient, ws_root) -> None:
    ws_id, root = ws_root
    (root / "plain").mkdir()
    resp = client.post(f"/api/v1/workspaces/{ws_id}/repositories/register", json={"path": str(root / "plain")})
    assert resp.status_code == 422
    assert "bukan repo git" in resp.json()["detail"]


def test_clone_route_refuses_non_github_and_audits_the_attempt(client: TestClient, db_session: Session, ws_root) -> None:
    ws_id, _ = ws_root
    resp = client.post(f"/api/v1/workspaces/{ws_id}/repositories/clone", json={"url": "https://evil.com/a/b", "name": "x"})
    assert resp.status_code == 422
    row = db_session.query(AuditLog).filter(AuditLog.action_name == "repository.clone").one()
    assert row.execution_status == "FAILED"


def test_register_refuses_a_folder_outside_the_workspace_root(client: TestClient, ws_root, tmp_path: Path) -> None:
    ws_id, _ = ws_root
    outside = tmp_path / "elsewhere" / "repo"
    _init_repo(outside)
    resp = client.post(f"/api/v1/workspaces/{ws_id}/repositories/register", json={"path": str(outside)})
    assert resp.status_code == 422
    assert "root workspace" in resp.json()["detail"]


def test_register_refuses_a_path_that_does_not_exist(client: TestClient, ws_root) -> None:
    ws_id, root = ws_root
    resp = client.post(f"/api/v1/workspaces/{ws_id}/repositories/register", json={"path": str(root / "ghost")})
    assert resp.status_code == 422

