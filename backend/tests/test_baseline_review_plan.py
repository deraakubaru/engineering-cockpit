"""Drift review plan + server-built acceptance/acknowledgment records (review_plan.py).

The integration tests feed one synthetic unified-drift report to both the review
endpoints and baseline gating, and check that a reviewed candidate passes gating and
can be promoted, while stale or invalid decisions are rejected.
"""
from datetime import UTC, datetime, timedelta

import pytest
from app.api.v1.routes import governance as governance_routes
from app.db.models import Resource, Workspace, WorkspaceResource
from app.domains.governance import baseline_service
from app.domains.governance.canonical_hasher import compute_urn_set_digest
from app.domains.governance.review_plan import (
    ReviewDecisionError,
    build_review_plan,
    build_review_records,
)
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
FUTURE = "2027-01-01T00:00:00Z"


def finding(n: int, severity: str, confidence: str, domain: str = "HTTP", code: str = "MISSING_FROM_GATEWAY") -> dict:
    return {
        "finding_urn": f"urn:cockpit:drift:test:{n}",
        "severity": severity,
        "confidence": confidence,
        "domain": domain,
        "classification_code": code,
        "resource_canonical_name": f"repo-{n % 2}",
        "title": f"finding {n}",
    }


def make_report(findings: list[dict], digest: str = "d" * 64, extractors: dict | None = None) -> dict:
    return {
        "workspace_id": "ws",
        "unified_evidence_digest": digest,
        "governance_status": {
            "contract_status": "DRIFT_DETECTED",
            "audit_completeness": "PARTIAL",
            "has_unverified_findings": any(f["confidence"] in ("UNVERIFIED", "NEEDS_REVIEW") for f in findings),
            "unverified_findings_count": 0,
        },
        "extractor_execution": extractors
        or {
            "HTTP": {"execution_status": "PARTIAL_SUCCESS", "completeness": "PARTIAL_DYNAMIC", "evidence_hash": "h1", "error": None},
            "DATABASE": {"execution_status": "SUCCESS", "completeness": "COMPLETE", "evidence_hash": "h2", "error": None},
        },
        "total_findings_count": len(findings),
        "findings": findings,
        "audit_timestamp": NOW.isoformat(),
    }


REPORT = make_report([
    finding(1, "HIGH", "CONFIRMED"),
    finding(1, "HIGH", "CONFIRMED"),  # duplicate URN, as seen in real reports
    finding(2, "HIGH", "CONFIRMED"),
    finding(3, "MEDIUM", "CONFIRMED"),  # needs no decision
    finding(4, "HIGH", "CONFIRMED", "DATABASE", "LIVE_TABLE_MISSING"),
    finding(5, "MEDIUM", "NEEDS_REVIEW", "HTTP", "UNVERIFIED_EXPRESSION"),
    finding(6, "LOW", "UNVERIFIED", "HTTP", "UNVERIFIED_EXPRESSION"),
])


def decisions_for(plan: dict, *, expires: str = FUTURE) -> tuple[list[dict], list[dict]]:
    acc = [
        {k: s[k] for k in ("domain", "classification_code", "findings_count", "urn_set_digest")}
        | {"rationale": "known gap, tracked in JIRA-1", "expires_at": expires}
        for s in plan["acceptance_scopes"]
    ]
    ack = [
        {k: s[k] for k in ("domain", "classification_code", "findings_count", "urn_set_digest")}
        | {"limitation_category": s["allowed_limitation_categories"][0], "rationale": "dynamic URLs"}
        for s in plan["acknowledgment_scopes"]
    ]
    return acc, ack


# --- pure functions ---------------------------------------------------------------

def test_plan_groups_unique_findings_by_scope() -> None:
    plan = build_review_plan(REPORT)

    assert plan["hard_blockers"] == []
    assert [(s["scope_key"], s["findings_count"]) for s in plan["acceptance_scopes"]] == [
        ("DATABASE:LIVE_TABLE_MISSING", 1),
        ("HTTP:MISSING_FROM_GATEWAY", 2),
    ]
    [ack] = plan["acknowledgment_scopes"]
    assert (ack["scope_key"], ack["findings_count"]) == ("HTTP:UNVERIFIED_EXPRESSION", 2)
    # HTTP acknowledgments must use an AST category to pass gating
    assert ack["allowed_limitation_categories"] == ["AST_GRAMMAR_COVERAGE", "PARTIAL_DYNAMIC_AST"]


def test_unverified_confidence_is_hashable() -> None:
    digest = compute_urn_set_digest([{"finding_urn": "urn:cockpit:drift:x", "severity": "LOW", "confidence": "UNVERIFIED"}])
    assert len(digest) == 64


def test_plan_reports_unwaivable_blockers() -> None:
    report = make_report(
        [finding(1, "CRITICAL", "CONFIRMED")],
        extractors={"HTTP": {"execution_status": "FAILED", "completeness": "DEGRADED", "evidence_hash": None, "error": "x"}},
    )
    blockers = build_review_plan(report)["hard_blockers"]
    assert any("CRITICAL" in b for b in blockers)
    assert any("FAILED" in b for b in blockers)


