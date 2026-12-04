"""Branch listing and switching: clean-tree guard, name validation, and audit trail."""
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.adapters.git_branch import BranchSwitchError, list_branches, switch_branch
from app.db.models import AuditLog, Resource


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        capture_output=True, text=True, check=True,
    ).stdout


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "svc"
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    (path / "a.txt").write_text("a\n", encoding="utf-8")
    _git(path, "add", "a.txt")
    _git(path, "commit", "-q", "-m", "init")
    _git(path, "branch", "feat-x")
    return path


def test_lists_branches_and_reports_clean_state(repo: Path) -> None:
    info = list_branches(repo)
    assert info["current"] == "main"
    assert info["branches"] == ["feat-x", "main"]
    assert info["dirty"] is False


def test_switches_to_an_existing_clean_branch(repo: Path) -> None:
    result = switch_branch(repo, "feat-x")
    assert result == {"switched": True, "current": "feat-x", "previous": "main"}
    assert list_branches(repo)["current"] == "feat-x"


def test_refuses_to_switch_with_uncommitted_changes(repo: Path) -> None:
    (repo / "a.txt").write_text("changed\n", encoding="utf-8")
    with pytest.raises(BranchSwitchError, match="uncommitted changes"):
        switch_branch(repo, "feat-x")
    assert list_branches(repo)["current"] == "main"  # nothing moved


@pytest.mark.parametrize("name", ["-evil", "../x", "main;rm -rf", "a b", "feat/", ""])
def test_rejects_suspicious_branch_names(repo: Path, name: str) -> None:
    with pytest.raises(BranchSwitchError):
        switch_branch(repo, name)


def test_refuses_a_branch_that_does_not_exist(repo: Path) -> None:
    with pytest.raises(BranchSwitchError, match="does not exist"):
        switch_branch(repo, "nope")


@pytest.fixture()
def repo_resource(db_session: Session, repo: Path) -> str:
    res = Resource(canonical_name="svc", resource_type="REPOSITORY", fingerprint="fp-svc-branch",
                   registry_status="REGISTERED", physical_path=str(repo))
    db_session.add(res)
    db_session.commit()
    return res.id


def test_api_switch_is_audited_for_success_and_refusal(client: TestClient, db_session: Session, repo: Path, repo_resource: str) -> None:
    base = f"/api/v1/resources/{repo_resource}/git"
    assert client.get(f"{base}/branches").json()["current"] == "main"

    ok = client.post(f"{base}/checkout", json={"branch": "feat-x"})
    assert ok.status_code == 200, ok.text

    (repo / "a.txt").write_text("dirty\n", encoding="utf-8")
    refused = client.post(f"{base}/checkout", json={"branch": "main"})
    assert refused.status_code == 422
    assert "uncommitted changes" in refused.json()["detail"]

    rows = db_session.query(AuditLog).filter(AuditLog.action_name == "repository.checkout").all()
    assert sorted(r.execution_status for r in rows) == ["FAILED", "SUCCEEDED"]
    assert all(r.sanitized_params["branch"] for r in rows)


def test_api_checkout_for_unknown_resource_is_404(client: TestClient) -> None:
    assert client.post("/api/v1/resources/does-not-exist/git/checkout", json={"branch": "x"}).status_code == 404


def test_repository_lists_the_services_it_produces(client: TestClient, db_session: Session, repo_resource: str) -> None:
    from app.db.models import ResourceRelationship

    svc = Resource(canonical_name="svc-service", resource_type="SERVICE", fingerprint="fp-svc-service-branch",
                   registry_status="REGISTERED")
    db_session.add(svc)
    db_session.commit()
    db_session.add(ResourceRelationship(source_resource_id=repo_resource, target_resource_id=svc.id, relationship_type="PRODUCES"))
    db_session.commit()

    body = client.get(f"/api/v1/resources/{repo_resource}/services").json()
    assert [s["canonical_name"] for s in body["services"]] == ["svc-service"]


def test_git_repository_ids_skip_folders_that_are_not_checkouts(client: TestClient, db_session: Session, repo: Path, repo_resource: str, tmp_path: Path) -> None:
    plain = tmp_path / "postman"
    plain.mkdir()
    db_session.add(Resource(canonical_name="postman", resource_type="REPOSITORY", fingerprint="fp-postman-plain",
                            registry_status="REGISTERED", physical_path=str(plain)))
    db_session.commit()

    ids = client.get("/api/v1/repositories/git-checkouts").json()["ids"]
    assert repo_resource in ids
    plain_id = db_session.query(Resource).filter(Resource.canonical_name == "postman").one().id
    assert plain_id not in ids
