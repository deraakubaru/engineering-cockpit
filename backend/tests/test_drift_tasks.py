"""Drift task list: derived statuses, agent prompts, and the claim endpoints."""
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.v1.routes import governance as governance_routes
from app.db.models import Resource, Workspace, WorkspaceResource
from app.domains.governance import baseline_service
from app.domains.governance.drift_tasks import build_task_list
from app.domains.governance.review_plan import SAMPLE_SIZE, build_review_plan
from tests.test_baseline_review_plan import REPORT, make_report, finding


def _plan(report: dict[str, Any] = REPORT) -> dict[str, Any]:
    return build_review_plan(report)


def test_every_scope_becomes_an_open_task_with_kind_and_prompt() -> None:
    result = build_task_list(_plan(), [], "ws-demo")

    kinds = {t["scope_key"]: t["kind"] for t in result["tasks"]}
    assert kinds["HTTP:MISSING_FROM_GATEWAY"] == "ACCEPT"
    assert kinds["HTTP:UNVERIFIED_EXPRESSION"] == "ACKNOWLEDGE"
    assert all(t["status"] == "OPEN" for t in result["tasks"])
    assert result["counts"] == {"CLAIMED": 0, "OPEN": 3, "RESOLVED": 0}


def test_claimed_scope_shows_owner_and_sorts_first() -> None:
    claims = [{"scope_key": "DATABASE:LIVE_TABLE_MISSING", "claimed_by": "budi", "claimed_at": "2026-12-04T01:00:00+00:00"}]
    tasks = build_task_list(_plan(), claims, "ws-demo")["tasks"]

    assert tasks[0]["scope_key"] == "DATABASE:LIVE_TABLE_MISSING"
    assert tasks[0]["status"] == "CLAIMED"
    assert tasks[0]["claimed_by"] == "budi"


def test_claim_whose_scope_left_the_audit_is_resolved() -> None:
    claims = [{"scope_key": "HTTP:HARDCODED_IP", "claimed_by": "budi", "claimed_at": "2026-12-04T01:00:00+00:00"}]
    tasks = build_task_list(_plan(), claims, "ws-demo")["tasks"]

    [resolved] = [t for t in tasks if t["scope_key"] == "HTTP:HARDCODED_IP"]
    assert resolved["status"] == "RESOLVED"
    assert resolved["prompt"] is None


def test_prompt_is_self_contained_and_lists_the_affected_scope() -> None:
    task = next(t for t in build_task_list(_plan(), [], "ws-demo")["tasks"] if t["scope_key"] == "HTTP:MISSING_FROM_GATEWAY")
    prompt = task["prompt"]

    assert 'workspace "ws-demo"' in prompt
    assert "HTTP:MISSING_FROM_GATEWAY" in prompt
    assert "2 finding(s)" in prompt
    assert "repo-0" in prompt or "repo-1" in prompt
    assert "new git branch" in prompt  # constraints travel with the prompt


def test_prompt_lists_the_examples_the_plan_kept_and_says_how_many_are_left() -> None:
    total = SAMPLE_SIZE + 7
    many = make_report([finding(n, "HIGH", "CONFIRMED") for n in range(1, total + 1)])
    task = build_task_list(_plan(many), [], "ws")["tasks"][0]

    assert task["findings_count"] == total
    assert len(task["samples"]) == SAMPLE_SIZE
    assert f"...and {total - SAMPLE_SIZE} more" in task["prompt"]


