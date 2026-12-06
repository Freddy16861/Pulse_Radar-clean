"""Topic radar: cached per-event video-topic scores with the user's verdicts, and report snapshots."""
from alembic import op
import sqlalchemy as sa

revision = "013"
down_revision = "012"

def upgrade():
    op.create_table('topic_scores',
        sa.Column('event_id', sa.String(), sa.ForeignKey('events.id'), primary_key=True),
        sa.Column('input_hash', sa.String(), nullable=False),
        sa.Column('screen', sa.Integer(), nullable=True),
        sa.Column('detail_json', sa.JSON(), nullable=True),
        sa.Column('model_name', sa.String(), nullable=False),
        sa.Column('scored_at', sa.String(), nullable=False),
        sa.Column('verdict', sa.String(), nullable=True),
        sa.Column('verdict_at', sa.String(), nullable=True))
    op.create_index('ix_topic_scores_verdict', 'topic_scores', ['verdict'])
    op.create_table('topic_reports',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('task_id', sa.String(), sa.ForeignKey('task_runs.id'), nullable=False, unique=True),
        sa.Column('created_at', sa.String(), nullable=False),
        sa.Column('model_name', sa.String(), nullable=False),
        sa.Column('content_json', sa.JSON(), nullable=False))
    op.create_index('ix_topic_reports_created_at', 'topic_reports', ['created_at'])

def downgrade():
    op.drop_index('ix_topic_reports_created_at', table_name='topic_reports')
    op.drop_table('topic_reports')
    op.drop_index('ix_topic_scores_verdict', table_name='topic_scores')
    op.drop_table('topic_scores')
