"""Repo readiness: is the base branch behind its remote, and do the harness docs look out of date?

Read-only with respect to the working tree and the checked-out branch. The one network action is
`git fetch`, which only updates remote-tracking refs. Nothing is pulled or merged here.
"""
from __future__ import annotations

import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.adapters.git_branch import list_branches
from app.domains.governance.doc_check import DOC_FILES, check_folder_docs

BASE_CANDIDATES = ("dev", "main", "master")
FETCH_TIMEOUT_SEC = 60
GIT_TIMEOUT_SEC = 20


def _git(repo: Path, *args: str, timeout: int = GIT_TIMEOUT_SEC) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(repo), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False,
        )
        return proc.returncode, (proc.stdout or proc.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)


def detect_base_branch(repo: Path, stored: str | None = None) -> str | None:
    local = set(list_branches(repo)["branches"])
    if stored and stored in local:
        return stored
    for candidate in BASE_CANDIDATES:
        if candidate in local:
            return candidate
    return None


def fetch_remote(repo: Path) -> dict[str, Any]:
    code, out = _git(repo, "fetch", "--quiet", "origin", timeout=FETCH_TIMEOUT_SEC)
    if code == 0:
        return {"ok": True, "error": None}
    return {"ok": False, "error": out[-300:] or "git fetch failed"}


def ahead_behind(repo: Path, branch: str) -> dict[str, Any]:
    code, _ = _git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}")
    if code != 0:
        return {"remote_branch": None, "ahead": None, "behind": None}
    code, out = _git(repo, "rev-list", "--left-right", "--count", f"{branch}...origin/{branch}")
    if code != 0 or not out:
        return {"remote_branch": f"origin/{branch}", "ahead": None, "behind": None}
    ahead, behind = (int(x) for x in out.split())
    return {"remote_branch": f"origin/{branch}", "ahead": ahead, "behind": behind}


def _last_commit_time(repo: Path, *pathspec: str) -> datetime | None:
    if not pathspec:
        return None
    code, out = _git(repo, "log", "-1", "--format=%ct", "--", *pathspec)
    if code != 0 or not out.strip():
        return None
    return datetime.fromtimestamp(int(out.strip()), tz=UTC)


def docs_status(repo: Path) -> dict[str, Any]:
    checked = check_folder_docs(repo)
    doc_paths = [name for name in DOC_FILES if (repo / name).is_file()]
    docs_changed = _last_commit_time(repo, *doc_paths) if doc_paths else None
    # Code changed = anything that is not markdown.
    code_changed = _last_commit_time(repo, ".", ":(exclude,glob)**/*.md")
    stale = bool(docs_changed and code_changed and code_changed > docs_changed)
    return {
        "docs_checked": checked["docs_checked"],
        "findings": len(checked["findings"]),
        "docs_last_changed": docs_changed.isoformat() if docs_changed else None,
        "code_last_changed": code_changed.isoformat() if code_changed else None,
        "possibly_stale": stale,
    }


def readiness(repo: Path, stored_base: str | None = None, fetch: bool = True) -> dict[str, Any]:
    state = list_branches(repo)
    base = detect_base_branch(repo, stored_base)
    fetched = fetch_remote(repo) if fetch else {"ok": None, "error": None, "skipped": True}
    base_info = ahead_behind(repo, base) if base else {"remote_branch": None, "ahead": None, "behind": None}
    return {
        "current_branch": state["current"],
        "dirty": state["dirty"],
        "changed_files": state["changed_files"],
        "base_branch": base,
        "base_vs_remote": base_info,
        "fetch": fetched,
        "docs": docs_status(repo),
    }
