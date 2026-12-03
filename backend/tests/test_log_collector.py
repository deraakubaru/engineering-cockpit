"""ADR-031 / ADR-034 log discovery, tailing and redaction (app.domains.logs.collector)."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import Resource, Workspace, WorkspaceResource
from app.domains.logs import collector


def _add_resource(db: Session, name: str, rtype: str = "SERVICE", **kw) -> Resource:
    r = Resource(canonical_name=name, resource_type=rtype, fingerprint=f"fp-{name}", registry_status="REGISTERED", **kw)
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def _add_workspace(db: Session, slug: str, *resources: Resource) -> str:
    ws = Workspace(slug=slug, name=slug)
    db.add(ws)
    db.commit()
    for r in resources:
        db.add(WorkspaceResource(workspace_id=ws.id, resource_id=r.id, association_type="PRIMARY"))
    db.commit()
    return ws.id


def _write_log(data_dir: Path, stem: str, text: str) -> Path:
    logs = data_dir / "logs"
    logs.mkdir(exist_ok=True)
    f = logs / f"{stem}.log"
    f.write_text(text, encoding="utf-8")
    return f


# --- pure helpers ---------------------------------------------------------------

@pytest.mark.parametrize(
    "line, leaked",
    [
        ("DB password=hunter2 connected", "hunter2"),
        ('api_key: "sk-live-abc123"', "sk-live-abc123"),
        ("TOKEN='tok_9f8e7d'", "tok_9f8e7d"),
        ("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig", "eyJhbGciOiJIUzI1NiJ9"),
        ('curl -H "Authorization: Bearer abcdefghijklmnop"', "abcdefghijklmnop"),
        ('Authorization: "Bearer abcdefghijklmnop"', "abcdefghijklmnop"),
        ("authorization=Basic dXNlcjpwYXNzd29yZA==", "dXNlcjpwYXNzd29yZA"),
        ("sending Bearer abcdefghijklmnop upstream", "abcdefghijklmnop"),
        ("connecting to mysql://root:s3cr3t@127.0.0.1:3306/app", "s3cr3t"),
    ],
)
def test_redact_log_line_scrubs_secrets(line: str, leaked: str) -> None:
    out = collector.redact_log_line(line)
    assert leaked not in out
    assert "REDACTED" in out


def test_redact_log_line_leaves_plain_lines_alone() -> None:
    line = "GET /api/v1/health 200 OK in 12ms"
    assert collector.redact_log_line(line) == line


@pytest.mark.parametrize(
    "line, expected",
    [
        ("[2026-01-01] production.ERROR: boom", "ERROR"),
        ("FATAL: could not connect", "ERROR"),
        ("PHP Exception thrown", "ERROR"),
        ("Traceback (most recent call last):", "ERROR"),
        ("WARN disk almost full", "WARNING"),
        ("warning: deprecated call", "WARNING"),
        ("DEBUG cache hit", "INFO"),
        ("just a line", "INFO"),
        ("ERRORS_TOTAL=0", "INFO"),  # word boundary: ERRORS is not ERROR
    ],
)
def test_classify_line_severity(line: str, expected: str) -> None:
    assert collector.classify_line_severity(line) == expected


# --- discovery & ownership -------------------------------------------------------

def test_unowned_managed_log_is_ambiguous_unbound(db_session: Session, isolated_data_dir: Path) -> None:
    _write_log(isolated_data_dir, "mystery", "hello\n")

    [src] = collector.discover_log_sources(db_session)
    assert src["source_id"] == "unbound:mystery"
    assert src["ownership_status"] == "AMBIGUOUS_UNBOUND"
    assert src["resource_id"] is None


def test_log_bound_by_service_canonical_name(db_session: Session, isolated_data_dir: Path) -> None:
    svc = _add_resource(db_session, "api-gateway")
    _write_log(isolated_data_dir, "api-gateway", "hello\n")

    [src] = collector.discover_log_sources(db_session)
    assert src["source_id"] == "managed:api-gateway"
    assert src["ownership_status"] == "BOUND"
    assert src["resource_id"] == svc.id


def test_log_bound_by_managed_process_manifest(db_session: Session, isolated_data_dir: Path) -> None:
    svc = _add_resource(db_session, "worker-service")
    lf = _write_log(isolated_data_dir, "spawn-1234", "hello\n")
    (isolated_data_dir / "managed_processes.json").write_text(
        json.dumps({"1234": {"resource_id": svc.id, "log_file": str(lf)}}), encoding="utf-8"
    )

    [src] = collector.discover_log_sources(db_session)
    assert src["resource_id"] == svc.id
    assert src["ownership_status"] == "BOUND"


def test_log_with_two_candidate_owners_stays_unbound(db_session: Session, isolated_data_dir: Path) -> None:
    a = _add_resource(db_session, "svc-a", metadata_json={"log_slug": "shared"})
    _add_resource(db_session, "svc-b", metadata_json={"log_slug": "shared"})
    _write_log(isolated_data_dir, "shared", "hello\n")
    assert a.id

    [src] = collector.discover_log_sources(db_session)
    assert src["ownership_status"] == "AMBIGUOUS_UNBOUND"


def test_corrupt_manifest_does_not_break_discovery(db_session: Session, isolated_data_dir: Path) -> None:
    (isolated_data_dir / "managed_processes.json").write_text("{not json", encoding="utf-8")
    _write_log(isolated_data_dir, "x", "hello\n")
    assert len(collector.discover_log_sources(db_session)) == 1


def test_repository_application_logs_are_discovered(
    db_session: Session, isolated_data_dir: Path, tmp_path: Path
) -> None:
    repo_dir = tmp_path / "shop-api"
    (repo_dir / "storage" / "logs").mkdir(parents=True)
    (repo_dir / "storage" / "logs" / "laravel.log").write_text("[x] local.INFO: up\n", encoding="utf-8")
    repo = _add_resource(db_session, "shop-api", "REPOSITORY", physical_path=str(repo_dir))

    [src] = collector.discover_log_sources(db_session)
    assert src["source_id"] == "repo:shop-api:laravel.log"
    assert src["category"] == "APPLICATION_LOG"
    assert src["resource_id"] == repo.id


def test_workspace_scope_hides_unbound_and_foreign_logs(
    db_session: Session, isolated_data_dir: Path, tmp_path: Path
) -> None:
    mine = _add_resource(db_session, "mine-svc")
    theirs = _add_resource(db_session, "theirs-svc")
    ws_mine = _add_workspace(db_session, "ws-mine", mine)
    _add_workspace(db_session, "ws-theirs", theirs)
    for stem in ("mine-svc", "theirs-svc", "orphan"):
        _write_log(isolated_data_dir, stem, "hello\n")

    all_ids = {s["source_id"] for s in collector.discover_log_sources(db_session)}
    assert all_ids == {"managed:mine-svc", "managed:theirs-svc", "unbound:orphan"}

    scoped = collector.discover_log_sources(db_session, workspace_id=ws_mine)
    assert [s["source_id"] for s in scoped] == ["managed:mine-svc"]
    assert scoped[0]["workspace_ids"] == [ws_mine]


def test_empty_workspace_sees_no_logs(db_session: Session, isolated_data_dir: Path) -> None:
    _add_resource(db_session, "svc")
    _write_log(isolated_data_dir, "svc", "hello\n")
    ws_empty = _add_workspace(db_session, "ws-empty")

    assert collector.discover_log_sources(db_session, workspace_id=ws_empty) == []


# --- tailing ---------------------------------------------------------------------

def test_tail_counts_filters_and_redacts(db_session: Session, isolated_data_dir: Path) -> None:
    _add_resource(db_session, "app")
    _write_log(
        isolated_data_dir,
        "app",
        "INFO booting\n"
        "WARN slow query\n"
        "\n"
        "ERROR db password=hunter2 rejected\n"
        "INFO ready\n",
    )

    out = collector.tail_log_source(db_session, "managed:app")
    assert out["found"] is True
    assert out["counts"] == {"INFO": 2, "WARNING": 1, "ERROR": 1}
    assert [e["severity"] for e in out["entries"]] == ["INFO", "WARNING", "ERROR", "INFO"]
    assert all("hunter2" not in e["text"] for e in out["entries"])

    errors = collector.tail_log_source(db_session, "managed:app", level_filter="error")
    assert [e["text"] for e in errors["entries"]] == ["ERROR db password=[REDACTED_BY_ADR_034] rejected"]
    # counts always reflect the full window, not the filtered view
    assert errors["counts"] == out["counts"]

    found = collector.tail_log_source(db_session, "managed:app", search_query="  SLOW ")
    assert [e["text"] for e in found["entries"]] == ["WARN slow query"]


def test_search_never_matches_on_redacted_secret(db_session: Session, isolated_data_dir: Path) -> None:
    _add_resource(db_session, "app")
    _write_log(isolated_data_dir, "app", "login token=supersecretvalue ok\n")

    out = collector.tail_log_source(db_session, "managed:app", search_query="supersecret")
    assert out["entries"] == []


def test_tail_is_bounded_by_bytes_and_lines(db_session: Session, isolated_data_dir: Path) -> None:
    _add_resource(db_session, "big")
    lines = [f"INFO line {i:04d}" for i in range(500)]
    _write_log(isolated_data_dir, "big", "\n".join(lines) + "\n")

    out = collector.tail_log_source(db_session, "managed:big", max_lines=10, max_tail_bytes=200)
    texts = [e["text"] for e in out["entries"]]
    assert len(texts) <= 10
    assert texts[-1] == "INFO line 0499"
    # the first, possibly partial, line of the byte window is dropped
    assert all(t.startswith("INFO line ") and len(t) == len("INFO line 0000") for t in texts)


def test_tail_truncates_very_long_lines(db_session: Session, isolated_data_dir: Path) -> None:
    _add_resource(db_session, "wide")
    _write_log(isolated_data_dir, "wide", "INFO " + "x" * 5000 + "\n")

    [entry] = collector.tail_log_source(db_session, "managed:wide")["entries"]
    assert len(entry["text"]) == 1000


def test_tail_unknown_source_and_cross_workspace(db_session: Session, isolated_data_dir: Path) -> None:
    other = _add_resource(db_session, "other-svc")
    _write_log(isolated_data_dir, "other-svc", "INFO hi\n")
    _add_workspace(db_session, "ws-other", other)
    ws_empty = _add_workspace(db_session, "ws-empty")

    assert collector.tail_log_source(db_session, "managed:nope")["found"] is False
    blocked = collector.tail_log_source(db_session, "managed:other-svc", workspace_id=ws_empty)
    assert blocked["found"] is False


# --- HTTP surface ----------------------------------------------------------------

def test_log_routes_list_and_tail(client: TestClient, db_session: Session, isolated_data_dir: Path) -> None:
    _add_resource(db_session, "routed")
    _write_log(isolated_data_dir, "routed", "ERROR secret=abc123xyz failed\nINFO ok\n")

    sources = client.get("/api/v1/logs/sources").json()
    assert [s["source_id"] for s in sources] == ["managed:routed"]

    tail = client.get("/api/v1/logs/tail", params={"source_id": "managed:routed", "level_filter": "ERROR"}).json()
    assert tail["found"] is True
    assert len(tail["entries"]) == 1
    assert "abc123xyz" not in tail["entries"][0]["text"]
