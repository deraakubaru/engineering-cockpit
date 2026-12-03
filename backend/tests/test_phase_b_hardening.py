from datetime import datetime, timedelta, timezone
from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import (
    Alert,
    AuditLog,
    EngineeringSession,
    HistoricalEvent,
    Resource,
    WorkspaceResource,
)
from app.domains.monitoring import engine as mon_engine


def test_primary_demotion_and_archived_workspace_guards(
    client: TestClient, db_session: Session, tmp_path: Path
) -> None:
    ws_a = client.post(
        "/api/v1/workspaces",
        json={"name": "Alpha WS", "slug": "alpha-ws", "description": "A", "root_paths": []},
    )
    assert ws_a.status_code == 200
    ws_a_id = ws_a.json()["workspace"]["id"]

    ws_b = client.post(
        "/api/v1/workspaces",
        json={"name": "Beta WS", "slug": "beta-ws", "description": "B", "root_paths": []},
    )
    assert ws_b.status_code == 200
    ws_b_id = ws_b.json()["workspace"]["id"]

    res1 = Resource(
        canonical_name="repo-alpha",
        resource_type="REPOSITORY",
        fingerprint="fp-repo-alpha",
        registry_status="REGISTERED",
        physical_path=str(tmp_path),
    )
    res2 = Resource(
        canonical_name="svc-shared",
        resource_type="SERVICE",
        fingerprint="fp-svc-shared",
        registry_status="CANDIDATE",
    )
    db_session.add_all([res1, res2])
    db_session.commit()
    db_session.refresh(res1)
    db_session.refresh(res2)

    r_assign_a = client.post(
        f"/api/v1/workspaces/{ws_a_id}/resources",
        json={"resource_id": res1.id, "association_type": "PRIMARY"},
    )
    assert r_assign_a.status_code == 200
    assert r_assign_a.json()["demoted_previous_primary"] == 0

    r_assign_shared = client.post(
        f"/api/v1/workspaces/{ws_a_id}/resources",
        json={"resource_id": res2.id, "association_type": "SHARED"},
    )
    assert r_assign_shared.status_code == 200

    # Assigning PRIMARY in ws_b must atomically demote ws_a PRIMARY -> SHARED
    r_assign_b = client.post(
        f"/api/v1/workspaces/{ws_b_id}/resources",
        json={"resource_id": res1.id, "association_type": "PRIMARY"},
    )
    assert r_assign_b.status_code == 200
    assert r_assign_b.json()["demoted_previous_primary"] == 1

    links = db_session.query(WorkspaceResource).filter(WorkspaceResource.resource_id == res1.id).all()
    primaries = [lnk for lnk in links if lnk.association_type == "PRIMARY"]
    shareds = [lnk for lnk in links if lnk.association_type == "SHARED"]
    assert len(primaries) == 1 and primaries[0].workspace_id == ws_b_id
    assert len(shareds) == 1 and shareds[0].workspace_id == ws_a_id

    # Archive ws_b non-destructively (CONFIRMED)
    arch = client.patch(
        f"/api/v1/workspaces/{ws_b_id}",
        json={"lifecycle_status": "ARCHIVED", "confirmed": True},
    )
    assert arch.status_code == 200
    assert arch.json()["workspace"]["lifecycle_status"] == "ARCHIVED"

    # Excluded from context switcher, included in /workspaces
    ctx = client.get("/api/v1/context").json()
    assert not any(w["id"] == ws_b_id for w in ctx["workspaces"])
    assert any(w["id"] == ws_a_id for w in ctx["workspaces"])

    # Reject scan, assign, remove, and metadata edits on ARCHIVED workspace
    assert client.post(f"/api/v1/workspaces/{ws_b_id}/scan").status_code == 400
    assert (
        client.post(
            f"/api/v1/workspaces/{ws_b_id}/resources",
            json={"resource_id": res2.id, "association_type": "SHARED"},
        ).status_code
        == 400
    )
    assert client.delete(f"/api/v1/workspaces/{ws_b_id}/resources/{res1.id}").status_code == 400
    assert client.patch(f"/api/v1/workspaces/{ws_b_id}", json={"name": "Nope"}).status_code == 400

    # Restore preserves membership
    rest = client.patch(f"/api/v1/workspaces/{ws_b_id}", json={"lifecycle_status": "ACTIVE"})
    assert rest.status_code == 200
    assert rest.json()["workspace"]["lifecycle_status"] == "ACTIVE"
    assert (
        db_session.query(WorkspaceResource)
        .filter(WorkspaceResource.workspace_id == ws_b_id, WorkspaceResource.resource_id == res1.id)
        .first()
        is not None
    )


