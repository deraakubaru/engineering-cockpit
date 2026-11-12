r"""
ADR-033: Standalone Read-Only Model Context Protocol (MCP) Stdio JSON-RPC 2.0 Server Bridge.
Allows Antigravity, Claude Code, and Cursor to query Engineering Cockpit's Resource Registry,
Git status, Impact Graph, Test Runner specs, and Knowledge Base directly over stdio.

Usage:
  .\backend\.venv\Scripts\python.exe -m app.mcp_server
"""
import json
import sys
from typing import Any

from app.db.session import SessionLocal
from app.domains.sessions.manager import (
    MCP_TOOLS_SPEC,
    execute_mcp_tool_call,
    get_mcp_server_manifest,
    list_knowledge_base_documents,
    read_knowledge_base_document,
)


def handle_jsonrpc_message(msg: dict[str, Any]) -> dict[str, Any] | None:
    req_id = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") or {}

    if method == "notifications/initialized":
        return None

    try:
        with SessionLocal() as db:
            if method == "initialize":
                manifest = get_mcp_server_manifest(db)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": manifest["protocolVersion"],
                        "capabilities": manifest["capabilities"],
                        "serverInfo": manifest["serverInfo"],
                    },
                }

            if method == "tools/list":
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"tools": MCP_TOOLS_SPEC},
                }

            if method == "tools/call":
                tool_name = params.get("name", "")
                arguments = params.get("arguments") or {}
                out = execute_mcp_tool_call(db, tool_name, arguments)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(out, indent=2),
                            }
                        ]
                    },
                }

            if method == "resources/list":
                docs = list_knowledge_base_documents()
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "resources": [
                            {
                                "uri": f"cockpit://knowledge/{d['doc_id']}",
                                "name": d["title"],
                                "mimeType": "text/markdown",
                            }
                            for d in docs
                        ]
                    },
                }

            if method == "resources/read":
                uri = params.get("uri", "")
                doc_id = uri.replace("cockpit://knowledge/", "")
                doc = read_knowledge_base_document(doc_id)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "contents": [
                            {
                                "uri": uri,
                                "mimeType": "text/markdown",
                                "text": doc["content"],
                            }
                        ]
                    },
                }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method '{method}' not found"},
        }
    except Exception as exc:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32000, "message": str(exc)},
        }


def main() -> None:
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            continue
        resp = handle_jsonrpc_message(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
