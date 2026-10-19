"""Persistent event clusters: stories, each event's membership, and the judged relations."""
from alembic import op
import sqlalchemy as sa

revision = "008"
down_revision = "007"

def upgrade():
    op.create_table('stories',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('created_at', sa.String(), nullable=False),
        sa.PrimaryKeyConstraint('id'))
    op.create_table('event_clusters',
        sa.Column('event_id', sa.String(), nullable=False),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('story_id', sa.String(), nullable=True),
        sa.Column('occurrence_id', sa.String(), nullable=True),
        sa.Column('role', sa.String(), nullable=True),
        sa.Column('relation', sa.String(), nullable=True),
        sa.Column('confidence', sa.Float(), nullable=True),
        sa.Column('matched_event_id', sa.String(), nullable=True),
        sa.Column('method', sa.String(), nullable=True),
        sa.Column('model', sa.String(), nullable=True),
        sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('locked', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('decided_at', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(['event_id'], ['events.id']),
        sa.ForeignKeyConstraint(['story_id'], ['stories.id']),
        sa.PrimaryKeyConstraint('event_id'))
    op.create_index('ix_event_cluster_story', 'event_clusters', ['story_id'])
    op.create_table('event_relations',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('event_id', sa.String(), nullable=False),
        sa.Column('candidate_event_id', sa.String(), nullable=False),
        sa.Column('relation', sa.String(), nullable=False),
        sa.Column('confidence', sa.Float(), nullable=False),
        sa.Column('note', sa.Text(), nullable=False),
        sa.Column('similarity', sa.Float(), nullable=False),
        sa.Column('model', sa.String(), nullable=False),
        sa.Column('prompt_version', sa.String(), nullable=False),
        sa.Column('task_id', sa.String(), nullable=True),
        sa.Column('created_at', sa.String(), nullable=False),
        sa.ForeignKeyConstraint(['event_id'], ['events.id']),
        sa.ForeignKeyConstraint(['candidate_event_id'], ['events.id']),
        sa.ForeignKeyConstraint(['task_id'], ['task_runs.id']),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_event_relation_event', 'event_relations', ['event_id'])

def downgrade():
    op.drop_index('ix_event_relation_event', table_name='event_relations')
    op.drop_table('event_relations')
    op.drop_index('ix_event_cluster_story', table_name='event_clusters')
    op.drop_table('event_clusters')
    op.drop_table('stories')
