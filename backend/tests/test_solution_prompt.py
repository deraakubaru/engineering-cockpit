"""Solution prompt: fixed structure, secrets removed from evidence, repo context from Cockpit's own data."""
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import Resource, ResourceRelationship, WorkspaceResource, Workspace
from app.domains.tasks.solution_prompt import Evidence, RepoContext, build_solution_prompt, redact


def _prompt(**over) -> str:
    base = dict(reference="TKT-1", title="Export gagal", description="Tombol export error 500", repos=[],
                module="", feature="", constraints="", evidence=[])
    base.update(over)
    return build_solution_prompt(**base)


def test_redacts_authorization_cookies_and_inline_secrets() -> None:
    out = redact("Authorization: Bearer abc.def.ghi\nCookie: sid=123\npassword=hunter2\napi_key: XYZ")
    assert "abc.def.ghi" not in out and "sid=123" not in out and "hunter2" not in out and "XYZ" not in out
    assert out.count("[DISENSOR]") == 4


def test_prompt_has_the_fixed_sections_and_answer_rules() -> None:
    text = _prompt()
    for heading in ("# Tugas", "# Lokasi", "# Kendala", "# Bukti", "# Aturan repo", "# Aturan menjawab", "## Fakta yang diverifikasi",
                    "## Asumsi dan yang belum diketahui", "## Solusi awal"):
        assert heading in text
    assert "Jangan mengubah file" in text


def test_evidence_is_numbered_redacted_and_trimmed() -> None:
    big = "x" * 9000
    text = _prompt(evidence=[Evidence("Response API", "token=secret123\n" + big)])
    assert "### Bukti 1: Response API" in text
    assert "secret123" not in text
    assert "[dipotong:" in text


def test_repo_context_includes_dependencies_and_rules() -> None:
    text = _prompt(repos=[RepoContext(name="web-daily", path="C:/x/web", branch="dev",
                                      dependencies=["local-sandbox-gateway"], rules_excerpt="Gunakan Tailwind.")])
    assert "**web-daily**" in text
    assert "branch: dev" in text
    assert "bergantung pada: local-sandbox-gateway" in text
    assert "Gunakan Tailwind." in text


def test_api_builds_prompt_from_registered_repo_and_refuses_unknown_repo(client: TestClient, db_session: Session, tmp_path: Path) -> None:
    repo_dir = tmp_path / "web"
    repo_dir.mkdir()
    (repo_dir / "AGENTS.md").write_text("Aturan: jangan ubah routes.\n", encoding="utf-8")
    web = Resource(canonical_name="web-x", resource_type="REPOSITORY", fingerprint="fp-web-x-prompt",
                   registry_status="REGISTERED", physical_path=str(repo_dir))
    gw = Resource(canonical_name="gateway-x", resource_type="SERVICE", fingerprint="fp-gw-x-prompt", registry_status="REGISTERED")
    db_session.add_all([web, gw])
    db_session.commit()
    db_session.add(ResourceRelationship(source_resource_id=web.id, target_resource_id=gw.id, relationship_type="DEPENDS_ON"))
    db_session.commit()
    task = client.post("/api/v1/work-tasks", json={"title": "Export gagal", "reference": "TKT-7", "description": "500"}).json()

    ok = client.post(f"/api/v1/work-tasks/{task['id']}/solution-prompt", json={
        "repo_names": ["web-x"], "module": "Export", "feature": "CSV",
        "constraints": "Tidak boleh ubah skema DB",
        "evidence": [{"label": "Response", "text": "Authorization: Bearer abc123\n500 Internal"}],
    })
    assert ok.status_code == 200, ok.text
    prompt = ok.json()["prompt"]
    assert "TKT-7" in prompt and "Export" in prompt and "CSV" in prompt
    assert "gateway-x" in prompt
    assert "Aturan: jangan ubah routes." in prompt
    assert "Tidak boleh ubah skema DB" in prompt
    assert "abc123" not in prompt

    unknown = client.post(f"/api/v1/work-tasks/{task['id']}/solution-prompt", json={"repo_names": ["nope"]})
    assert unknown.status_code == 422
