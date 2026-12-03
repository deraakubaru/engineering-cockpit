"""
Read-Only Git Intelligence Adapter.
Aligned with Blueprint Section 6.2 & 9, ADR-017 (Read-Only Adapter), ADR-028 (Git Safety), and ADR-034 (Secret Guard).
Never mutates working tree or .git/index (uses --no-optional-locks).
"""
import hashlib
import re
import subprocess
from pathlib import Path
from typing import Any
from app.core.security import SENSITIVE_FILE_NAMES, sanitize_payload


_SAFE_REF_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./~^@{}-]{0,199}$")


def _run_git_readonly(repo_path: Path, args: list[str], timeout: int = 8) -> tuple[int, str]:
    """Execute a strictly read-only git command with --no-optional-locks.

    --literal-pathspecs stops caller-supplied paths such as '*env' or ':(icase).ENV'
    from being expanded by git into protected files.
    """
    cmd = ["git", "--no-optional-locks", "--literal-pathspecs", "-C", str(repo_path), *args]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout.strip()
    except Exception as exc:
        return 1, str(exc)


def compute_git_fingerprint(repo_path: Path) -> str:
    """
    ADR-010: Compute a stable identity fingerprint for a repository using its root commit
    and sanitized remote origin so folder renames/moves can be matched safely.
    """
    code_root, root_commit = _run_git_readonly(repo_path, ["rev-list", "--max-parents=0", "HEAD", "-n", "1"])
    code_rem, remote_url = _run_git_readonly(repo_path, ["config", "--get", "remote.origin.url"])
    clean_remote = str(sanitize_payload(remote_url)) if code_rem == 0 and remote_url else ""
    seed = f"git:{root_commit if code_root == 0 else ''}:{clean_remote}:{repo_path.name}"
    return "repo_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]