def test_scheduler_lock_409_and_failure_self_health(client: TestClient, db_session: Session) -> None:
    assert mon_engine._RECONCILE_LOCK.acquire(blocking=False)
    try:
        resp = client.post("/api/v1/monitoring/reconcile?include_git=false")
        assert resp.status_code == 409
    finally:
        mon_engine._RECONCILE_LOCK.release()

    orig_inspect = mon_engine.inspect_host_resources
    orig_state = dict(mon_engine._SCHEDULER_STATE)
    try:
        mon_engine._SCHEDULER_STATE["running"] = True
        # Earlier tests in the same process can leave failures behind; start from a clean count.
        mon_engine._SCHEDULER_STATE["consecutive_failures"] = 0

        def _broken_inspect(_drive: str = "C:\\") -> dict:
            raise RuntimeError("sensitive-internal-secret-detail")

        mon_engine.inspect_host_resources = _broken_inspect
        raised = False
        try:
            mon_engine.run_reconciliation_cycle(db_session, include_git=False, wait_for_lock=False)
        except RuntimeError:
            raised = True
        assert raised

        sh = client.get("/api/v1/self-health")
        assert sh.status_code == 200
        body = sh.json()
        # One scheduler failure means WARNING. The overall status may still be DEGRADED when
        # the host itself is under memory pressure (RAM > 92% or process RSS > 512 MB), which
        # happens on small dev machines late in the full suite. That case is reported through
        # degraded_mode and is not caused by the scheduler (it needs >= 3 failures).
        failures = body["components"]["scheduler_consecutive_failures"]
        assert 1 <= failures < 3
        assert body["status"] == ("DEGRADED" if body["degraded_mode"] else "WARNING")
        assert body["components"]["monitoring_scheduler"] == "DEGRADED"
        assert body["components"]["last_scheduler_error_type"] == "RuntimeError"
        assert "sensitive-internal-secret-detail" not in str(body)
    finally:
        mon_engine.inspect_host_resources = orig_inspect
        mon_engine._SCHEDULER_STATE.clear()
        mon_engine._SCHEDULER_STATE.update(orig_state)


