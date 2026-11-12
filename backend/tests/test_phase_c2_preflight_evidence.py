import subprocess
import sys
import threading
import time
from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.adapters.git_adapter import (
    capture_git_evidence_fingerprint,
    evaluate_test_evidence_freshness,
    inspect_git_repository,
)
from app.core.config import settings
from app.db.models import AuditLog, HistoricalEvent, Resource, ResourceRelationship
from app.domains.quality import engine as quality_engine


def _init_git_repo_with_commit(repo_dir: Path, filename: str = "app.php", content: str = "<?php\n") -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(repo_dir), check=True)
    (repo_dir / filename).write_text(content, encoding="utf-8")
    (repo_dir / "phpunit.xml").write_text("<phpunit/>", encoding="utf-8")
    subprocess.run(["git", "add", filename, "phpunit.xml"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial commit"], cwd=str(repo_dir), check=True)


def test_c2_input_validation_blocks_traversal_and_flag_injection(
    client: TestClient, db_session: Session, tmp_path: Path
) -> None:
    repo_dir = tmp_path / "backend-wms-daily"
    _init_git_repo_with_commit(repo_dir)

    res = Resource(
        canonical_name="backend-wms-daily",
        resource_type="REPOSITORY",
        fingerprint="fp-c2-val",
        registry_status="REGISTERED",
        physical_path=str(repo_dir),
    )
    db_session.add(res)
    db_session.commit()

    bad_payloads = [
        {"test_file": "../secret.php"},
        {"test_file": "--configuration=evil.xml"},
        {"test_file": "README.md"},
        {"test_filter": "--evil-flag"},
        {"test_filter": "ExampleTest; whoami"},
    ]
    for body in bad_payloads:
        resp = client.post("/api/v1/quality/test/backend-wms-daily/run", json=body)
        assert resp.status_code == 400, f"Expected 400 for payload {body}, got {resp.status_code}"


def test_c2_runner_lock_409_and_cancel_process_tree_cleanup(
    client: TestClient, db_session: Session, tmp_path: Path
) -> None:
    assert quality_engine._RUNNER_EXEC_LOCK.acquire(blocking=False)
    try:
        assert client.post("/api/v1/quality/test/backend-wms-daily/run", json={}).status_code == 409
        assert client.post("/api/v1/quality/sql-portability?repo_name=backend-wms-daily").status_code == 409
    finally:
        quality_engine._RUNNER_EXEC_LOCK.release()

    # Run a real sleeping Python subprocess through _run_bounded_subprocess and cancel it cleanly
    out_holder: dict[str, object] = {}

    def _run_sleeper() -> None:
        assert quality_engine._RUNNER_EXEC_LOCK.acquire(blocking=False)
        try:
            rc, raw, dur, hint = quality_engine._run_bounded_subprocess(
                cmd=[sys.executable, "-c", "import time; time.sleep(20)"],
                cwd=tmp_path,
                env=dict(**{"PATH": ""}),
                timeout_sec=15.0,
                run_id="sleep-test-1",
                repo_name="sleeper-repo",
            )
            out_holder["res"] = (rc, raw, dur, hint)
        finally:
            quality_engine._RUNNER_EXEC_LOCK.release()

    t = threading.Thread(target=_run_sleeper, daemon=True)
    t.start()

    # Wait until runner enters RUNNING
    started = False
    for _ in range(40):
        st = client.get("/api/v1/quality/runner/status").json()
        if st.get("running"):
            started = True
            break
        time.sleep(0.05)
    assert started

    # Overlapping preflight request must return 409 while sleeper runs
    repo_dir = tmp_path / "backend-wms-daily"
    _init_git_repo_with_commit(repo_dir)
    res = Resource(
        canonical_name="backend-wms-daily",
        resource_type="REPOSITORY",
        fingerprint="fp-c2-lock",
        registry_status="REGISTERED",
        physical_path=str(repo_dir),
    )
    db_session.add(res)
    db_session.commit()
    assert client.post("/api/v1/quality/preflight", json={"repo_name": "backend-wms-daily"}).status_code == 409

    # Trigger official cancel lifecycle
    cancel_resp = client.post("/api/v1/quality/preflight/cancel")
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "CANCELLED"

    t.join(timeout=5.0)
    assert not t.is_alive()
    assert out_holder["res"][3] == "CANCELLED"
    assert client.get("/api/v1/quality/runner/status").json()["running"] is False


def test_c2_conservative_freshness_evaluator_all_states_and_env_privacy(tmp_path: Path) -> None:
    repo_dir = tmp_path / "fresh-repo"
    _init_git_repo_with_commit(repo_dir)
    # Untracked sensitive .env file must never have its value leaked into inspect output
    (repo_dir / ".env").write_text("APP_KEY=base64:TOP_SECRET_VALUE_999\n", encoding="utf-8")

    snap_clean = capture_git_evidence_fingerprint(repo_dir)
    # Remove .env to test true clean tree -> FRESH
    (repo_dir / ".env").unlink()
    snap_clean = capture_git_evidence_fingerprint(repo_dir)
    assert snap_clean["is_dirty"] is False
    run_clean = {
        "status": "PASSED",
        "git_head_sha": snap_clean["head_sha"],
        "git_is_dirty": snap_clean["is_dirty"],
        "working_tree_fingerprint": snap_clean["working_tree_fingerprint"],
    }

    assert evaluate_test_evidence_freshness(run_clean, capture_git_evidence_fingerprint(repo_dir))["status"] == "FRESH"

    # Legacy record missing fingerprint must conservatively yield UNKNOWN
    assert evaluate_test_evidence_freshness({"status": "PASSED"}, snap_clean)["status"] == "UNKNOWN"
    assert evaluate_test_evidence_freshness({"status": "CANCELLED"}, snap_clean)["status"] == "STALE"

    # Modify tracked file -> STALE relative to clean run; DIRTY_AT_TEST if re-tested dirty and unchanged
    (repo_dir / "app.php").write_text("<?php echo 1;\n", encoding="utf-8")
    snap_dirty1 = capture_git_evidence_fingerprint(repo_dir)
    assert snap_dirty1["is_dirty"] is True
    assert evaluate_test_evidence_freshness(run_clean, snap_dirty1)["status"] == "STALE"

    run_dirty = {
        "status": "PASSED",
        "git_head_sha": snap_dirty1["head_sha"],
        "git_is_dirty": snap_dirty1["is_dirty"],
        "working_tree_fingerprint": snap_dirty1["working_tree_fingerprint"],
    }
    assert evaluate_test_evidence_freshness(run_dirty, capture_git_evidence_fingerprint(repo_dir))["status"] == "DIRTY_AT_TEST"

    # Further edit while already dirty must change fingerprint -> STALE!
    time.sleep(0.02)
    (repo_dir / "app.php").write_text("<?php echo 123456789;\n", encoding="utf-8")
    assert evaluate_test_evidence_freshness(run_dirty, capture_git_evidence_fingerprint(repo_dir))["status"] == "STALE"

    # Ensure sensitive .env content is never included in inspect_git_repository
    (repo_dir / ".env").write_text("DB_PASSWORD=SUPER_SECRET_XYZ\n", encoding="utf-8")
    git_full = inspect_git_repository(repo_dir)
    assert "SUPER_SECRET_XYZ" not in str(git_full)


def test_c2_preflight_preview_cap_3_stop_on_fail_and_audit_status(
    client: TestClient, db_session: Session, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(quality_engine, "TEST_HISTORY_FILE", tmp_path / "hist.json")
    ws_a = client.post(
        "/api/v1/workspaces",
        json={"name": "PF WS A", "slug": "pf-ws-a", "description": "A", "root_paths": []},
    ).json()["workspace"]["id"]
    ws_b = client.post(
        "/api/v1/workspaces",
        json={"name": "PF WS B", "slug": "pf-ws-b", "description": "B", "root_paths": []},
    ).json()["workspace"]["id"]

    names = [
        ("backend-wms-daily", ws_a, "REGISTERED"),
        ("backend-audit", ws_a, "REGISTERED"),
        ("backend-finance-daily", ws_a, "REGISTERED"),
        ("backend-it-daily", ws_a, "REGISTERED"),
        ("vis-frontend", ws_a, "REGISTERED"),
        ("backend-pos-daily", ws_b, "REGISTERED"),
    ]
    created: dict[str, Resource] = {}
    for idx, (cname, ws, rstat) in enumerate(names):
        d = tmp_path / cname
        _init_git_repo_with_commit(d)
        r = Resource(
            canonical_name=cname,
            resource_type="REPOSITORY",
            fingerprint=f"fp-pf-{idx}",
            registry_status=rstat,
            physical_path=str(d),
        )
        db_session.add(r)
        db_session.flush()
        client.post(f"/api/v1/workspaces/{ws}/resources", json={"resource_id": r.id, "association_type": "PRIMARY"})
        created[cname] = r

    # Connect everything to primary backend-wms-daily so Impact Graph recommends all of them
    for dep_name in ("backend-audit", "backend-finance-daily", "backend-it-daily", "vis-frontend", "backend-pos-daily"):
        db_session.add(
            ResourceRelationship(
                source_resource_id=created[dep_name].id,
                target_resource_id=created["backend-wms-daily"].id,
                relationship_type="DEPENDS_ON",
            )
        )
    db_session.commit()

    prev = client.get(
        f"/api/v1/quality/preflight/preview?repo_name=backend-wms-daily&include_impacted=true&workspace_id={ws_a}"
    )
    assert prev.status_code == 200
    pdata = prev.json()
    assert len(pdata["eligible_targets"]) == 3
    assert pdata["eligible_targets"][0]["repo_name"] == "backend-wms-daily"
    skipped_reasons = {s["repo_name"]: s["reason"] for s in pdata["skipped_candidates"]}
    assert skipped_reasons["vis-frontend"] == "NO_TEST_RUNNER"
    assert skipped_reasons["backend-pos-daily"] == "OUT_OF_WORKSPACE_SCOPE"
    assert skipped_reasons["backend-it-daily"] == "BATCH_CAP_REACHED_MAX_3"

    # Execute Pre-Flight where step 1 test fails -> must stop-on-fail after 1 repo & audit FAILED
    called_cmds: list[str] = []

    def _fake_subprocess(cmd, cwd, env, timeout_sec, run_id, repo_name, preflight_run_id=None):
        called_cmds.append(repo_name)
        if repo_name.startswith("sql-linter:"):
            return 0, "Backends Scanned: 1\nTotal Files Scanned: 3\n", 10, "COMPLETED"
        return 1, "FAILURES!\nTests: 1, Assertions: 1, Failures: 1.\n", 25, "COMPLETED"

    monkeypatch.setattr(quality_engine, "_run_bounded_subprocess", _fake_subprocess)
    pf_resp = client.post(
        "/api/v1/quality/preflight",
        json={"repo_name": "backend-wms-daily", "include_impacted": True, "workspace_id": ws_a},
    )
    assert pf_resp.status_code == 200
    pf_data = pf_resp.json()
    assert pf_data["status"] == "FAILED"
    assert len(pf_data["steps"]) == 1
    assert called_cmds == ["sql-linter:backend-wms-daily", "backend-wms-daily"]

    audit = db_session.query(AuditLog).filter(AuditLog.id == pf_data["audit_id"]).first()
    assert audit is not None and audit.execution_status == "FAILED"
    ev = db_session.query(HistoricalEvent).filter(HistoricalEvent.event_type == "PREFLIGHT_COMPLETED").first()
    assert ev is not None and ev.workspace_id == ws_a


def test_c2_session_evidence_and_mcp_workspace_isolation(
    client: TestClient, db_session: Session, tmp_path: Path, monkeypatch
) -> None:
    history_file = tmp_path / "sess_hist.json"
    monkeypatch.setattr(quality_engine, "TEST_HISTORY_FILE", history_file)
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")

    ws_a = client.post(
        "/api/v1/workspaces",
        json={"name": "Sess WS A", "slug": "sess-ws-a", "description": "A", "root_paths": []},
    ).json()["workspace"]["id"]
    ws_b = client.post(
        "/api/v1/workspaces",
        json={"name": "Sess WS B", "slug": "sess-ws-b", "description": "B", "root_paths": []},
    ).json()["workspace"]["id"]

    dir_a = tmp_path / "backend-wms-daily"
    _init_git_repo_with_commit(dir_a)
    dir_b = tmp_path / "backend-audit"
    _init_git_repo_with_commit(dir_b)

    res_a = Resource(
        canonical_name="backend-wms-daily",
        resource_type="REPOSITORY",
        fingerprint="fp-sa",
        registry_status="REGISTERED",
        physical_path=str(dir_a),
    )
    res_b = Resource(
        canonical_name="backend-audit",
        resource_type="REPOSITORY",
        fingerprint="fp-sb",
        registry_status="REGISTERED",
        physical_path=str(dir_b),
    )
    db_session.add_all([res_a, res_b])
    db_session.commit()
    db_session.refresh(res_a)
    db_session.refresh(res_b)

    client.post(f"/api/v1/workspaces/{ws_a}/resources", json={"resource_id": res_a.id, "association_type": "PRIMARY"})
    client.post(f"/api/v1/workspaces/{ws_b}/resources", json={"resource_id": res_b.id, "association_type": "PRIMARY"})

    snap_a = capture_git_evidence_fingerprint(dir_a)
    history_file.write_text(
        f'[{{"run_id":"run-a1","workspace_id":"{ws_a}","repo_name":"backend-wms-daily","resource_id":"{res_a.id}","status":"PASSED","passed_count":4,"failed_count":0,"regression_status":"BASELINE_PASS","git_head_sha":"{snap_a["head_sha"]}","git_is_dirty":false,"working_tree_fingerprint":"{snap_a["working_tree_fingerprint"]}","executed_at":"2026-11-12T06:00:00Z"}}]',
        encoding="utf-8",
    )

    sess = client.post(
        "/api/v1/sessions",
        json={
            "session_code": "SESSION-C2-001",
            "workspace_id": ws_a,
            "title": "Workspace A Task",
            "active_resource_ids": [res_a.id, res_b.id],
        },
    ).json()

    # Cross-workspace resource res_b must be excluded from session snapshot
    assert sess["active_resource_ids"] == [res_a.id]
    assert sess["git_branch_snapshot"]["out_of_scope_resource_ids"] == [res_b.id]
    ev_a = sess["git_branch_snapshot"]["repositories"]["backend-wms-daily"]["latest_test_evidence"]
    assert ev_a["freshness_status"] == "FRESH"

    # Explicit capture evidence endpoint
    cap = client.post(f"/api/v1/sessions/{sess['id']}/evidence")
    assert cap.status_code == 200
    assert (
        db_session.query(HistoricalEvent)
        .filter(HistoricalEvent.event_type == "SESSION_EVIDENCE_ATTACHED", HistoricalEvent.workspace_id == ws_a)
        .count()
        == 1
    )

    # Task brief rejects out-of-scope-only request instead of hardcoded fallback
    bad_brief = client.post(
        "/api/v1/agents/task-brief",
        json={"resource_ids": [res_b.id], "task_title": "T", "task_goal": "G", "session_id": sess["id"]},
    )
    assert bad_brief.status_code == 400

    good_brief = client.post(
        "/api/v1/agents/task-brief",
        json={"resource_ids": [res_a.id], "task_title": "Verify WMS", "task_goal": "Check freshness", "session_id": sess["id"]},
    )
    assert good_brief.status_code == 200
    assert "Latest Test Evidence (`FRESH`)" in good_brief.json()["brief_markdown"]

    # MCP tool test+freshness & workspace boundary guard
    mcp_ok = client.post(
        "/api/v1/mcp/call",
        json={
            "tool_name": "cockpit_get_test_and_sql_status",
            "arguments": {"repo_name": "backend-wms-daily", "workspace_id": ws_a, "run_linter": False},
        },
    )
    assert mcp_ok.status_code == 200
    assert mcp_ok.json()["latest_test_run"]["run_id"] == "run-a1"
    assert mcp_ok.json()["evidence_freshness"]["status"] == "FRESH"

    mcp_blocked = client.post(
        "/api/v1/mcp/call",
        json={
            "tool_name": "cockpit_inspect_repository",
            "arguments": {"repo_name": "backend-audit", "workspace_id": ws_a},
        },
    )
    assert mcp_blocked.status_code == 400
