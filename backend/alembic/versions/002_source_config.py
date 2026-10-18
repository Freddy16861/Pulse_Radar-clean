"""Per-source config for multi-feed sources (YouTube channels, RSS feeds)."""
from alembic import op
import sqlalchemy as sa

revision = "002"
down_revision = "001"

def upgrade():
    with op.batch_alter_table('sources') as batch:
        batch.add_column(sa.Column('config_json', sa.JSON(), nullable=False, server_default='{}'))

def downgrade():
    with op.batch_alter_table('sources') as batch:
        batch.drop_column('config_json')
