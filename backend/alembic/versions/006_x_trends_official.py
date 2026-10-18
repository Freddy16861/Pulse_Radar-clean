"""X trends now come from X's own trends API instead of the trends24.in mirror."""
from alembic import op

revision = "006"
down_revision = "005"

def upgrade():
    op.execute("UPDATE sources SET url = 'https://x.com/explore/tabs/trending', name = 'X · 热门榜（美国）' "
               "WHERE id = 'x_trends' AND url LIKE '%trends24.in%'")

def downgrade():
    op.execute("UPDATE sources SET url = 'https://trends24.in/united-states/', name = 'X · 热门话题（美国）' WHERE id = 'x_trends'")
