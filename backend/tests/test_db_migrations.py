"""Alembic migration tests: fresh install, pre-Alembic databases, and model drift."""
from pathlib import Path

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

import app.db.models  # noqa: F401
from app.db.migrate import BASELINE_REVISION, run_migrations
from app.db.session import Base


def _engine(path: Path):
    return create_engine(f"sqlite:///{path.as_posix()}", future=True)


def _current_revision(eng) -> str | None:
    with eng.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def test_fresh_database_upgrades_to_exact_model_schema(tmp_path: Path) -> None:
    eng = _engine(tmp_path / "fresh.sqlite3")
    run_migrations(eng)
    with eng.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    # If this fails, a model changed without a migration: run
    #   alembic revision --autogenerate -m "<what changed>"
    assert diffs == []
    assert _current_revision(eng) is not None
    eng.dispose()


def test_pre_alembic_database_is_stamped_and_keeps_data(tmp_path: Path) -> None:
    eng = _engine(tmp_path / "legacy.sqlite3")
    # How databases were created before Alembic: the schema of revision 0001, i.e. every
    # model table except those added by later revisions.
    later = {"drift_task_claims", "drift_task_dispatches", "work_tasks"}  # every table added after revision 0001
    Base.metadata.create_all(bind=eng, tables=[t for t in Base.metadata.sorted_tables if t.name not in later])
    with eng.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO workspaces (id, name, slug, description, root_paths, lifecycle_status, "
                "isolation_policy, created_at, updated_at) VALUES ('w1', 'Keep Me', 'keep-me', '', '[]', "
                "'ACTIVE', '{}', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )

    run_migrations(eng)

    assert "alembic_version" in inspect(eng).get_table_names()
    assert _current_revision(eng) is not None
    with eng.connect() as conn:
        assert conn.execute(text("SELECT name FROM workspaces WHERE id='w1'")).scalar() == "Keep Me"
    eng.dispose()


def test_run_migrations_is_idempotent(tmp_path: Path) -> None:
    eng = _engine(tmp_path / "twice.sqlite3")
    run_migrations(eng)
    first = _current_revision(eng)
    run_migrations(eng)
    assert _current_revision(eng) == first
    eng.dispose()


def test_baseline_revision_exists() -> None:
    versions = Path(__file__).resolve().parents[1] / "migrations" / "versions"
    assert any(p.name.startswith(f"{BASELINE_REVISION}_") for p in versions.glob("*.py"))


def test_empty_alembic_version_table_is_treated_as_unstamped(tmp_path: Path) -> None:
    """An interrupted stamp can leave alembic_version with no rows; startup must not re-create tables."""
    eng = _engine(tmp_path / "half_stamped.sqlite3")
    later = {"drift_task_claims", "drift_task_dispatches", "work_tasks"}  # every table added after revision 0001
    Base.metadata.create_all(bind=eng, tables=[t for t in Base.metadata.sorted_tables if t.name not in later])
    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))

    run_migrations(eng)

    assert _current_revision(eng) is not None
    eng.dispose()