def test_alert_transitions_idempotency_and_audit_integrity(
    client: TestClient, db_session: Session
) -> None:
    ws_a = client.post(
        "/api/v1/workspaces",
        json={"name": "WS A", "slug": "ws-a-alert", "description": "A", "root_paths": []},
    ).json()["workspace"]
    ws_other = client.post(
        "/api/v1/workspaces",
        json={"name": "WS Other", "slug": "ws-other-alert", "description": "Other", "root_paths": []},
    ).json()["workspace"]

    res = Resource(
        canonical_name="svc-alert-shared",
        resource_type="SERVICE",
        fingerprint="fp-svc-alert",
        registry_status="REGISTERED",
    )
    db_session.add(res)
    db_session.commit()
    db_session.refresh(res)

    now = datetime.now(timezone.utc)
    a1 = Alert(
        workspace_id=ws_a["id"],
        resource_id=res.id,
        rule_code="RULE_1",
        fingerprint="fp-alert-1",
        severity="HIGH",
        lifecycle_status="OPEN",
        occurrence_count=1,
        title="Alert One",
        message="Msg 1",
        first_triggered_at=now,
        last_triggered_at=now,
    )
    a2 = Alert(
        workspace_id=ws_a["id"],
        resource_id=res.id,
        rule_code="RULE_2",
        fingerprint="fp-alert-2",
        severity="LOW",
        lifecycle_status="OPEN",
        occurrence_count=1,
        title="Alert Two",
        message="Msg 2",
        first_triggered_at=now,
        last_triggered_at=now,
    )
    db_session.add_all([a1, a2])
    db_session.commit()
    db_session.refresh(a1)
    db_session.refresh(a2)

    ev_before = db_session.query(HistoricalEvent).count()
    audit_before = db_session.query(AuditLog).count()

    # Idempotent self-transition OPEN -> OPEN without note
    same_resp = client.patch(
        f"/api/v1/alerts/{a1.id}",
        json={"lifecycle_status": "OPEN", "note": None},
    )
    assert same_resp.status_code == 200
    assert same_resp.json()["unchanged"] is True
    assert db_session.query(HistoricalEvent).count() == ev_before
    assert db_session.query(AuditLog).count() == audit_before

    # Add note, Ack, Resolve
    n_resp = client.post(f"/api/v1/alerts/{a1.id}/notes", json={"note": "Root cause inspected"})
    assert n_resp.status_code == 200
    assert n_resp.json()["actor"] == "local_engineer"

    assert (
        client.patch(
            f"/api/v1/alerts/{a1.id}",
            json={"lifecycle_status": "ACKNOWLEDGED", "note": "Acked"},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/alerts/{a1.id}",
            json={"lifecycle_status": "RESOLVED", "note": "Resolved"},
        ).status_code
        == 200
    )

    # Disallowed RESOLVED -> ACKNOWLEDGED
    assert (
        client.patch(
            f"/api/v1/alerts/{a1.id}",
            json={"lifecycle_status": "ACKNOWLEDGED", "note": "Illegal"},
        ).status_code
        == 400
    )

    # Note on a2 sharing same resource_id
    assert (
        client.post(f"/api/v1/alerts/{a2.id}/notes", json={"note": "Alert 2 only"}).status_code == 200
    )

    # Verify zero ACTION_EXECUTED duplicates
    new_evs = db_session.query(HistoricalEvent).offset(ev_before).all()
    assert not any(ev.event_type == "ACTION_EXECUTED" for ev in new_evs)

    inv1 = client.get(f"/api/v1/alerts/{a1.id}/investigation")
    assert inv1.status_code == 200
    tl = inv1.json()["timeline"]
    assert len(tl) == 3
    assert all(item["alert_id"] == a1.id for item in tl)
    assert all(item["actor"] == "local_engineer" for item in tl)
    assert not any("Alert 2 only" in (item.get("note") or "") for item in tl)

    new_audits = db_session.query(AuditLog).offset(audit_before).all()
    assert [a.action_name for a in new_audits] == [
        "alert.add_note",
        "alert.acknowledge",
        "alert.resolve",
        "alert.add_note",
    ]
    assert all(a.actor == "local_engineer" and a.resource_id == res.id for a in new_audits)

    # Workspace boundary check
    assert (
        client.get(f"/api/v1/alerts/{a1.id}/investigation?workspace_id={ws_other['id']}").status_code
        == 404
    )


def test_td_b02_alert_investigation_not_truncated_beyond_200_other_events(
    client: TestClient, db_session: Session
) -> None:
    """TD-B02 regression: >200 newer events on other alerts must not hide target alert timeline."""
    t0 = datetime(2026, 11, 1, 10, 0, 0, tzinfo=timezone.utc)
    target = Alert(
        rule_code="TARGET_RULE",
        fingerprint="fp-target-tdb02",
        severity="HIGH",
        lifecycle_status="OPEN",
        occurrence_count=1,
        title="Target Alert",
        message="Target",
        first_triggered_at=t0,
        last_triggered_at=t0,
    )
    other = Alert(
        rule_code="OTHER_RULE",
        fingerprint="fp-other-tdb02",
        severity="LOW",
        lifecycle_status="OPEN",
        occurrence_count=1,
        title="Noise Alert",
        message="Noise",
        first_triggered_at=t0,
        last_triggered_at=t0,
    )
    db_session.add_all([target, other])
    db_session.commit()
    db_session.refresh(target)
    db_session.refresh(other)

    # Insert 2 older notes for target alert
    db_session.add_all(
        [
            HistoricalEvent(
                event_type="ALERT_INVESTIGATION_NOTE",
                severity="HIGH",
                summary="Target note 1",
                payload={"alert_id": target.id, "actor": "local_engineer", "note": "Target note 1"},
                occurred_at=t0 + timedelta(seconds=1),
            ),
            HistoricalEvent(
                event_type="ALERT_INVESTIGATION_NOTE",
                severity="HIGH",
                summary="Target note 2",
                payload={"alert_id": target.id, "actor": "local_engineer", "note": "Target note 2"},
                occurred_at=t0 + timedelta(seconds=2),
            ),
        ]
    )
    # Insert 205 newer notes on other alert
    for i in range(205):
        db_session.add(
            HistoricalEvent(
                event_type="ALERT_INVESTIGATION_NOTE",
                severity="LOW",
                summary=f"Noise note {i}",
                payload={"alert_id": other.id, "actor": "local_engineer", "note": f"Noise {i}"},
                occurred_at=t0 + timedelta(minutes=1, seconds=i),
            )
        )
    db_session.commit()

    resp = client.get(f"/api/v1/alerts/{target.id}/investigation")
    assert resp.status_code == 200
    timeline = resp.json()["timeline"]
    assert [item["note"] for item in timeline] == ["Target note 2", "Target note 1"]


