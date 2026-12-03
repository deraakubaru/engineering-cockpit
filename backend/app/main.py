"""
Engineering Cockpit — FastAPI Application & Lifespan Bootstrap.
Aligned with Blueprint v0.1, ADR-001..056, and Technical_Spec_v0.1.md.
"""
from contextlib import asynccontextmanager
import asyncio
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import router as api_v1_router
from app.core.auth_adapter import LocalAuthMiddleware, SingleWorkerLock, local_token_manager
from app.core.config import settings
from app.db.models import AuditLog, EngineeringSession, HistoricalEvent, MonitoringSnapshot, Workspace
from app.db.migrate import run_migrations
from app.db.session import SessionLocal, engine
from app.domains.discovery.scanner import scan_workspace_roots
from app.domains.monitoring.engine import monitoring_scheduler_loop, run_reconciliation_cycle


def bootstrap_initial_workspace() -> None:
    """
    Apply schema migrations and seed the initial 'Daily Ecosystem' workspace (C:\\laragon\\www)
    ONLY on the first virgin install if no history or user actions exist yet.
    """
    run_migrations(engine)
    db = SessionLocal()
    try:
        has_history = db.query(AuditLog).first() is not None or db.query(HistoricalEvent).first() is not None
        ws = db.query(Workspace).filter(Workspace.slug == "daily-ecosystem").first()
        if ws is None:
            if has_history:
                # Engineer has explicitly deleted or customized workspaces; do not resurrect.
                return
            laragon_root = Path("C:/laragon/www")
            cockpit_root = Path(__file__).resolve().parents[2]
            roots = [str(laragon_root)] if laragon_root.exists() else [str(cockpit_root)]

            ws = Workspace(
                name="Daily Ecosystem (Laragon)" if laragon_root.exists() else "Local Engineering Workspace",
                slug="daily-ecosystem",
                description=(
                    "Primary local-first engineering workspace for Anyar Group / Daily multi-repository ecosystem."
                ),
                lifecycle_status="ACTIVE",
                root_paths=roots,
                isolation_policy={
                    "enforce_workspace_boundary": True,
                    "read_only_default": True,
                    "protect_env_files": True,
                },
            )
            db.add(ws)
            db.commit()
            db.refresh(ws)

            # Perform initial read-only discovery scan on first-ever empty DB onboarding
            scan_workspace_roots(db, ws, auto_register=True, link_new_resources=True)
        else:
            # Refresh existing REGISTERED resources while keeping new discoveries unassigned/CANDIDATE
            scan_workspace_roots(db, ws, auto_register=False, link_new_resources=False)

        # Ensure at least one initial MonitoringSnapshot exists on boot
        if db.query(MonitoringSnapshot).count() == 0:
            run_reconciliation_cycle(db, include_git=False)

        # Seed initial Engineering Session (#WMS-2026-001 from firstofall.html) if none exists
        sess = db.query(EngineeringSession).filter(EngineeringSession.session_code == "SESSION #WMS-2026-001").first()
        if sess is None:
            db.add(
                EngineeringSession(
                    session_code="SESSION #WMS-2026-001",
                    workspace_id=ws.id,
                    title="WMS Bin Transfer & Blueprint Foundation Audit",
                    status="ACTIVE",
                    active_resource_ids=[],
                    git_branch_snapshot={
                        "backend-wms-daily": "main (uncommitted changes tracked read-only)",
                        "web-daily": "main",
                    },
                    agent_prompt_history=[
                        {
                            "time": "10:42",
                            "agent": "Antigravity",
                            "prompt": "Audit Blueprint v0.1, reconcile ADR-001..056, and verify C:\\laragon\\www\\",
                            "outcome": "Reconciled 56 ADRs, Technical Spec v0.1, and Master Roadmap v0.1",
                        }
                    ],
                    handoff_notes=(
                        "Phase 0 (Blueprint, ADR-001..056, Tech Spec, Roadmap) complete. "
                        "Phase 1 Core Workspace Engine & Global Resource Registry active."
                    ),
                )
            )
            db.commit()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Enforce single worker process in non-testing runtime
    worker_lock = None
    if not settings.testing:
        worker_lock = SingleWorkerLock(settings.local_worker_lock_path)
        if not worker_lock.acquire():
            raise RuntimeError(
                "Another Cockpit instance is already running (SingleWorkerLock active). Refusing startup."
            )
        # Ensure local token is generated and hardened on boot
        local_token_manager.get_or_create_token()

    bootstrap_initial_workspace()
    stop_event = asyncio.Event()
    scheduler_task = asyncio.create_task(monitoring_scheduler_loop(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        scheduler_task.cancel()
        try:
            await scheduler_task
        except asyncio.CancelledError:
            pass
        if worker_lock:
            worker_lock.release()


app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    description="Hybrid Local-first Engineering Command Center (ADR-001 through ADR-056)",
    lifespan=lifespan,
)

# In Starlette, middlewares are applied in reverse registration order.
# Adding LocalAuthMiddleware first, then CORSMiddleware, ensures CORSMiddleware is outer.
app.add_middleware(LocalAuthMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_v1_router)


@app.get("/health")
def root_health() -> dict[str, str]:
    return {"status": "ok", "app": settings.app_name, "version": settings.version}

