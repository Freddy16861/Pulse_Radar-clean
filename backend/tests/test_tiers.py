"""Source tiers: seeds, per-feed tiers, ingest, ranking weight and the migration backfill."""
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
import httpx
from sqlalchemy import text
from app import sources
from app.brief import candidates
from app.db import Session, engine
from app.models import Event, EventSignal, FetchRun, Signal, Snapshot, Source, Task
from app.ranking import score
from app.sources import Batch, Item, fetch
from app.tasks import ingest
from app.tiers import best_tier, feed_tier

FIXTURES = Path(__file__).parent / 'fixtures'
REAL_CLIENT = httpx.AsyncClient

def test_seeded_tiers():
    with Session() as s:
        tiers = {source.id: source.tier for source in s.query(Source)}
        feeds = {f['name']: f['tier'] for f in s.get(Source, 'rss_feeds').config_json['feeds']}
        accounts = {a['tier'] for a in s.get(Source, 'instagram_accounts').config_json['accounts']}
    assert tiers['weibo_hot'] == tiers['x_trends'] == tiers['zhihu_hot'] == tiers['bilibili_hotword'] == 'HOT'
    assert tiers['instagram_accounts'] == 'T1' and tiers['hf_trending'] == 'T1_5' and tiers['hn_top'] == 'T2'
    assert feeds['OpenAI News'] == feeds['Google DeepMind'] == feeds['Hugging Face Blog'] == 'T1' and feeds['量子位'] == 'T2'
    assert accounts == {'T1'}

def test_tier_helpers():
    assert best_tier(['T2', None, 'T1_5', 'HOT']) == 'T1_5' and best_tier([None]) is None
    assert feed_tier({'url': 'https://deepmind.google/blog/rss.xml'}, 'T2') == 'T1'
    assert feed_tier({'url': 'https://www.qbitai.com/feed'}, 'T2') == 'T2'
    assert feed_tier({'url': 'https://openai.com/news/rss.xml', 'tier': 'T2'}, 'T2') == 'T2'

async def test_feed_items_carry_their_feed_tier(monkeypatch):
    rss = (FIXTURES / 'rss.xml').read_text(encoding='utf-8')  # real DeepMind feed, trimmed
    monkeypatch.setattr(sources.httpx, 'AsyncClient', lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(lambda request: httpx.Response(200, text=rss)), **kw))
    source = SimpleNamespace(id='rss_feeds', board='feeds', platform='rss', url='', tier='T2',
                             config_json={'feeds': [{'url': 'https://deepmind.google/blog/rss.xml', 'name': 'DeepMind', 'tier': 'T1'}]})
    batch = await fetch(source, 30, 24 * 365 * 10)
    assert batch.items and {item.tier for item in batch.items} == {'T1'}

def test_ingest_keeps_most_first_hand_tier():
    stamp = datetime.now(timezone.utc).isoformat()
    item = lambda tier: Item('C1', 'https://www.instagram.com/p/C1/', 'post', 1, {}, published_at=stamp, tier=tier, byline='@openai')
    with Session.begin() as s:
        task = Task(task_type='scan'); s.add(task); s.flush()
        for source_id, tier in (('instagram_explore', None), ('instagram_accounts', 'T1'), ('instagram_explore', None)):
            source = s.get(Source, source_id)
            run = FetchRun(source_id=source_id, task_id=task.id); s.add(run); s.flush()
            ingest(s, source, run, Batch(source_id, source.board, stamp, [item(tier)], 'success', None, 1, 'headless-chrome-v1', 1))
        assert s.query(Signal).one().tier == 'T1'

def test_official_tier_outranks_same_relevance():
    stamp = datetime.now(timezone.utc).isoformat()
    event = SimpleNamespace(first_seen_at=stamp, title='x', insight_json={'relevance': 70})
    t1, t2, hot = (score(event, ['rss'], [5], [tier])['priority'] for tier in ('T1', 'T2', 'HOT'))
    assert t1 > t2 == hot
    assert score(event, ['rss'], [5], ['T1'])['source_credibility'] == '官方一手'
    assert score(SimpleNamespace(first_seen_at=stamp, title='x', insight_json={'relevance': 95}), ['rss'], [], ['T1'])['creator_fit'] == 95

