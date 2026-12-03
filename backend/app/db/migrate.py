"""Apply Alembic migrations at startup.

Databases created before Alembic was introduced (via ``Base.metadata.create_all``)
have every table but no ``alembic_version``. Their schema matches revision 0001,
so they are stamped at 0001 and then upgraded like any other database.
"""
from __future__ import annotations

import logging
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import inspect
from sqlalchemy.engine import Engine

import app.db.models  # noqa: F401  (registers every table on Base.metadata)
from app.db.session import Base, engine as app_engine

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]
BASELINE_REVISION = "0001"


def _alembic_config() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    # Keep the application's logging configuration intact.
    cfg.attributes["configure_logger"] = False
    return cfg


def run_migrations(bind: Engine | None = None) -> None:
    """Bring the database schema to the latest revision."""
    eng = bind or app_engine
    cfg = _alembic_config()
    with eng.begin() as conn:
        cfg.attributes["connection"] = conn
        tables = set(inspect(conn).get_table_names())
        known = set(Base.metadata.tables)
        ctx = MigrationContext.configure(conn)
        # An empty alembic_version (e.g. left by an interrupted stamp) counts as unstamped too.
        if ctx.get_current_revision() is None and tables & known:
            diffs = compare_metadata(ctx, Base.metadata)
            if diffs:
                logger.warning(
                    "Pre-Alembic database differs from the models in %d place(s); "
                    "stamping at %s anyway. Differences: %s",
                    len(diffs),
                    BASELINE_REVISION,
                    diffs,
                )
            command.stamp(cfg, BASELINE_REVISION)
        command.upgrade(cfg, "head")
