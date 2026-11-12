"""
Phase 5 — AI Agent Integration, Engineering Sessions, Task Brief Bundler, Knowledge Base & MCP Bridge.
Aligned with:
- ADR-032 (AI Agent Integration & Structured Task Brief Context Bundler)
- ADR-033 (Read-Only Model Context Protocol [MCP] Server Bridge)
- ADR-034 (Zero Credential Leakage & Secret Redaction)
- ADR-044 (Immutable Action & Session Audit Trail)
- firstofall.html Section 4 (Killer Feature: Contextual Engineering Sessions & 1-Click Session Handoff)
"""
from datetime import datetime, timezone
from pathlib import Path
import re
import uuid
from typing import Any
from sqlalchemy.orm import Session

from app.adapters.git_adapter import inspect_git_repository
from app.adapters.process_adapter import detect_toolchains
from app.core.config import settings
from app.core.security import sanitize_payload
from app.db.models import (
    Alert,
    EngineeringSession,
    HistoricalEvent,
    Resource,
    ResourceCurrentState,
    ResourceRelationship,
)
from app.domains.actions.orchestrator import execute_controlled_action
from app.domains.graph.impact import analyze_resource_impact
from app.domains.logs.collector import tail_log_source
from app.domains.quality.engine import (
    CANONICAL_TEST_REGISTRY,
    get_test_runner_registry,
    list_test_run_history,
    run_sql_portability_linter,
)

WORKSPACE_ROOT = Path("C:/laragon/www")
COCKPIT_DOC_DIR = Path(__file__).resolve().parents[4] / "document"
HANDOFF_DIR = settings.data_dir / "handoffs"


def _capture_resources_context(db: Session, resource_ids: list[str]) -> dict[str, Any]:
    """Capture live Git branch/dirty state, runtime state, and recent log errors for a list of resources."""
    if not resource_ids:
        return {"repositories": {}, "services": {}, "captured_at": datetime.now(timezone.utc).isoformat()}

    resources = db.query(Resource).filter(Resource.id.in_(resource_ids)).all()
    states = {
        s.resource_id: s
        for s in db.query(ResourceCurrentState).filter(ResourceCurrentState.resource_id.in_(resource_ids)).all()
    }

    repo_snapshots: dict[str, Any] = {}
    service_snapshots: dict[str, Any] = {}

    for r in resources:
        st = states.get(r.id)
        if r.resource_type == "REPOSITORY" and r.physical_path:
            git_info = inspect_git_repository(Path(r.physical_path))
            repo_snapshots[r.canonical_name] = {
                "resource_id": r.id,
                "branch": git_info.get("branch"),
                "is_dirty": git_info.get("is_dirty"),
                "modified_count": git_info.get("counts", {}).get("modified", 0),
                "untracked_count": git_info.get("counts", {}).get("untracked", 0),
                "modified_files": (git_info.get("files", {}).get("modified") or [])[:15],
                "untracked_files": (git_info.get("files", {}).get("untracked") or [])[:15],
                "head_commit": (git_info.get("recent_commits") or [{}])[0] if git_info.get("recent_commits") else None,
            }
        elif r.resource_type in ("SERVICE", "DATABASE"):
            service_snapshots[r.canonical_name] = {
                "resource_id": r.id,
                "health_status": st.health_status if st else "UNKNOWN",
                "ownership_mode": st.ownership_mode if st else "UNMANAGED",
                "active_port": st.active_port if st else (r.metadata_json or {}).get("default_port"),
                "active_pid": st.active_pid if st else None,
            }

    return {
        "repositories": repo_snapshots,
        "services": service_snapshots,
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }


