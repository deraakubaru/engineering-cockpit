"""Branch listing and switching for one repo.

This is the one place Cockpit changes git state, and only when an operator presses the button.
Guards: the name must be a plain local branch, the working tree must be clean (nothing is stashed
or discarded), and every switch is written to the audit log by the caller.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

from app.adapters.git_adapter import _run_git_readonly

BRANCH_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$")
SWITCH_TIMEOUT_SEC = 60


class BranchSwitchError(ValueError):
    """The switch was refused. The message is safe to show to the operator."""


def _require_repo(repo: Path) -> None:
    if not repo.is_dir() or not (repo / ".git").exists():
        raise BranchSwitchError(f"'{repo}' is not a git repository")


def list_branches(repo: Path) -> dict[str, Any]:
    _require_repo(repo)
    code, current = _run_git_readonly(repo, ["branch", "--show-current"])
    code_b, raw = _run_git_readonly(repo, ["branch", "--format=%(refname:short)"])
    if code != 0 or code_b != 0:
        raise BranchSwitchError("Could not read branches from git")
    code_s, status = _run_git_readonly(repo, ["status", "--porcelain"])
    changed = [line for line in status.splitlines() if line.strip()] if code_s == 0 else []
    return {
        "current": current.strip() or None,
        "branches": sorted(line.strip() for line in raw.splitlines() if line.strip()),
        "dirty": bool(changed),
        "changed_files": len(changed),
    }


def switch_branch(repo: Path, branch: str) -> dict[str, Any]:
    """Check out an existing local branch. Refuses if the working tree has any uncommitted change."""
    _require_repo(repo)
    if not BRANCH_NAME.match(branch) or ".." in branch or branch.endswith("/"):
        raise BranchSwitchError(f"'{branch}' is not a valid branch name")

    before = list_branches(repo)
    if branch not in before["branches"]:
        raise BranchSwitchError(f"Branch '{branch}' does not exist locally")
    if before["current"] == branch:
        return {"switched": False, "current": branch, "previous": branch}
    if before["dirty"]:
        raise BranchSwitchError(
            f"{before['changed_files']} file(s) have uncommitted changes. Commit or stash them yourself, then switch."
        )

    # No shell; the name was validated above and cannot start with '-'.
    proc = subprocess.run(
        ["git", "-C", str(repo), "checkout", branch],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=SWITCH_TIMEOUT_SEC,
        check=False,
    )
    if proc.returncode != 0:
        raise BranchSwitchError((proc.stderr or proc.stdout).strip() or "git checkout failed")
    return {"switched": True, "current": branch, "previous": before["current"]}
