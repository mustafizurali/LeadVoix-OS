"""add trial_started_at and trial_ends_at to organizations

Revision ID: 6b8d2f4a1c9e
Revises: 5a9c3d7e8f1b
Create Date: 2026-12-24 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "6b8d2f4a1c9e"
down_revision: Union[str, Sequence[str], None] = "5a9c3d7e8f1b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add nullable trial window columns for existing-row safety."""
    op.add_column(
        "organizations",
        sa.Column("trial_started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "organizations",
        sa.Column("trial_ends_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    """Remove trial window columns from organizations."""
    op.drop_column("organizations", "trial_ends_at")
    op.drop_column("organizations", "trial_started_at")