def inspect_git_repository(repo_path: Path) -> dict[str, Any]:
    """
    Inspect Git working tree status, branch, ahead/behind, recent commits, and sensitive file exposure
    without altering repository state.
    """
    if not repo_path.exists() or not (repo_path / ".git").exists():
        return {
            "available": False,
            "health_status": "UNAVAILABLE",
            "error": "Path or .git directory not found",
        }

    code, porcelain = _run_git_readonly(repo_path, ["status", "--porcelain=v2", "--branch"])
    if code != 0:
        return {
            "available": False,
            "health_status": "WARNING",
            "error": porcelain or "Failed to read git status",
        }

    branch = "detached"
    upstream = None
    ahead = 0
    behind = 0
    staged_files: list[str] = []
    modified_files: list[str] = []
    untracked_files: list[str] = []
    sensitive_warnings: list[str] = []

    for line in porcelain.splitlines():
        if line.startswith("# branch.head "):
            branch = line.removeprefix("# branch.head ").strip()
        elif line.startswith("# branch.upstream "):
            upstream = line.removeprefix("# branch.upstream ").strip()
        elif line.startswith("# branch.ab "):
            parts = line.removeprefix("# branch.ab ").strip().split()
            for p in parts:
                if p.startswith("+"):
                    ahead = int(p[1:])
                elif p.startswith("-"):
                    behind = int(p[1:])
        elif line.startswith(("1 ", "2 ")):
            parts = line.split(" ")
            xy = parts[1]
            filepath = parts[-1].split("\t")[0]
            if xy[0] != ".":
                staged_files.append(filepath)
            if xy[1] != ".":
                modified_files.append(filepath)
        elif line.startswith("? "):
            filepath = line[2:].strip()
            untracked_files.append(filepath)

    # Check for sensitive files in working tree or untracked list (ADR-028, ADR-034)
    all_touched = set(staged_files + modified_files + untracked_files)
    for f in all_touched:
        fname = Path(f).name
        if fname in SENSITIVE_FILE_NAMES or fname.startswith(".env"):
            sensitive_warnings.append(f"Sensitive file '{f}' is modified or untracked in working tree")

    # Full HEAD SHA and non-sensitive working tree fingerprint (Phase C0.D2 & ADR-034)
    code_head, head_sha_raw = _run_git_readonly(repo_path, ["rev-parse", "HEAD"])
    head_sha = head_sha_raw.strip() if code_head == 0 and head_sha_raw.strip() else None

    fp_hasher = hashlib.sha256()
    fp_hasher.update(f"head:{head_sha or 'UNBORN'}|branch:{branch}|dirty:{bool(all_touched)}\n".encode("utf-8"))
    for line in sorted(porcelain.splitlines()):
        if not line.startswith("# "):
            fp_hasher.update((line + "\n").encode("utf-8"))
    for rel in sorted(all_touched):
        fname = Path(rel).name
        is_sensitive = fname in SENSITIVE_FILE_NAMES or fname.startswith(".env")
        target = repo_path / rel
        if is_sensitive:
            # ADR-034: Never read or stat-hash contents of .env*/secrets; record presence marker only
            fp_hasher.update(f"{rel}:SENSITIVE:{target.exists()}\n".encode("utf-8"))
        elif target.exists():
            try:
                st = target.lstat()
                fp_hasher.update(f"{rel}:{st.st_size}:{st.st_mtime_ns}\n".encode("utf-8"))
            except Exception:
                fp_hasher.update(f"{rel}:STAT_ERR\n".encode("utf-8"))
        else:
            fp_hasher.update(f"{rel}:MISSING\n".encode("utf-8"))
    working_tree_fingerprint = fp_hasher.hexdigest()

    # Also detect existing .env* files on disk without reading their contents
    env_files_present = [
        p.name for p in repo_path.glob(".env*") if p.is_file()
    ]

    # ADR-028: Verify that non-template .env* files are covered by .gitignore
    non_template_envs = [
        f for f in env_files_present
        if f not in (".env.example", ".env.sample", ".env.template", ".env.testing")
    ]
    if non_template_envs:
        _, ignored_out = _run_git_readonly(repo_path, ["check-ignore", *non_template_envs])
        ignored_set = {line.strip() for line in ignored_out.splitlines() if line.strip()}
        for env_f in non_template_envs:
            if env_f not in ignored_set and f"Sensitive file '{env_f}' is modified or untracked in working tree" not in sensitive_warnings:
                sensitive_warnings.append(
                    f"Sensitive file '{env_f}' is not matched by .gitignore (ADR-028)"
                )

    # Stash count (read-only)
    _, stash_out = _run_git_readonly(repo_path, ["stash", "list"])
    stash_count = len(stash_out.splitlines()) if stash_out else 0

    # Recent commits (up to 20 per Roadmap Phase 2.1)
    _, log_out = _run_git_readonly(
        repo_path,
        ["log", "-n", "20", "--pretty=format:%h|%an|%ar|%s"],
    )
    recent_commits: list[dict[str, str]] = []
    if log_out:
        for row in log_out.splitlines():
            segs = row.split("|", 3)
            if len(segs) == 4:
                recent_commits.append(
                    {
                        "hash": segs[0],
                        "author": segs[1],
                        "relative_time": segs[2],
                        "subject": segs[3],
                    }
                )

    # Local branches
    _, branches_out = _run_git_readonly(
        repo_path,
        ["for-each-ref", "--format=%(refname:short)|%(committerdate:relative)", "refs/heads/"],
    )
    branches: list[dict[str, Any]] = []
    if branches_out:
        for row in branches_out.splitlines()[:25]:
            segs = row.split("|", 1)
            branches.append(
                {
                    "name": segs[0],
                    "last_activity": segs[1] if len(segs) > 1 else "",
                    "is_current": segs[0] == branch,
                }
            )

    is_dirty = bool(staged_files or modified_files or untracked_files)
    health_status = "WARNING" if (is_dirty or sensitive_warnings) else "HEALTHY"

    return {
        "available": True,
        "health_status": health_status,
        "branch": branch,
        "head_sha": head_sha,
        "working_tree_fingerprint": working_tree_fingerprint,
        "upstream": upstream,
        "ahead": ahead,
        "behind": behind,
        "is_dirty": is_dirty,
        "stash_count": stash_count,
        "counts": {
            "staged": len(staged_files),
            "modified": len(modified_files),
            "untracked": len(untracked_files),
            "total_changes": len(staged_files) + len(modified_files) + len(untracked_files),
        },
        "files": {
            "staged": staged_files[:50],
            "modified": modified_files[:50],
            "untracked": untracked_files[:50],
        },
        "env_files_detected": env_files_present,
        "sensitive_warnings": sensitive_warnings,
        "last_commit": recent_commits[0] if recent_commits else None,
        "recent_commits": recent_commits,
        "branches": branches,
    }


