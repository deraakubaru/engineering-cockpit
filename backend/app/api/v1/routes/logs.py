"""Log sources, tail and live log stream."""

import asyncio
import json
from typing import Any
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.db.session import SessionLocal, get_db
from app.domains.logs.collector import discover_log_sources, tail_log_source


from app.api.v1.permissions import (
    require_token_operator,
)

router = APIRouter()

@router.get("/logs/sources")
def list_log_sources_endpoint(
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """ADR-031 & Phase C0.E: Discover bounded log streams filtered cleanly by workspace_id when supplied."""
    return discover_log_sources(db, workspace_id=workspace_id)


@router.get("/logs/tail", dependencies=[Depends(require_token_operator)])
def get_log_tail_endpoint(
    source_id: str = Query(...),
    max_lines: int = Query(default=150, ge=10, le=1000),
    level_filter: str | None = Query(default=None),
    search_query: str | None = Query(default=None),
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """ADR-031 & ADR-034: Bounded log tailing with severity classification and secret redaction."""
    return tail_log_source(
        db=db,
        source_id=source_id,
        max_lines=max_lines,
        level_filter=level_filter,
        search_query=search_query,
        workspace_id=workspace_id,
    )


@router.get("/stream/logs", dependencies=[Depends(require_token_operator)])
async def stream_realtime_logs(
    source_id: str = Query(...),
    max_lines: int = Query(default=80, ge=10, le=300),
    level_filter: str | None = Query(default=None),
    workspace_id: str | None = Query(default=None),
) -> StreamingResponse:
    """
    ADR-031 & ADR-047: Server-Sent Events (SSE) real-time log stream for a selected log source.
    Emits sanitized log tail updates every 3 seconds without heavy memory buffering.
    """
    async def _log_generator():
        sent_once = False
        last_mtime: str | None = None
        last_size: float | None = None
        while True:
            try:
                with SessionLocal() as db:
                    tail = tail_log_source(
                        db=db,
                        source_id=source_id,
                        max_lines=max_lines,
                        level_filter=level_filter,
                        workspace_id=workspace_id,
                    )
                source_meta = tail.get("source") or {}
                cur_mtime = source_meta.get("updated_at")
                cur_size = source_meta.get("size_kb")
                if not sent_once or cur_mtime != last_mtime or cur_size != last_size:
                    sent_once = True
                    last_mtime = cur_mtime
                    last_size = cur_size
                    yield f"data: {json.dumps(tail)}\n\n"
            except asyncio.CancelledError:
                break
            except Exception:
                pass
            await asyncio.sleep(3.0)

    return StreamingResponse(
        _log_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
