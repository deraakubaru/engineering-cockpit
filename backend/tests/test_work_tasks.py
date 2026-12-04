"""Work tasks: stage rules and the API that drives them."""
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.domains.tasks.work_tasks import (
    STAGES,
    TaskStageError,
    apply_stage_change,
    check_stage_change,
)


def _task(stage: str = "RECEIVED") -> SimpleNamespace:
    now = datetime(2026, 12, 4, tzinfo=UTC)
    return SimpleNamespace(stage=stage, stage_history=[], stage_changed_at=now, updated_at=now, submitted_at=None)


def test_moves_one_stage_forward_and_records_history() -> None:
    task = _task()
    apply_stage_change(task, "INITIAL_SOLUTION")
    assert task.stage == "INITIAL_SOLUTION"
    assert task.stage_history[0]["from"] == "RECEIVED"
    assert task.stage_history[0]["to"] == "INITIAL_SOLUTION"


def test_refuses_to_skip_a_stage() -> None:
    with pytest.raises(TaskStageError, match="one stage at a time"):
        check_stage_change("RECEIVED", "PLANNING")


def test_can_move_back_to_any_earlier_stage() -> None:
    task = _task("TESTING")
    apply_stage_change(task, "PLANNING")
    assert task.stage == "PLANNING"


def test_refuses_same_stage_and_unknown_stage() -> None:
    with pytest.raises(TaskStageError, match="already"):
        check_stage_change("RECEIVED", "RECEIVED")
    with pytest.raises(TaskStageError, match="Unknown"):
        check_stage_change("RECEIVED", "NOPE")


def test_submitting_sets_submitted_at() -> None:
    task = _task("READY_TO_SUBMIT")
    apply_stage_change(task, "SUBMITTED")
    assert task.submitted_at is not None


def test_stage_order_is_the_documented_one() -> None:
    assert STAGES[0] == "RECEIVED" and STAGES[-1] == "SUBMITTED" and len(STAGES) == 8


def test_api_create_edit_advance_and_hide_when_submitted(client: TestClient) -> None:
    created = client.post("/api/v1/work-tasks", json={"title": "Fix export", "reference": "TKT-42", "description": "Export gagal"}).json()
    assert created["stage"] == "RECEIVED"
    assert created["reference"] == "TKT-42"
    assert created["next_step"]

    edited = client.patch(f"/api/v1/work-tasks/{created['id']}", json={"title": "Fix export (CSV)"}).json()
    assert edited["title"] == "Fix export (CSV)"
    assert edited["description"] == "Export gagal"

    advanced = client.post(f"/api/v1/work-tasks/{created['id']}/stage", json={"stage": "INITIAL_SOLUTION"}).json()
    assert advanced["stage"] == "INITIAL_SOLUTION"
    assert len(advanced["history"]) == 1

    skip = client.post(f"/api/v1/work-tasks/{created['id']}/stage", json={"stage": "PLANNING"})
    assert skip.status_code == 422

    active_ids = [t["id"] for t in client.get("/api/v1/work-tasks").json()["tasks"]]
    assert created["id"] in active_ids

    # Walk the rest of the way to submitted, then it leaves the active list
    for stage in STAGES[2:]:
        client.post(f"/api/v1/work-tasks/{created['id']}/stage", json={"stage": stage})
    active_ids = [t["id"] for t in client.get("/api/v1/work-tasks").json()["tasks"]]
    assert created["id"] not in active_ids
    done_ids = [t["id"] for t in client.get("/api/v1/work-tasks?include_done=true").json()["tasks"]]
    assert created["id"] in done_ids


def test_api_requires_a_title(client: TestClient) -> None:
    assert client.post("/api/v1/work-tasks", json={"title": ""}).status_code == 422


def test_accepting_the_solution_is_the_action_that_leaves_received(client: TestClient) -> None:
    task = client.post("/api/v1/work-tasks", json={"title": "Solve me"}).json()
    accepted = client.post(f"/api/v1/work-tasks/{task['id']}/accept-solution").json()
    assert accepted["stage"] == "INITIAL_SOLUTION"
    again = client.post(f"/api/v1/work-tasks/{task['id']}/accept-solution")
    assert again.status_code == 422
