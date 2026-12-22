"""link paper library events to competitions

Revision ID: b7e1d9c4a2f0
Revises: 8c2f4a6b9d10
Create Date: 2026-12-22 20:40:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b7e1d9c4a2f0'
down_revision: Union[str, None] = '8c2f4a6b9d10'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'paper_library_events',
        sa.Column('competition_id', sa.String(length=36), nullable=True),
    )
    op.create_index(
        'ix_paper_library_events_competition_id',
        'paper_library_events',
        ['competition_id'],
    )


def downgrade() -> None:
    op.drop_index('ix_paper_library_events_competition_id', table_name='paper_library_events')
    op.drop_column('paper_library_events', 'competition_id')