def capture_git_evidence_fingerprint(repo_path: Path) -> dict[str, Any]:
    """Return conservative Git HEAD + non-sensitive working-tree fingerprint snapshot (Phase C0.D2)."""
    info = inspect_git_repository(repo_path)
    return {
        "available": bool(info.get("available")),
        "branch": info.get("branch"),
        "head_sha": info.get("head_sha"),
        "is_dirty": info.get("is_dirty"),
        "working_tree_fingerprint": info.get("working_tree_fingerprint"),
    }


def evaluate_test_evidence_freshness(
    run_record: dict[str, Any] | None,
    live_git: dict[str, Any] | None,
) -> dict[str, str]:
    """
    Phase C0.D2 Conservative Evidence Trust evaluator:
    Returns FRESH, DIRTY_AT_TEST, STALE, or UNKNOWN. Never claims FRESH without matching
    git_head_sha + working_tree_fingerprint + clean working tree state.
    """
    if not run_record:
        return {"status": "UNKNOWN", "reason": "No test execution record exists"}

    run_status = str(run_record.get("status") or "").upper()
    if run_status in ("TIMED_OUT", "CANCELLED"):
        return {"status": "STALE", "reason": f"Test run ended as {run_status}"}

    rec_head = run_record.get("git_head_sha")
    rec_fp = run_record.get("working_tree_fingerprint")
    rec_dirty = run_record.get("git_is_dirty")

    if (
        not rec_head
        or not rec_fp
        or rec_dirty is None
        or not live_git
        or not live_git.get("available")
        or not live_git.get("head_sha")
        or not live_git.get("working_tree_fingerprint")
    ):
        return {
            "status": "UNKNOWN",
            "reason": "Missing Git HEAD/working-tree fingerprint at test time or live inspection",
        }

    if live_git["head_sha"] != rec_head:
        return {"status": "STALE", "reason": "Repository HEAD commit changed after test run"}

    if live_git["working_tree_fingerprint"] != rec_fp:
        return {"status": "STALE", "reason": "Working tree files changed after test run"}

    if rec_dirty is True or live_git.get("is_dirty") is True:
        return {
            "status": "DIRTY_AT_TEST",
            "reason": "Executed on dirty working tree; unchanged since test run",
        }

    return {
        "status": "FRESH",
        "reason": "Clean working tree and HEAD commit match tested code",
    }


def _redact_diff_text(raw_diff: str) -> str:
    """
    ADR-034: Ensure any secret-like assignments inside unified diff hunks are redacted
    before leaving the adapter.
    """
    import re
    redacted_lines: list[str] = []
    secret_assign_re = re.compile(
        r"^([+\-\s]*[A-Za-z0-9_]*(?:SECRET|PASSWORD|PASSWD|TOKEN|API_KEY|PRIVATE_KEY|CREDENTIAL|JWT)[A-Za-z0-9_]*\s*[:=]\s*)(.+)$",
        re.IGNORECASE,
    )
    for line in raw_diff.splitlines():
        m = secret_assign_re.match(line)
        if m:
            redacted_lines.append(f"{m.group(1)}[REDACTED_BY_ADR_034]")
        else:
            redacted_lines.append(str(sanitize_payload(line)))
    return "\n".join(redacted_lines)


