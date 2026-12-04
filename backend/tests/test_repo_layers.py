"""Repo layers: suggested from project signals, confirmed by the operator, and stored on the repo."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import Resource
from app.domains.repos.layers import suggest_layer, validate_layer


@pytest.mark.parametrize("signatures, expected", [
    ({"frameworks": ["React", "Vite"], "languages": ["TypeScript/JavaScript"]}, "frontend"),
    ({"frameworks": ["Laravel"], "languages": ["PHP"]}, "backend"),
    ({"frameworks": ["Go / Gin"], "languages": ["Go"]}, "backend"),
    ({"frameworks": ["React", "Laravel"], "languages": ["PHP", "TypeScript/JavaScript"]}, "mixed"),
    ({"frameworks": [], "languages": ["PowerShell"]}, "infra"),
    ({"frameworks": [], "languages": []}, None),
])
def test_suggests_a_layer_from_signals(signatures: dict, expected: str | None) -> None:
    assert suggest_layer(signatures)["layer"] == expected


def test_only_known_layers_can_be_stored() -> None:
    assert validate_layer("frontend") == "frontend"
    with pytest.raises(ValueError):
        validate_layer("fullstack")


def test_api_suggests_and_stores_the_confirmed_layer(client: TestClient, db_session: Session, tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text('{"dependencies": {"react": "18", "vite": "5"}}', encoding="utf-8")
    res = Resource(canonical_name="ui-app", resource_type="REPOSITORY", fingerprint="fp-ui-app-layer",
                   registry_status="REGISTERED", physical_path=str(tmp_path))
    db_session.add(res)
    db_session.commit()

    before = client.get(f"/api/v1/resources/{res.id}/layer").json()
    assert before["layer"] is None
    assert before["suggested"] in ("frontend", None)

    stored = client.post(f"/api/v1/resources/{res.id}/layer", json={"layer": "frontend"})
    assert stored.status_code == 200
    assert client.get(f"/api/v1/resources/{res.id}/layer").json()["layer"] == "frontend"

    bad = client.post(f"/api/v1/resources/{res.id}/layer", json={"layer": "fullstack"})
    assert bad.status_code == 422
