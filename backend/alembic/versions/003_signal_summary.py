"""Source-provided summary and byline per signal; Hugging Face moves to its public API."""
from alembic import op
import sqlalchemy as sa

revision = "003"
down_revision = "002"

def upgrade():
    with op.batch_alter_table('raw_signals') as batch:
        batch.add_column(sa.Column('summary', sa.Text(), nullable=True))
        batch.add_column(sa.Column('byline', sa.String(), nullable=True))
    # Jina rate-blocks anonymous huggingface.co reads; the official API is direct and carries real counts.
    op.execute(sa.text("UPDATE sources SET url = :url WHERE id = 'hf_trending'").bindparams(url='https://huggingface.co/api/models?sort=trendingScore&limit=30&expand[]=pipeline_tag&expand[]=likes&expand[]=downloads&expand[]=createdAt&expand[]=trendingScore&expand[]=safetensors'))

def downgrade():
    op.execute(sa.text("UPDATE sources SET url = 'https://huggingface.co/models?sort=trending' WHERE id = 'hf_trending'"))
    with op.batch_alter_table('raw_signals') as batch:
        batch.drop_column('byline')
        batch.drop_column('summary')
