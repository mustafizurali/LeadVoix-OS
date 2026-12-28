"""add unique correlation_id to agent_calls

Revision ID: 9e1a5c7d4f3b
Revises: 8d0f4b6c3e2a
Create Date: 2026-12-24 00:03:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "9e1a5c7d4f3b"
down_revision: Union[str, Sequence[str], None] = "8d0f4b6c3e2a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add nullable unique correlation_id for safe outbound webhook correlation."""
    op.add_column(
        "agent_calls",
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "ix_agent_calls_correlation_id",
        "agent_calls",
        ["correlation_id"],
        unique=True,
    )


def downgrade() -> None:
    """Remove correlation_id column and unique index from agent_calls."""
    op.drop_index("ix_agent_calls_correlation_id", table_name="agent_calls")
    op.drop_column("agent_calls", "correlation_id")
