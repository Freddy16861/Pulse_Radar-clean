"""AI digest per event."""
from alembic import op
import sqlalchemy as sa

revision = "004"
down_revision = "003"

def upgrade():
    with op.batch_alter_table('events') as batch:
        batch.add_column(sa.Column('insight_json', sa.JSON(), nullable=True))

def downgrade():
    with op.batch_alter_table('events') as batch:
        batch.drop_column('insight_json')
