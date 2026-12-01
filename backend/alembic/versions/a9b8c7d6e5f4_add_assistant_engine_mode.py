"""Add engine_mode column to assistants table.

Revision ID: a9b8c7d6e5f4
Revises: f8a9b0c1d2e3
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "a9b8c7d6e5f4"
down_revision: Union[str, None] = "f8a9b0c1d2e3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Check if column already exists before attempting to add (idempotent guard)
    conn = op.get_bind()
    result = conn.execute(
        sa.text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'assistants' AND column_name = 'engine_mode';"
        )
    ).fetchone()
    if not result:
        op.add_column(
            "assistants",
            sa.Column(
                "engine_mode",
                sa.String(length=50),
                server_default="ai_answer",
                nullable=False,
            ),
        )


def downgrade() -> None:
    conn = op.get_bind()
    result = conn.execute(
        sa.text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'assistants' AND column_name = 'engine_mode';"
        )
    ).fetchone()
    if result:
        op.drop_column("assistants", "engine_mode")
