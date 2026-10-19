"""Source tiers (T1 / T1_5 / T2 / HOT) on sources, feed entries and stored signals."""
import json
from urllib.parse import urlsplit
from alembic import op
import sqlalchemy as sa

revision = "007"
down_revision = "006"

HOT = ('zhihu_hot', 'weibo_tech', 'weibo_hot', 'douyin_hot', 'toutiao_hot', 'baidu_hot', 'juejin_hot', 'bilibili_hotword', 'x_trends', 'x_explore')
TIERS = {**{source: 'HOT' for source in HOT}, 'instagram_accounts': 'T1', 'github_trending': 'T1_5', 'hf_trending': 'T1_5'}
# Frozen copy of tiers.OFFICIAL_HOSTS at the time of this migration.
OFFICIAL = ('openai.com', 'deepmind.google', 'blog.google', 'research.google', 'huggingface.co', 'anthropic.com',
            'ai.meta.com', 'blogs.nvidia.com', 'mistral.ai', 'qwenlm.github.io', 'blogs.microsoft.com')
ORDER = ('T1', 'T1_5', 'T2', 'HOT')

def official(url):
    host = (urlsplit(url).hostname or '').lower()
    return any(host == h or host.endswith('.' + h) for h in OFFICIAL)

def upgrade():
    op.add_column('sources', sa.Column('tier', sa.String(), nullable=False, server_default='T2'))
    op.add_column('raw_signals', sa.Column('tier', sa.String(), nullable=True))
    bind = op.get_bind()
    for source_id, tier in TIERS.items():
        bind.execute(sa.text('UPDATE sources SET tier = :tier WHERE id = :id'), {'tier': tier, 'id': source_id})
    # Explicit tiers on feed entries, so the settings page shows them and they can be edited.
    for source_id, config in bind.execute(sa.text("SELECT id, config_json FROM sources WHERE id IN ('rss_feeds', 'youtube_channels', 'instagram_accounts')")).all():
        config = json.loads(config) if isinstance(config, str) else (config or {})
        for key in ('feeds', 'channels', 'accounts'):
            for entry in config.get(key, []):
                entry.setdefault('tier', 'T1' if source_id == 'instagram_accounts' or official(entry.get('url', '')) else 'T2')
        bind.execute(sa.text('UPDATE sources SET config_json = :c WHERE id = :id'), {'c': json.dumps(config, ensure_ascii=False), 'id': source_id})
    # Stored signals: the most first-hand tier of the sources that saw them; RSS articles by their host.
    rows = bind.execute(sa.text('SELECT DISTINCT m.signal_id, s.tier, s.platform, r.canonical_url FROM metric_snapshots m '
                                'JOIN sources s ON s.id = m.source_id JOIN raw_signals r ON r.id = m.signal_id')).all()
    best = {}
    for signal_id, tier, platform, url in rows:
        if platform == 'rss' and official(url):
            tier = 'T1'
        if signal_id not in best or ORDER.index(tier) < ORDER.index(best[signal_id]):
            best[signal_id] = tier
    for signal_id, tier in best.items():
        bind.execute(sa.text('UPDATE raw_signals SET tier = :tier WHERE id = :id'), {'tier': tier, 'id': signal_id})

def downgrade():
    with op.batch_alter_table('raw_signals') as batch:
        batch.drop_column('tier')
    with op.batch_alter_table('sources') as batch:
        batch.drop_column('tier')
