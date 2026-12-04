"""Doc check: verifiable claims in agent docs are checked; prose and examples are not."""
from pathlib import Path

from app.domains.governance.doc_check import check_folder_docs


def _repo(path: Path) -> None:
    (path / ".git").mkdir(parents=True)


def _folder(tmp_path: Path) -> Path:
    root = tmp_path / "www"
    root.mkdir()
    _repo(root / "a")
    _repo(root / "b")
    (root / "c").mkdir()  # plain folder, not a repo
    (root / "a" / "src").mkdir()
    (root / "a" / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (root / "a" / "README.md").write_text("# a\n", encoding="utf-8")
    return root


AGENTS = """# Workspace
This workspace has 3 independent Git repositories.

See [the roadmap](docs/missing.md) and [a readme](a/README.md).
Entry point: `a/src/app.py`. Gone: `missing/thing.py`.
Routes such as `/api/v1/things` and `api/v1/other` are not files.

```
`ghost/example.py`
```
"""


def test_reports_missing_links_paths_and_a_wrong_repo_count(tmp_path: Path) -> None:
    root = _folder(tmp_path)
    (root / "AGENTS.md").write_text(AGENTS, encoding="utf-8")

    result = check_folder_docs(root)
    found = {(f["kind"], f["claim"]) for f in result["findings"]}

    assert ("PATH_MISSING", "docs/missing.md") in found
    assert ("PATH_MISSING", "missing/thing.py") in found
    assert ("REPO_COUNT_MISMATCH", "3 independent Git repositories") in found
    assert result["docs_checked"] == ["AGENTS.md"]


def test_existing_files_routes_and_fenced_examples_are_not_reported(tmp_path: Path) -> None:
    root = _folder(tmp_path)
    (root / "AGENTS.md").write_text(AGENTS, encoding="utf-8")

    claims = {f["claim"] for f in check_folder_docs(root)["findings"]}

    assert "a/README.md" not in claims
    assert "a/src/app.py" not in claims
    assert "/api/v1/things" not in claims
    assert "api/v1/other" not in claims
    assert "ghost/example.py" not in claims


def test_correct_repo_count_is_not_reported(tmp_path: Path) -> None:
    root = _folder(tmp_path)
    (root / "AGENTS.md").write_text("There are 2 independent Git repositories here.\n", encoding="utf-8")

    assert [f for f in check_folder_docs(root)["findings"] if f["kind"] == "REPO_COUNT_MISMATCH"] == []


def test_links_inside_a_subfolder_resolve_from_the_doc_first(tmp_path: Path) -> None:
    root = _folder(tmp_path)
    (root / "a" / "docs").mkdir()
    (root / "a" / "docs" / "guide.md").write_text("see [sibling](intro.md)\n", encoding="utf-8")
    (root / "a" / "docs" / "intro.md").write_text("hi\n", encoding="utf-8")
    (root / "a" / "AGENTS.md").write_text("[guide](docs/guide.md)\n", encoding="utf-8")

    assert check_folder_docs(root / "a")["findings"] == []
    assert check_folder_docs(root / "a" / "docs")["findings"] == []


def test_folder_without_docs_has_nothing_to_report(tmp_path: Path) -> None:
    root = _folder(tmp_path)
    result = check_folder_docs(root / "a")
    assert result == {"folder": str((root / "a").resolve()), "docs_checked": ["README.md"], "findings": []}


def test_doc_check_endpoint_reports_the_workspace_root_and_repos(client, db_session, tmp_path: Path) -> None:
    from app.db.models import Resource, Workspace, WorkspaceResource

    root = _folder(tmp_path)
    (root / "AGENTS.md").write_text(AGENTS, encoding="utf-8")
    ws = Workspace(slug="ws-doccheck", name="ws-doccheck", root_paths=[str(root)])
    db_session.add(ws)
    db_session.commit()
    repo = Resource(canonical_name="a", resource_type="SERVICE", fingerprint="fp-a-doccheck", registry_status="REGISTERED",
                    physical_path=str(root / "a"))
    db_session.add(repo)
    db_session.commit()
    db_session.add(WorkspaceResource(workspace_id=ws.id, resource_id=repo.id))
    db_session.commit()

    body = client.get(f"/api/v1/workspaces/{ws.id}/harness/doc-check").json()

    by_label = {c["label"].split(" ")[0] if c["label"].startswith("workspace") else c["label"]: c for c in body["checks"]}
    assert "workspace" in by_label
    assert any(f["kind"] == "REPO_COUNT_MISMATCH" for f in by_label["workspace"]["findings"])
    assert "a" in by_label  # the repo's own README was checked too
    assert body["finding_count"] >= 3


def test_doc_problems_become_claimable_tasks_that_resolve_when_the_doc_is_fixed(
    client, db_session, tmp_path: Path, monkeypatch
) -> None:
    from app.api.v1.routes import governance as governance_routes
    from app.db.models import Workspace
    from app.domains.governance import baseline_service
    from tests.test_baseline_review_plan import REPORT

    fake_audit = lambda _db, _ws: REPORT
    monkeypatch.setattr(governance_routes, "audit_workspace_unified_drift", fake_audit)
    monkeypatch.setattr(baseline_service, "audit_workspace_unified_drift", fake_audit)

    root = _folder(tmp_path)
    (root / "AGENTS.md").write_text("Entry: `missing/thing.py`\n", encoding="utf-8")
    ws = Workspace(slug="ws-doctasks", name="ws-doctasks", root_paths=[str(root)])
    db_session.add(ws)
    db_session.commit()

    base = f"/api/v1/workspaces/{ws.id}/harness/drift-tasks"
    tasks = client.get(base).json()["tasks"]
    doc = next(t for t in tasks if t["domain"] == "DOC")
    assert doc["kind"] == "DOC_FIX"
    assert doc["findings_count"] == 1
    assert "missing/thing.py" in doc["prompt"]
    assert doc["status"] == "OPEN"

    claimed = client.post(f"{base}/{doc['scope_key']}/claim")
    assert claimed.status_code == 200, claimed.text

    # Fix the doc: the problem is gone, so the claim shows as resolved on the next read
    (root / "AGENTS.md").write_text("Entry: `a/src/app.py`\n", encoding="utf-8")
    after = {t["scope_key"]: t for t in client.get(base).json()["tasks"]}
    assert after[doc["scope_key"]]["status"] == "RESOLVED"
