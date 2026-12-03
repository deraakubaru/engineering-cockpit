"""ADR-033 stdio JSON-RPC bridge (app.mcp_server)."""
import io
import json
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app import mcp_server
from app.db.models import Resource
from app.domains.sessions import manager


@pytest.fixture(autouse=True)
def _bind_to_test_db(db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_server, "SessionLocal", sessionmaker(bind=db_session.get_bind(), future=True))
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "ADR.md").write_text("# ADR\ntoken Bearer abcdefghijklmnop\n", encoding="utf-8")
    monkeypatch.setattr(manager, "COCKPIT_DOC_DIR", docs)
    monkeypatch.setattr(manager, "WORKSPACE_ROOT", tmp_path / "www")


def rpc(method: str, params: dict | None = None, req_id: int = 1) -> dict | None:
    msg: dict = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        msg["params"] = params
    return mcp_server.handle_jsonrpc_message(msg)


def test_initialize() -> None:
    resp = rpc("initialize")
    assert resp["id"] == 1
    assert resp["result"]["protocolVersion"] == "2024-11-05"
    assert resp["result"]["serverInfo"]["name"] == "engineering-cockpit-mcp"


def test_initialized_notification_gets_no_reply() -> None:
    assert mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_tools_list_matches_spec() -> None:
    tools = rpc("tools/list")["result"]["tools"]
    assert [t["name"] for t in tools] == [t["name"] for t in manager.MCP_TOOLS_SPEC]


def test_tools_call_returns_text_content(db_session: Session) -> None:
    db_session.add(Resource(canonical_name="svc", resource_type="SERVICE", fingerprint="fp-svc", registry_status="REGISTERED"))
    db_session.commit()

    resp = rpc("tools/call", {"name": "cockpit_get_ecosystem_overview", "arguments": {}})
    [content] = resp["result"]["content"]
    assert content["type"] == "text"
    assert json.loads(content["text"])["total_resources"] == 1


def test_tools_call_error_becomes_jsonrpc_error() -> None:
    resp = rpc("tools/call", {"name": "does_not_exist"}, req_id=7)
    assert resp["id"] == 7
    assert resp["error"]["code"] == -32000
    assert "Unknown MCP tool" in resp["error"]["message"]
    assert "result" not in resp


def test_resources_list_and_read_are_sanitized() -> None:
    [res] = rpc("resources/list")["result"]["resources"]
    assert res == {"uri": "cockpit://knowledge/cockpit:ADR.md", "name": "Cockpit Spec: ADR.md", "mimeType": "text/markdown"}

    [content] = rpc("resources/read", {"uri": res["uri"]})["result"]["contents"]
    assert "abcdefghijklmnop" not in content["text"]


def test_resources_read_unknown_doc() -> None:
    resp = rpc("resources/read", {"uri": "cockpit://knowledge/../../etc/passwd"})
    assert resp["error"]["code"] == -32000


def test_unknown_method() -> None:
    resp = rpc("tools/delete_everything")
    assert resp["error"] == {"code": -32601, "message": "Method 'tools/delete_everything' not found"}


def test_main_loop_skips_blank_and_invalid_lines(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    lines = [
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
        "",
        "{not json",
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
    ]
    monkeypatch.setattr("sys.stdin", io.StringIO("\n".join(lines) + "\n"))

    mcp_server.main()

    out = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [r["id"] for r in out] == [1, 2]
    assert "tools" in out[1]["result"]