def test_records_are_bound_to_actor_digest_and_scope() -> None:
    acc, ack = decisions_for(build_review_plan(REPORT))
    records, acks = build_review_records(REPORT, acc, ack, actor="local-operator", now=NOW)

    http = next(r for r in records if r["scope_identifier"] == "HTTP:MISSING_FROM_GATEWAY")
    assert http["accepted_by"] == "local-operator"
    assert http["evidence_digest_bound"] == "d" * 64
    assert http["matched_findings_count"] == 2
    assert {c["finding_urn"] for c in http["covered_findings"]} == {"urn:cockpit:drift:test:1", "urn:cockpit:drift:test:2"}
    assert http["expires_at"] == "2027-01-01T00:00:00Z"
    [a] = acks
    assert a["matched_findings_count"] == 2 and a["acknowledged_by"] == "local-operator"


def test_stale_scope_is_rejected() -> None:
    acc, ack = decisions_for(build_review_plan(REPORT))
    grown = make_report(REPORT["findings"] + [finding(9, "HIGH", "CONFIRMED")])
    with pytest.raises(ReviewDecisionError, match="changed since it was reviewed"):
        build_review_records(grown, acc, ack, actor="op", now=NOW)


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda acc, ack: acc[0].update(rationale="  "), "needs a rationale"),
        (lambda acc, ack: acc[0].update(expires_at="2020-01-01T00:00:00Z"), "must be in the future"),
        (lambda acc, ack: acc[0].update(expires_at="2027-01-01T00:00:00"), "must include a timezone"),
        (lambda acc, ack: ack[0].update(limitation_category="EPHEMERAL_ENVIRONMENT"), "not accepted for domain"),
        (lambda acc, ack: acc.append(dict(acc[0])), "Duplicate acceptance"),
        (lambda acc, ack: acc[0].update(classification_code="NOPE"), "no live HIGH confirmed findings"),
    ],
)
def test_invalid_decisions_are_rejected(mutate, message: str) -> None:
    acc, ack = decisions_for(build_review_plan(REPORT))
    mutate(acc, ack)
    with pytest.raises(ReviewDecisionError, match=message):
        build_review_records(REPORT, acc, ack, actor="op", now=NOW)


# --- API + gating integration -----------------------------------------------------

@pytest.fixture()
def workspace(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> str:
    ws = Workspace(slug="ws-review", name="ws-review")
    gw = Resource(canonical_name="gateway", resource_type="SERVICE", fingerprint="fp-gw-review", registry_status="REGISTERED")
    db_session.add_all([ws, gw])
    db_session.commit()
    db_session.add(WorkspaceResource(workspace_id=ws.id, resource_id=gw.id))
    db_session.commit()

    fake_audit = lambda _db, _ws: REPORT
    monkeypatch.setattr(governance_routes, "audit_workspace_unified_drift", fake_audit)
    monkeypatch.setattr(baseline_service, "audit_workspace_unified_drift", fake_audit)
    return ws.id


def test_reviewed_candidate_passes_gating_and_promotes(client: TestClient, workspace: str) -> None:
    base = f"/api/v1/workspaces/{workspace}/harness/baseline"
    plan = client.get(f"{base}/review-plan").json()

    # Without decisions the candidate is blocked.
    bare = client.post(f"{base}/candidate", json={"note": "bare"}).json()
    blocked = client.post(f"{base}/validate", json={"candidate_id": bare["candidate_id"]}).json()
    assert blocked["can_promote"] is False

    acc, ack = decisions_for(plan, expires=(datetime.now(UTC) + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    resp = client.post(f"{base}/candidate-with-review", json={"note": "reviewed", "acceptances": acc, "acknowledgments": ack})
    assert resp.status_code == 200, resp.text
    cand = resp.json()

    report = client.post(f"{base}/validate", json={"candidate_id": cand["candidate_id"]}).json()
    assert report["gating_reasons"] == []
    assert report["can_promote"] is True

    promoted = client.post(f"{base}/promote", json={
        "candidate_id": cand["candidate_id"],
        "expected_evidence_digest": report["candidate_evidence_digest"],
        "expected_active_id": None,
        "expected_active_revision": None,
        "change_reason": "reviewed",
    })
    assert promoted.status_code == 200, promoted.text
    assert client.get(f"{base}/active").json()["active_baseline"]["id"] == cand["candidate_id"]


def test_reviewed_candidate_rejects_stale_decisions(client: TestClient, workspace: str) -> None:
    base = f"/api/v1/workspaces/{workspace}/harness/baseline"
    plan = client.get(f"{base}/review-plan").json()
    acc, ack = decisions_for(plan)
    acc[0]["findings_count"] += 1

    resp = client.post(f"{base}/candidate-with-review", json={"acceptances": acc, "acknowledgments": ack})
    assert resp.status_code == 409
    assert resp.json()["detail"]["error_code"] == "E_REVIEW_STALE_OR_INVALID"


def test_reviewed_candidate_requires_operator_token(workspace: str) -> None:
    from app.main import app

    anon = TestClient(app, base_url="http://127.0.0.1:8765")
    resp = anon.post(f"/api/v1/workspaces/{workspace}/harness/baseline/candidate-with-review", json={})
    assert resp.status_code == 401
