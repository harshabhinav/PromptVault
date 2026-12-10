"""evaluation_engine_tables

Revision ID: 122bd4cb7fe2
Revises: 771cd9e86f59
Create Date: 2026-12-10 01:24:05.151352

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


revision: str = '122bd4cb7fe2'
down_revision: Union[str, Sequence[str], None] = '771cd9e86f59'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'evaluationsession',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('mode', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('blueprint_a_id', sa.Integer(), nullable=True),
        sa.Column('blueprint_b_id', sa.Integer(), nullable=True),
        sa.Column('version_a_id', sa.Integer(), nullable=False),
        sa.Column('version_b_id', sa.Integer(), nullable=False),
        sa.Column('provider', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('judge_model', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('completion_model', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('status', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('winner', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('score_a', sa.Float(), nullable=True),
        sa.Column('score_b', sa.Float(), nullable=True),
        sa.Column('confidence', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('verdict', sa.Text(), nullable=True),
        sa.Column('report_json', sa.Text(), nullable=True),
        sa.Column('parameters_json', sa.Text(), nullable=True),
        sa.Column('weights_json', sa.Text(), nullable=True),
        sa.Column('test_inputs_json', sa.Text(), nullable=True),
        sa.Column('outputs_json', sa.Text(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('completed_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_evaluationsession_user_id'), 'evaluationsession', ['user_id'])
    op.create_index(op.f('ix_evaluationsession_mode'), 'evaluationsession', ['mode'])
    op.create_index(op.f('ix_evaluationsession_status'), 'evaluationsession', ['status'])
    op.create_index(op.f('ix_evaluationsession_blueprint_a_id'), 'evaluationsession', ['blueprint_a_id'])
    op.create_index(op.f('ix_evaluationsession_blueprint_b_id'), 'evaluationsession', ['blueprint_b_id'])
    op.create_index(op.f('ix_evaluationsession_version_a_id'), 'evaluationsession', ['version_a_id'])
    op.create_index(op.f('ix_evaluationsession_version_b_id'), 'evaluationsession', ['version_b_id'])

    op.create_table(
        'evaluationparameterscore',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('session_id', sa.Integer(), nullable=False),
        sa.Column('prompt_label', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('parameter', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('score', sa.Float(), nullable=False),
        sa.Column('explanation', sa.Text(), nullable=True),
        sa.Column('strengths_json', sa.Text(), nullable=True),
        sa.Column('weaknesses_json', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['session_id'], ['evaluationsession.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_evaluationparameterscore_session_id'), 'evaluationparameterscore', ['session_id'])
    op.create_index(op.f('ix_evaluationparameterscore_prompt_label'), 'evaluationparameterscore', ['prompt_label'])
    op.create_index(op.f('ix_evaluationparameterscore_parameter'), 'evaluationparameterscore', ['parameter'])


def downgrade() -> None:
    op.drop_index(op.f('ix_evaluationparameterscore_parameter'), table_name='evaluationparameterscore')
    op.drop_index(op.f('ix_evaluationparameterscore_prompt_label'), table_name='evaluationparameterscore')
    op.drop_index(op.f('ix_evaluationparameterscore_session_id'), table_name='evaluationparameterscore')
    op.drop_table('evaluationparameterscore')

    op.drop_index(op.f('ix_evaluationsession_version_b_id'), table_name='evaluationsession')
    op.drop_index(op.f('ix_evaluationsession_version_a_id'), table_name='evaluationsession')
    op.drop_index(op.f('ix_evaluationsession_blueprint_b_id'), table_name='evaluationsession')
    op.drop_index(op.f('ix_evaluationsession_blueprint_a_id'), table_name='evaluationsession')
    op.drop_index(op.f('ix_evaluationsession_status'), table_name='evaluationsession')
    op.drop_index(op.f('ix_evaluationsession_mode'), table_name='evaluationsession')
    op.drop_index(op.f('ix_evaluationsession_user_id'), table_name='evaluationsession')
    op.drop_table('evaluationsession')
