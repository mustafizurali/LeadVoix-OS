"""add twilio phone number to agents

Revision ID: 5a9c3d7e8f1b
Revises: 3c8d1e2f4a5b
Create Date: 2026-11-29 17:00:00.000000

Adds unique tenant-isolated inbound Twilio phone number mapping columns to public.agents.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5a9c3d7e8f1b'
down_revision: Union[str, Sequence[str], None] = '3c8d1e2f4a5b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('agents', sa.Column('twilio_phone_number', sa.String(), nullable=True))
    op.add_column('agents', sa.Column('twilio_phone_number_normalized', sa.String(length=32), nullable=True))
    op.create_index(
        'ix_agents_twilio_phone_number_normalized',
        'agents',
        ['twilio_phone_number_normalized'],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index('ix_agents_twilio_phone_number_normalized', table_name='agents')
    op.drop_column('agents', 'twilio_phone_number_normalized')
    op.drop_column('agents', 'twilio_phone_number')
