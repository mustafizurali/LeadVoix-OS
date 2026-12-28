"""add reserved_seconds to agent_calls

Revision ID: 7c9e3a5b2d1f
Revises: 6b8d2f4a1c9e
Create Date: 2026-12-24 00:01:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "7c9e3a5b2d1f"
down_revision: Union[str, Sequence[str], None] = "6b8d2f4a1c9e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add nullable reserved_seconds column for durable quota reservations."""
    op.add_column(
        "agent_calls",
        sa.Column("reserved_seconds", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    """Remove reserved_seconds column from agent_calls."""
    op.drop_column("agent_calls", "reserved_seconds")
