"""Days each feed published on (last 90 days), for judging its own update rhythm."""
from alembic import op
import sqlalchemy as sa

revision = "011"
down_revision = "010"

def upgrade():
    with op.batch_alter_table('feed_states') as batch:
        batch.add_column(sa.Column('output_days', sa.JSON(), nullable=True))
        batch.add_column(sa.Column('last_entry_day', sa.String(), nullable=True))

def downgrade():
    with op.batch_alter_table('feed_states') as batch:
        batch.drop_column('last_entry_day')
        batch.drop_column('output_days')
