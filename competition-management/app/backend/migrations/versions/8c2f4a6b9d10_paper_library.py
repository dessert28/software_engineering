"""paper library tables

Revision ID: 8c2f4a6b9d10
Revises: d4d6048721cb
Create Date: 2026-12-21 17:30:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '8c2f4a6b9d10'
down_revision: Union[str, None] = 'd4d6048721cb'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'paper_library_events',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('year', sa.Integer(), nullable=False),
        sa.Column('code', sa.String(length=60), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('month', sa.Integer(), nullable=False),
        sa.Column('sort_order', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('year', 'code', name='uq_paper_library_event_year_code'),
    )
    op.create_index('ix_paper_library_events_year', 'paper_library_events', ['year'])

    op.create_table(
        'paper_library_papers',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('event_id', sa.String(length=36), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('original_name', sa.String(length=255), nullable=False),
        sa.Column('storage_key', sa.String(length=255), nullable=False),
        sa.Column('md5', sa.String(length=32), nullable=False),
        sa.Column('size_bytes', sa.Integer(), nullable=False),
        sa.Column('mime_type', sa.String(length=120), nullable=True),
        sa.Column('parse_status', sa.String(length=20), nullable=False),
        sa.Column('parse_method', sa.String(length=30), nullable=True),
        sa.Column('parse_reason', sa.Text(), nullable=True),
        sa.Column('parsed_text', sa.Text(), nullable=True),
        sa.Column('uploaded_by', sa.String(length=36), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['event_id'], ['paper_library_events.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['uploaded_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('event_id', 'md5', name='uq_paper_library_event_md5'),
    )
    op.create_index('ix_paper_library_papers_event_id', 'paper_library_papers', ['event_id'])

    op.create_table(
        'paper_library_assessments',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('paper_id', sa.String(length=36), nullable=False),
        sa.Column('event_id', sa.String(length=36), nullable=False),
        sa.Column('model_id', sa.String(length=120), nullable=False),
        sa.Column('prompt_version', sa.String(length=40), nullable=False),
        sa.Column('input_hash', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('evaluation_level', sa.String(length=4), nullable=False),
        sa.Column('total_score', sa.Float(), nullable=True),
        sa.Column('grade', sa.String(length=20), nullable=True),
        sa.Column('confidence', sa.Float(), nullable=True),
        sa.Column('groups_json', sa.Text(), nullable=False),
        sa.Column('indicators_json', sa.Text(), nullable=False),
        sa.Column('ai_trace_json', sa.Text(), nullable=False),
        sa.Column('logic_fault_json', sa.Text(), nullable=False),
        sa.Column('risk_flags_json', sa.Text(), nullable=False),
        sa.Column('features_json', sa.Text(), nullable=False),
        sa.Column('level_reason', sa.Text(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('authority', sa.String(length=20), nullable=False),
        sa.Column('assessed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['event_id'], ['paper_library_events.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['paper_id'], ['paper_library_papers.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'paper_id', 'model_id', 'prompt_version', 'input_hash',
            name='uq_paper_library_assessment_idem',
        ),
    )
    op.create_index(
        'ix_paper_library_assessments_paper_id', 'paper_library_assessments', ['paper_id']
    )
    op.create_index(
        'ix_paper_library_assessments_event_id', 'paper_library_assessments', ['event_id']
    )
    op.create_index(
        'ix_paper_library_assessments_status', 'paper_library_assessments', ['status']
    )


def downgrade() -> None:
    op.drop_table('paper_library_assessments')
    op.drop_table('paper_library_papers')
    op.drop_table('paper_library_events')
