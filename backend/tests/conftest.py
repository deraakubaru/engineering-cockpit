from collections.abc import Generator
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import Base, get_db
from app.main import app


@pytest.fixture()
def db_session(tmp_path: Path) -> Generator[Session, None, None]:
    """Provide an isolated per-test SQLite database without touching .cockpit_data."""
    db_file = tmp_path / "test_cockpit.sqlite3"
    test_engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, future=True)
    db = TestSession()
    try:
        yield db
    finally:
        db.close()
        test_engine.dispose()


@pytest.fixture()
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point settings.data_dir (logs, backups, db_path, test history) at a per-test temp dir."""
    from app.core.config import settings

    data_dir = tmp_path / "cockpit_data"
    data_dir.mkdir()
    monkeypatch.setattr(settings, "data_dir", data_dir)
    return data_dir


TEST_OPERATOR_TOKEN = "test-operator-token-not-a-secret"


@pytest.fixture()
def client(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    """FastAPI TestClient bound to the isolated test DB session.

    Mutations require the local operator Bearer token, so the client sends a fixed
    test token and the token manager is patched to expect it (the real
    .cockpit_data/local_token is never read or created).
    """
    from app.core.auth_adapter import local_token_manager

    monkeypatch.setattr(local_token_manager, "get_token", lambda: TEST_OPERATOR_TOKEN)

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield TestClient(app, headers={"Authorization": f"Bearer {TEST_OPERATOR_TOKEN}"})
    finally:
        app.dependency_overrides.clear()