def test_brief_candidates_prefer_official_reports():
    stamp = datetime.now(timezone.utc).isoformat()
    ids = {}
    with Session.begin() as s:
        task = Task(task_type='scan'); s.add(task); s.flush()
        run = FetchRun(source_id='rss_feeds', task_id=task.id); s.add(run); s.flush()
        for key, tier in (('media', 'T2'), ('official', 'T1')):
            event = Event(title=key, canonical_url=f'https://example.com/{key}', first_seen_at=stamp,
                          insight_json={'title_zh': key, 'what': key, 'category': 'AI 模型', 'relevance': 70, 'tags': [], 'basis': 'summary'})
            signal = Signal(platform='rss', external_id=key, canonical_url=f'https://example.com/{key}', title=key, published_at=stamp, tier=tier)
            s.add_all([event, signal]); s.flush()
            s.add(EventSignal(event_id=event.id, signal_id=signal.id))
            s.add(Snapshot(source_id='rss_feeds', signal_id=signal.id, fetch_run_id=run.id, rank=1, metrics_json={}))
            ids[key] = event.id
    with Session() as s:
        items = candidates(s)
    assert [i['event_id'] for i in items] == [ids['official'], ids['media']] and items[0]['sources'][0]['tier'] == 'T1'

def test_migration_backfills_existing_rows():
    """Upgrade an at-006 database holding pre-tier rows, as the live database was."""
    from alembic import command
    from alembic.config import Config
    from app.settings import ROOT
    cfg = Config(str(ROOT / 'backend/alembic.ini'))
    cfg.set_main_option('script_location', str(ROOT / 'backend/alembic'))
    cfg.set_main_option('sqlalchemy.url', engine.url.render_as_string(hide_password=False).replace('%', '%%'))
    command.downgrade(cfg, '006')
    with engine.begin() as c:
        c.execute(text("UPDATE sources SET config_json = :c WHERE id = 'rss_feeds'"),
                  {'c': '{"feeds": [{"url": "https://openai.com/news/rss.xml", "name": "OpenAI News"}, {"url": "https://sspai.com/feed", "name": "少数派"}]}'})
        c.execute(text("INSERT INTO task_runs (id, task_type, status, priority, payload_json, created_at, retry_count) VALUES ('t', 'scan', 'succeeded', 50, '{}', '2026-10-18', 0)"))
        for source_id in ('rss_feeds', 'weibo_hot', 'hn_top'):
            c.execute(text("INSERT INTO fetch_runs (id, source_id, task_id, started_at, status, count, raw_count, parser_version, duration_ms) VALUES (:id, :id, 't', '2026-10-18', 'success', 1, 1, 'v', 1)"), {'id': source_id})
        for signal_id, platform, url, source_id in (('a', 'rss', 'https://openai.com/index/x/', 'rss_feeds'), ('b', 'rss', 'https://sspai.com/post/1', 'rss_feeds'),
                                                    ('c', 'weibo', 'https://s.weibo.com/weibo?q=x', 'weibo_hot'), ('d', 'hackernews', 'https://openai.com/index/x/', 'hn_top')):
            c.execute(text("INSERT INTO raw_signals (id, platform, external_id, canonical_url, title, first_seen_at, last_seen_at) VALUES (:id, :p, :id, :u, 't', '2026-10-18', '2026-10-18')"),
                      {'id': signal_id, 'p': platform, 'u': url})
            c.execute(text("INSERT INTO metric_snapshots (id, source_id, signal_id, fetch_run_id, observed_at, rank, metrics_json) VALUES (:id, :s, :id, :s, '2026-10-18', 1, '{}')"),
                      {'id': signal_id, 's': source_id})
    command.upgrade(cfg, 'head')
    with Session() as s:
        assert {x.id: x.tier for x in s.query(Signal)} == {'a': 'T1', 'b': 'T2', 'c': 'HOT', 'd': 'T2'}
        assert [f['tier'] for f in s.get(Source, 'rss_feeds').config_json['feeds']] == ['T1', 'T2']
        assert s.get(Source, 'weibo_hot').tier == 'HOT' and s.get(Source, 'instagram_accounts').tier == 'T1'
