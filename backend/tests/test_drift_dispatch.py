"""Sending a claimed drift task to a local agent: worktree isolation, claim checks, and the run record.

The agent is replaced by a tiny Python script, so no real Claude CLI is needed.
"""
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.v1.routes import governance as governance_routes
from app.core.config import settings
from app.db.models import DriftTaskClaim, DriftTaskDispatch, Resource, Workspace, WorkspaceResource
from app.domains.governance import agent_dispatch, baseline_service
from tests.test_baseline_review_plan import REPORT

FAKE_AGENT = """\
import pathlib, sys
pathlib.Path("fixed.txt").write_text("done", encoding="utf-8")
print("GOT PROMPT:", sys.argv[1][:60])
"""


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "root" / "repo-0"
    path.mkdir(parents=True)
    _git(path, "init", "-q")
    _git(path, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "init")
    return path


@pytest.fixture()
def env(tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    """Keep all run data in a temp dir and make the agent a local script."""
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    script = tmp_path / "fake_agent.py"
    script.write_text(FAKE_AGENT, encoding="utf-8")
    monkeypatch.setattr(agent_dispatch, "_agent_argv", lambda prompt: [sys.executable, str(script), prompt])
    monkeypatch.setattr(agent_dispatch, "RUN_IN_BACKGROUND", False)
    return {"root": tmp_path / "root"}


@pytest.fixture()
def workspace(db_session: Session, env: dict, repo: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    ws = Workspace(slug="ws-dispatch", name="ws-dispatch", root_paths=[str(env["root"])])
    db_session.add(ws)
    db_session.commit()
    for name in ("repo-0", "repo-1"):
        res = Resource(
            canonical_name=name,
            resource_type="SERVICE",
            fingerprint=f"fp-{name}-dispatch",
            registry_status="REGISTERED",
            physical_path=str(repo if name == "repo-0" else env["root"] / name),
        )
        db_session.add(res)
        db_session.commit()
        db_session.add(WorkspaceResource(workspace_id=ws.id, resource_id=res.id))
        db_session.commit()

    fake_audit = lambda _db, _ws: REPORT
    monkeypatch.setattr(governance_routes, "audit_workspace_unified_drift", fake_audit)
    monkeypatch.setattr(baseline_service, "audit_workspace_unified_drift", fake_audit)
    return ws.id


SCOPE = "HTTP:MISSING_FROM_GATEWAY"


def _claim(db_session: Session, workspace: str, by: str = "local-operator") -> None:
    db_session.add(DriftTaskClaim(workspace_id=workspace, scope_key=SCOPE, claimed_by=by))
    db_session.commit()


def _url(workspace: str, suffix: str = "dispatch") -> str:
    return f"/api/v1/workspaces/{workspace}/harness/drift-tasks/{SCOPE}/{suffix}"


def test_dispatch_runs_agent_in_a_new_worktree_and_leaves_the_repo_alone(
    client: TestClient, workspace: str, db_session: Session, repo: Path
) -> None:
    _claim(db_session, workspace)

    resp = client.post(_url(workspace), json={"repo": "repo-0"})
    assert resp.status_code == 200, resp.text
    run = resp.json()
    assert run["status"] == "SUCCEEDED", run
    assert run["branch"].startswith("cockpit/drift-http-missing-from-gateway-")

    worktree = Path(run["worktree_path"])
    assert (worktree / "fixed.txt").read_text(encoding="utf-8") == "done"
    assert not (repo / "fixed.txt").exists(), "the repo's own checkout must not be edited"
    assert run["branch"] in _git(repo, "branch", "--list", run["branch"])

    detail = client.get(f"/api/v1/workspaces/{workspace}/harness/drift-tasks/dispatches/{run['id']}").json()
    assert "GOT PROMPT: Task: fix drift scope HTTP:MISSING_FROM_GATEWAY" in detail["log_tail"]


def test_dispatch_needs_your_claim(client: TestClient, workspace: str) -> None:
    resp = client.post(_url(workspace), json={"repo": "repo-0"})
    assert resp.status_code == 409
    assert "Claim this task" in resp.json()["detail"]


def test_dispatch_refuses_a_task_claimed_by_someone_else(client: TestClient, workspace: str, db_session: Session) -> None:
    _claim(db_session, workspace, by="someone-else")
    resp = client.post(_url(workspace), json={"repo": "repo-0"})
    assert resp.status_code == 409


def test_dispatch_refuses_a_repo_the_task_does_not_affect(client: TestClient, workspace: str, db_session: Session) -> None:
    _claim(db_session, workspace)
    resp = client.post(_url(workspace), json={"repo": "not-a-repo"})
    assert resp.status_code == 422


def test_dispatch_refuses_a_checkout_outside_the_workspace_roots(
    client: TestClient, workspace: str, db_session: Session, repo: Path
) -> None:
    _claim(db_session, workspace)
    ws = db_session.get(Workspace, workspace)
    ws.root_paths = [str(repo.parent / "somewhere-else")]
    db_session.commit()

    resp = client.post(_url(workspace), json={"repo": "repo-0"})
    assert resp.status_code == 422
    assert "outside the workspace roots" in resp.json()["detail"]


def test_dispatch_reports_a_missing_agent_cli(
    client: TestClient, workspace: str, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _claim(db_session, workspace)
    monkeypatch.setattr(agent_dispatch, "_agent_argv", lambda prompt: (_ for _ in ()).throw(
        agent_dispatch.AgentDispatchError("Agent command 'claude' was not found on PATH.")
    ))
    resp = client.post(_url(workspace), json={"repo": "repo-0"})
    assert resp.status_code == 422
    assert "was not found" in resp.json()["detail"]


def test_only_one_active_run_per_task(client: TestClient, workspace: str, db_session: Session) -> None:
    _claim(db_session, workspace)
    db_session.add(DriftTaskDispatch(
        workspace_id=workspace, scope_key=SCOPE, repo_name="repo-0", actor="local-operator", status="RUNNING",
        branch="b", worktree_path="w", log_path="l",
    ))
    db_session.commit()

    resp = client.post(_url(workspace), json={"repo": "repo-0"})
    assert resp.status_code == 409
    assert "already in progress" in resp.json()["detail"]


def test_failed_agent_run_is_recorded_as_failed(
    client: TestClient, workspace: str, db_session: Session, env: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _claim(db_session, workspace)
    failing = tmp_path / "failing_agent.py"
    failing.write_text("import sys; print('boom'); sys.exit(3)", encoding="utf-8")
    monkeypatch.setattr(agent_dispatch, "_agent_argv", lambda prompt: [sys.executable, str(failing), prompt])

    run = client.post(_url(workspace), json={"repo": "repo-0"}).json()
    assert run["status"] == "FAILED"
    assert run["exit_code"] == 3
    assert "boom" in client.get(f"/api/v1/workspaces/{workspace}/harness/drift-tasks/dispatches/{run['id']}").json()["log_tail"]


def test_dispatch_requires_operator_token(workspace: str) -> None:
    from app.main import app

    anon = TestClient(app, base_url="http://127.0.0.1:8765")
    resp = anon.post(f"/api/v1/workspaces/{workspace}/harness/drift-tasks/{SCOPE}/dispatch", json={"repo": "repo-0"})
    assert resp.status_code == 401


def test_agent_command_can_be_overridden_by_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COCKPIT_AGENT_COMMAND", sys.executable)
    assert agent_dispatch.agent_command() == sys.executable
    assert agent_dispatch._agent_argv("hi")[0] == sys.executable


def test_missing_agent_command_gives_a_clear_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COCKPIT_AGENT_COMMAND", "definitely-not-a-real-agent-binary")
    with pytest.raises(agent_dispatch.AgentDispatchError, match="COCKPIT_AGENT_COMMAND"):
        agent_dispatch._agent_argv("hi")


def test_every_dispatch_attempt_is_audited(client: TestClient, workspace: str, db_session: Session) -> None:
    from app.db.models import AuditLog

    _claim(db_session, workspace)
    client.post(_url(workspace), json={"repo": "not-a-repo"})  # refused
    client.post(_url(workspace), json={"repo": "repo-0"})  # succeeds

    rows = db_session.query(AuditLog).filter(AuditLog.action_name == "drift_task.dispatch").all()
    assert sorted(r.execution_status for r in rows) == ["FAILED", "SUCCEEDED"]
