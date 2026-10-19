"""Rule-based daily editions."""
from alembic import op
import sqlalchemy as sa

revision = "009"
down_revision = "008"

def upgrade():
    op.create_table('daily_reports',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('edition_date', sa.String(), nullable=False),
        sa.Column('window_start', sa.String(), nullable=False),
        sa.Column('window_end', sa.String(), nullable=False),
        sa.Column('created_at', sa.String(), nullable=False),
        sa.Column('rule_version', sa.String(), nullable=False),
        sa.Column('content_json', sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('edition_date'))

def downgrade():
    op.drop_table('daily_reports')
