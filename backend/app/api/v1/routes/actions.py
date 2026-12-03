"""Controlled action execution."""

from typing import Any
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.domains.actions.orchestrator import execute_controlled_action
from app.domains.runtime.manager import (
    restart_service_resource,
    start_service_resource,
    stop_service_resource,
)


from app.api.v1.schemas import (
    ActionExecuteRequest,
)

router = APIRouter()

@router.post("/actions/execute")
def execute_action_endpoint(req: ActionExecuteRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """ADR-021 & ADR-022: Centralized Action Execution Orchestrator."""
    if req.action_name == "service.start" and req.resource_id:
        try:
            return start_service_resource(db, req.resource_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    if req.action_name == "service.stop" and req.resource_id:
        try:
            return stop_service_resource(
                db,
                req.resource_id,
                confirmed=req.confirmed,
                allow_external_override=bool(req.params.get("allow_external_override", False)),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    if req.action_name == "service.restart" and req.resource_id:
        try:
            return restart_service_resource(
                db,
                req.resource_id,
                confirmed=req.confirmed,
                allow_external_override=bool(req.params.get("allow_external_override", False)),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    return execute_controlled_action(
        db=db,
        action_name=req.action_name,
        workspace_id=req.workspace_id,
        resource_id=req.resource_id,
        params=req.params,
        confirmed=req.confirmed,
    )
