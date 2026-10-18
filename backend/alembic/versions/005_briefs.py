"""Daily brief snapshots."""
from alembic import op
import sqlalchemy as sa

revision = "005"
down_revision = "004"

def upgrade():
    op.create_table('briefs',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('task_id', sa.String(), nullable=False),
        sa.Column('created_at', sa.String(), nullable=False),
        sa.Column('model_name', sa.String(), nullable=False),
        sa.Column('content_json', sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(['task_id'], ['task_runs.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('task_id'))
    op.create_index(op.f('ix_briefs_created_at'), 'briefs', ['created_at'], unique=False)

def downgrade():
    op.drop_index(op.f('ix_briefs_created_at'), table_name='briefs')
    op.drop_table('briefs')
