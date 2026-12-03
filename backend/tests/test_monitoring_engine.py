"""ADR-017..020 reconciliation cycle and alert lifecycle (app.domains.monitoring.engine).

Host, port and git probes are replaced with fakes so the cycle is deterministic.
"""
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import (
    Alert,
    HistoricalEvent,
    MonitoringSnapshot,
    Resource,
    ResourceCurrentState,
)
from app.domains.monitoring import engine as mon


class FakeProbes:
    def __init__(self) -> None:
        self.memory_percent = 50.0
        self.listening: dict[int, int] = {}  # port -> pid
        self.git_health = "HEALTHY"
        self.git_calls = 0

    def host(self, _drive: str) -> dict[str, Any]:
        return {
            "cpu": {"percent": 12.5},
            "memory": {"percent": self.memory_percent, "used_gb": 4.0, "available_gb": 4.0, "total_gb": 8.0},
            "disk": {"free_gb": 100.0},
        }

    def snapshot(self, target_ports: set[int]) -> dict[int, Any]:
        return {p: self.listening[p] for p in target_ports if p in self.listening}

    def check_port(self, port: int, ports_snapshot: dict[int, Any]) -> dict[str, Any]:
        pid = ports_snapshot.get(port)
        return {
            "running": pid is not None,
            "pid": pid,
            "process_name": "fake.exe" if pid else None,
            "memory_mb": 10.0 if pid else None,
            "ownership_mode": "OBSERVED_EXTERNAL" if pid else "UNMANAGED",
        }

    def git(self, _path: Path) -> dict[str, Any]:
        self.git_calls += 1
        return {"health_status": self.git_health, "branch": "main", "is_dirty": self.git_health != "HEALTHY"}


@pytest.fixture()
def probes(monkeypatch: pytest.MonkeyPatch) -> FakeProbes:
    fake = FakeProbes()
    monkeypatch.setattr(mon, "inspect_host_resources", fake.host)
    monkeypatch.setattr(mon, "snapshot_listening_ports_by_port", fake.snapshot)
    monkeypatch.setattr(mon, "check_port_process", fake.check_port)
    monkeypatch.setattr(mon, "inspect_git_repository", fake.git)
    return fake


@pytest.fixture(autouse=True)
def _restore_scheduler_state():
    saved = dict(mon._SCHEDULER_STATE)
    yield
    mon._SCHEDULER_STATE.clear()
    mon._SCHEDULER_STATE.update(saved)


def _resource(db: Session, name: str, rtype: str, health: str = "UNKNOWN", **kw) -> Resource:
    r = Resource(canonical_name=name, resource_type=rtype, fingerprint=f"fp-{name}", registry_status="REGISTERED", **kw)
    db.add(r)
    db.commit()
    db.add(ResourceCurrentState(resource_id=r.id, health_status=health))
    db.commit()
    return r


def _state(db: Session, r: Resource) -> ResourceCurrentState:
    db.expire_all()
    return db.query(ResourceCurrentState).filter_by(resource_id=r.id).one()


def _events(db: Session, r: Resource) -> list[HistoricalEvent]:
    return db.query(HistoricalEvent).filter_by(resource_id=r.id, event_type="STATE_CHANGED").all()


# --- _sync_alert_rule ---------------------------------------------------------------

def test_alert_rule_opens_dedupes_resolves_and_reopens(db_session: Session) -> None:
    def sync(triggered: bool) -> None:
        mon._sync_alert_rule(db_session, None, None, "RULE_X", triggered, "WARNING", "t", f"msg {triggered}")
        db_session.commit()

    sync(False)
    assert db_session.query(Alert).count() == 0  # nothing to resolve, nothing created

    sync(True)
    sync(True)
    [alert] = db_session.query(Alert).all()
    assert alert.lifecycle_status == "OPEN"
    assert alert.occurrence_count == 2

    sync(False)
    db_session.refresh(alert)
    assert alert.lifecycle_status == "RESOLVED"
    assert alert.resolved_at is not None

    sync(True)
    db_session.refresh(alert)
    assert alert.lifecycle_status == "OPEN"
    assert alert.resolved_at is None
    assert alert.occurrence_count == 3
    assert db_session.query(Alert).count() == 1


def test_alert_fingerprint_is_scoped_per_resource(db_session: Session) -> None:
    mon._sync_alert_rule(db_session, None, "res-a", "RULE", True, "WARNING", "t", "m")
    mon._sync_alert_rule(db_session, None, "res-b", "RULE", True, "WARNING", "t", "m")
    db_session.commit()
    assert db_session.query(Alert).count() == 2


def test_acknowledged_alert_is_not_auto_resolved(db_session: Session) -> None:
    mon._sync_alert_rule(db_session, None, None, "RULE", True, "WARNING", "t", "m")
    db_session.commit()
    alert = db_session.query(Alert).one()
    alert.lifecycle_status = "ACKNOWLEDGED"
    db_session.commit()

    mon._sync_alert_rule(db_session, None, None, "RULE", False, "WARNING", "t", "m")
    db_session.commit()
    db_session.refresh(alert)
    assert alert.lifecycle_status == "ACKNOWLEDGED"


# --- run_reconciliation_cycle -------------------------------------------------------

