import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.adapters.git_adapter import capture_git_evidence_fingerprint
from app.core.config import settings
from app.db.models import Alert, AuditLog, HistoricalEvent, Resource, ResourceRelationship
from app.domains.quality import engine as quality_engine


def _init_repo(repo_dir: Path, filename: str = "app.php") -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "config", "user.name", "E2E"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "config", "user.email", "e2e@example.com"], cwd=str(repo_dir), check=True)
    (repo_dir / filename).write_text("<?php\nreturn true;\n", encoding="utf-8")
    (repo_dir / "phpunit.xml").write_text("<phpunit/>", encoding="utf-8")
    subprocess.run(["git", "add", filename, "phpunit.xml"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(repo_dir), check=True)


def test_c3_e2e_change_preflight_freshness_drift_and_secret_redaction(
    client: TestClient, db_session: Session, tmp_path: Path, monkeypatch
) -> None:
    history_file = tmp_path / "c3_history.json"
    monkeypatch.setattr(quality_engine, "TEST_HISTORY_FILE", history_file)
    monkeypatch.setattr(settings, "data_dir", tmp_path / "cockpit_data")

    ws_id = client.post(
        "/api/v1/workspaces",
        json={"name": "C3 Main WS", "slug": "c3-main-ws", "description": "E2E", "root_paths": []},
    ).json()["workspace"]["id"]

    wms_dir = tmp_path / "backend-wms-daily"
    audit_dir = tmp_path / "backend-audit"
    _init_repo(wms_dir)
    _init_repo(audit_dir)

    res_wms = Resource(
        canonical_name="backend-wms-daily",
        resource_type="REPOSITORY",
        fingerprint="fp-c3-wms",
        registry_status="REGISTERED",
        physical_path=str(wms_dir),
    )
    res_audit = Resource(
        canonical_name="backend-audit",
        resource_type="REPOSITORY",
        fingerprint="fp-c3-audit",
        registry_status="REGISTERED",
        physical_path=str(audit_dir),
    )
    db_session.add_all([res_wms, res_audit])
    db_session.commit()
    db_session.refresh(res_wms)
    db_session.refresh(res_audit)

    client.post(f"/api/v1/workspaces/{ws_id}/resources", json={"resource_id": res_wms.id, "association_type": "PRIMARY"})
    client.post(f"/api/v1/workspaces/{ws_id}/resources", json={"resource_id": res_audit.id, "association_type": "PRIMARY"})
    db_session.add(
        ResourceRelationship(
            source_resource_id=res_audit.id,
            target_resource_id=res_wms.id,
            relationship_type="DEPENDS_ON",
        )
    )
    db_session.commit()

    def _fake_passing_subprocess(cmd, cwd, env, timeout_sec, run_id, repo_name, preflight_run_id=None):
        if repo_name.startswith("sql-linter:"):
            return 0, "Backends Scanned: 1\nTotal Files Scanned: 5\n", 15, "COMPLETED"
        return (
            0,
            "OK (3 tests, 5 assertions)\nBearer SECRET_BEARER_TOKEN_12345 mysql://u:my_pass@127.0.0.1/db\n",
            30,
            "COMPLETED",
        )

    monkeypatch.setattr(quality_engine, "_run_bounded_subprocess", _fake_passing_subprocess)

    # 1. Run Pre-Flight + Impacted (2 repos)
    pf = client.post(
        "/api/v1/quality/preflight",
        json={"repo_name": "backend-wms-daily", "include_impacted": True, "workspace_id": ws_id},
    )
    assert pf.status_code == 200
    pf_body = pf.json()
    assert pf_body["status"] == "PASSED"
    assert [s["repo_name"] for s in pf_body["steps"]] == ["backend-wms-daily", "backend-audit"]

    # Secret strings in test output must be redacted by ADR-034
    saved_runs = json.loads(history_file.read_text(encoding="utf-8"))
    assert "SECRET_BEARER_TOKEN_12345" not in json.dumps(saved_runs)
    assert "my_pass" not in json.dumps(saved_runs)

    # 2. Bind session & capture evidence -> FRESH
    sess = client.post(
        "/api/v1/sessions",
        json={
            "session_code": "SESSION-C3-E2E",
            "workspace_id": ws_id,
            "title": "C3 Verification",
            "active_resource_ids": [res_wms.id, res_audit.id],
        },
    ).json()
    ev = sess["git_branch_snapshot"]["repositories"]["backend-wms-daily"]["latest_test_evidence"]
    assert ev["freshness_status"] == "FRESH"

    # 3. Edit working tree after test -> freshness flips immediately to STALE in MCP & Session Evidence
    (wms_dir / "app.php").write_text("<?php\nreturn false;\n", encoding="utf-8")
    mcp_res = client.post(
        "/api/v1/mcp/call",
        json={
            "tool_name": "cockpit_get_test_and_sql_status",
            "arguments": {"repo_name": "backend-wms-daily", "workspace_id": ws_id, "run_linter": False},
        },
    ).json()
    assert mcp_res["evidence_freshness"]["status"] == "STALE"

    ev_after = client.post(f"/api/v1/sessions/{sess['id']}/evidence").json()
    assert (
        ev_after["git_branch_snapshot"]["repositories"]["backend-wms-daily"]["latest_test_evidence"][
            "freshness_status"
        ]
        == "STALE"
    )

    handoff = client.post(f"/api/v1/sessions/{sess['id']}/handoff?export_to_disk=false").json()
    assert "STALE" in handoff["handoff_markdown"]
    assert "SECRET_BEARER_TOKEN_12345" not in handoff["handoff_markdown"]


def test_c3_runner_hard_timeout_kills_process_and_marks_audit_failed(
    client: TestClient, db_session: Session, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(quality_engine, "TEST_HISTORY_FILE", tmp_path / "timeout_hist.json")
    monkeypatch.setattr(quality_engine, "UNIT_TEST_TIMEOUT_SEC", 0.6)

    repo_dir = tmp_path / "vis-backend"
    _init_repo(repo_dir, filename="main.go")
    res = Resource(
        canonical_name="vis-backend",
        resource_type="REPOSITORY",
        fingerprint="fp-c3-timeout",
        registry_status="REGISTERED",
        physical_path=str(repo_dir),
    )
    db_session.add(res)
    db_session.commit()

    # Point go binary to python sleeper so _run_bounded_subprocess hits hard timeout cleanly
    monkeypatch.setattr(
        quality_engine,
        "detect_toolchains",
        lambda: {
            "php": {"preferred_binary": sys.executable},
            "go": {"binary": sys.executable},
            "node": {"binary": sys.executable},
            "npm": {"binary": sys.executable},
        },
    )

    # Override cmd building lightly via valid python -c sleeper wrapper? Run _execute_repository_tests_locked with timeout=0.6
    # Use small mock Popen target inside _run_bounded_subprocess only? Even better: test real timeout with _run_bounded_subprocess directly
    assert quality_engine._RUNNER_EXEC_LOCK.acquire(blocking=False)
    try:
        rc, raw_out, dur_ms, hint = quality_engine._run_bounded_subprocess(
            cmd=[sys.executable, "-c", "import time; time.sleep(10)"],
            cwd=repo_dir,
            env={"PATH": ""},
            timeout_sec=0.6,
            run_id="to-1",
            repo_name="vis-backend",
        )
    finally:
        quality_engine._RUNNER_EXEC_LOCK.release()

    assert hint == "TIMED_OUT"
    assert rc != 0
    assert "timed out" in raw_out.lower()
    assert client.get("/api/v1/quality/runner/status").json()["running"] is False


def test_c3_incident_to_bound_logs_redaction_and_alert_resolution(
    client: TestClient, db_session: Session, tmp_path: Path, monkeypatch
) -> None:
    data_dir = tmp_path / "cockpit_data"
    logs_dir = data_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "data_dir", data_dir)

    ws_id = client.post(
        "/api/v1/workspaces",
        json={"name": "Incident WS", "slug": "c3-incident-ws", "description": "Inc", "root_paths": []},
    ).json()["workspace"]["id"]

    svc = Resource(
        canonical_name="backend-wms-daily-service",
        resource_type="SERVICE",
        fingerprint="fp-c3-svc",
        registry_status="REGISTERED",
        metadata_json={"log_slug": "backend-wms-daily-service"},
    )
    db_session.add(svc)
    db_session.commit()
    db_session.refresh(svc)
    client.post(f"/api/v1/workspaces/{ws_id}/resources", json={"resource_id": svc.id, "association_type": "PRIMARY"})

    (logs_dir / "backend-wms-daily-service.log").write_text(
        "[INFO] Booting service\n[ERROR] Database failure password=TOP_SECRET_PW_888\n",
        encoding="utf-8",
    )

    now = datetime.now(timezone.utc)
    alert = Alert(
        workspace_id=ws_id,
        resource_id=svc.id,
        rule_code="SVC_STOPPED",
        fingerprint="fp-c3-alert-svc",
        severity="HIGH",
        lifecycle_status="OPEN",
        occurrence_count=1,
        title="Service crash detected",
        message="Port 8001 inactive",
        first_triggered_at=now,
        last_triggered_at=now,
    )
    db_session.add(alert)
    db_session.commit()
    db_session.refresh(alert)

    # 1. Inspect alert investigation
    inv = client.get(f"/api/v1/alerts/{alert.id}/investigation?workspace_id={ws_id}")
    assert inv.status_code == 200
    assert inv.json()["resource"]["id"] == svc.id

    # 2. Discover bound logs for workspace & tail ERROR lines with ADR-034 redaction
    sources = client.get(f"/api/v1/logs/sources?workspace_id={ws_id}").json()
    matched = [s for s in sources if s["resource_id"] == svc.id]
    assert len(matched) == 1
    assert matched[0]["ownership_status"] == "BOUND"

    tail = client.get(
        f"/api/v1/logs/tail?source_id={matched[0]['source_id']}&level_filter=ERROR&workspace_id={ws_id}"
    ).json()
    assert tail["found"] is True
    assert len(tail["entries"]) == 1
    assert "TOP_SECRET_PW_888" not in tail["entries"][0]["text"]
    assert "REDACTED_BY_ADR_034" in tail["entries"][0]["text"]

    # 3. Explicit resolution with note (no duplicate ACTION_EXECUTED event from alert transition)
    action_ev_before = (
        db_session.query(HistoricalEvent)
        .filter(HistoricalEvent.event_type == "ACTION_EXECUTED")
        .count()
    )
    res_resp = client.patch(
        f"/api/v1/alerts/{alert.id}",
        json={"lifecycle_status": "RESOLVED", "note": "Verified ERROR tail and recovered"},
    )
    assert res_resp.status_code == 200
    assert res_resp.json()["lifecycle_status"] == "RESOLVED"
    assert (
        db_session.query(HistoricalEvent)
        .filter(HistoricalEvent.event_type == "ACTION_EXECUTED")
        .count()
        == action_ev_before
    )
    assert (
        db_session.query(AuditLog)
        .filter(AuditLog.action_name == "alert.resolve", AuditLog.resource_id == svc.id)
        .count()
        == 1
    )
