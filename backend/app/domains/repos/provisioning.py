"""Bring repositories into a workspace: clone from GitHub, or register a folder that already exists.

Rules: the folder always lives directly inside the workspace root, names are validated, only GitHub
URLs are accepted, and no credential is stored here (git and gh use the login already on this machine).
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from sqlalchemy.orm import Session

from app.adapters.git_adapter import compute_git_fingerprint
from app.db.models import Resource, WorkspaceResource, Workspace

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
GITHUB_URL_RE = re.compile(
    r"^(?:https://github\.com/|git@github\.com:)[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?(?:\.git)?/?$"
)
CLONE_TIMEOUT_SEC = 900


class ProvisioningError(ValueError):
    """Safe to show to the operator."""


def validate_name(name: str) -> str:
    name = name.strip()
    if not NAME_RE.match(name) or name in (".", ".."):
        raise ProvisioningError("Folder name may only contain letters, digits, dots, hyphens and underscores")
    return name


def validate_github_url(url: str) -> str:
    url = url.strip()
    if not GITHUB_URL_RE.match(url):
        raise ProvisioningError("Only GitHub URLs are accepted (https://github.com/owner/repo or git@github.com:owner/repo)")
    return url


def workspace_root(ws: Workspace) -> Path:
    roots = [r for r in (ws.root_paths or []) if r]
    if not roots:
        raise ProvisioningError("Workspace has no root folder yet")
    return Path(roots[0]).resolve()


def child_folder(root: Path, name: str) -> Path:
    """root/name, refusing anything that would land outside the root."""
    dest = (root / name).resolve()
    if dest.parent != root:
        raise ProvisioningError("The target folder must sit directly inside the workspace root")
    return dest


def clone_repo(url: str, dest: Path, timeout: int = CLONE_TIMEOUT_SEC) -> None:
    if dest.exists():
        raise ProvisioningError(f"Folder '{dest.name}' already exists")
    proc = subprocess.run(
        ["git", "clone", "--", url, str(dest)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        shutil.rmtree(dest, ignore_errors=True)
        raise ProvisioningError((proc.stderr or proc.stdout).strip()[-800:] or "git clone failed")


def register_folder(db: Session, ws: Workspace, folder: Path) -> Resource:
    """Register a repo folder that already exists under the workspace root."""
    if not (folder / ".git").exists():
        raise ProvisioningError(f"'{folder.name}' is not a git repo")
    fingerprint = compute_git_fingerprint(folder)
    res = db.query(Resource).filter(Resource.fingerprint == fingerprint).one_or_none()
    if res is None:
        res = Resource(
            resource_type="REPOSITORY",
            canonical_name=folder.name,
            fingerprint=fingerprint,
            physical_path=str(folder),
            registry_status="REGISTERED",
            metadata_json={"source": "cockpit_provisioning"},
        )
        db.add(res)
        db.flush()
    link = db.query(WorkspaceResource).filter(
        WorkspaceResource.workspace_id == ws.id, WorkspaceResource.resource_id == res.id
    ).one_or_none()
    if link is None:
        db.add(WorkspaceResource(workspace_id=ws.id, resource_id=res.id))
    db.commit()
    db.refresh(res)
    return res
