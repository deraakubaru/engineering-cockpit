"""Run a local agent CLI on one claimed drift task, in its own git worktree.

Guarantees, by design:
- The repo's own checkout is never edited: the agent works in a new worktree on a new branch.
- Nothing is committed, pushed, merged, or written to the Cockpit database by the agent.
- The agent's tool permissions are limited (see ALLOWED_TOOLS). Everything else needs a human.
- At most one run per drift scope is active at a time, and every run has a timeout.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.db.models import DriftTaskDispatch, Resource, Workspace, WorkspaceResource

logger = logging.getLogger(__name__)

# Tools the agent may use without asking. Anything not listed is refused in non-interactive mode.
ALLOWED_TOOLS = "Read Edit Write Grep Glob Bash(git status) Bash(git diff *) Bash(git log *)"
LOG_TAIL_CHARS = 6000
GIT_TIMEOUT_SEC = 120

# Tests replace this to run the agent in the calling thread.
RUN_IN_BACKGROUND = True


class AgentDispatchError(ValueError):
    """The dispatch cannot start. The message is safe to show to the operator."""


class AgentRunBusyError(AgentDispatchError):
    """Another run for the same task is still in progress."""


def _now() -> datetime:
    return datetime.now(UTC)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60]


def branch_name_for(scope_key: str, dispatch_id: str) -> str:
    return f"cockpit/drift-{_slug(scope_key)}-{dispatch_id[:8]}"


def _data_path(*parts: str) -> Path:
    path = Path(settings.data_dir, *parts)
    path.mkdir(parents=True, exist_ok=True)
    return path


def resolve_repo(db: Session, workspace_id: str, repo_name: str) -> Path:
    """Find the repo's checkout, and refuse anything outside the workspace roots or not a git repo."""
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise AgentDispatchError("Workspace not found")
    row = (
        db.query(Resource)
        .join(WorkspaceResource, WorkspaceResource.resource_id == Resource.id)
        .filter(WorkspaceResource.workspace_id == workspace_id, Resource.canonical_name == repo_name)
        .one_or_none()
    )
    if row is None or not row.physical_path:
        raise AgentDispatchError(f"Repo '{repo_name}' has no known checkout path in this workspace")
    repo = Path(row.physical_path).resolve()
    roots = [Path(r).resolve() for r in (ws.root_paths or [])]
    if not any(repo == root or root in repo.parents for root in roots):
        raise AgentDispatchError(f"Repo '{repo_name}' is outside the workspace roots")
    if not repo.is_dir() or not (repo / ".git").exists():
        raise AgentDispatchError(f"'{repo}' is not a git repository")
    return repo


def agent_command() -> str:
    """COCKPIT_AGENT_COMMAND (a name on PATH or a full path) overrides the configured default."""
    return os.environ.get("COCKPIT_AGENT_COMMAND", "").strip() or settings.agent_command


def _agent_argv(prompt: str) -> list[str]:
    command = agent_command()
    exe = shutil.which(command)
    if exe is None:
        raise AgentDispatchError(
            f"Agent command '{command}' was not found. Set COCKPIT_AGENT_COMMAND to the full path of the claude executable."
        )
    return [exe, "-p", prompt, "--permission-mode", "acceptEdits", "--allowedTools", ALLOWED_TOOLS]


def _run_agent(
    session_factory: sessionmaker,
    dispatch_id: str,
    argv: list[str],
    cwd: Path,
    log_path: Path,
) -> None:
    """Run the agent and record the outcome. Opens its own session, so it can run in a thread."""
    session = session_factory()
    status, exit_code, error = "FAILED", None, None
    try:
        with open(log_path, "w", encoding="utf-8", errors="replace") as log:
            proc = subprocess.run(
                argv,
                cwd=str(cwd),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=settings.agent_timeout_sec,
                check=False,
            )
        exit_code = proc.returncode
        status = "SUCCEEDED" if exit_code == 0 else "FAILED"
        if exit_code != 0:
            error = f"Agent exited with code {exit_code}. See the log."
    except subprocess.TimeoutExpired:
        error = f"Agent timed out after {settings.agent_timeout_sec} seconds and was stopped."
    except OSError as exc:
        error = f"Could not start the agent: {exc}"
    except Exception as exc:  # noqa: BLE001 - record any failure instead of losing the run
        logger.exception("drift dispatch %s crashed", dispatch_id)
        error = f"Unexpected error: {exc}"
    finally:
        row = session.get(DriftTaskDispatch, dispatch_id)
        if row is not None:
            row.status = status
            row.exit_code = exit_code
            row.error = error
            row.finished_at = _now()
            session.commit()
        session.close()


def start_dispatch(
    db: Session,
    *,
    workspace_id: str,
    scope_key: str,
    repo_name: str,
    actor: str,
    prompt: str,
) -> DriftTaskDispatch:
    """Create the worktree and start the agent. Returns the RUNNING record immediately (unless testing)."""
    active = (
        db.query(DriftTaskDispatch)
        .filter(
            DriftTaskDispatch.workspace_id == workspace_id,
            DriftTaskDispatch.scope_key == scope_key,
            DriftTaskDispatch.status == "RUNNING",
        )
        .first()
    )
    if active is not None:
        raise AgentRunBusyError(f"A run for {scope_key} is already in progress ({active.id[:8]})")

    repo = resolve_repo(db, workspace_id, repo_name)
    argv = _agent_argv(prompt)  # fails early if the agent CLI is missing

    dispatch_id = str(uuid.uuid4())
    branch = branch_name_for(scope_key, dispatch_id)
    worktree = _data_path("worktrees") / dispatch_id
    log_path = _data_path("dispatch_logs") / f"{dispatch_id}.log"

    added = subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "-b", branch, str(worktree), "HEAD"],
        capture_output=True,
        text=True,
        timeout=GIT_TIMEOUT_SEC,
        check=False,
    )
    if added.returncode != 0:
        raise AgentDispatchError(f"Could not create a worktree: {added.stderr.strip() or added.stdout.strip()}")

    row = DriftTaskDispatch(
        id=dispatch_id,
        workspace_id=workspace_id,
        scope_key=scope_key,
        repo_name=repo_name,
        actor=actor,
        status="RUNNING",
        branch=branch,
        worktree_path=str(worktree),
        log_path=str(log_path),
        started_at=_now(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    if RUN_IN_BACKGROUND:
        factory = sessionmaker(bind=db.get_bind(), future=True)
        threading.Thread(target=_run_agent, args=(factory, dispatch_id, argv, worktree, log_path), daemon=True).start()
    else:
        _run_agent(sessionmaker(bind=db.get_bind(), future=True), dispatch_id, argv, worktree, log_path)
        db.refresh(row)
    return row


def read_log_tail(path: str) -> str:
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text[-LOG_TAIL_CHARS:]


def serialize_dispatch(row: DriftTaskDispatch, include_log: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": row.id,
        "scope_key": row.scope_key,
        "repo_name": row.repo_name,
        "actor": row.actor,
        "status": row.status,
        "branch": row.branch,
        "worktree_path": row.worktree_path,
        "error": row.error,
        "exit_code": row.exit_code,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
    }
    if include_log:
        out["log_tail"] = read_log_tail(row.log_path)
    return out
