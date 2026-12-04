"""Work tasks: one unit of work from the moment it is received until it is submitted.

Stages move forward one step at a time, and can move back to any earlier stage. Nothing
moves on its own; every change is an explicit request from the operator.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

STAGES: tuple[str, ...] = (
    "RECEIVED",
    "INITIAL_SOLUTION",
    "BRANCH_READY",
    "PLANNING",
    "IN_PROGRESS",
    "TESTING",
    "READY_TO_SUBMIT",
    "SUBMITTED",
)
DONE_STAGE = "SUBMITTED"

# What the operator does next, per stage. Shown on the Workin' page.
NEXT_STEP: dict[str, str] = {
    "RECEIVED": "Request an initial solution from the agent.",
    "INITIAL_SOLUTION": "Prepare a branch in the related repos.",
    "BRANCH_READY": "Request a plan from the agent.",
    "PLANNING": "Approve the plan, then start working.",
    "IN_PROGRESS": "Run the runtime and tests.",
    "TESTING": "Record the test results, then mark ready to submit.",
    "READY_TO_SUBMIT": "Copy the solution and attachments to the external system.",
    "SUBMITTED": "Done.",
}


class TaskStageError(ValueError):
    """A stage change that the workflow does not allow. Safe to show to the operator."""


def _now() -> datetime:
    return datetime.now(UTC)


def check_stage_change(current: str, target: str) -> None:
    if target not in STAGES:
        raise TaskStageError(f"Unknown stage '{target}'")
    cur, tgt = STAGES.index(current), STAGES.index(target)
    if tgt == cur:
        raise TaskStageError(f"Task is already in {target}")
    if tgt > cur + 1:
        raise TaskStageError(f"Cannot skip from {current} to {target}; move one stage at a time")


def apply_stage_change(task: Any, target: str, now: datetime | None = None) -> None:
    """Change the stage on a WorkTask model and record it in its history."""
    when = now or _now()
    check_stage_change(task.stage, target)
    history = list(task.stage_history or [])
    history.append({"from": task.stage, "to": target, "at": when.isoformat()})
    task.stage_history = history
    task.stage = target
    task.stage_changed_at = when
    task.updated_at = when
    if target == DONE_STAGE:
        task.submitted_at = when


def serialize_task(task: Any) -> dict[str, Any]:
    stage = task.stage
    return {
        "id": task.id,
        "reference": task.reference,
        "title": task.title,
        "description": task.description,
        "workspace_id": task.workspace_id,
        "repo_names": list(task.repo_names or []),
        "planned_repos": list(task.planned_repos or []),
        "stage": stage,
        "stage_index": STAGES.index(stage),
        "stage_count": len(STAGES),
        "next_step": NEXT_STEP.get(stage, ""),
        "can_advance": stage != DONE_STAGE,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "updated_at": task.updated_at.isoformat() if task.updated_at else None,
        "submitted_at": task.submitted_at.isoformat() if task.submitted_at else None,
        "history": task.stage_history or [],
    }
