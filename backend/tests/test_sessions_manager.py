"""Phase 5 engineering sessions, knowledge base and MCP tool calls (app.domains.sessions.manager).

Resources are SERVICE/DATABASE only so no git subprocess runs; the knowledge-base
roots and handoff dir are redirected into tmp_path.
"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import (
    Alert,
    AuditLog,
    EngineeringSession,
    HistoricalEvent,
    Resource,
    Workspace,
    WorkspaceResource,
)
from app.domains.sessions import manager


@pytest.fixture(autouse=True)
def _isolate(isolated_data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(manager, "HANDOFF_DIR", tmp_path / "handoffs")
    monkeypatch.setattr(manager, "COCKPIT_DOC_DIR", tmp_path / "cockpit-docs")
    monkeypatch.setattr(manager, "WORKSPACE_ROOT", tmp_path / "www")


def _svc(db: Session, name: str, rtype: str = "SERVICE") -> Resource:
    r = Resource(canonical_name=name, resource_type=rtype, fingerprint=f"fp-{name}", registry_status="REGISTERED")
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def _ws(db: Session, slug: str, *resources: Resource) -> str:
    ws = Workspace(slug=slug, name=slug)
    db.add(ws)
    db.commit()
    for r in resources:
        db.add(WorkspaceResource(workspace_id=ws.id, resource_id=r.id, association_type="PRIMARY"))
    db.commit()
    return ws.id


@pytest.fixture()
def two_workspaces(db_session: Session) -> dict:
    a, b = _svc(db_session, "svc-a"), _svc(db_session, "svc-b")
    return {"a": a, "b": b, "ws_a": _ws(db_session, "ws-a", a), "ws_b": _ws(db_session, "ws-b", b)}


# --- create / resume -------------------------------------------------------------

def test_create_session_snapshots_only_in_scope_resources(db_session: Session, two_workspaces: dict) -> None:
    a, b, ws_a = two_workspaces["a"], two_workspaces["b"], two_workspaces["ws_a"]

    s = manager.create_contextual_session(db_session, "S-1", "Fix login", workspace_id=ws_a, active_resource_ids=[a.id, b.id])

    assert s["status"] == "ACTIVE"
    assert s["active_resource_ids"] == [a.id]
    snap = s["git_branch_snapshot"]
    assert snap["out_of_scope_resource_ids"] == [b.id]
    assert set(snap["services"]) == {"svc-a"}
    assert [r["canonical_name"] for r in s["linked_resources"]] == ["svc-a"]
    assert db_session.query(AuditLog).filter_by(action_name="session.create_or_sync").count() == 1


def test_resume_keeps_workspace_and_notes(db_session: Session, two_workspaces: dict) -> None:
    ws_a = two_workspaces["ws_a"]
    manager.create_contextual_session(db_session, "S-1", "v1", workspace_id=ws_a, handoff_notes="first notes")

    resumed = manager.create_contextual_session(db_session, "S-1", "v2")

    assert db_session.query(EngineeringSession).count() == 1
    assert resumed["title"] == "v2"
    assert resumed["workspace_id"] == ws_a
    assert resumed["handoff_notes"] == "first notes"


def test_open_alerts_are_counted_in_snapshot(db_session: Session) -> None:
    svc = _svc(db_session, "noisy")
    db_session.add(Alert(resource_id=svc.id, rule_code="R", fingerprint="fp-alert", severity="WARNING",
                         lifecycle_status="OPEN", title="t", message="m"))
    db_session.commit()

    s = manager.create_contextual_session(db_session, "S-2", "t", active_resource_ids=[svc.id])
    assert s["git_branch_snapshot"]["services"]["noisy"]["open_alerts"] == 1


# --- lifecycle updates keep the workspace boundary -------------------------------

def test_lifecycle_update_cannot_link_resources_from_another_workspace(
    db_session: Session, two_workspaces: dict
) -> None:
    a, b, ws_a = two_workspaces["a"], two_workspaces["b"], two_workspaces["ws_a"]
    s = manager.create_contextual_session(db_session, "S-1", "t", workspace_id=ws_a, active_resource_ids=[a.id])

    updated = manager.update_session_lifecycle(db_session, s["id"], "ACTIVE", active_resource_ids=[a.id, b.id])

    assert updated["active_resource_ids"] == [a.id]
    assert updated["git_branch_snapshot"]["out_of_scope_resource_ids"] == [b.id]
    assert set(updated["git_branch_snapshot"]["services"]) == {"svc-a"}


def test_lifecycle_completed_sets_end_time_and_sanitizes_notes(db_session: Session) -> None:
    s = manager.create_contextual_session(db_session, "S-1", "t")

    done = manager.update_session_lifecycle(
        db_session, s["id"], "COMPLETED", handoff_notes="deploy with mysql://root:hunter2@db:3306/app"
    )
    assert done["status"] == "COMPLETED"
    assert done["ended_at"] is not None
    assert "hunter2" not in done["handoff_notes"]


@pytest.mark.parametrize(
    "call",
    [
        lambda db: manager.sync_session_live_context(db, "missing"),
        lambda db: manager.attach_session_evidence(db, "missing"),
        lambda db: manager.record_agent_interaction(db, "missing", "a", "o", "p"),
        lambda db: manager.update_session_lifecycle(db, "missing", "ACTIVE"),
        lambda db: manager.generate_session_handoff(db, "missing"),
    ],
)
def test_unknown_session_raises(db_session: Session, call) -> None:
    with pytest.raises(ValueError, match="not found"):
        call(db_session)


# --- evidence & agent interactions -----------------------------------------------

def test_attach_evidence_records_event_with_audit_link(db_session: Session, two_workspaces: dict) -> None:
    a, ws_a = two_workspaces["a"], two_workspaces["ws_a"]
    s = manager.create_contextual_session(db_session, "S-1", "t", workspace_id=ws_a, active_resource_ids=[a.id])

    manager.attach_session_evidence(db_session, s["id"])

    ev = db_session.query(HistoricalEvent).filter_by(event_type="SESSION_EVIDENCE_ATTACHED").one()
    assert ev.workspace_id == ws_a
    assert ev.payload["session_id"] == s["id"]
    assert ev.payload["audit_id"]


def test_record_interaction_redacts_and_truncates(db_session: Session, two_workspaces: dict) -> None:
    a, b, ws_a = two_workspaces["a"], two_workspaces["b"], two_workspaces["ws_a"]
    s = manager.create_contextual_session(db_session, "S-1", "t", workspace_id=ws_a, active_resource_ids=[a.id])

    out = manager.record_agent_interaction(
        db_session,
        s["id"],
        agent_name="Claude",
        task_objective="rotate keys",
        prompt_text="use Bearer abcdefghijklmnopqrstuvwxyz " + "x" * 7000,
        implementation_report={"api_key": "sk-123", "files": ["a.py"]},
    )

    [entry] = out["agent_prompt_history"]
    assert "abcdefghijklmnopqrstuvwxyz" not in entry["prompt_text"]
    assert len(entry["prompt_text"]) <= 6000
    assert entry["implementation_report"] == {"api_key": "[REDACTED]", "files": ["a.py"]}
    # the refreshed snapshot stays inside the session's workspace
    assert set(out["git_branch_snapshot"]["services"]) == {"svc-a"}
    assert out["git_branch_snapshot"]["workspace_id"] == ws_a
    assert b.id not in out["active_resource_ids"]


# --- handoff ---------------------------------------------------------------------

def test_handoff_markdown_and_safe_export_path(db_session: Session, tmp_path: Path) -> None:
    svc = _svc(db_session, "orders-db", "DATABASE")
    s = manager.create_contextual_session(
        db_session, "../../evil #1", "Orders", active_resource_ids=[svc.id], handoff_notes="password: hunter2xx"
    )
    manager.record_agent_interaction(db_session, s["id"], "Claude", "add index", "p", "done")

    out = manager.generate_session_handoff(db_session, s["id"])

    exported = Path(out["exported_path"])
    assert exported.parent == tmp_path / "handoffs"
    assert exported.name == "______evil__1_HANDOFF.md"
    md = exported.read_text(encoding="utf-8")
    assert md == out["handoff_markdown"]
    assert "`orders-db`" in md
    assert "Interaction #1" in md
    assert out["status"] == "HANDOFF_READY"


def test_handoff_without_export(db_session: Session, tmp_path: Path) -> None:
    s = manager.create_contextual_session(db_session, "S-1", "t")
    out = manager.generate_session_handoff(db_session, s["id"], export_to_disk=False)
    assert out["exported_path"] is None
    assert "_No repositories linked to this session._" in out["handoff_markdown"]
    assert not (tmp_path / "handoffs").exists()


# --- knowledge base --------------------------------------------------------------

def _seed_kb(tmp_path: Path) -> None:
    (tmp_path / "cockpit-docs").mkdir()
    (tmp_path / "cockpit-docs" / "ROADMAP.md").write_text("# Roadmap\nDB url mysql://u:pw123456@h/db\n", encoding="utf-8")
    (tmp_path / "www" / "system-handbook").mkdir(parents=True)
    (tmp_path / "www" / "system-handbook" / "00-START.md").write_text("start", encoding="utf-8")
    (tmp_path / "www" / "system-handbook" / "notes.txt").write_text("ignored", encoding="utf-8")
    (tmp_path / "www" / "shop" / "docs" / "codebase").mkdir(parents=True)
    (tmp_path / "www" / "shop" / "AGENTS.md").write_text("agents", encoding="utf-8")
    (tmp_path / "www" / "shop" / "docs" / "codebase" / "INDEX.md").write_text("index", encoding="utf-8")


def test_knowledge_base_index_and_read(tmp_path: Path) -> None:
    _seed_kb(tmp_path)

    ids = [d["doc_id"] for d in manager.list_knowledge_base_documents()]
    assert ids == [
        "cockpit:ROADMAP.md",
        "handbook:00-START.md",
        "repo:shop:AGENTS.md",
        "repo:shop:docs/codebase/INDEX.md",
    ]

    doc = manager.read_knowledge_base_document("cockpit:ROADMAP.md")
    assert "pw123456" not in doc["content"]
    assert doc["truncated"] is False

    short = manager.read_knowledge_base_document("cockpit:ROADMAP.md", max_chars=5)
    assert short["truncated"] is True and len(short["content"]) == 5


@pytest.mark.parametrize("doc_id", ["cockpit:../../secrets.md", "repo:shop:../.env", "nope"])
def test_knowledge_base_only_serves_indexed_docs(tmp_path: Path, doc_id: str) -> None:
    _seed_kb(tmp_path)
    with pytest.raises(ValueError, match="not found"):
        manager.read_knowledge_base_document(doc_id)


# --- MCP tool calls --------------------------------------------------------------

def test_mcp_overview_respects_workspace(db_session: Session, two_workspaces: dict) -> None:
    out = manager.execute_mcp_tool_call(db_session, "cockpit_get_ecosystem_overview", {"workspace_id": two_workspaces["ws_a"]})
    assert out["total_resources"] == 1
    assert out["by_type"] == {"SERVICE": 1}

    everything = manager.execute_mcp_tool_call(db_session, "cockpit_get_ecosystem_overview", {})
    assert everything["total_resources"] == 2


def test_mcp_session_implies_workspace_and_resource_boundary(
    db_session: Session, two_workspaces: dict, tmp_path: Path
) -> None:
    a, ws_a = two_workspaces["a"], two_workspaces["ws_a"]
    s = manager.create_contextual_session(db_session, "S-1", "t", workspace_id=ws_a, active_resource_ids=[a.id])

    out = manager.execute_mcp_tool_call(db_session, "cockpit_get_ecosystem_overview", {"session_id": s["id"]})
    assert out["workspace_id"] == ws_a

    with pytest.raises(ValueError, match="outside active workspace boundary"):
        manager.execute_mcp_tool_call(db_session, "cockpit_analyze_impact_graph", {"canonical_name": "svc-b", "session_id": s["id"]})


def test_mcp_inspect_repository_boundaries(db_session: Session, two_workspaces: dict, tmp_path: Path) -> None:
    repo = Resource(canonical_name="repo-b", resource_type="REPOSITORY", fingerprint="fp-repo-b",
                    registry_status="REGISTERED", physical_path=str(tmp_path))
    db_session.add(repo)
    db_session.commit()
    db_session.add(WorkspaceResource(workspace_id=two_workspaces["ws_b"], resource_id=repo.id))
    db_session.commit()

    with pytest.raises(ValueError, match="outside active workspace boundary"):
        manager.execute_mcp_tool_call(db_session, "cockpit_inspect_repository",
                                      {"repo_name": "repo-b", "workspace_id": two_workspaces["ws_a"]})
    with pytest.raises(ValueError, match="not found"):
        manager.execute_mcp_tool_call(db_session, "cockpit_inspect_repository", {"repo_name": "ghost"})


def test_mcp_task_brief_rejects_out_of_scope_repos(db_session: Session, two_workspaces: dict) -> None:
    with pytest.raises(ValueError, match="No valid resources"):
        manager.execute_mcp_tool_call(
            db_session,
            "cockpit_generate_task_brief",
            {"repo_names": ["svc-b"], "workspace_id": two_workspaces["ws_a"], "task_title": "t", "task_goal": "g"},
        )


def test_mcp_errors(db_session: Session) -> None:
    with pytest.raises(ValueError, match="Unknown MCP tool"):
        manager.execute_mcp_tool_call(db_session, "rm_rf", {})
    with pytest.raises(ValueError, match="Session 'nope' not found"):
        manager.execute_mcp_tool_call(db_session, "cockpit_get_ecosystem_overview", {"session_id": "nope"})
    with pytest.raises(ValueError, match="repo_name is required"):
        manager.execute_mcp_tool_call(db_session, "cockpit_get_test_and_sql_status", {})


def test_mcp_manifest(db_session: Session) -> None:
    _svc(db_session, "one")
    m = manager.get_mcp_server_manifest(db_session)
    assert m["serverInfo"]["mode"] == "READ_ONLY_BRIDGE"
    assert m["stats"]["registered_resources"] == 1
    assert m["stats"]["mcp_tools_count"] == len(manager.MCP_TOOLS_SPEC)
    assert m["client_config_snippet"]["mcpServers"]["engineering-cockpit"]["args"] == ["-m", "app.mcp_server"]


# --- HTTP surface ----------------------------------------------------------------

def test_session_routes_round_trip(client: TestClient, db_session: Session, two_workspaces: dict) -> None:
    a, b, ws_a = two_workspaces["a"], two_workspaces["b"], two_workspaces["ws_a"]

    created = client.post("/api/v1/sessions", json={
        "session_code": "S-HTTP", "title": "t", "workspace_id": ws_a, "active_resource_ids": [a.id],
    }).json()
    sid = created["id"]

    patched = client.patch(f"/api/v1/sessions/{sid}", json={"status": "PAUSED", "active_resource_ids": [a.id, b.id]})
    assert patched.status_code == 200
    assert patched.json()["active_resource_ids"] == [a.id]

    assert client.post(f"/api/v1/sessions/{sid}/interactions", json={"task_objective": "x"}).status_code == 200
    handoff = client.post(f"/api/v1/sessions/{sid}/handoff", params={"export_to_disk": False})
    assert handoff.status_code == 200

    listed = client.get("/api/v1/sessions", params={"workspace_id": ws_a}).json()
    assert [s["session_code"] for s in listed] == ["S-HTTP"]
    assert client.get("/api/v1/sessions", params={"workspace_id": two_workspaces["ws_b"]}).json() == []

    assert client.patch("/api/v1/sessions/missing", json={"status": "ACTIVE"}).status_code == 404
    assert client.post("/api/v1/mcp/call", json={"tool_name": "nope"}).status_code == 400
    assert client.get("/api/v1/knowledge/document", params={"doc_id": "nope"}).status_code == 404
