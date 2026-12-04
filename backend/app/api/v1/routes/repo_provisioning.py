"""Bring repositories into a workspace: clone from GitHub, or register a folder that already exists."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.models import AuditLog, Workspace
from app.db.session import get_db
from app.adapters.folder_picker import pick_folder
from app.domains.repos.provisioning import (
    ProvisioningError,
    child_folder,
    clone_repo,
    register_folder,
    validate_github_url,
    validate_name,
    workspace_root,
)

router = APIRouter()


class CloneRequest(BaseModel):
    url: str = Field(min_length=1, max_length=300)
    name: str = Field(min_length=1, max_length=100)


class RegisterRequest(BaseModel):
    path: str = Field(min_length=1, max_length=500)


def _audit(db: Session, workspace_id: str, action: str, status: str, summary: str, params: dict[str, Any], started: datetime) -> None:
    db.add(AuditLog(
        workspace_id=workspace_id,
        actor="local-operator",
        action_name=action,
        risk_level="CONFIRMED",
        execution_status=status,
        sanitized_params=params,
        outcome_summary=summary[:2000],
        duration_ms=int((datetime.now(UTC) - started).total_seconds() * 1000),
        executed_at=started,
    ))
    db.commit()


def _workspace(db: Session, workspace_id: str) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise HTTPException(status_code=404, detail="Workspace tidak ditemukan")
    return ws


def _view(res: Any) -> dict[str, Any]:
    return {"id": res.id, "canonical_name": res.canonical_name, "physical_path": res.physical_path}


@router.post("/workspaces/{workspace_id}/repositories/clone")
def clone_repository(workspace_id: str, req: CloneRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Clone a GitHub repo into a new folder directly under the workspace root, then register it."""
    started = datetime.now(UTC)
    ws = _workspace(db, workspace_id)
    params = {"name": req.name, "url": req.url}
    try:
        url = validate_github_url(req.url)
        name = validate_name(req.name)
        dest = child_folder(workspace_root(ws), name)
        clone_repo(url, dest)
        res = register_folder(db, ws, dest)
    except ProvisioningError as exc:
        _audit(db, workspace_id, "repository.clone", "FAILED", str(exc), params, started)
        raise HTTPException(status_code=422, detail=str(exc))
    _audit(db, workspace_id, "repository.clone", "SUCCEEDED", f"Cloned {name} into {dest}", params, started)
    return _view(res)


@router.post("/workspaces/{workspace_id}/repositories/register")
def register_repository(workspace_id: str, req: RegisterRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Register a repo folder that already sits directly under the workspace root. The folder is picked, not typed."""
    started = datetime.now(UTC)
    ws = _workspace(db, workspace_id)
    params = {"path": req.path}
    try:
        root = workspace_root(ws)
        folder = Path(req.path).resolve()
        if folder.parent != root:
            raise ProvisioningError("Folder harus berada langsung di dalam root workspace")
        if not folder.is_dir():
            raise ProvisioningError("Folder tidak ditemukan")
        res = register_folder(db, ws, folder)
    except ProvisioningError as exc:
        _audit(db, workspace_id, "repository.register", "FAILED", str(exc), params, started)
        raise HTTPException(status_code=422, detail=str(exc))
    _audit(db, workspace_id, "repository.register", "SUCCEEDED", f"Registered {folder.name}", params, started)
    return _view(res)


@router.post("/repositories/pick-folder")
def pick_folder_on_this_machine() -> dict[str, Any]:
    """Open the native folder dialog on this machine. Returns the chosen path, or null if cancelled."""
    try:
        return {"path": pick_folder()}
    except ProvisioningError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
