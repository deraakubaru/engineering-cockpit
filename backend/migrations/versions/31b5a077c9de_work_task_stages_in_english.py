"""work task stages in english

Revision ID: 31b5a077c9de
Revises: c7d3f06d4236
Create Date: 2026-12-05 00:00:00

"""
from typing import Sequence, Union

import json

from alembic import op
import sqlalchemy as sa

_FORWARD = {
    "DITERIMA": "RECEIVED", "SOLUSI_AWAL": "INITIAL_SOLUTION", "BRANCH_SIAP": "BRANCH_READY",
    "DIKERJAKAN": "IN_PROGRESS", "DITEST": "TESTING", "SIAP_SUBMIT": "READY_TO_SUBMIT", "DISUBMIT": "SUBMITTED",
}
_BACKWARD = {v: k for k, v in _FORWARD.items()}


# revision identifiers, used by Alembic.
revision: str = '31b5a077c9de'
down_revision: Union[str, Sequence[str], None] = 'c7d3f06d4236'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _rename(mapping: dict[str, str]) -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, stage, stage_history FROM work_tasks")).fetchall()
    for row in rows:
        stage = mapping.get(row.stage, row.stage)
        history = row.stage_history
        if isinstance(history, str):
            history = json.loads(history or "[]")
        history = [
            {**h, "from": mapping.get(h.get("from"), h.get("from")), "to": mapping.get(h.get("to"), h.get("to"))}
            for h in (history or [])
        ]
        bind.execute(
            sa.text("UPDATE work_tasks SET stage = :stage, stage_history = :history WHERE id = :id"),
            {"stage": stage, "history": json.dumps(history), "id": row.id},
        )


def upgrade() -> None:
    """Rename stored stage keys from Indonesian to English (existing rows, including their history)."""
    _rename(_FORWARD)


def downgrade() -> None:
    _rename(_BACKWARD)
