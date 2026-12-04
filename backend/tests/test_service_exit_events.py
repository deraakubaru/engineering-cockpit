"""A managed service that disappears is recorded once as SERVICE_EXITED, not silently dropped."""
import json
from pathlib import Path

from sqlalchemy.orm import Session

from app.adapters import process_adapter
from app.db.models import HistoricalEvent
from app.domains.monitoring.engine import record_vanished_services

DEAD_PID = 987654321  # not a live process on this machine


def _ledger(tmp_path: Path, monkeypatch, entries: dict) -> None:
    path = tmp_path / "managed_processes.json"
    path.write_text(json.dumps(entries), encoding="utf-8")
    monkeypatch.setattr(process_adapter, "_ledger_path", lambda: path)
    monkeypatch.setattr(process_adapter, "_VANISHED", [])


def test_vanished_service_is_recorded_once(tmp_path: Path, monkeypatch, db_session: Session) -> None:
    _ledger(tmp_path, monkeypatch, {str(DEAD_PID): {
        "pid": DEAD_PID, "create_time": 1.0, "resource_id": None, "port": 8090,
        "command_summary": "local-sandbox-gateway (:8090)", "log_file": "x.log", "started_at": "t",
    }})

    assert record_vanished_services(db_session) == 1
    assert record_vanished_services(db_session) == 0  # second cycle must not duplicate it

    [event] = db_session.query(HistoricalEvent).filter(HistoricalEvent.event_type == "SERVICE_EXITED").all()
    assert event.severity == "WARNING"
    assert "local-sandbox-gateway (:8090) stopped" in event.summary
    assert event.payload["port"] == 8090