def test_service_port_transitions_emit_events_only_on_change(db_session: Session, probes: FakeProbes) -> None:
    svc = _resource(db_session, "api", "SERVICE", metadata_json={"default_port": 8080})

    probes.listening = {8080: 4242}
    out = mon.run_reconciliation_cycle(db_session)
    st = _state(db_session, svc)
    assert st.health_status == "HEALTHY"
    assert st.active_pid == 4242 and st.active_port == 8080
    assert st.state_summary["process_name"] == "fake.exe"
    assert out["state_transitions"] == 1 and out["checked_resources"] == 1

    mon.run_reconciliation_cycle(db_session)  # unchanged -> no new event
    assert len(_events(db_session, svc)) == 1

    probes.listening = {}
    out = mon.run_reconciliation_cycle(db_session)
    assert _state(db_session, svc).health_status == "STOPPED"
    assert out["state_transitions"] == 1
    events = sorted(_events(db_session, svc), key=lambda e: e.occurred_at)
    assert [e.payload["current"] for e in events] == ["HEALTHY", "STOPPED"]
    assert events[-1].severity == "WARNING"


def test_non_registered_and_stateless_resources_are_skipped(db_session: Session, probes: FakeProbes) -> None:
    cand = Resource(
        canonical_name="cand", resource_type="SERVICE", fingerprint="fp-cand",
        registry_status="CANDIDATE", metadata_json={"default_port": 9000},
    )
    no_state = Resource(
        canonical_name="nostate", resource_type="SERVICE", fingerprint="fp-nostate",
        registry_status="REGISTERED", metadata_json={"default_port": 9001},
    )
    db_session.add_all([cand, no_state])
    db_session.commit()

    out = mon.run_reconciliation_cycle(db_session)
    assert out["checked_resources"] == 0


def test_missing_repository_path_raises_alert_and_recovers(
    db_session: Session, probes: FakeProbes, tmp_path: Path
) -> None:
    repo_dir = tmp_path / "repo"
    repo = _resource(db_session, "repo", "REPOSITORY", physical_path=str(repo_dir))

    mon.run_reconciliation_cycle(db_session)
    assert _state(db_session, repo).health_status == "UNAVAILABLE"
    alert = db_session.query(Alert).filter_by(rule_code="RESOURCE_PATH_UNAVAILABLE").one()
    assert alert.lifecycle_status == "OPEN" and alert.severity == "CRITICAL"

    repo_dir.mkdir()
    mon.run_reconciliation_cycle(db_session, include_git=True)
    db_session.refresh(alert)
    assert alert.lifecycle_status == "RESOLVED"
    assert _state(db_session, repo).health_status == "HEALTHY"


def test_git_reconcile_only_when_requested(db_session: Session, probes: FakeProbes, tmp_path: Path) -> None:
    repo = _resource(db_session, "repo", "REPOSITORY", health="HEALTHY", physical_path=str(tmp_path))

    mon.run_reconciliation_cycle(db_session, include_git=False)
    assert probes.git_calls == 0

    probes.git_health = "WARNING"
    out = mon.run_reconciliation_cycle(db_session, include_git=True)
    assert probes.git_calls == 1
    assert out["state_transitions"] == 1
    st = _state(db_session, repo)
    assert st.health_status == "WARNING"
    assert st.state_summary["is_dirty"] is True
    assert mon.get_scheduler_telemetry()["last_git_reconcile_ts"] > 0


def test_host_memory_alert(db_session: Session, probes: FakeProbes) -> None:
    probes.memory_percent = 95.0
    mon.run_reconciliation_cycle(db_session)
    alert = db_session.query(Alert).filter_by(rule_code="HOST_MEMORY_HIGH").one()
    assert alert.lifecycle_status == "OPEN"

    probes.memory_percent = 40.0
    mon.run_reconciliation_cycle(db_session)
    db_session.refresh(alert)
    assert alert.lifecycle_status == "RESOLVED"


def test_snapshot_ring_buffer_is_bounded(
    db_session: Session, probes: FakeProbes, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "max_snapshots_per_resource", 3)
    for _ in range(6):
        mon.run_reconciliation_cycle(db_session)
    assert db_session.query(MonitoringSnapshot).count() == 3


def test_busy_lock_raises_without_waiting(db_session: Session, probes: FakeProbes) -> None:
    assert mon._RECONCILE_LOCK.acquire(blocking=False)
    try:
        with pytest.raises(mon.ReconciliationBusyError):
            mon.run_reconciliation_cycle(db_session, wait_for_lock=False)
    finally:
        mon._RECONCILE_LOCK.release()


def test_failure_updates_telemetry_rolls_back_and_releases_lock(
    db_session: Session, probes: FakeProbes, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(_drive: str) -> dict[str, Any]:
        raise OSError("psutil exploded")

    monkeypatch.setattr(mon, "inspect_host_resources", boom)
    with pytest.raises(OSError):
        mon.run_reconciliation_cycle(db_session)

    tel = mon.get_scheduler_telemetry()
    assert tel["consecutive_failures"] >= 1
    assert tel["last_error_type"] == "OSError"
    assert tel["reconciliation_in_progress"] is False
    assert not mon._RECONCILE_LOCK.locked()

    # A good cycle afterwards resets the failure streak.
    monkeypatch.setattr(mon, "inspect_host_resources", probes.host)
    mon.run_reconciliation_cycle(db_session)
    tel = mon.get_scheduler_telemetry()
    assert tel["consecutive_failures"] == 0
    assert tel["last_error_type"] is None


def test_telemetry_is_a_copy() -> None:
    tel = mon.get_scheduler_telemetry()
    tel["cycles_completed"] = -1
    assert mon.get_scheduler_telemetry()["cycles_completed"] != -1