@pytest.fixture()
def workspace(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> str:
    ws = Workspace(slug="ws-tasks", name="ws-tasks")
    gw = Resource(canonical_name="gateway", resource_type="SERVICE", fingerprint="fp-gw-tasks", registry_status="REGISTERED")
    db_session.add_all([ws, gw])
    db_session.commit()
    db_session.add(WorkspaceResource(workspace_id=ws.id, resource_id=gw.id))
    db_session.commit()

    fake_audit = lambda _db, _ws: REPORT
    monkeypatch.setattr(governance_routes, "audit_workspace_unified_drift", fake_audit)
    monkeypatch.setattr(baseline_service, "audit_workspace_unified_drift", fake_audit)
    return ws.id


def test_claim_list_release_round_trip(client: TestClient, workspace: str) -> None:
    base = f"/api/v1/workspaces/{workspace}/harness/drift-tasks"

    claim = client.post(f"{base}/HTTP:MISSING_FROM_GATEWAY/claim")
    assert claim.status_code == 200, claim.text
    assert claim.json()["claimed_by"]

    tasks = client.get(base).json()
    assert tasks["counts"]["CLAIMED"] == 1
    assert tasks["tasks"][0]["scope_key"] == "HTTP:MISSING_FROM_GATEWAY"
    assert tasks["tasks"][0]["status"] == "CLAIMED"

    released = client.delete(f"{base}/HTTP:MISSING_FROM_GATEWAY/claim")
    assert released.json() == {"released": True}
    assert client.get(base).json()["counts"]["CLAIMED"] == 0


def test_reclaiming_your_own_scope_is_idempotent(client: TestClient, workspace: str) -> None:
    url = f"/api/v1/workspaces/{workspace}/harness/drift-tasks/HTTP:MISSING_FROM_GATEWAY/claim"
    first = client.post(url).json()
    again = client.post(url).json()
    assert first["claimed_at"] == again["claimed_at"]


def test_claim_by_another_operator_is_rejected(client: TestClient, workspace: str, db_session: Session) -> None:
    from app.db.models import DriftTaskClaim

    db_session.add(DriftTaskClaim(workspace_id=workspace, scope_key="HTTP:MISSING_FROM_GATEWAY", claimed_by="someone-else"))
    db_session.commit()

    resp = client.post(f"/api/v1/workspaces/{workspace}/harness/drift-tasks/HTTP:MISSING_FROM_GATEWAY/claim")
    assert resp.status_code == 409
    assert "someone-else" in resp.json()["detail"]


def test_malformed_scope_key_is_rejected(client: TestClient, workspace: str) -> None:
    resp = client.post(f"/api/v1/workspaces/{workspace}/harness/drift-tasks/NOCOLON/claim")
    assert resp.status_code == 422


def test_claim_requires_operator_token(workspace: str) -> None:
    from app.main import app

    anon = TestClient(app, base_url="http://127.0.0.1:8765")
    resp = anon.post(f"/api/v1/workspaces/{workspace}/harness/drift-tasks/HTTP:MISSING_FROM_GATEWAY/claim")
    assert resp.status_code == 401


def _f(urn: str, domain: str, code: str, severity: str, title: str) -> dict:
    return {
        "finding_urn": urn, "severity": severity, "confidence": "CONFIRMED", "domain": domain,
        "classification_code": code, "resource_canonical_name": "backend-x", "title": title,
    }


def test_composite_scope_is_derived_and_related_to_the_table_it_depends_on() -> None:
    report = make_report([
        _f("urn:cockpit:drift:rel:1", "DATABASE", "LIVE_TABLE_MISSING", "HIGH", "Database table 'sandbox_daily_pos.cache' live table missing"),
        _f("urn:cockpit:drift:rel:2", "COMPOSITE", "CORRELATED_PERSISTENCE_FAULT_RISK", "HIGH",
           "Correlated persistence fault risk on table 'sandbox_daily_pos.cache'"),
        _f("urn:cockpit:drift:rel:3", "HTTP", "MISSING_FROM_GATEWAY", "HIGH", "HTTP endpoint 'GET /x' missing from gateway"),
    ])
    tasks = build_task_list(build_review_plan(report), [], "ws")["tasks"]
    by_key = {t["scope_key"]: t for t in tasks}

    composite = by_key["COMPOSITE:CORRELATED_PERSISTENCE_FAULT_RISK"]
    table = by_key["DATABASE:LIVE_TABLE_MISSING"]
    assert composite["derived"] is True
    assert table["derived"] is False
    assert composite["related"] == ["DATABASE:LIVE_TABLE_MISSING"]
    assert table["related"] == ["COMPOSITE:CORRELATED_PERSISTENCE_FAULT_RISK"]
    assert by_key["HTTP:MISSING_FROM_GATEWAY"]["related"] == []
    # Root cause first, derived consequence after it
    keys = [t["scope_key"] for t in tasks]
    assert keys.index("DATABASE:LIVE_TABLE_MISSING") < keys.index("COMPOSITE:CORRELATED_PERSISTENCE_FAULT_RISK")


def test_derived_task_hangs_under_its_root_cause() -> None:
    report = make_report([
        _f("urn:cockpit:drift:rel:1", "DATABASE", "LIVE_TABLE_MISSING", "HIGH", "Database table 'sandbox_daily_pos.cache' live table missing"),
        _f("urn:cockpit:drift:rel:2", "COMPOSITE", "CORRELATED_PERSISTENCE_FAULT_RISK", "HIGH",
           "Correlated persistence fault risk on table 'sandbox_daily_pos.cache'"),
        _f("urn:cockpit:drift:rel:3", "HTTP", "MISSING_FROM_GATEWAY", "HIGH", "HTTP endpoint 'GET /x' missing from gateway"),
    ])
    by_key = {t["scope_key"]: t for t in build_task_list(build_review_plan(report), [], "ws")["tasks"]}

    composite = by_key["COMPOSITE:CORRELATED_PERSISTENCE_FAULT_RISK"]
    assert composite["parent"] == "DATABASE:LIVE_TABLE_MISSING"
    assert by_key["DATABASE:LIVE_TABLE_MISSING"]["children"] == ["COMPOSITE:CORRELATED_PERSISTENCE_FAULT_RISK"]
    assert by_key["HTTP:MISSING_FROM_GATEWAY"]["parent"] is None
    assert by_key["HTTP:MISSING_FROM_GATEWAY"]["children"] == []


def test_derived_task_with_no_shared_root_stays_top_level() -> None:
    report = make_report([
        _f("urn:cockpit:drift:rel:4", "COMPOSITE", "CORRELATED_PERSISTENCE_FAULT_RISK", "HIGH",
           "Correlated persistence fault risk on table 'sandbox_daily_pos.cache'"),
    ])
    [task] = build_task_list(build_review_plan(report), [], "ws")["tasks"]
    assert task["derived"] is True
    assert task["parent"] is None