def test_workspace_context_propagation_across_search_context_and_sessions(
    client: TestClient, db_session: Session, tmp_path: Path
) -> None:
    ws1 = client.post(
        "/api/v1/workspaces",
        json={"name": "WS One", "slug": "ws-one-prop", "description": "One", "root_paths": []},
    ).json()["workspace"]["id"]
    ws2 = client.post(
        "/api/v1/workspaces",
        json={"name": "WS Two", "slug": "ws-two-prop", "description": "Two", "root_paths": []},
    ).json()["workspace"]["id"]

    r1 = Resource(
        canonical_name="PROP_TOKEN_RES1",
        resource_type="REPOSITORY",
        fingerprint="fp-prop-1",
        registry_status="REGISTERED",
        physical_path=str(tmp_path),
    )
    r2 = Resource(
        canonical_name="PROP_TOKEN_RES2",
        resource_type="REPOSITORY",
        fingerprint="fp-prop-2",
        registry_status="CANDIDATE",
        physical_path=str(tmp_path),
    )
    db_session.add_all([r1, r2])
    db_session.commit()
    db_session.refresh(r1)
    db_session.refresh(r2)

    client.post(
        f"/api/v1/workspaces/{ws1}/resources",
        json={"resource_id": r1.id, "association_type": "PRIMARY"},
    )
    client.post(
        f"/api/v1/workspaces/{ws2}/resources",
        json={"resource_id": r2.id, "association_type": "PRIMARY"},
    )

    now = datetime.now(timezone.utc)
    a1 = Alert(
        workspace_id=ws1,
        resource_id=r1.id,
        rule_code="R1",
        fingerprint="fp-p-a1",
        severity="LOW",
        lifecycle_status="OPEN",
        occurrence_count=1,
        title="PROP_TOKEN_ALERT1",
        message="m1",
        first_triggered_at=now,
        last_triggered_at=now,
    )
    a2 = Alert(
        workspace_id=ws2,
        resource_id=r2.id,
        rule_code="R2",
        fingerprint="fp-p-a2",
        severity="LOW",
        lifecycle_status="OPEN",
        occurrence_count=1,
        title="PROP_TOKEN_ALERT2",
        message="m2",
        first_triggered_at=now,
        last_triggered_at=now,
    )
    ev1 = HistoricalEvent(
        workspace_id=ws1,
        resource_id=r1.id,
        event_type="CUSTOM",
        severity="INFO",
        summary="PROP_TOKEN_EV1",
        payload={},
        occurred_at=now,
    )
    ev2 = HistoricalEvent(
        workspace_id=ws2,
        resource_id=r2.id,
        event_type="CUSTOM",
        severity="INFO",
        summary="PROP_TOKEN_EV2",
        payload={},
        occurred_at=now,
    )
    s1 = EngineeringSession(
        workspace_id=ws1,
        session_code="S-1",
        title="PROP_TOKEN_SESS1",
        status="ACTIVE",
        started_at=now,
    )
    s2 = EngineeringSession(
        workspace_id=ws2,
        session_code="S-2",
        title="PROP_TOKEN_SESS2",
        status="ACTIVE",
        started_at=now,
    )
    db_session.add_all([a1, a2, ev1, ev2, s1, s2])
    db_session.commit()

    search = client.get(f"/api/v1/search?q=PROP_TOKEN&workspace_id={ws1}").json()
    assert [x["id"] for x in search["resources"]] == [r1.id]
    assert [x["id"] for x in search["alerts"]] == [a1.id]
    assert [x["id"] for x in search["events"]] == [ev1.id]
    assert [x["title"] for x in search["sessions"]] == ["PROP_TOKEN_SESS1"]

    ctx1 = client.get(f"/api/v1/context?workspace_id={ws1}").json()
    assert ctx1["active_context"] == "WORKSPACE"
    assert ctx1["counts"] == {"total_resources": 1, "candidate_resources": 0, "open_alerts": 1}

    sess1 = client.get(f"/api/v1/sessions?workspace_id={ws1}").json()
    assert [x["title"] for x in sess1] == ["PROP_TOKEN_SESS1"]

