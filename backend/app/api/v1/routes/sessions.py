"""Engineering sessions, agent task briefs, knowledge base and MCP bridge (Phase 5)."""

from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.models import (
    EngineeringSession,
)
from app.db.session import get_db
from app.domains.actions.orchestrator import execute_controlled_action
from app.domains.sessions.manager import (
    attach_session_evidence,
    create_contextual_session,
    execute_mcp_tool_call,
    generate_agent_task_brief,
    generate_session_handoff,
    get_mcp_server_manifest,
    list_knowledge_base_documents,
    read_knowledge_base_document,
    record_agent_interaction,
    serialize_session,
    sync_session_live_context,
    update_session_lifecycle,
)


from app.api.v1.schemas import (
    McpToolCallRequest,
    SessionCreateRequest,
    SessionInteractionRequest,
    SessionLifecycleUpdateRequest,
    TaskBriefGenerateRequest,
)

router = APIRouter()

@router.get("/sessions")
def list_engineering_sessions(
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Phase 5 / ADR-004: Contextual Engineering Sessions list with optional workspace filter."""
    q = db.query(EngineeringSession)
    if workspace_id:
        q = q.filter(EngineeringSession.workspace_id == workspace_id)
    sessions = q.order_by(EngineeringSession.started_at.desc()).all()
    return [serialize_session(db, s) for s in sessions]


@router.post("/sessions")
def create_engineering_session(req: SessionCreateRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Phase 5: Create or resume a contextual Engineering Session with automatic Git & Runtime snapshot."""
    return create_contextual_session(
        db=db,
        session_code=req.session_code,
        title=req.title,
        workspace_id=req.workspace_id,
        active_resource_ids=req.active_resource_ids,
        handoff_notes=req.handoff_notes,
    )


# ==============================================================================
# PHASE 5: AI Agent Integration, Engineering Sessions, Knowledge Base & MCP Bridge
# ==============================================================================


@router.post("/sessions/{session_id}/sync")
def sync_session_context_endpoint(
    session_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Phase 5: Refresh live Git branch & runtime snapshot for an Engineering Session."""
    try:
        return sync_session_live_context(db, session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/sessions/{session_id}/evidence")
def attach_session_evidence_endpoint(
    session_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Phase C0.D: Explicitly capture workspace-scoped Git, Quality & Runtime evidence snapshot."""
    try:
        return attach_session_evidence(db, session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.patch("/sessions/{session_id}")
def update_session_endpoint(
    session_id: str,
    req: SessionLifecycleUpdateRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Phase 5: Update session lifecycle status, handoff notes, or linked resources."""
    try:
        return update_session_lifecycle(
            db=db,
            session_id=session_id,
            status=req.status,
            handoff_notes=req.handoff_notes,
            active_resource_ids=req.active_resource_ids,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/sessions/{session_id}/interactions")
def record_session_agent_interaction_endpoint(
    session_id: str,
    req: SessionInteractionRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-032 & ADR-034: Record an AI coding agent prompt, analysis response, and Implementation Report."""
    try:
        return record_agent_interaction(
            db=db,
            session_id=session_id,
            agent_name=req.agent_name,
            task_objective=req.task_objective,
            prompt_text=req.prompt_text,
            agent_response=req.agent_response,
            implementation_report=req.implementation_report,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/sessions/{session_id}/handoff")
def generate_session_handoff_endpoint(
    session_id: str,
    export_to_disk: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Phase 5 Killer Feature: Generate a 1-Click Session Handoff & Continuity Walkthrough Markdown document."""
    try:
        return generate_session_handoff(db, session_id, export_to_disk=export_to_disk)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/agents/task-brief")
def generate_task_brief_endpoint(
    req: TaskBriefGenerateRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-032, ADR-034 & C0.D: Structured Agent Task Brief & Context Bundler with session/workspace isolation."""
    try:
        return generate_agent_task_brief(
            db=db,
            resource_ids=req.resource_ids,
            task_title=req.task_title,
            task_goal=req.task_goal,
            target_agent=req.target_agent,
            session_id=req.session_id,
            workspace_id=req.workspace_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/knowledge/documents")
def list_knowledge_docs_endpoint() -> list[dict[str, Any]]:
    """Phase 5 Knowledge Base: List all indexed System Handbook, Local Sandbox, Cockpit ADR, and Repository AGENTS.md/INDEX.md docs."""
    return list_knowledge_base_documents()


@router.get("/knowledge/document")
def read_knowledge_doc_endpoint(doc_id: str = Query(...)) -> dict[str, Any]:
    """Phase 5 Knowledge Base: Read an indexed architectural or governance document."""
    try:
        return read_knowledge_base_document(doc_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/mcp/manifest")
def get_mcp_manifest_endpoint(db: Session = Depends(get_db)) -> dict[str, Any]:
    """ADR-033: Read-only Model Context Protocol (MCP) Server Bridge manifest & client connection snippet."""
    return get_mcp_server_manifest(db)


@router.post("/mcp/call")
def call_mcp_tool_endpoint(
    req: McpToolCallRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-033: Execute a read-only MCP tool call directly via REST/JSON-RPC bridge."""
    execute_controlled_action(
        db=db,
        action_name="mcp.tool_call",
        params={"tool_name": req.tool_name, "arguments": req.arguments},
    )
    try:
        return execute_mcp_tool_call(db, req.tool_name, req.arguments)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# --- Domain G: Autonomous Engineering Harness Governance (ADR-059 & ADR-060) ---