def create_contextual_session(
    db: Session,
    session_code: str,
    title: str,
    workspace_id: str | None = None,
    active_resource_ids: list[str] | None = None,
    handoff_notes: str = "",
) -> dict[str, Any]:
    """
    Create or resume an Engineering Session and automatically snapshot Git branches,
    uncommitted files, and active runtime services for all linked resources.
    """
    res_ids = active_resource_ids or []
    existing = db.query(EngineeringSession).filter(EngineeringSession.session_code == session_code).first()
    snapshot = _capture_resources_context(db, res_ids)

    if existing:
        existing.title = title
        existing.active_resource_ids = res_ids
        existing.git_branch_snapshot = snapshot
        if handoff_notes:
            existing.handoff_notes = handoff_notes
        existing.status = "ACTIVE"
        db.commit()
        db.refresh(existing)
        session_obj = existing
    else:
        session_obj = EngineeringSession(
            session_code=session_code,
            workspace_id=workspace_id,
            title=title,
            status="ACTIVE",
            active_resource_ids=res_ids,
            git_branch_snapshot=snapshot,
            agent_prompt_history=[],
            handoff_notes=handoff_notes,
        )
        db.add(session_obj)
        db.commit()
        db.refresh(session_obj)

    execute_controlled_action(
        db=db,
        action_name="session.create_or_sync",
        workspace_id=workspace_id,
        params={"session_code": session_code, "resource_count": len(res_ids)},
    )
    return serialize_session(db, session_obj)


def serialize_session(db: Session, s: EngineeringSession) -> dict[str, Any]:
    res_ids = s.active_resource_ids or []
    resources = db.query(Resource).filter(Resource.id.in_(res_ids)).all() if res_ids else []
    states = {
        st.resource_id: st
        for st in db.query(ResourceCurrentState).filter(ResourceCurrentState.resource_id.in_(res_ids)).all()
    } if res_ids else {}

    return {
        "id": s.id,
        "session_code": s.session_code,
        "workspace_id": s.workspace_id,
        "title": s.title,
        "status": s.status,
        "active_resource_ids": res_ids,
        "linked_resources": [
            {
                "id": r.id,
                "canonical_name": r.canonical_name,
                "resource_type": r.resource_type,
                "health_status": states[r.id].health_status if r.id in states else "UNKNOWN",
                "ownership_mode": states[r.id].ownership_mode if r.id in states else "UNMANAGED",
                "active_port": states[r.id].active_port if r.id in states else None,
            }
            for r in resources
        ],
        "git_branch_snapshot": s.git_branch_snapshot or {},
        "agent_prompt_history": s.agent_prompt_history or [],
        "handoff_notes": s.handoff_notes or "",
        "started_at": s.started_at.isoformat() if s.started_at else None,
        "ended_at": s.ended_at.isoformat() if s.ended_at else None,
    }


def sync_session_live_context(db: Session, session_id: str) -> dict[str, Any]:
    """Refresh a session's Git branch & runtime snapshot from live disk/process state."""
    s = db.query(EngineeringSession).filter(EngineeringSession.id == session_id).first()
    if not s:
        raise ValueError("Engineering Session not found")
    s.git_branch_snapshot = _capture_resources_context(db, s.active_resource_ids or [])
    db.commit()
    db.refresh(s)
    return serialize_session(db, s)