def inspect_git_diff(
    repo_path: Path,
    mode: str = "working_tree",
    base_ref: str | None = None,
    target_ref: str | None = None,
    file_path: str | None = None,
    max_bytes: int = 32000,
) -> dict[str, Any]:
    """
    ADR-028 & ADR-034: Read-Only Visual Diff & Branch Comparison Viewer.
    Supports modes:
    - 'working_tree': Unstaged + staged changes against HEAD (or unstaged if HEAD missing)
    - 'staged': Staged changes (--cached)
    - 'branch_compare': Diff & commit log between base_ref and target_ref
    Never locks .git/index (--no-optional-locks) and blocks sensitive .env* file content exposure.
    """
    if not repo_path.exists() or not (repo_path / ".git").exists():
        return {"available": False, "error": "Repository path or .git not found"}

    # Refs are interpolated into git argv; a leading '-' would be parsed as an option
    # (e.g. --output=<file>), so only plain ref names are accepted.
    for ref in (base_ref, target_ref):
        if ref is not None and (not _SAFE_REF_RE.match(ref) or ".." in ref):
            return {"available": False, "error": f"Invalid git ref: {ref!r}"}

    if file_path:
        fname = Path(file_path).name
        if fname in SENSITIVE_FILE_NAMES or fname.startswith(".env"):
            return {
                "available": True,
                "mode": mode,
                "file_path": file_path,
                "redacted": True,
                "stat_summary": f"{file_path} (Sensitive file protected by ADR-034)",
                "changed_files": [{"path": file_path, "additions": 0, "deletions": 0, "sensitive": True}],
                "diff_patch": (
                    f"# [ADR-034 ZERO-CREDENTIAL EXPOSURE GUARD]\n"
                    f"# Raw diff inspection for sensitive file '{file_path}' is blocked by policy.\n"
                ),
                "commits_between": [],
            }

    path_args = ["--", file_path] if file_path else []
    commits_between: list[dict[str, str]] = []

    if mode == "staged":
        diff_target_args = ["diff", "--cached"]
    elif mode == "branch_compare" and base_ref and target_ref:
        ref_range = f"{base_ref}..{target_ref}"
        diff_target_args = ["diff", ref_range]
        _, log_out = _run_git_readonly(
            repo_path,
            ["log", ref_range, "-n", "30", "--pretty=format:%h|%an|%ar|%s"],
        )
        if log_out:
            for row in log_out.splitlines():
                segs = row.split("|", 3)
                if len(segs) == 4:
                    commits_between.append(
                        {
                            "hash": segs[0],
                            "author": segs[1],
                            "relative_time": segs[2],
                            "subject": segs[3],
                        }
                    )
    else:
        # working_tree
        diff_target_args = ["diff", "HEAD"]

    _, numstat_out = _run_git_readonly(repo_path, [*diff_target_args, "--numstat", *path_args])
    changed_files: list[dict[str, Any]] = []
    safe_files_for_patch: list[str] = []

    if numstat_out:
        for line in numstat_out.splitlines()[:60]:
            parts = line.split("\t")
            if len(parts) >= 3:
                adds = int(parts[0]) if parts[0].isdigit() else 0
                dels = int(parts[1]) if parts[1].isdigit() else 0
                fpath = parts[2]
                fname = Path(fpath).name
                is_sens = fname in SENSITIVE_FILE_NAMES or fname.startswith(".env")
                changed_files.append(
                    {
                        "path": fpath,
                        "additions": adds,
                        "deletions": dels,
                        "sensitive": is_sens,
                    }
                )
                if not is_sens:
                    safe_files_for_patch.append(fpath)

    _, stat_summary = _run_git_readonly(repo_path, [*diff_target_args, "--stat", *path_args])

    # Build unified diff patch while excluding any sensitive .env* files
    if file_path:
        _, raw_patch = _run_git_readonly(repo_path, [*diff_target_args, "--unified=3", "--", file_path])
    elif safe_files_for_patch:
        _, raw_patch = _run_git_readonly(
            repo_path,
            [*diff_target_args, "--unified=3", "--", *safe_files_for_patch[:20]],
        )
    else:
        raw_patch = ""

    truncated = False
    if len(raw_patch) > max_bytes:
        raw_patch = raw_patch[:max_bytes] + "\n... [Diff truncated to respect local memory budget]"
        truncated = True

    return {
        "available": True,
        "mode": mode,
        "base_ref": base_ref,
        "target_ref": target_ref,
        "file_path": file_path,
        "redacted": False,
        "truncated": truncated,
        "stat_summary": stat_summary or "No differences detected.",
        "changed_files": changed_files,
        "diff_patch": _redact_diff_text(raw_patch) if raw_patch else "No diff hunks to display.",
        "commits_between": commits_between,
    }

