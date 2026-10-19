"""Per-feed HTTP validators for conditional requests."""
from alembic import op
import sqlalchemy as sa

revision = "010"
down_revision = "009"

def upgrade():
    op.create_table('feed_states',
        sa.Column('source_id', sa.String(), nullable=False),
        sa.Column('url', sa.String(), nullable=False),
        sa.Column('etag', sa.String(), nullable=True),
        sa.Column('last_modified', sa.String(), nullable=True),
        sa.Column('response_url', sa.String(), nullable=True),
        sa.Column('config_hash', sa.String(), nullable=False, server_default=''),
        sa.Column('checked_at', sa.String(), nullable=False),
        sa.Column('changed_at', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(['source_id'], ['sources.id']),
        sa.PrimaryKeyConstraint('source_id', 'url'))

def downgrade():
    op.drop_table('feed_states')
