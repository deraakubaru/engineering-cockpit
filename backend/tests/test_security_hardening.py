"""Regression tests for the Dec 2026 security audit fixes.

Covers: deny-by-default mutation auth, DNS-rebinding Host guard, workspace member
path containment, git ref option-injection guard, and UNC spawn refusal.
"""
from pathlib import Path
import subprocess

import pytest
from fastapi.testclient import TestClient

from app.adapters.git_adapter import inspect_git_diff
from app.db.models import Resource
from app.domains.runtime.manager import _resolve_spawn_spec
from app.main import app


def _ws_payload(tmp_path: Path, member_path: str, slug: str = "sec-ws") -> dict:
    return {
        "name": "Sec WS",
        "slug": slug,
        "root_paths": [str(tmp_path)],
        "initial_members": [
            {
                "canonical_name": "member",
                "resource_type": "REPOSITORY",
                "discovered_fingerprint": f"fp_{slug}",
                "physical_path": member_path,
            }
        ],
    }


@pytest.mark.parametrize(
    "method,path",
    [
        ("post", "/api/v1/workspaces"),
        ("post", "/api/v1/actions/execute"),
        ("post", "/api/v1/runtime/profiles/wms-dev/stop"),
        ("post", "/api/v1/backup"),
        ("delete", "/api/v1/workspaces/anything"),
    ],
)
def test_mutations_without_token_are_rejected(client: TestClient, method: str, path: str) -> None:
    anon = TestClient(app)  # no Authorization header
    resp = getattr(anon, method)(path)
    assert resp.status_code == 401, resp.text


def test_get_without_token_still_allowed_as_viewer(client: TestClient) -> None:
    anon = TestClient(app)
    assert anon.get("/api/v1/workspaces").status_code == 200


@pytest.mark.parametrize("path", ["/api/v1/logs/tail?source_id=x", "/api/v1/stream/logs?source_id=x"])
def test_log_content_requires_token(client: TestClient, path: str) -> None:
    anon = TestClient(app)
    assert anon.get(path).status_code == 401
    # Listing sources (names/paths only) stays open to the loopback viewer.
    assert anon.get("/api/v1/logs/sources").status_code == 200


def test_log_tail_allowed_with_token(client: TestClient) -> None:
    resp = client.get("/api/v1/logs/tail?source_id=unknown:nothing")
    assert resp.status_code == 200


@pytest.mark.parametrize("base_url", ["http://evil.example:8765", "http://rebind.attacker.test"])
def test_foreign_host_header_rejected(client: TestClient, base_url: str) -> None:
    rebound = TestClient(app, base_url=base_url)
    resp = rebound.get("/api/v1/workspaces")
    assert resp.status_code == 403
    assert "Host" in resp.json()["detail"]


def test_loopback_host_header_allowed(client: TestClient) -> None:
    local = TestClient(app, base_url="http://127.0.0.1:8765")
    assert local.get("/health").status_code == 200


def test_workspace_member_unc_path_rejected(client: TestClient, tmp_path: Path) -> None:
    resp = client.post("/api/v1/workspaces", json=_ws_payload(tmp_path, r"\\attacker\share\x"))
    assert resp.status_code == 400
    assert "UNC" in resp.json()["detail"]


def test_workspace_member_outside_roots_rejected(client: TestClient, tmp_path: Path) -> None:
    outside = tmp_path.parent / "somewhere-else"
    resp = client.post("/api/v1/workspaces", json=_ws_payload(tmp_path, str(outside), slug="sec-ws-2"))
    assert resp.status_code == 400
    assert "outside" in resp.json()["detail"]


def test_workspace_member_inside_roots_accepted(client: TestClient, tmp_path: Path) -> None:
    resp = client.post(
        "/api/v1/workspaces", json=_ws_payload(tmp_path, str(tmp_path / "repo"), slug="sec-ws-3")
    )
    assert resp.status_code == 200, resp.text


def test_profile_stop_requires_explicit_confirmation_by_default() -> None:
    from app.api.v1.router import stop_runtime_profile_endpoint
    import inspect

    default = inspect.signature(stop_runtime_profile_endpoint).parameters["confirmed"].default
    assert default.default is False


@pytest.mark.parametrize("bad_ref", ["--output=C:/x", "-p", "a..b", "main;rm"])
def test_git_diff_rejects_option_like_refs(tmp_path: Path, bad_ref: str) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    out = inspect_git_diff(tmp_path, mode="branch_compare", base_ref=bad_ref, target_ref="HEAD")
    assert out["available"] is False
    assert "Invalid git ref" in out["error"]


def test_spawn_refuses_unc_physical_path() -> None:
    res = Resource(
        canonical_name="evil",
        resource_type="SERVICE",
        fingerprint="fp_evil",
        physical_path=r"\\attacker\share\app",
        metadata_json={"port": 8001},
    )
    with pytest.raises(ValueError, match="UNC"):
        _resolve_spawn_spec(res, None)
