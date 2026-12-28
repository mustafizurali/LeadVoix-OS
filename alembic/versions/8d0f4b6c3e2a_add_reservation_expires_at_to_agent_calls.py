"""add reservation_expires_at to agent_calls

Revision ID: 8d0f4b6c3e2a
Revises: 7c9e3a5b2d1f
Create Date: 2026-12-24 00:02:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "8d0f4b6c3e2a"
down_revision: Union[str, Sequence[str], None] = "7c9e3a5b2d1f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add nullable reservation_expires_at column for safe stale recovery."""
    op.add_column(
        "agent_calls",
        sa.Column("reservation_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_agent_calls_reservation_expires_at",
        "agent_calls",
        ["reservation_expires_at"],
    )


def downgrade() -> None:
    """Remove reservation_expires_at column and index from agent_calls."""
    op.drop_index("ix_agent_calls_reservation_expires_at", table_name="agent_calls")
    op.drop_column("agent_calls", "reservation_expires_at")
