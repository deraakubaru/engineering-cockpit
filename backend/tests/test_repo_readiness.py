"""Repo readiness: base branch vs remote (read-only) and harness docs that may be out of date."""
import os
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.adapters.git_readiness import detect_base_branch, readiness
from app.db.models import Resource

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def _git(cwd: Path, *args: str, when: str | None = None) -> str:
    env = dict(ENV)
    if when:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = when
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env=env, check=True).stdout


def _commit(cwd: Path, name: str, text: str, when: str) -> None:
    (cwd / name).parent.mkdir(parents=True, exist_ok=True)
    (cwd / name).write_text(text, encoding="utf-8")
    _git(cwd, "add", name)
    _git(cwd, "commit", "-q", "-m", f"edit {name}", when=when)


def _setup(tmp_path: Path) -> tuple[Path, Path, Path]:
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    local = tmp_path / "local"
    subprocess.run(["git", "clone", "-q", str(remote), str(local)], check=True, env=ENV, capture_output=True)
    _git(local, "checkout", "-q", "-b", "main")
    _commit(local, "README.md", "# svc\n", "2026-01-01T10:00:00Z")
    _commit(local, "src/app.py", "x = 1\n", "2026-01-01T10:01:00Z")
    _git(local, "push", "-q", "-u", "origin", "main")
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(remote), str(other)], check=True, env=ENV, capture_output=True)
    _commit(other, "src/feature.py", "y = 2\n", "2026-01-02T10:00:00Z")
    _git(other, "push", "-q", "origin", "main")
    return remote, local, other


def test_base_branch_is_behind_remote_after_fetch(tmp_path: Path) -> None:
    _, local, _ = _setup(tmp_path)
    info = readiness(local, fetch=True)
    assert info["fetch"]["ok"] is True
    assert info["base_branch"] == "main"
    assert info["base_vs_remote"]["behind"] == 1
    assert info["base_vs_remote"]["ahead"] == 0


def test_fetch_does_not_touch_the_working_tree_or_current_branch(tmp_path: Path) -> None:
    _, local, _ = _setup(tmp_path)
    before = _git(local, "rev-parse", "HEAD").strip()
    readiness(local, fetch=True)
    assert _git(local, "rev-parse", "HEAD").strip() == before
    assert not (local / "src" / "feature.py").exists()


def test_dev_is_preferred_as_base_when_it_exists(tmp_path: Path) -> None:
    _, local, _ = _setup(tmp_path)
    _git(local, "branch", "dev")
    assert detect_base_branch(local) == "dev"
    assert detect_base_branch(local, stored="main") == "main"


def test_docs_are_flagged_when_code_changed_after_them(tmp_path: Path) -> None:
    _, local, _ = _setup(tmp_path)
    info = readiness(local, fetch=False)
    assert info["docs"]["possibly_stale"] is True  # README is from 10:00 Jan 1, code from 10:01 same day

    _commit(local, "AGENTS.md", "# rules\n", "2026-02-01T10:00:00Z")
    fresh = readiness(local, fetch=False)
    assert fresh["docs"]["possibly_stale"] is False


def test_api_readiness_and_base_branch_setting(client: TestClient, db_session: Session, tmp_path: Path) -> None:
    _, local, _ = _setup(tmp_path)
    res = Resource(canonical_name="svc-ready", resource_type="REPOSITORY", fingerprint="fp-svc-ready",
                   registry_status="REGISTERED", physical_path=str(local))
    db_session.add(res)
    db_session.commit()

    body = client.get(f"/api/v1/resources/{res.id}/readiness?fetch=true").json()
    assert body["base_vs_remote"]["behind"] == 1  # main is the base while there is no dev

    _git(local, "branch", "dev")  # local only, no origin/dev: it is a valid base, but has no remote to compare
    ok = client.post(f"/api/v1/resources/{res.id}/base-branch", json={"branch": "dev"})
    assert ok.status_code == 200
    assert client.get(f"/api/v1/resources/{res.id}/readiness?fetch=false").json()["base_branch"] == "dev"

    missing = client.post(f"/api/v1/resources/{res.id}/base-branch", json={"branch": "nope"})
    assert missing.status_code == 422
