"""Work tasks API: create, read, edit, and move through the stages (domains/tasks/work_tasks.py)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.models import WorkTask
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
