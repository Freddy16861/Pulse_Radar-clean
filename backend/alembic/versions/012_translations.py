"""Cache of translated backend texts, one row per (language, source text) hash."""
from alembic import op
import sqlalchemy as sa

revision = "012"
down_revision = "011"

def upgrade():
    op.create_table('translations',
        sa.Column('key', sa.String(), primary_key=True),
        sa.Column('lang', sa.String(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('created_at', sa.String(), nullable=False))
    op.create_index('ix_translations_lang', 'translations', ['lang'])

def downgrade():
    op.drop_index('ix_translations_lang', table_name='translations')
    op.drop_table('translations')
