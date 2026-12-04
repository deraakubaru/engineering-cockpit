"""Work tasks API: create, read, edit, and move through the stages (domains/tasks/work_tasks.py)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.adapters.git_branch import BranchSwitchError, list_branches
from app.db.models import Resource, ResourceRelationship, WorkTask
from app.domains.tasks.solution_prompt import Evidence, RepoContext, build_solution_prompt
from app.db.session import get_db
from app.domains.tasks.work_tasks import (
    DONE_STAGE,
    STAGES,
    TaskStageError,
    apply_stage_change,
    serialize_task,
)

router = APIRouter()


class WorkTaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    reference: str | None = Field(default=None, max_length=120)
    description: str = Field(default="", max_length=20000)


class WorkTaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    reference: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=20000)


class StageChange(BaseModel):
    stage: str


def _get(db: Session, task_id: str) -> WorkTask:
    task = db.get(WorkTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@router.get("/work-tasks")
def list_work_tasks(
    include_done: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Active tasks first (newest change first). Submitted tasks are hidden unless asked for."""
    query = db.query(WorkTask)
    if not include_done:
        query = query.filter(WorkTask.stage != DONE_STAGE)
    rows = query.order_by(WorkTask.updated_at.desc()).all()
    return {"tasks": [serialize_task(t) for t in rows], "stages": list(STAGES)}


@router.post("/work-tasks")
def create_work_task(req: WorkTaskCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    task = WorkTask(title=req.title.strip(), reference=(req.reference or "").strip() or None, description=req.description)
    task.stage_history = []
    db.add(task)
    db.commit()
    db.refresh(task)
    return serialize_task(task)


@router.get("/work-tasks/{task_id}")
def get_work_task(task_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    return serialize_task(_get(db, task_id))


@router.patch("/work-tasks/{task_id}")
def update_work_task(task_id: str, req: WorkTaskUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    from datetime import UTC, datetime

    task = _get(db, task_id)
    if req.title is not None:
        task.title = req.title.strip()
    if req.reference is not None:
        task.reference = req.reference.strip() or None
    if req.description is not None:
        task.description = req.description
    task.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(task)
    return serialize_task(task)


@router.post("/work-tasks/{task_id}/stage")
def change_work_task_stage(task_id: str, req: StageChange, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Move one stage forward, or back to any earlier stage. Skipping stages is refused."""
    task = _get(db, task_id)
    try:
        apply_stage_change(task, req.stage)
    except TaskStageError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    db.commit()
    db.refresh(task)
    return serialize_task(task)


class EvidenceItem(BaseModel):
    label: str = Field(default="", max_length=200)
    text: str = Field(default="", max_length=200000)


class SolutionPromptRequest(BaseModel):
    repo_names: list[str] = Field(default_factory=list, max_length=20)
    module: str = Field(default="", max_length=200)
    feature: str = Field(default="", max_length=200)
    constraints: str = Field(default="", max_length=20000)
    evidence: list[EvidenceItem] = Field(default_factory=list, max_length=50)


_RULE_FILES = ("AGENTS.md", "CLAUDE.md")


def _rules_excerpt(folder: str | None) -> str | None:
    if not folder:
        return None
    for name in _RULE_FILES:
        path = Path(folder) / name
        if path.is_file():
            return path.read_text(encoding="utf-8", errors="replace")[:4000]
    return None


@router.post("/work-tasks/{task_id}/solution-prompt")
def build_work_task_solution_prompt(task_id: str, req: SolutionPromptRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Build the editable prompt for an initial solution from the task and the repo context Cockpit already has."""
    task = _get(db, task_id)
    repos: list[RepoContext] = []
    for name in req.repo_names:
        res = db.query(Resource).filter(Resource.resource_type == "REPOSITORY", Resource.canonical_name == name).one_or_none()
        if res is None:
            raise HTTPException(status_code=422, detail=f"Repo '{name}' tidak terdaftar")
        branch = None
        if res.physical_path:
            try:
                branch = list_branches(Path(res.physical_path))["current"]
            except BranchSwitchError:
                branch = None
        deps = (
            db.query(Resource.canonical_name)
            .join(ResourceRelationship, ResourceRelationship.target_resource_id == Resource.id)
            .filter(ResourceRelationship.source_resource_id == res.id, ResourceRelationship.relationship_type == "DEPENDS_ON")
            .all()
        )
        repos.append(RepoContext(
            name=res.canonical_name,
            path=res.physical_path,
            branch=branch,
            dependencies=sorted(d[0] for d in deps),
            rules_excerpt=_rules_excerpt(res.physical_path),
        ))
    prompt = build_solution_prompt(
        reference=task.reference,
        title=task.title,
        description=task.description or "",
        repos=repos,
        module=req.module,
        feature=req.feature,
        constraints=req.constraints,
        evidence=[Evidence(label=e.label, text=e.text) for e in req.evidence],
    )
    return {"prompt": prompt, "repos": [r.name for r in repos]}
