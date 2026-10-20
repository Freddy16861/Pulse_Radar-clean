"""Event heat: once per independent source in 48 hours, 24-hour half-life, new/rising against six hours ago."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import pytest
from app import heat
from app.db import Session
from app.models import Event, EventCluster, EventSignal, FetchRun, Signal, Snapshot, Story, Task

FIXTURE = {e['key']: e for e in json.loads((Path(__file__).parent / 'fixtures' / 'cluster_events.json').read_text(encoding='utf-8'))}
NOW = datetime.now(timezone.utc)

def event(key, first_seen):
    e = FIXTURE[key]
    with Session.begin() as s:
        row = Event(title=e['title'], canonical_url=e['signals'][0]['url'], first_seen_at=first_seen.isoformat(), insight_json={**e['insight'], 'tags': []})
        s.add(row); s.flush()
        return row.id

def seen(event_id, source_id, platform, at, byline=None, published=None, key=None):
    """One observation of the event by source_id at `at`."""
    with Session.begin() as s:
        signal = s.query(Signal).filter_by(platform=platform, external_id=key or f'{event_id}-{platform}').one_or_none()
        if not signal:
            signal = Signal(platform=platform, external_id=key or f'{event_id}-{platform}', canonical_url=f'https://example.com/{event_id}/{platform}', title='t',
                            byline=byline, published_at=published.isoformat() if published else None, first_seen_at=at.isoformat())
            s.add(signal); s.flush()
            s.add(EventSignal(event_id=event_id, signal_id=signal.id))
        task = Task(task_type='scan'); s.add(task); s.flush()
        run = FetchRun(source_id=source_id, task_id=task.id); s.add(run); s.flush()
        s.add(Snapshot(source_id=source_id, signal_id=signal.id, fetch_run_id=run.id, observed_at=at.isoformat(), rank=1, metrics_json={}))

def one_story(*event_ids):
    with Session.begin() as s:
        story = Story(); s.add(story); s.flush()
        for i, event_id in enumerate(event_ids):
            s.add(EventCluster(event_id=event_id, status='done', story_id=story.id, occurrence_id='o', role='root' if i == 0 else 'occurrence', method='pi'))
        return story.id

def compute():
    with Session() as s:
        return heat.compute(s, NOW)

def test_each_source_counts_once_and_halves_every_day():
    hn = event('e1', NOW - timedelta(hours=30))
    for hours in (30, 20, 1):  # three scans of the same front page
        seen(hn, 'hn_top', 'hackernews', NOW - timedelta(hours=hours))
    old = event('e13', NOW - timedelta(hours=30))
    seen(old, 'github_trending', 'github', NOW - timedelta(hours=24))
    gone = event('e14', NOW - timedelta(days=4))
    seen(gone, 'github_trending', 'github', NOW - timedelta(hours=50), key='gone')
    h = compute()
    assert h[hn]['sources'] == 1 and h[hn]['heat'] == pytest.approx(0.5 ** (1 / 24), abs=.01)
    assert h[old]['heat'] == pytest.approx(.5, abs=.01)
    assert gone not in h  # nothing inside 48 hours

def test_story_counts_independent_sources_across_platforms():
    x = event('e0', NOW - timedelta(hours=10))
    thread = event('e1', NOW - timedelta(hours=10))
    seen(x, 'x_explore', 'x', NOW - timedelta(hours=1))
    seen(thread, 'reddit_hot', 'reddit', NOW - timedelta(hours=1), published=NOW - timedelta(hours=11))
    seen(thread, 'hn_top', 'hackernews', NOW - timedelta(hours=2))
    story = one_story(thread, x)
    h = compute()
    assert x not in h and thread not in h
    assert h[story]['sources'] == 3 and h[story]['platforms'] == ['hackernews', 'reddit', 'x'] and sorted(h[story]['events']) == sorted([x, thread])

def test_feeds_count_each_feed_at_its_publication_time():
    posts = [event(k, NOW - timedelta(hours=3)) for k in ('e2', 'e3', 'e4', 'e5')]
    for event_id in posts:  # four Gemini posts from one blog, picked up by the same scan
        seen(event_id, 'rss_feeds', 'rss', NOW - timedelta(hours=3), byline='Google DeepMind News', published=NOW - timedelta(hours=27))
    demo = event('e6', NOW - timedelta(hours=3))
    seen(demo, 'instagram_accounts', 'instagram', NOW - timedelta(hours=3), byline='@googledeepmind', published=NOW - timedelta(hours=3))
    story = one_story(*posts, demo)
    h = compute()[story]
    # One blog is one source, dated by publication; the Instagram account is another.
    assert h['sources'] == 2 and h['heat'] == pytest.approx(.5 ** (27 / 24) + .5 ** (3 / 24), abs=.01)

def test_new_and_rising_against_six_hours_ago():
    fresh = event('e15', NOW - timedelta(hours=2))
    seen(fresh, 'instagram_accounts', 'instagram', NOW - timedelta(hours=2), byline='@nvidia', published=NOW - timedelta(hours=2))
    rising = event('e0', NOW - timedelta(hours=20))
    seen(rising, 'x_explore', 'x', NOW - timedelta(hours=20))
    for source, platform in (('hn_top', 'hackernews'), ('reddit_hot', 'reddit'), ('weibo_tech', 'weibo')):
        seen(rising, source, platform, NOW - timedelta(hours=1))
    steady = event('e13', NOW - timedelta(hours=20))
    for hours in (20, 7, 1):
        seen(steady, 'github_trending', 'github', NOW - timedelta(hours=hours))
    h = compute()
    assert h[fresh]['trend'] == 'new'
    assert h[rising]['trend'] == 'rising' and h[rising]['trend_pct'] > 100 and h[rising]['sources'] == 4
    assert h[steady]['trend'] == 'steady'
    # A story seen days ago is not "new" because one of its reports is.
    later = event('e16', NOW - timedelta(hours=1))
    seen(later, 'instagram_accounts', 'instagram', NOW - timedelta(hours=1), byline='@nvidia', published=NOW - timedelta(hours=1))
    old_member = event('e14', NOW - timedelta(days=5))
    story = one_story(old_member, later)
    assert compute()[story]['trend'] != 'new'

def test_heat_drives_ranking_api_and_insights(client):
    quiet = event('e13', NOW - timedelta(hours=5))
    seen(quiet, 'github_trending', 'github', NOW - timedelta(hours=5), published=datetime(2023, 1, 1, tzinfo=timezone.utc))
    loud = event('e14', NOW - timedelta(hours=5))
    for source, platform in (('github_trending', 'github'), ('hn_top', 'hackernews'), ('reddit_hot', 'reddit'), ('x_explore', 'x')):
        seen(loud, source, platform, NOW - timedelta(hours=1), published=datetime(2023, 1, 1, tzinfo=timezone.utc))
    items = client.get('/api/events?sort=heat').json()['items']
    assert [i['id'] for i in items] == [loud, quiet]
    assert items[0]['score_json']['heat_sources'] == 4 and items[0]['score_json']['priority'] > items[1]['score_json']['priority']
    hot = client.get('/api/insights').json()['hot']
    assert hot[0]['id'] == loud and hot[0]['sources'] == 4 and hot[0]['trend'] == 'new'

def test_radar_drops_gossip_stories_but_keeps_tech_stories_a_hot_list_also_carries(client):
    tech, hot_copy, gossip = event('e4', NOW - timedelta(hours=3)), event('e9', NOW - timedelta(hours=3)), event('e10', NOW - timedelta(hours=3))
    with Session.begin() as s:
        s.get(Event, hot_copy).insight_json = {**s.get(Event, hot_copy).insight_json, 'category': '大众热点', 'relevance': 30}
        s.get(Event, gossip).insight_json = {**s.get(Event, gossip).insight_json, 'category': '大众热点', 'relevance': 20}
    one_story(tech, hot_copy)  # the AI story also trending on Weibo
    seen(tech, 'hn_top', 'hackernews', NOW - timedelta(hours=1))
    seen(hot_copy, 'weibo_hot', 'weibo', NOW - timedelta(hours=1))
    for source, platform in (('weibo_hot', 'weibo'), ('douyin_hot', 'douyin'), ('baidu_hot', 'baidu')):
        seen(gossip, source, platform, NOW - timedelta(hours=1))
    hot = client.get('/api/insights').json()['hot']
    assert [h['id'] for h in hot] == [tech] and hot[0]['sources'] == 2