def record_agent_interaction(
    db: Session,
    session_id: str,
    agent_name: str,
    task_objective: str,
    prompt_text: str,
    agent_response: str = "",
    implementation_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    ADR-032 & ADR-034: Append a sanitized AI agent prompt, analysis response, and
    structured Implementation Report to an Engineering Session.
    """
    s = db.query(EngineeringSession).filter(EngineeringSession.id == session_id).first()
    if not s:
        raise ValueError("Engineering Session not found")

    history = list(s.agent_prompt_history or [])
    entry = sanitize_payload(
        {
            "interaction_id": str(uuid.uuid4()),
            "agent_name": agent_name or "Antigravity",
            "task_objective": task_objective,
            "prompt_text": prompt_text[:6000],
            "agent_response": agent_response[:6000],
            "implementation_report": implementation_report or {},
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    history.append(entry)
    s.agent_prompt_history = history
    s.git_branch_snapshot = _capture_resources_context(db, s.active_resource_ids or [])

    db.add(
        HistoricalEvent(
            workspace_id=s.workspace_id,
            event_type="AGENT_INTERACTION_RECORDED",
            severity="INFO",
            summary=f"[{s.session_code}] Recorded {agent_name} task & implementation report: {task_objective}",
            payload={"session_id": s.id, "agent_name": agent_name, "objective": task_objective},
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    db.refresh(s)
    return serialize_session(db, s)


def update_session_lifecycle(
    db: Session,
    session_id: str,
    status: str,
    handoff_notes: str | None = None,
    active_resource_ids: list[str] | None = None,
) -> dict[str, Any]:
    s = db.query(EngineeringSession).filter(EngineeringSession.id == session_id).first()
    if not s:
        raise ValueError("Engineering Session not found")
    s.status = status
    if handoff_notes is not None:
        s.handoff_notes = str(sanitize_payload(handoff_notes))
    if active_resource_ids is not None:
        s.active_resource_ids = active_resource_ids
        s.git_branch_snapshot = _capture_resources_context(db, active_resource_ids)
    if status == "COMPLETED":
        s.ended_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(s)
    return serialize_session(db, s)


def generate_agent_task_brief(
    db: Session,
    resource_ids: list[str],
    task_title: str,
    task_goal: str,
    target_agent: str = "Antigravity",
    session_id: str | None = None,
) -> dict[str, Any]:
    """
    ADR-032 & ADR-034: 1-Click Structured Agent Task Brief & Context Bundler.
    Aggregates:
    - Repository governance rules (`AGENTS.md`, `CLAUDE.md`) and codebase architecture index (`docs/codebase/INDEX.md`)
    - Live Git branch, uncommitted modified/untracked files, and recent commits (`git --no-optional-locks`)
    - Cross-Repository Dependency & Blast Radius edges (`ADR-015`)
    - Official Test Runner command & Toolchain Binary (`Laragon PHP 8.3.30` / `Go 1.25` / `Node 22` per `ADR-030` & `ADR-049`)
    - Recent sanitized ERROR log lines (`ADR-031` & `ADR-034`)
    """
    resources = db.query(Resource).filter(Resource.id.in_(resource_ids)).all() if resource_ids else []
    if not resources:
        # Default to backend-wms-daily + web-daily if none selected
        resources = (
            db.query(Resource)
            .filter(Resource.canonical_name.in_(["backend-wms-daily", "web-daily"]))
            .all()
        )

    toolchains = detect_toolchains()
    preferred_php = toolchains["php"]["preferred_binary"]
    test_history = list_test_run_history(limit=25)

    sections: list[str] = []
    sections.append(f"# STRUCTURED AI AGENT TASK BRIEF — {task_title}")
    sections.append(
        f"- **Target AI Agent:** `{target_agent}`\n"
        f"- **Generated At:** `{datetime.now(timezone.utc).isoformat()}`\n"
        f"- **Host Environment:** Windows 10 · Laragon Ecosystem (`C:\\laragon\\www\\`) · Core i3-1115G4 (12 GB RAM)\n"
        f"- **Mandatory PHP Binary (`ADR-049`):** `{preferred_php}` (has `pdo_sqlite` & `curl`; NEVER use `C:\\php\\php.exe`)\n"
        f"- **Security Policy (`ADR-034`):** Zero `.env*` secret exposure; strictly read-only Git inspection (`git --no-optional-locks`)."
    )
    sections.append(f"## 1. Task Objective & Engineering Goal\n\n{task_goal}")

    repo_sections: list[str] = []
    included_files: list[str] = []

    for r in resources:
        if r.resource_type == "REPOSITORY" and r.physical_path:
            rp = Path(r.physical_path)
            git_info = inspect_git_repository(rp)
            impact = analyze_resource_impact(db, r.id)
            test_spec = CANONICAL_TEST_REGISTRY.get(r.canonical_name, {})
            last_test = next((t for t in test_history if t.get("repo_name") == r.canonical_name), None)

            # Read AGENTS.md and docs/codebase/INDEX.md excerpts
            gov_excerpts: list[str] = []
            for doc_rel in ("AGENTS.md", "CLAUDE.md", "docs/codebase/INDEX.md"):
                fp = rp / doc_rel
                if fp.is_file():
                    try:
                        raw_txt = fp.read_text(encoding="utf-8", errors="ignore")[:1200]
                        gov_excerpts.append(f"#### `{doc_rel}` Excerpt\n```markdown\n{raw_txt.strip()}\n```")
                        included_files.append(f"{r.canonical_name}/{doc_rel}")
                    except Exception:
                        pass

            # Recent error logs
            err_tail = tail_log_source(db, f"repo:{r.canonical_name}:laravel.log", max_lines=5, level_filter="ERROR")
            err_lines = [e["text"] for e in (err_tail.get("entries") or [])[-3:]]

            mod_files = git_info.get("files", {}).get("modified") or []
            untracked_files = git_info.get("files", {}).get("untracked") or []
            deps = [
                f"{n['canonical_name']} ({n['resource_type']})"
                for n in (impact.get("upstream_dependencies") or [])[:8]
            ]
            dependents = [
                f"{n['canonical_name']} ({n['resource_type']})"
                for n in (impact.get("downstream_dependents") or [])[:8]
            ]

            block = [
                f"### Repository: `{r.canonical_name}` (`{r.physical_path}`)",
                f"- **Active Git Branch:** `{git_info.get('branch', 'unknown')}` (Dirty: `{git_info.get('is_dirty')}`)",
                f"- **Modified Files ({len(mod_files)}):** `{', '.join(mod_files[:10]) or 'Clean'}`",
                f"- **Untracked Files ({len(untracked_files)}):** `{', '.join(untracked_files[:8]) or 'None'}`",
                f"- **Upstream Dependencies (`ADR-015`):** {', '.join(deps) or 'None'}",
                f"- **Downstream Dependents (`ADR-015`):** {', '.join(dependents) or 'None'}",
            ]
            if test_spec:
                block.append(
                    f"- **Official Test Runner (`ADR-030`):** `{test_spec.get('testCommand')}` "
                    f"(`{test_spec.get('testFramework')}`, DB: `{test_spec.get('testDbTier')}`)"
                )
            if last_test:
                block.append(
                    f"- **Latest Test Suite Status:** `{last_test['status']}` "
                    f"({last_test['passed_count']} passed, {last_test['failed_count']} failed, `{last_test['regression_status']}`)"
                )
            if err_lines:
                block.append("- **Recent Application Error Logs (`ADR-031`):**\n  ```\n  " + "\n  ".join(err_lines) + "\n  ```")
            if gov_excerpts:
                block.extend(gov_excerpts)

            repo_sections.append("\n".join(block))
        else:
            st = db.query(ResourceCurrentState).filter(ResourceCurrentState.resource_id == r.id).first()
            repo_sections.append(
                f"### Resource: `{r.canonical_name}` (`{r.resource_type}`)\n"
                f"- **Health Status:** `{st.health_status if st else 'UNKNOWN'}`\n"
                f"- **Ownership Mode:** `{st.ownership_mode if st else 'UNMANAGED'}` · Port: `:{st.active_port if st else 'N/A'}`"
            )

    sections.append("## 2. Scoped Repository & Runtime Context\n\n" + "\n\n---\n\n".join(repo_sections))
    sections.append(
        "## 3. Required Agent Execution & Verification Protocol\n\n"
        "1. **Audit Before Mutation:** Verify the working tree files listed above before making edits.\n"
        f"2. **Toolchain Compliance (`ADR-049`):** Always execute PHP/Artisan/PHPUnit commands using `{preferred_php}`.\n"
        "3. **SQL Portability (`ADR-030`):** Ensure queries are compatible with SQLite (`:memory:`) and MySQL 8.4 (`local-sandbox`); run `node C:\\laragon\\www\\local-sandbox\\scripts\\check-sql-portability.cjs --repo=<repo>`.\n"
        "4. **Mandatory Implementation Report:** Conclude with a structured summary containing *Objective, Files Modified, Validation Performed, Test Results, and Remaining Work*."
    )

    brief_markdown = str(sanitize_payload("\n\n".join(sections)))

    if session_id:
        try:
            record_agent_interaction(
                db=db,
                session_id=session_id,
                agent_name=target_agent,
                task_objective=task_title,
                prompt_text=brief_markdown,
                agent_response="Task Brief generated and bundled via ADR-032 Context Bundler.",
                implementation_report={"status": "BRIEF_GENERATED", "included_files": included_files},
            )
        except Exception:
            pass

    execute_controlled_action(
        db=db,
        action_name="agent.generate_task_brief",
        params={"task_title": task_title, "target_agent": target_agent, "resource_count": len(resources)},
    )

    return {
        "task_title": task_title,
        "target_agent": target_agent,
        "resource_count": len(resources),
        "included_governance_files": included_files,
        "brief_markdown": brief_markdown,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def generate_session_handoff(
    db: Session,
    session_id: str,
    export_to_disk: bool = True,
) -> dict[str, Any]:
    """
    Phase 5 / firstofall.html Killer Feature:
    Generate a 1-Click Session Handoff & Continuity Walkthrough Markdown document,
    and optionally export it to .cockpit_data/handoffs/<session_code>.md.
    """
    s = db.query(EngineeringSession).filter(EngineeringSession.id == session_id).first()
    if not s:
        raise ValueError("Engineering Session not found")

    # Refresh live snapshot first
    snapshot = _capture_resources_context(db, s.active_resource_ids or [])
    s.git_branch_snapshot = snapshot
    s.status = "HANDOFF_READY"
    db.commit()
    db.refresh(s)

    lines: list[str] = [
        f"# ENGINEERING SESSION HANDOFF — `{s.session_code}`",
        f"**Title:** {s.title}  ",
        f"**Status:** `{s.status}`  ",
        f"**Started At:** `{s.started_at.isoformat() if s.started_at else 'N/A'}`  ",
        f"**Handoff Generated At:** `{datetime.now(timezone.utc).isoformat()}`",
        "---",
        "## 1. Continuity & Handoff Notes",
        s.handoff_notes or "_No manual handoff notes entered._",
        "---",
        "## 2. Active Repository Git Branch & Working Tree Snapshot",
    ]

    repos = snapshot.get("repositories") or {}
    if not repos:
        lines.append("_No repositories linked to this session._")
    else:
        for rname, rinfo in repos.items():
            lines.append(
                f"- **`{rname}`** — Branch: `{rinfo.get('branch')}` · Dirty: `{rinfo.get('is_dirty')}` "
                f"(`{rinfo.get('modified_count')}M / {rinfo.get('untracked_count')}U`)\n"
                f"  - Modified Files: `{', '.join(rinfo.get('modified_files') or []) or 'None'}`"
            )

    lines.append("\n---\n## 3. Linked Runtime Services State")
    svcs = snapshot.get("services") or {}
    if not svcs:
        lines.append("_No runtime services linked to this session._")
    else:
        for sname, sinfo in svcs.items():
            lines.append(
                f"- **`{sname}`** — Port: `:{sinfo.get('active_port')}` · Status: `{sinfo.get('health_status')}` "
                f"· Ownership: `{sinfo.get('ownership_mode')}` (PID: `{sinfo.get('active_pid')}`)"
            )

    lines.append("\n---\n## 4. AI Agent Prompt & Implementation Report Ledger")
    interactions = s.agent_prompt_history or []
    if not interactions:
        lines.append("_No AI agent interactions recorded in this session yet._")
    else:
        for idx, item in enumerate(interactions, start=1):
            lines.append(
                f"### Interaction #{idx} — `{item.get('agent_name', 'Antigravity')}` ({item.get('recorded_at')})\n"
                f"- **Objective:** {item.get('task_objective')}\n"
                f"- **Agent Summary / Response:** {item.get('agent_response') or 'N/A'}\n"
                f"- **Implementation Report:**\n```json\n{item.get('implementation_report')}\n```"
            )

    lines.append(
        "\n---\n## 5. Ready-to-Paste Continuation Prompt for Next AI Session\n"
        "```markdown\n"
        f"Resume Engineering Session {s.session_code} ({s.title}).\n"
        f"Handoff Context: {s.handoff_notes or 'Continue from current working tree state.'}\n"
        f"Linked Repositories: {', '.join(repos.keys()) or 'See Engineering Cockpit'}\n"
        "Please query the Engineering Cockpit MCP Server (`cockpit_get_ecosystem_overview` / `cockpit_inspect_repository`) or review the handoff report above before making changes.\n"
        "```"
    )

    markdown_text = str(sanitize_payload("\n\n".join(lines)))
    exported_path: str | None = None

    if export_to_disk:
        HANDOFF_DIR.mkdir(parents=True, exist_ok=True)
        safe_slug = re.sub(r"[^a-zA-Z0-9_-]", "_", s.session_code)
        target_file = HANDOFF_DIR / f"{safe_slug}_HANDOFF.md"
        target_file.write_text(markdown_text, encoding="utf-8")
        exported_path = str(target_file)

    execute_controlled_action(
        db=db,
        action_name="session.export_handoff",
        workspace_id=s.workspace_id,
        params={"session_code": s.session_code, "exported_path": exported_path},
    )

    return {
        "session_id": s.id,
        "session_code": s.session_code,
        "title": s.title,
        "status": s.status,
        "exported_path": exported_path,
        "handoff_markdown": markdown_text,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def list_knowledge_base_documents() -> list[dict[str, Any]]:
    """
    Phase 5 Knowledge Base Indexer:
    Discovers canonical governance, architecture, and handbook documents across:
    1. Engineering Cockpit's own `document/` specifications (`Blueprint v0.1`, `ADR_Reconciliation`, `ROADMAP_v0.1.md`, Phase Reports)
    2. `C:\\laragon\\www\\system-handbook\\*.md`
    3. `C:\\laragon\\www\\local-sandbox\\*.md`
    4. `C:\\laragon\\www\\*\\AGENTS.md` and `docs/codebase/INDEX.md`
    """
    docs: list[dict[str, Any]] = []

    # 1. Engineering Cockpit Docs
    if COCKPIT_DOC_DIR.is_dir():
        for fp in sorted(COCKPIT_DOC_DIR.iterdir()):
            if fp.is_file():
                docs.append(
                    {
                        "doc_id": f"cockpit:{fp.name}",
                        "title": f"Cockpit Spec: {fp.name}",
                        "category": "COCKPIT_ARCHITECTURE",
                        "path": str(fp),
                        "size_kb": round(fp.stat().st_size / 1024, 1),
                    }
                )

    # 2. System Handbook
    hb_dir = WORKSPACE_ROOT / "system-handbook"
    if hb_dir.is_dir():
        for fp in sorted(hb_dir.glob("*.md")):
            docs.append(
                {
                    "doc_id": f"handbook:{fp.name}",
                    "title": f"System Handbook: {fp.name}",
                    "category": "SYSTEM_HANDBOOK",
                    "path": str(fp),
                    "size_kb": round(fp.stat().st_size / 1024, 1),
                }
            )

    # 3. Local Sandbox Docs
    sb_dir = WORKSPACE_ROOT / "local-sandbox"
    if sb_dir.is_dir():
        for fp in sorted(sb_dir.glob("*.md")):
            docs.append(
                {
                    "doc_id": f"sandbox:{fp.name}",
                    "title": f"Local Sandbox: {fp.name}",
                    "category": "LOCAL_SANDBOX",
                    "path": str(fp),
                    "size_kb": round(fp.stat().st_size / 1024, 1),
                }
            )

    # 4. Per-Repository AGENTS.md & docs/codebase/INDEX.md
    if WORKSPACE_ROOT.is_dir():
        for entry in sorted(WORKSPACE_ROOT.iterdir()):
            if not entry.is_dir() or entry.name in ("local-sandbox", "system-handbook"):
                continue
            for rel_doc in ("AGENTS.md", "docs/codebase/INDEX.md", "docs/codebase/ARCHITECTURE.md"):
                fp = entry / rel_doc
                if fp.is_file():
                    docs.append(
                        {
                            "doc_id": f"repo:{entry.name}:{rel_doc}",
                            "title": f"{entry.name} — {rel_doc}",
                            "category": "REPO_GOVERNANCE",
                            "path": str(fp),
                            "size_kb": round(fp.stat().st_size / 1024, 1),
                        }
                    )

    return docs


def read_knowledge_base_document(doc_id: str, max_chars: int = 16000) -> dict[str, Any]:
    """Read a single indexed Knowledge Base document (sanitized via ADR-034)."""
    catalog = list_knowledge_base_documents()
    matched = next((d for d in catalog if d["doc_id"] == doc_id), None)
    if not matched:
        raise ValueError(f"Knowledge document '{doc_id}' not found")

    fp = Path(matched["path"])
    content = fp.read_text(encoding="utf-8", errors="replace")[:max_chars]
    return {
        **matched,
        "content": str(sanitize_payload(content)),
        "truncated": fp.stat().st_size > max_chars,
    }


# ==============================================================================
# ADR-033: Read-Only Model Context Protocol (MCP) Server Bridge
# ==============================================================================

MCP_TOOLS_SPEC: list[dict[str, Any]] = [
    {
        "name": "cockpit_get_ecosystem_overview",
        "description": "Read-only summary of all 60 registered resources, dirty Git repositories, active ports, and open alerts in Engineering Cockpit.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "cockpit_inspect_repository",
        "description": "Read-only Git working tree inspection (`git --no-optional-locks`) and AGENTS.md governance excerpt for a repository.",
        "inputSchema": {
            "type": "object",
            "properties": {"repo_name": {"type": "string", "description": "Repository name (e.g. backend-wms-daily)"}},
            "required": ["repo_name"],
        },
    },
    {
        "name": "cockpit_analyze_impact_graph",
        "description": "Compute upstream dependencies and downstream blast radius (ADR-015) for a repository, service, or database.",
        "inputSchema": {
            "type": "object",
            "properties": {"canonical_name": {"type": "string", "description": "Resource canonical_name"}},
            "required": ["canonical_name"],
        },
    },
    {
        "name": "cockpit_get_test_and_sql_status",
        "description": "Get official test runner specification (Laragon PHP 8.3.30), latest test run result, and SQL portability linter status for a backend repository.",
        "inputSchema": {
            "type": "object",
            "properties": {"repo_name": {"type": "string", "description": "Repository name (e.g. backend-wms-daily)"}},
            "required": ["repo_name"],
        },
    },
    {
        "name": "cockpit_generate_task_brief",
        "description": "Bundle AGENTS.md, INDEX.md, Git diff status, dependency graph, and error logs into a sanitized Task Brief (ADR-032).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo_names": {"type": "array", "items": {"type": "string"}},
                "task_title": {"type": "string"},
                "task_goal": {"type": "string"},
            },
            "required": ["repo_names", "task_title", "task_goal"],
        },
    },
    {
        "name": "cockpit_read_knowledge_doc",
        "description": "Read an indexed System Handbook, Local Sandbox, Cockpit ADR, or Repository AGENTS.md/INDEX.md document.",
        "inputSchema": {
            "type": "object",
            "properties": {"doc_id": {"type": "string", "description": "Document ID from Knowledge Base"}},
            "required": ["doc_id"],
        },
    },
]


def get_mcp_server_manifest(db: Session) -> dict[str, Any]:
    """ADR-033: Return the MCP Server capability manifest and connection config for Antigravity / Claude Code / Cursor."""
    res_count = db.query(Resource).count()
    docs = list_knowledge_base_documents()
    return {
        "protocolVersion": "2024-11-05",
        "serverInfo": {
            "name": "engineering-cockpit-mcp",
            "version": "0.1.0",
            "mode": "READ_ONLY_BRIDGE",
            "adr": "ADR-033",
        },
        "capabilities": {
            "resources": {"subscribe": False, "listChanged": False},
            "tools": {"listChanged": False},
        },
        "stats": {
            "registered_resources": res_count,
            "mcp_tools_count": len(MCP_TOOLS_SPEC),
            "knowledge_docs_indexed": len(docs),
        },
        "tools": MCP_TOOLS_SPEC,
        "client_config_snippet": {
            "mcpServers": {
                "engineering-cockpit": {
                    "command": str((Path(__file__).resolve().parents[3] / ".venv" / "Scripts" / "python.exe")),
                    "args": ["-m", "app.mcp_server"],
                    "cwd": str(Path(__file__).resolve().parents[3]),
                    "env": {"PYTHONPATH": str(Path(__file__).resolve().parents[3])},
                }
            }
        },
    }


def execute_mcp_tool_call(db: Session, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """ADR-033: Execute a read-only MCP tool call and return sanitized structured content."""
    if tool_name == "cockpit_get_ecosystem_overview":
        resources = db.query(Resource).all()
        open_alerts = db.query(Alert).filter(Alert.lifecycle_status == "OPEN").count()
        by_type: dict[str, int] = {}
        for r in resources:
            by_type[r.resource_type] = by_type.get(r.resource_type, 0) + 1
        return {
            "tool": tool_name,
            "total_resources": len(resources),
            "by_type": by_type,
            "open_alerts": open_alerts,
            "repositories": [r.canonical_name for r in resources if r.resource_type == "REPOSITORY"],
        }

    if tool_name == "cockpit_inspect_repository":
        repo_name = arguments.get("repo_name", "")
        res = db.query(Resource).filter(Resource.canonical_name == repo_name).first()
        if not res or not res.physical_path:
            raise ValueError(f"Repository '{repo_name}' not found")
        git_data = inspect_git_repository(Path(res.physical_path))
        agents_md = Path(res.physical_path) / "AGENTS.md"
        excerpt = agents_md.read_text(encoding="utf-8", errors="ignore")[:1500] if agents_md.is_file() else None
        return {
            "tool": tool_name,
            "repo_name": repo_name,
            "physical_path": res.physical_path,
            "git": git_data,
            "agents_md_excerpt": excerpt,
        }

    if tool_name == "cockpit_analyze_impact_graph":
        cname = arguments.get("canonical_name", "")
        res = db.query(Resource).filter(Resource.canonical_name == cname).first()
        if not res:
            raise ValueError(f"Resource '{cname}' not found")
        return analyze_resource_impact(db, res.id)

    if tool_name == "cockpit_get_test_and_sql_status":
        repo_name = arguments.get("repo_name", "backend-wms-daily")
        reg = get_test_runner_registry(db)
        matched = next((r for r in reg if r["repo_name"] == repo_name), None)
        sql_res = (
            run_sql_portability_linter(db, repo_name)
            if repo_name.startswith("backend-")
            else {"status": "NOT_APPLICABLE"}
        )
        return {
            "tool": tool_name,
            "repo_name": repo_name,
            "test_runner_spec": matched,
            "sql_portability": sql_res,
        }

    if tool_name == "cockpit_generate_task_brief":
        repo_names = arguments.get("repo_names") or ["backend-wms-daily"]
        resources = db.query(Resource).filter(Resource.canonical_name.in_(repo_names)).all()
        return generate_agent_task_brief(
            db=db,
            resource_ids=[r.id for r in resources],
            task_title=arguments.get("task_title", "MCP Agent Task"),
            task_goal=arguments.get("task_goal", "Inspect and implement requested changes safely."),
        )

    if tool_name == "cockpit_read_knowledge_doc":
        doc_id = arguments.get("doc_id", "handbook:00-START-HERE.md")
        return read_knowledge_base_document(doc_id)

    raise ValueError(f"Unknown MCP tool '{tool_name}'")

